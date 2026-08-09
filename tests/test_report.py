import datetime
import unittest

from arvan.report import (
    BucketReport,
    DayUsage,
    Report,
    build_days,
    build_report,
    parse_report_date,
)

START = datetime.date(2026, 8, 1)
END = datetime.date(2026, 8, 7)


def row(date, upload=0, bypass=0, cached=0, storage=0):
    return {
        "reportDate": date,
        "uploadBytes": upload,
        "bypassTrafficBytes": bypass,
        "cachedTrafficBytes": cached,
        "storageBytes": storage,
    }


class TestParseReportDate(unittest.TestCase):
    def test_formats(self):
        self.assertEqual(
            parse_report_date("2026-08-01T00:00:00Z"), datetime.date(2026, 8, 1)
        )
        self.assertEqual(parse_report_date("2026-08-01"), datetime.date(2026, 8, 1))
        self.assertEqual(
            parse_report_date("2026-08-01T12:30:00+03:30"), datetime.date(2026, 8, 1)
        )

    def test_junk(self):
        self.assertIsNone(parse_report_date(""))
        self.assertIsNone(parse_report_date(None))
        self.assertIsNone(parse_report_date("not-a-date"))
        self.assertIsNone(parse_report_date(12345))


class TestBuildDays(unittest.TestCase):
    def test_fills_every_day_in_range(self):
        days = build_days([row("2026-08-03T00:00:00Z", upload=100)], START, END)
        self.assertEqual(len(days), 7)
        self.assertEqual([d.date for d in days][0], START)
        self.assertEqual([d.date for d in days][-1], END)
        self.assertEqual(days[2].upload, 100)
        self.assertTrue(days[0].missing)
        self.assertFalse(days[2].missing)

    def test_drops_rows_outside_range(self):
        rows = [row("2026-07-31", upload=5), row("2026-08-09", upload=9)]
        days = build_days(rows, START, END)
        self.assertEqual(sum(d.upload for d in days), 0)
        self.assertTrue(all(d.missing for d in days))

    def test_merges_duplicate_days(self):
        rows = [
            row("2026-08-01", upload=10, bypass=1, storage=500),
            row("2026-08-01", upload=5, cached=2, storage=800),
        ]
        days = build_days(rows, START, END)
        self.assertEqual(days[0].upload, 15)
        self.assertEqual(days[0].bypass, 1)
        self.assertEqual(days[0].cached, 2)
        self.assertEqual(days[0].storage, 800)

    def test_float_and_null_values(self):
        days = build_days(
            [row("2026-08-01", upload=1.6, bypass=None, cached="3")], START, END
        )
        self.assertEqual(days[0].upload, 2)
        self.assertEqual(days[0].bypass, 0)
        self.assertEqual(days[0].cached, 3)

    def test_totals(self):
        day = DayUsage(date=START, upload=1, bypass=2, cached=3)
        self.assertEqual(day.download, 5)
        self.assertEqual(day.total_traffic, 6)


class FakeClient:
    """Stand-in for arvan.api.Client, no network."""

    def __init__(self, buckets, usage, fail_usage_for=(), operations=None):
        self._buckets = buckets
        self._usage = usage
        self._fail = set(fail_usage_for)
        self._operations = operations or {}
        self.calls = []

    def list_buckets(self):
        return self._buckets

    def usage_rate(self, start, end, bucket=None):
        self.calls.append(("usage", bucket, start, end))
        if bucket in self._fail:
            from arvan.api import ApiError

            raise ApiError(404, "bucket not found")
        return self._usage.get(bucket, [])

    def bucket_metrics(self, bucket):
        return {"totalObjects": 3, "bucketSize": 999}

    def operations(self, start, end, bucket=None):
        return self._operations.get(bucket, [])

    def storage_usage(self, bucket=None):
        return {"storageBytes": 1024, "objectsCount": 3, "bucketsCount": 2}

    def traffic_usage(self, start, end, bucket=None):
        return {"uploadBytes": 10, "bypassTrafficBytes": 20, "cachedTrafficBytes": 30}


class TestBuildReport(unittest.TestCase):
    def make_client(self, **kwargs):
        buckets = [
            {"name": "small", "region": "ir-central1", "regionType": "STANDARD"},
            {"name": "big", "region": "ir-northwest1", "regionType": "HI_OPS"},
        ]
        usage = {
            "small": [row("2026-08-01", upload=1)],
            "big": [row("2026-08-01", upload=1000), row("2026-08-02", cached=500)],
        }
        return FakeClient(buckets, usage, **kwargs)

    def test_sorted_by_traffic_desc(self):
        report = build_report(self.make_client(), START, END)
        self.assertEqual([b.name for b in report.buckets], ["big", "small"])
        self.assertEqual(report.buckets[0].total_traffic, 1500)

    def test_bucket_filter(self):
        report = build_report(self.make_client(), START, END, only_buckets=["small"])
        self.assertEqual([b.name for b in report.buckets], ["small"])

    def test_unknown_bucket_still_reported(self):
        report = build_report(self.make_client(), START, END, only_buckets=["ghost"])
        self.assertEqual([b.name for b in report.buckets], ["ghost"])
        self.assertEqual(len(report.buckets[0].days), 7)

    def test_failing_bucket_does_not_kill_report(self):
        client = self.make_client(fail_usage_for=["big"])
        report = build_report(client, START, END)
        by_name = {b.name: b for b in report.buckets}
        self.assertIn("bucket not found", by_name["big"].error)
        self.assertEqual(by_name["small"].total_traffic, 1)
        self.assertEqual(len(by_name["big"].days), 7)

    def test_skipping_extra_calls(self):
        report = build_report(
            self.make_client(), START, END, with_metrics=False, with_operations=False
        )
        self.assertEqual(report.buckets[0].metrics, {})
        self.assertEqual(report.buckets[0].operations, [])

    def test_account_summary_present(self):
        report = build_report(self.make_client(), START, END)
        self.assertEqual(report.account_storage["objectsCount"], 3)
        self.assertEqual(report.account_traffic["uploadBytes"], 10)


class TestBucketTotals(unittest.TestCase):
    def test_last_storage_ignores_missing_days(self):
        bucket = BucketReport(name="b")
        bucket.days = [
            DayUsage(date=START, storage=100),
            DayUsage(date=START + datetime.timedelta(days=1), storage=300),
            DayUsage(date=START + datetime.timedelta(days=2), missing=True),
        ]
        self.assertEqual(bucket.last_storage, 300)
        self.assertEqual(bucket.peak_storage, 300)

    def test_empty_bucket(self):
        bucket = BucketReport(name="b")
        self.assertEqual(bucket.total_traffic, 0)
        self.assertEqual(bucket.peak_storage, 0)
        self.assertEqual(bucket.last_storage, 0)

    def test_report_dates_span(self):
        self.assertEqual(len(Report(start=START, end=END).dates), 7)


if __name__ == "__main__":
    unittest.main()

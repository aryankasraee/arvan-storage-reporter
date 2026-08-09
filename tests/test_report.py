import datetime
import unittest

from arvan.report import DayUsage, Report, build_days, build_report, parse_report_date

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
        self.assertEqual(days[0].date, START)
        self.assertEqual(days[-1].date, END)
        self.assertEqual(days[2].upload, 100)
        self.assertTrue(days[0].missing)
        self.assertFalse(days[2].missing)

    def test_drops_rows_outside_range(self):
        # The server-side date filter is undocumented, so the client re-applies
        # the range; a response covering more days must not leak in.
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

    def test_day_totals(self):
        day = DayUsage(date=START, upload=1, bypass=2, cached=3)
        self.assertEqual(day.download, 5)
        self.assertEqual(day.total_traffic, 6)


class FakeClient:
    """Stand-in for arvan.api.Client, no network.

    Its report methods take no bucket argument, mirroring the real client:
    the API ignores that parameter, so it is not offered.
    """

    def __init__(self, rows, fail=()):
        self.rows = rows
        self.fail = set(fail)
        self.calls = []

    def _maybe_fail(self, name):
        if name in self.fail:
            from arvan.api import ApiError

            raise ApiError(500, f"{name} exploded")

    def usage_rate(self, start, end):
        self.calls.append(("usage_rate", start, end))
        self._maybe_fail("usage_rate")
        return self.rows

    def operations(self, start, end):
        self.calls.append(("operations", start, end))
        self._maybe_fail("operations")
        return [
            {"category": "get_obj", "successfulOpsCount": 10, "totalOpsCount": 12}
        ]

    def storage_usage(self):
        self._maybe_fail("storage_usage")
        return {"storageBytes": 1024, "objectsCount": 3, "bucketsCount": 2}

    def traffic_usage(self, start, end):
        self._maybe_fail("traffic_usage")
        return {"uploadBytes": 10, "bypassTrafficBytes": 20, "cachedTrafficBytes": 30}


class TestBuildReport(unittest.TestCase):
    def test_happy_path(self):
        client = FakeClient([row("2026-08-01", upload=1000, cached=500)])
        report = build_report(client, START, END)
        self.assertEqual(len(report.days), 7)
        self.assertEqual(report.total_traffic, 1500)
        self.assertEqual(report.storage["objectsCount"], 3)
        self.assertEqual(report.traffic["uploadBytes"], 10)
        self.assertEqual(report.operations[0]["category"], "get_obj")
        self.assertEqual(report.warnings, [])

    def test_range_is_passed_through(self):
        client = FakeClient([])
        build_report(client, START, END)
        self.assertIn(("usage_rate", "2026-08-01", "2026-08-07"), client.calls)

    def test_failing_daily_report_becomes_a_warning(self):
        report = build_report(FakeClient([], fail=["usage_rate"]), START, END)
        self.assertEqual(len(report.days), 7)
        self.assertTrue(all(d.missing for d in report.days))
        self.assertTrue(any("گزارش روزانه" in w for w in report.warnings))

    def test_each_secondary_failure_is_isolated(self):
        report = build_report(
            FakeClient([row("2026-08-01", upload=7)],
                       fail=["operations", "storage_usage", "traffic_usage"]),
            START,
            END,
        )
        self.assertEqual(report.total_upload, 7)  # main table survives
        self.assertEqual(len(report.warnings), 3)

    def test_auth_error_propagates(self):
        from arvan.api import AuthError

        class Unauthorized(FakeClient):
            def usage_rate(self, start, end):
                raise AuthError(401, "nope")

        with self.assertRaises(AuthError):
            build_report(Unauthorized([]), START, END)

    def test_report_totals(self):
        report = Report(start=START, end=END)
        report.days = [
            DayUsage(date=START, upload=1, bypass=2, cached=3, storage=100),
            DayUsage(date=END, upload=1, bypass=1, cached=1, storage=300),
        ]
        self.assertEqual(report.total_upload, 2)
        self.assertEqual(report.total_bypass, 3)
        self.assertEqual(report.total_cached, 4)
        self.assertEqual(report.total_traffic, 9)
        self.assertEqual(report.peak_storage, 300)

    def test_empty_report_totals(self):
        report = Report(start=START, end=END)
        self.assertEqual(report.total_traffic, 0)
        self.assertEqual(report.peak_storage, 0)


if __name__ == "__main__":
    unittest.main()

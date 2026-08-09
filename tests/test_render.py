import datetime
import json
import unittest

from arvan import render
from arvan.report import BucketReport, DayUsage, Report

START = datetime.date(2026, 8, 1)
END = datetime.date(2026, 8, 7)


def make_report():
    days = []
    for i in range(7):
        day = DayUsage(
            date=START + datetime.timedelta(days=i),
            upload=1024 * 1024 * (i + 1),
            bypass=1024 * 1024 * 10,
            cached=1024 * 1024 * 2,
            storage=1024 * 1024 * 1024,
        )
        days.append(day)
    days[3] = DayUsage(date=START + datetime.timedelta(days=3), missing=True)

    ok = BucketReport(
        name="my-bucket",
        region="ir-central1",
        region_type="STANDARD",
        days=days,
        metrics={
            "totalObjects": 574,
            "bucketSize": 3953938432,
            "multiPartObjects": 2,
            "requestsByType": {"putObject": 5, "getObject": 43},
        },
        operations=[
            {"category": "putObject", "successfulOpsCount": 100, "totalOpsCount": 120}
        ],
    )
    broken = BucketReport(name="broken", error="bucket not found")
    return Report(
        start=START,
        end=END,
        buckets=[ok, broken],
        account_storage={
            "storageBytes": 1073741824,
            "objectsCount": 1000,
            "bucketsCount": 5,
            "maxBucketsCount": 100,
        },
        account_traffic={
            "uploadBytes": 536870912,
            "bypassTrafficBytes": 268435456,
            "cachedTrafficBytes": 134217728,
        },
        warnings=["نمونه هشدار"],
    )


class TestHumanBytes(unittest.TestCase):
    def test_auto_scaling(self):
        self.assertEqual(render.human_bytes(0), "0.00 B")
        self.assertEqual(render.human_bytes(1024), "1.00 KB")
        self.assertEqual(render.human_bytes(1024 ** 3), "1.00 GB")
        self.assertEqual(render.human_bytes(None), "0.00 B")

    def test_forced_unit(self):
        self.assertEqual(render.human_bytes(1024 ** 3, "MB"), "1,024.00 MB")
        self.assertEqual(render.human_bytes(512, "KB"), "0.50 KB")


class TestText(unittest.TestCase):
    def setUp(self):
        self.out = render.render_text(make_report())

    def test_lists_buckets_and_weekdays(self):
        self.assertIn("my-bucket", self.out)
        self.assertIn("شنبه", self.out)
        self.assertIn("جمعه", self.out)

    def test_shows_error_bucket(self):
        self.assertIn("broken", self.out)
        self.assertIn("bucket not found", self.out)

    def test_shows_storage_and_account_summary(self):
        self.assertIn("استوریج", self.out)
        self.assertIn("خلاصه‌ی کل حساب", self.out)
        self.assertIn("574", self.out)

    def test_missing_day_footnote(self):
        self.assertIn("*", self.out)

    def test_empty_report(self):
        out = render.render_text(Report(start=START, end=END))
        self.assertIn("هیچ باکتی پیدا نشد", out)

    def test_calendar_modes(self):
        rep = make_report()
        self.assertIn("1405-05-10", render.render_text(rep, "jalali"))
        self.assertIn("2026-08-01", render.render_text(rep, "gregorian"))


class TestJson(unittest.TestCase):
    def test_parses_and_has_expected_shape(self):
        data = json.loads(render.render_json(make_report()))
        self.assertEqual(data["range"]["from"], "2026-08-01")
        self.assertEqual(len(data["buckets"][0]["days"]), 7)
        first = data["buckets"][0]["days"][0]
        self.assertEqual(first["downloadBytes"], first["bypassTrafficBytes"] + first["cachedTrafficBytes"])
        self.assertTrue(data["buckets"][0]["days"][3]["noData"])
        self.assertEqual(data["account"]["storage"]["objectsCount"], 1000)


class TestCsv(unittest.TestCase):
    def test_header_and_row_count(self):
        lines = render.render_csv(make_report()).strip().splitlines()
        self.assertTrue(lines[0].startswith("bucket,region,date"))
        # 7 days for the good bucket, 0 for the errored one
        self.assertEqual(len(lines), 8)


class TestHtml(unittest.TestCase):
    def setUp(self):
        self.out = render.render_html(make_report())

    def test_is_self_contained(self):
        self.assertIn("<!doctype html>", self.out)
        self.assertNotIn("http://", self.out)
        self.assertNotIn("https://", self.out)
        self.assertIn("<style>", self.out)

    def test_rtl_and_theme_tokens(self):
        self.assertIn("dir='rtl'", self.out)
        self.assertIn("prefers-color-scheme: dark", self.out)
        self.assertIn('[data-theme="dark"]', self.out)

    def test_contains_data(self):
        self.assertIn("my-bucket", self.out)
        self.assertIn("bucket not found", self.out)
        self.assertIn("574", self.out)

    def test_escapes_bucket_names(self):
        rep = Report(start=START, end=END, buckets=[BucketReport(name="<script>x")])
        out = render.render_html(rep)
        self.assertNotIn("<script>x", out)
        self.assertIn("&lt;script&gt;x", out)


if __name__ == "__main__":
    unittest.main()

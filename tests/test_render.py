import datetime
import json
import unittest

from arvan import render
from arvan.report import DayUsage, Report

START = datetime.date(2026, 8, 1)
END = datetime.date(2026, 8, 7)
MB = 1024 * 1024


def make_report():
    days = []
    for i in range(7):
        days.append(
            DayUsage(
                date=START + datetime.timedelta(days=i),
                upload=MB * (i + 1),
                bypass=MB * 10,
                cached=MB * 2,
                storage=1024 * MB,
            )
        )
    days[3] = DayUsage(date=START + datetime.timedelta(days=3), missing=True)

    return Report(
        start=START,
        end=END,
        days=days,
        operations=[
            {"category": "get_obj", "successfulOpsCount": 100, "totalOpsCount": 120}
        ],
        storage={
            "storageBytes": 1024 ** 3,
            "objectsCount": 1000,
            "bucketsCount": 5,
            "maxBucketsCount": 100,
        },
        traffic={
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

    def test_weekdays_and_totals(self):
        self.assertIn("شنبه", self.out)
        self.assertIn("جمعه", self.out)
        self.assertIn("جمع", self.out)

    def test_says_it_is_account_wide(self):
        # The report must never be mistaken for a per-bucket breakdown.
        self.assertIn("کل حساب", self.out)
        self.assertIn("arvan_buckets.py", self.out)

    def test_shows_storage_and_operations(self):
        self.assertIn("استوریج", self.out)
        self.assertIn("1,000", self.out)
        self.assertIn("get_obj", self.out)

    def test_missing_day_footnote(self):
        self.assertIn("*", self.out)

    def test_warnings_shown(self):
        self.assertIn("نمونه هشدار", self.out)

    def test_calendar_modes(self):
        rep = make_report()
        self.assertIn("1405-05-10", render.render_text(rep, "jalali"))
        self.assertIn("2026-08-01", render.render_text(rep, "gregorian"))

    def test_empty_report_still_renders(self):
        out = render.render_text(Report(start=START, end=END))
        self.assertIn("مصرف کل حساب", out)


class TestJson(unittest.TestCase):
    def test_shape(self):
        data = json.loads(render.render_json(make_report()))
        self.assertEqual(data["scope"], "account")
        self.assertEqual(data["range"]["from"], "2026-08-01")
        self.assertEqual(len(data["days"]), 7)
        first = data["days"][0]
        self.assertEqual(
            first["downloadBytes"],
            first["bypassTrafficBytes"] + first["cachedTrafficBytes"],
        )
        self.assertTrue(data["days"][3]["noData"])
        self.assertEqual(data["storage"]["objectsCount"], 1000)

    def test_no_bucket_key_anywhere(self):
        # Nothing in this payload is per-bucket; a "buckets" key would imply
        # data the API does not provide.
        raw = render.render_json(make_report())
        self.assertNotIn('"buckets"', raw)


class TestCsv(unittest.TestCase):
    def test_header_and_row_count(self):
        lines = render.render_csv(make_report()).strip().splitlines()
        self.assertTrue(lines[0].startswith("date,date_jalali,weekday"))
        self.assertEqual(len(lines), 8)  # header + 7 days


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

    def test_carries_the_scope_note(self):
        self.assertIn("کل حساب", self.out)
        self.assertIn("arvan_buckets.py", self.out)

    def test_contains_data(self):
        self.assertIn("1,000", self.out)
        self.assertIn("get_obj", self.out)

    def test_empty_report_still_renders(self):
        out = render.render_html(Report(start=START, end=END))
        self.assertIn("<!doctype html>", out)


if __name__ == "__main__":
    unittest.main()

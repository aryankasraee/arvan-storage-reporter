import datetime
import unittest

import arvan_report
from arvan_report import AUTO, auto_name, build_parser, resolve_output, resolve_range

START = datetime.date(2026, 8, 1)
END = datetime.date(2026, 8, 7)


AT = datetime.datetime(2026, 8, 9, 14, 5)


class TestResolveOutput(unittest.TestCase):
    def test_auto_name_uses_the_range_and_run_time(self):
        self.assertEqual(
            resolve_output(AUTO, "html", "", START, END, moment=AT),
            "arvan-report_2026-08-01_2026-08-07_1405.html",
        )

    def test_two_runs_the_same_day_do_not_collide(self):
        morning = auto_name("html", START, END, moment=datetime.datetime(2026, 8, 9, 9, 0))
        evening = auto_name("html", START, END, moment=datetime.datetime(2026, 8, 9, 21, 0))
        self.assertNotEqual(morning, evening)

    def test_alias_and_tag_in_name(self):
        name = auto_name("csv", START, END, alias="classeh", tag="before deploy", moment=AT)
        self.assertEqual(
            name, "arvan-report_classeh_2026-08-01_2026-08-07_1405_before-deploy.csv"
        )

    def test_outdir_applies_to_relative_paths(self):
        self.assertEqual(
            resolve_output("out.csv", "csv", "/app/storage", START, END),
            "/app/storage/out.csv",
        )
        self.assertEqual(
            resolve_output(AUTO, "json", "/app/storage", START, END, moment=AT),
            "/app/storage/arvan-report_2026-08-01_2026-08-07_1405.json",
        )

    def test_absolute_path_ignores_outdir(self):
        self.assertEqual(
            resolve_output("/tmp/x.html", "html", "/app/storage", START, END),
            "/tmp/x.html",
        )

    def test_stdout_passes_through(self):
        self.assertEqual(resolve_output("-", "json", "/app/storage", START, END), "-")


class TestResolveRange(unittest.TestCase):
    def parse(self, argv):
        return build_parser().parse_args(argv)

    def test_days_default(self):
        start, end = resolve_range(self.parse([]))
        self.assertEqual((end - start).days, 6)

    def test_explicit_range_accepts_jalali(self):
        start, end = resolve_range(self.parse(["--from", "1405-05-10", "--to", "1405-05-16"]))
        self.assertEqual(start, START)
        self.assertEqual(end, END)

    def test_half_range_rejected(self):
        with self.assertRaises(SystemExit):
            resolve_range(self.parse(["--from", "1405-05-10"]))

    def test_reversed_range_rejected(self):
        with self.assertRaises(SystemExit):
            resolve_range(self.parse(["--to", "1405-05-10", "--from", "1405-05-16"]))

    def test_zero_days_rejected(self):
        with self.assertRaises(SystemExit):
            resolve_range(self.parse(["--days", "0"]))


class TestApiKey(unittest.TestCase):
    def test_cli_value_wins(self):
        self.assertEqual(arvan_report.read_api_key("  abc  "), "abc")

    def test_env_fallback(self):
        import os

        os.environ["ARVAN_API_KEY"] = "from-env"
        try:
            self.assertEqual(arvan_report.read_api_key(None), "from-env")
        finally:
            del os.environ["ARVAN_API_KEY"]


class TestKeyPrefix(unittest.TestCase):
    def test_bare_key_gets_apikey_prefix(self):
        from arvan.api import Client

        self.assertEqual(Client("abc123").api_key, "Apikey abc123")
        self.assertEqual(Client("Apikey abc123").api_key, "Apikey abc123")
        self.assertEqual(Client("Bearer xyz").api_key, "Bearer xyz")

    def test_empty_key_rejected(self):
        from arvan.api import Client

        with self.assertRaises(ValueError):
            Client("")


if __name__ == "__main__":
    unittest.main()

import datetime
import unittest

from arvan import dates


class TestJdn(unittest.TestCase):
    def test_gregorian_jdn_matches_proleptic_ordinal(self):
        for d in (
            datetime.date(1970, 1, 1),
            datetime.date(2000, 2, 29),
            datetime.date(2026, 8, 9),
            datetime.date(2100, 12, 31),
        ):
            self.assertEqual(
                dates.gregorian_to_jdn(d.year, d.month, d.day),
                d.toordinal() + 1721425,
                d,
            )

    def test_jdn_roundtrip(self):
        d = datetime.date(2020, 3, 20)
        for _ in range(4000):
            jdn = dates.gregorian_to_jdn(d.year, d.month, d.day)
            self.assertEqual(dates.jdn_to_gregorian(jdn), (d.year, d.month, d.day))
            d += datetime.timedelta(days=1)


class TestJalali(unittest.TestCase):
    ANCHORS = {
        (1399, 1, 1): datetime.date(2020, 3, 20),
        (1400, 1, 1): datetime.date(2021, 3, 21),
        (1401, 1, 1): datetime.date(2022, 3, 21),
        (1402, 1, 1): datetime.date(2023, 3, 21),
        (1403, 1, 1): datetime.date(2024, 3, 20),
        (1404, 1, 1): datetime.date(2025, 3, 21),
        (1405, 1, 1): datetime.date(2026, 3, 21),
        (1403, 12, 30): datetime.date(2025, 3, 20),
    }

    def test_known_anchors(self):
        for jalali, gregorian in self.ANCHORS.items():
            self.assertEqual(dates.from_jalali(*jalali), gregorian, jalali)
            self.assertEqual(dates.to_jalali(gregorian), jalali, gregorian)

    def test_roundtrip_over_ten_years(self):
        d = datetime.date(2018, 1, 1)
        while d.year < 2028:
            self.assertEqual(dates.from_jalali(*dates.to_jalali(d)), d, d)
            d += datetime.timedelta(days=1)

    def test_1403_is_leap_and_1404_is_not(self):
        # A leap year has Esfand 30 and 366 days.
        self.assertEqual(dates.to_jalali(datetime.date(2025, 3, 20)), (1403, 12, 30))
        year_1403 = (
            dates.from_jalali(1404, 1, 1) - dates.from_jalali(1403, 1, 1)
        ).days
        year_1404 = (
            dates.from_jalali(1405, 1, 1) - dates.from_jalali(1404, 1, 1)
        ).days
        self.assertEqual(year_1403, 366)
        self.assertEqual(year_1404, 365)


class TestWeekday(unittest.TestCase):
    def test_saturday_is_first(self):
        # 2026-08-08 is a Saturday.
        self.assertEqual(dates.weekday_fa(datetime.date(2026, 8, 8)), "شنبه")
        self.assertEqual(dates.weekday_fa(datetime.date(2026, 8, 9)), "یک‌شنبه")
        self.assertEqual(dates.weekday_fa(datetime.date(2026, 8, 14)), "جمعه")


class TestParsing(unittest.TestCase):
    def test_jalali_year_detected(self):
        self.assertEqual(dates.parse_date("1405-01-01"), datetime.date(2026, 3, 21))

    def test_gregorian_year_kept(self):
        self.assertEqual(dates.parse_date("2026-08-09"), datetime.date(2026, 8, 9))

    def test_slashes_allowed(self):
        self.assertEqual(dates.parse_date("1405/1/1"), datetime.date(2026, 3, 21))

    def test_bad_input(self):
        with self.assertRaises(ValueError):
            dates.parse_date("nope")


class TestRanges(unittest.TestCase):
    def test_last_n_days_ends_yesterday(self):
        today = datetime.date(2026, 8, 9)
        start, end = dates.last_n_days(7, today)
        self.assertEqual(end, datetime.date(2026, 8, 8))
        self.assertEqual(start, datetime.date(2026, 8, 2))
        self.assertEqual(len(dates.date_range(start, end)), 7)

    def test_last_jalali_week_is_saturday_to_friday(self):
        # 2026-08-09 is a Sunday, so the previous week is Aug 1..Aug 7.
        start, end = dates.last_jalali_week(datetime.date(2026, 8, 9))
        self.assertEqual(dates.weekday_fa(start), "شنبه")
        self.assertEqual(dates.weekday_fa(end), "جمعه")
        self.assertEqual(start, datetime.date(2026, 8, 1))
        self.assertEqual(end, datetime.date(2026, 8, 7))

    def test_last_jalali_week_from_a_saturday(self):
        start, end = dates.last_jalali_week(datetime.date(2026, 8, 8))
        self.assertEqual(start, datetime.date(2026, 8, 1))
        self.assertEqual(end, datetime.date(2026, 8, 7))

    def test_date_range_rejects_reversed(self):
        with self.assertRaises(ValueError):
            dates.date_range(datetime.date(2026, 8, 9), datetime.date(2026, 8, 1))


if __name__ == "__main__":
    unittest.main()

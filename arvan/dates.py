"""Jalali <-> Gregorian conversion and date-range helpers.

The conversion is a direct port of the jalaali-js algorithm (Borkowski's
33-year cycle breaks). Pure stdlib, no external deps.
"""

from __future__ import annotations

import datetime
import re

# Persian weekday names, indexed so that Saturday == 0.
PERSIAN_WEEKDAYS = [
    "شنبه",
    "یک‌شنبه",
    "دوشنبه",
    "سه‌شنبه",
    "چهارشنبه",
    "پنج‌شنبه",
    "جمعه",
]

PERSIAN_MONTHS = [
    "فروردین",
    "اردیبهشت",
    "خرداد",
    "تیر",
    "مرداد",
    "شهریور",
    "مهر",
    "آبان",
    "آذر",
    "دی",
    "بهمن",
    "اسفند",
]

_BREAKS = [
    -61, 9, 38, 199, 426, 686, 756, 818, 1111, 1181, 1210,
    1635, 2060, 2097, 2192, 2262, 2324, 2394, 2456,
]


def _div(a: int, b: int) -> int:
    """Truncated division, like C/JS — not Python's floor division.

    The algorithm below is a port of jalaali-js and feeds negative operands
    into div/mod (e.g. `div(gm - 8, 6)` for months before August). Floor
    semantics shift those results by one and throw the whole conversion off
    by a year, so both operators are reimplemented with truncation.
    """
    q = abs(a) // abs(b)
    return q if (a < 0) == (b < 0) else -q


def _mod(a: int, b: int) -> int:
    """Truncated modulo: the remainder keeps the sign of the dividend."""
    return a - _div(a, b) * b


def gregorian_to_jdn(gy: int, gm: int, gd: int) -> int:
    """Julian Day Number for a Gregorian date."""
    return (
        _div((gy + _div(gm - 8, 6) + 100100) * 1461, 4)
        + _div(153 * _mod(gm + 9, 12) + 2, 5)
        + gd
        - 34840408
        - _div(_div(gy + 100100 + _div(gm - 8, 6), 100) * 3, 4)
        + 752
    )


def jdn_to_gregorian(jdn: int) -> tuple[int, int, int]:
    j = 4 * jdn + 139361631
    j = j + _div(_div(4 * jdn + 183187720, 146097) * 3, 4) * 4 - 3908
    i = _div(_mod(j, 1461), 4) * 5 + 308
    gd = _div(_mod(i, 153), 5) + 1
    gm = _mod(_div(i, 153), 12) + 1
    gy = _div(j, 1461) - 100100 + _div(8 - gm, 6)
    return gy, gm, gd


def _jal_cal(jy: int) -> dict:
    """Leap flag, base Gregorian year, and March day of Farvardin 1."""
    if jy < _BREAKS[0] or jy >= _BREAKS[-1]:
        raise ValueError(f"jalali year out of supported range: {jy}")

    gy = jy + 621
    leap_j = -14
    jp = _BREAKS[0]
    jump = 0

    for jm in _BREAKS[1:]:
        jump = jm - jp
        if jy < jm:
            break
        leap_j += _div(jump, 33) * 8 + _div(_mod(jump, 33), 4)
        jp = jm

    n = jy - jp
    leap_j += _div(n, 33) * 8 + _div(_mod(n, 33) + 3, 4)
    if _mod(jump, 33) == 4 and jump - n == 4:
        leap_j += 1

    leap_g = _div(gy, 4) - _div((_div(gy, 100) + 1) * 3, 4) - 150
    march = 20 + leap_j - leap_g

    if jump - n < 6:
        n = n - jump + _div(jump + 4, 33) * 33
    leap = _mod(_mod(n + 1, 33) - 1, 4)
    if leap == -1:
        leap = 4

    return {"leap": leap, "gy": gy, "march": march}


def jalali_to_jdn(jy: int, jm: int, jd: int) -> int:
    r = _jal_cal(jy)
    return (
        gregorian_to_jdn(r["gy"], 3, r["march"])
        + (jm - 1) * 31
        - _div(jm, 7) * (jm - 7)
        + jd
        - 1
    )


def jdn_to_jalali(jdn: int) -> tuple[int, int, int]:
    gy = jdn_to_gregorian(jdn)[0]
    jy = gy - 621
    r = _jal_cal(jy)
    jdn1f = gregorian_to_jdn(r["gy"], 3, r["march"])
    k = jdn - jdn1f

    if k >= 0:
        if k <= 185:
            return jy, 1 + _div(k, 31), _mod(k, 31) + 1
        k -= 186
    else:
        jy -= 1
        k += 179
        if r["leap"] == 1:
            k += 1

    return jy, 7 + _div(k, 30), _mod(k, 30) + 1


def to_jalali(d: datetime.date) -> tuple[int, int, int]:
    return jdn_to_jalali(gregorian_to_jdn(d.year, d.month, d.day))


def from_jalali(jy: int, jm: int, jd: int) -> datetime.date:
    gy, gm, gd = jdn_to_gregorian(jalali_to_jdn(jy, jm, jd))
    return datetime.date(gy, gm, gd)


def jalali_str(d: datetime.date) -> str:
    jy, jm, jd = to_jalali(d)
    return f"{jy:04d}-{jm:02d}-{jd:02d}"


def jalali_long(d: datetime.date) -> str:
    jy, jm, jd = to_jalali(d)
    return f"{jd} {PERSIAN_MONTHS[jm - 1]} {jy}"


def weekday_fa(d: datetime.date) -> str:
    """Persian weekday name. Python's Monday=0 shifted so Saturday=0."""
    return PERSIAN_WEEKDAYS[(d.weekday() + 2) % 7]


_DATE_RE = re.compile(r"^(\d{3,4})[-/](\d{1,2})[-/](\d{1,2})$")


def parse_date(text: str) -> datetime.date:
    """Parse a date string. Years below 1700 are treated as Jalali."""
    m = _DATE_RE.match(text.strip())
    if not m:
        raise ValueError(f"bad date {text!r}, expected YYYY-MM-DD")
    y, mo, dy = (int(g) for g in m.groups())
    if y < 1700:
        return from_jalali(y, mo, dy)
    return datetime.date(y, mo, dy)


def date_range(start: datetime.date, end: datetime.date) -> list[datetime.date]:
    if end < start:
        raise ValueError("end date is before start date")
    days = (end - start).days
    return [start + datetime.timedelta(days=i) for i in range(days + 1)]


def last_n_days(n: int, today: datetime.date | None = None) -> tuple[datetime.date, datetime.date]:
    """The n complete days ending yesterday (today's numbers are partial)."""
    today = today or datetime.date.today()
    end = today - datetime.timedelta(days=1)
    return end - datetime.timedelta(days=n - 1), end


def last_jalali_week(today: datetime.date | None = None) -> tuple[datetime.date, datetime.date]:
    """Saturday..Friday of the previous Jalali week."""
    today = today or datetime.date.today()
    days_since_saturday = (today.weekday() + 2) % 7
    this_saturday = today - datetime.timedelta(days=days_since_saturday)
    start = this_saturday - datetime.timedelta(days=7)
    return start, start + datetime.timedelta(days=6)

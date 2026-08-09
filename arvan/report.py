"""Account-wide daily usage.

Scope note: this is deliberately *not* per bucket. The public API's report
endpoints ignore their `bucket` parameter — `usage-rate`, `operations` and
`storage` all answer with the same account-wide numbers whether you name a
bucket, name a different one, or name one that does not exist. Presenting
those figures under a bucket heading would be a lie, so the per-bucket report
lives in arvan/panel.py and uses the panel API instead.
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass, field

from . import dates
from .api import ApiError, AuthError, Client


@dataclass
class DayUsage:
    date: datetime.date
    upload: int = 0
    bypass: int = 0
    cached: int = 0
    storage: int = 0
    missing: bool = False  # API returned no row for this day

    @property
    def download(self) -> int:
        return self.bypass + self.cached

    @property
    def total_traffic(self) -> int:
        return self.upload + self.bypass + self.cached


@dataclass
class Report:
    start: datetime.date
    end: datetime.date
    days: list[DayUsage] = field(default_factory=list)
    operations: list[dict] = field(default_factory=list)
    storage: dict = field(default_factory=dict)
    traffic: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    @property
    def total_upload(self) -> int:
        return sum(d.upload for d in self.days)

    @property
    def total_bypass(self) -> int:
        return sum(d.bypass for d in self.days)

    @property
    def total_cached(self) -> int:
        return sum(d.cached for d in self.days)

    @property
    def total_traffic(self) -> int:
        return sum(d.total_traffic for d in self.days)

    @property
    def peak_storage(self) -> int:
        return max((d.storage for d in self.days), default=0)


def parse_report_date(value) -> datetime.date | None:
    """Accept '2024-01-15', '2024-01-15T00:00:00Z' and friends."""
    if not value or not isinstance(value, str):
        return None
    text = value.strip().replace("Z", "+00:00")
    try:
        return datetime.datetime.fromisoformat(text).date()
    except ValueError:
        pass
    try:
        return datetime.date.fromisoformat(text[:10])
    except ValueError:
        return None


def _to_int(value) -> int:
    if value is None:
        return 0
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return 0


def build_days(
    rows: list[dict], start: datetime.date, end: datetime.date
) -> list[DayUsage]:
    """Map API rows onto every day in the range, zero-filling the gaps.

    The range is re-applied here on purpose. Only
    `reportDate=gte:X&reportDate=lte:Y` is honoured server-side, and that is
    not in the spec, so the response is never trusted to be the range asked
    for.
    """
    by_date: dict[datetime.date, DayUsage] = {}
    for row in rows:
        day = parse_report_date(row.get("reportDate"))
        if day is None or day < start or day > end:
            continue
        usage = DayUsage(
            date=day,
            upload=_to_int(row.get("uploadBytes")),
            bypass=_to_int(row.get("bypassTrafficBytes")),
            cached=_to_int(row.get("cachedTrafficBytes")),
            storage=_to_int(row.get("storageBytes")),
        )
        existing = by_date.get(day)
        if existing is None:
            by_date[day] = usage
        else:  # more than one row per day: sum traffic, keep the larger storage
            existing.upload += usage.upload
            existing.bypass += usage.bypass
            existing.cached += usage.cached
            existing.storage = max(existing.storage, usage.storage)

    return [
        by_date.get(day) or DayUsage(date=day, missing=True)
        for day in dates.date_range(start, end)
    ]


def build_report(
    client: Client, start: datetime.date, end: datetime.date
) -> Report:
    report = Report(start=start, end=end)
    start_s, end_s = start.isoformat(), end.isoformat()

    try:
        rows = client.usage_rate(start_s, end_s)
    except AuthError:
        raise
    except ApiError as exc:
        report.warnings.append(f"گزارش روزانه نیامد: {exc.message}")
        rows = []
    report.days = build_days(rows, start, end)

    try:
        report.operations = client.operations(start_s, end_s)
    except ApiError as exc:
        report.warnings.append(f"گزارش عملیات نیامد: {exc.message}")
    try:
        report.storage = client.storage_usage()
    except ApiError as exc:
        report.warnings.append(f"گزارش حجم نیامد: {exc.message}")
    try:
        report.traffic = client.traffic_usage(start_s, end_s)
    except ApiError as exc:
        report.warnings.append(f"گزارش ترافیک نیامد: {exc.message}")

    return report

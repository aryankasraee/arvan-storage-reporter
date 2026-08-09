"""Fetch and shape the usage report.

Everything the renderers need lives in the dataclasses below; no rendering
concern leaks in here, and no HTTP concern leaks out.
"""

from __future__ import annotations

import datetime
from concurrent.futures import ThreadPoolExecutor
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
class BucketReport:
    name: str
    region: str = ""
    region_type: str = ""
    days: list[DayUsage] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)
    operations: list[dict] = field(default_factory=list)
    error: str = ""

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

    @property
    def last_storage(self) -> int:
        for day in reversed(self.days):
            if not day.missing:
                return day.storage
        return 0


@dataclass
class Report:
    start: datetime.date
    end: datetime.date
    buckets: list[BucketReport] = field(default_factory=list)
    account_storage: dict = field(default_factory=dict)
    account_traffic: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    @property
    def dates(self) -> list[datetime.date]:
        return dates.date_range(self.start, self.end)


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

    The range is re-applied here on purpose: the server-side date filter
    syntax is not pinned by the spec, so its result is never trusted.
    """
    by_date: dict[datetime.date, DayUsage] = {}
    for row in rows:
        day = parse_report_date(row.get("reportDate"))
        if day is None or day < start or day > end:
            continue
        existing = by_date.get(day)
        usage = DayUsage(
            date=day,
            upload=_to_int(row.get("uploadBytes")),
            bypass=_to_int(row.get("bypassTrafficBytes")),
            cached=_to_int(row.get("cachedTrafficBytes")),
            storage=_to_int(row.get("storageBytes")),
        )
        if existing is None:
            by_date[day] = usage
        else:  # more than one row per day: sum traffic, keep the larger storage
            existing.upload += usage.upload
            existing.bypass += usage.bypass
            existing.cached += usage.cached
            existing.storage = max(existing.storage, usage.storage)

    out = []
    for day in dates.date_range(start, end):
        out.append(by_date.get(day) or DayUsage(date=day, missing=True))
    return out


def build_report(
    client: Client,
    start: datetime.date,
    end: datetime.date,
    only_buckets: list[str] | None = None,
    with_metrics: bool = True,
    with_operations: bool = True,
    workers: int = 6,
) -> Report:
    report = Report(start=start, end=end)
    start_s, end_s = start.isoformat(), end.isoformat()

    try:
        raw_buckets = client.list_buckets()
    except AuthError:
        raise
    except ApiError as exc:
        report.warnings.append(f"لیست باکت‌ها نیامد: {exc.message}")
        raw_buckets = []

    wanted = {b.lower() for b in only_buckets} if only_buckets else None
    selected = []
    for item in raw_buckets:
        name = item.get("name") or ""
        if not name:
            continue
        if wanted and name.lower() not in wanted:
            continue
        selected.append(
            BucketReport(
                name=name,
                region=item.get("region") or "",
                region_type=item.get("regionType") or "",
            )
        )

    # A name passed with --bucket that the account does not list is still
    # queried; the report should say "no such bucket" rather than stay silent.
    if wanted:
        known = {b.name.lower() for b in selected}
        for name in only_buckets or []:
            if name.lower() not in known:
                selected.append(BucketReport(name=name))

    def fill(bucket: BucketReport) -> BucketReport:
        try:
            rows = client.usage_rate(start_s, end_s, bucket.name)
            bucket.days = build_days(rows, start, end)
        except ApiError as exc:
            bucket.error = exc.message or str(exc)
            bucket.days = build_days([], start, end)
            return bucket

        if with_metrics:
            try:
                bucket.metrics = client.bucket_metrics(bucket.name)
            except ApiError:
                bucket.metrics = {}
        if with_operations:
            try:
                bucket.operations = client.operations(start_s, end_s, bucket.name)
            except ApiError:
                bucket.operations = []
        return bucket

    if selected:
        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            report.buckets = list(pool.map(fill, selected))

    try:
        report.account_storage = client.storage_usage()
    except ApiError as exc:
        report.warnings.append(f"گزارش کل استوریج نیامد: {exc.message}")
    try:
        report.account_traffic = client.traffic_usage(start_s, end_s)
    except ApiError as exc:
        report.warnings.append(f"گزارش کل ترافیک نیامد: {exc.message}")

    report.buckets.sort(key=lambda b: b.total_traffic, reverse=True)
    return report

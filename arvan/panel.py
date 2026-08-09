"""Per-bucket usage via the Arvan panel API.

The public storage API (arvan/api.py) has no per-bucket breakdown — its
report endpoints ignore the `bucket` parameter and always answer with
account-wide numbers. The panel endpoint used here does break it down, in a
single request for every bucket on the account.

Verified against the live account on 2026-08-09: summing
`download_traffic_bytes` over all buckets equals the account's download
traffic from Farvardin-style month start (Mordad 1 = 2026-07-23) through
today, to the byte. So these counters are **Jalali-month-to-date**, not
lifetime and not a rolling window.

Two consequences the rest of this module is built around:

* Traffic for an arbitrary day is the difference between two snapshots.
* The counter resets to zero at the start of each Jalali month, so a
  decrease is a reset, not negative usage.
"""

from __future__ import annotations

import datetime
import json
import pathlib
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from . import dates
from .api import ApiError, AuthError

DEFAULT_PANEL_URL = "https://api.arvanstorage.ir"
BUCKETS_PATH = "/panel/v1/dashboard/general/buckets/"


class PanelClient:
    def __init__(
        self,
        token: str,
        base_url: str = DEFAULT_PANEL_URL,
        timeout: float = 120.0,
        retries: int = 3,
    ):
        if not token:
            raise ValueError("panel token is empty")
        token = token.strip()
        if not token.lower().startswith(("bearer ", "apikey ")):
            token = f"Bearer {token}"
        self.token = token
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.retries = retries

    def bucket_usage(self) -> list[dict]:
        """Every bucket with its month-to-date traffic and current size."""
        req = urllib.request.Request(
            f"{self.base_url}{BUCKETS_PATH}",
            headers={
                "authorization": self.token,
                "accept": "application/json, text/plain, */*",
                "accept-language": "fa",
                "origin": "https://panel.arvancloud.ir",
                "referer": "https://panel.arvancloud.ir/",
                "user-agent": "arvan-usage-report/1.0",
            },
            method="GET",
        )
        last_error = None
        for attempt in range(self.retries):
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
                return payload.get("data") or []
            except urllib.error.HTTPError as exc:
                body = exc.read().decode("utf-8", "replace")
                if exc.code in (401, 403):
                    raise AuthError(
                        exc.code, "panel token rejected or expired", body
                    ) from None
                if exc.code == 429 or exc.code >= 500:
                    last_error = ApiError(exc.code, exc.reason or "", body)
                    continue
                raise ApiError(exc.code, exc.reason or "", body) from None
            except urllib.error.URLError as exc:
                last_error = ApiError(0, f"network error: {exc.reason}")
        raise last_error or ApiError(0, "panel request failed")


# ------------------------------------------------------------------ snapshots


@dataclass
class BucketUsage:
    name: str
    storage: int = 0
    download: int = 0
    upload: int = 0
    objects: int = 0

    @property
    def traffic(self) -> int:
        return self.download + self.upload


@dataclass
class Snapshot:
    taken_at: datetime.datetime
    month_start: datetime.date
    buckets: dict[str, BucketUsage] = field(default_factory=dict)

    @property
    def date(self) -> datetime.date:
        return self.taken_at.date()

    @property
    def totals(self) -> BucketUsage:
        total = BucketUsage(name="__total__")
        for b in self.buckets.values():
            total.storage += b.storage
            total.download += b.download
            total.upload += b.upload
            total.objects += b.objects
        return total


def _to_int(value) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def jalali_month_start(day: datetime.date) -> datetime.date:
    jy, jm, _ = dates.to_jalali(day)
    return dates.from_jalali(jy, jm, 1)


def snapshot_from_rows(rows: list[dict], taken_at: datetime.datetime) -> Snapshot:
    snap = Snapshot(
        taken_at=taken_at, month_start=jalali_month_start(taken_at.date())
    )
    for row in rows:
        name = row.get("name")
        if not name or row.get("is_deleted"):
            continue
        snap.buckets[name] = BucketUsage(
            name=name,
            storage=_to_int(row.get("storage_bytes")),
            download=_to_int(row.get("download_traffic_bytes")),
            upload=_to_int(row.get("upload_traffic_bytes")),
            objects=_to_int(row.get("total_objects")),
        )
    return snap


def save_snapshot(snap: Snapshot, directory: str | pathlib.Path) -> pathlib.Path:
    directory = pathlib.Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{snap.taken_at.strftime('%Y-%m-%dT%H%M%S')}.json"
    path.write_text(
        json.dumps(
            {
                "takenAt": snap.taken_at.isoformat(timespec="seconds"),
                "takenAtJalali": dates.jalali_str(snap.date),
                "monthStart": snap.month_start.isoformat(),
                "monthStartJalali": dates.jalali_str(snap.month_start),
                "buckets": [
                    {
                        "name": b.name,
                        "storageBytes": b.storage,
                        "downloadTrafficBytes": b.download,
                        "uploadTrafficBytes": b.upload,
                        "totalObjects": b.objects,
                    }
                    for b in snap.buckets.values()
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return path


def load_snapshot(path: str | pathlib.Path) -> Snapshot:
    data = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    snap = Snapshot(
        taken_at=datetime.datetime.fromisoformat(data["takenAt"]),
        month_start=datetime.date.fromisoformat(data["monthStart"]),
    )
    for row in data.get("buckets", []):
        snap.buckets[row["name"]] = BucketUsage(
            name=row["name"],
            storage=_to_int(row.get("storageBytes")),
            download=_to_int(row.get("downloadTrafficBytes")),
            upload=_to_int(row.get("uploadTrafficBytes")),
            objects=_to_int(row.get("totalObjects")),
        )
    return snap


def list_snapshots(directory: str | pathlib.Path) -> list[pathlib.Path]:
    directory = pathlib.Path(directory)
    if not directory.is_dir():
        return []
    return sorted(directory.glob("*.json"))


def latest_snapshot_before(
    directory: str | pathlib.Path, taken_at: datetime.datetime
) -> pathlib.Path | None:
    """Newest snapshot strictly older than `taken_at`."""
    best = None
    for path in list_snapshots(directory):
        try:
            snap = load_snapshot(path)
        except (ValueError, KeyError, OSError):
            continue
        if snap.taken_at < taken_at:
            if best is None or snap.taken_at > best[1]:
                best = (path, snap.taken_at)
    return best[0] if best else None


# ----------------------------------------------------------------------- diff


@dataclass
class BucketDelta:
    name: str
    download: int = 0
    upload: int = 0
    storage_change: int = 0
    storage_now: int = 0
    objects_now: int = 0
    objects_change: int = 0
    is_new: bool = False
    counter_reset: bool = False

    @property
    def traffic(self) -> int:
        return self.download + self.upload


@dataclass
class UsageDiff:
    previous: Snapshot
    current: Snapshot
    deltas: list[BucketDelta] = field(default_factory=list)

    @property
    def hours(self) -> float:
        return (self.current.taken_at - self.previous.taken_at).total_seconds() / 3600

    @property
    def crossed_month(self) -> bool:
        return self.current.month_start != self.previous.month_start

    @property
    def total_download(self) -> int:
        return sum(d.download for d in self.deltas)

    @property
    def total_upload(self) -> int:
        return sum(d.upload for d in self.deltas)


@dataclass
class Interval:
    start: datetime.datetime
    end: datetime.datetime

    @property
    def hours(self) -> float:
        return (self.end - self.start).total_seconds() / 3600


@dataclass
class Timeline:
    """Per-bucket traffic across every consecutive pair of snapshots.

    One row per bucket, one column per interval. Built entirely from stored
    snapshots, so it needs no network and covers as far back as the snapshots
    on disk go.
    """

    alias: str
    intervals: list[Interval] = field(default_factory=list)
    download: dict[str, list[int]] = field(default_factory=dict)
    upload: dict[str, list[int]] = field(default_factory=dict)
    storage: dict[str, int] = field(default_factory=dict)
    objects: dict[str, int] = field(default_factory=dict)
    reset_columns: set[int] = field(default_factory=set)

    def traffic(self, bucket: str) -> list[int]:
        down = self.download.get(bucket, [])
        up = self.upload.get(bucket, [])
        return [d + u for d, u in zip(down, up)]

    def total(self, bucket: str) -> int:
        return sum(self.traffic(bucket))

    @property
    def buckets(self) -> list[str]:
        """Bucket names, busiest first."""
        return sorted(self.download, key=self.total, reverse=True)

    @property
    def active_buckets(self) -> list[str]:
        return [b for b in self.buckets if self.total(b)]

    def column_totals(self) -> list[int]:
        return [
            sum(self.traffic(b)[i] for b in self.download)
            for i in range(len(self.intervals))
        ]

    @property
    def grand_total(self) -> int:
        return sum(self.column_totals())


def build_timeline(snapshots: list[Snapshot], alias: str = "") -> Timeline:
    """Turn an ordered run of snapshots into a bucket-by-interval matrix.

    Fewer than two snapshots means no interval exists yet, so the timeline
    comes back empty rather than pretending a single reading is usage.
    """
    # Two readings with the same timestamp are the same reading; keeping both
    # would add a zero-width interval column.
    unique = {s.taken_at: s for s in snapshots}
    ordered = [unique[k] for k in sorted(unique)]
    line = Timeline(alias=alias)
    if len(ordered) < 2:
        return line

    for index, (before, after) in enumerate(zip(ordered, ordered[1:])):
        diff = diff_snapshots(before, after)
        line.intervals.append(Interval(start=before.taken_at, end=after.taken_at))
        seen = set()
        for delta in diff.deltas:
            seen.add(delta.name)
            line.download.setdefault(delta.name, [])
            line.upload.setdefault(delta.name, [])
            # Buckets first seen in a later snapshot get zeros for the columns
            # before them, so every row has one cell per interval.
            while len(line.download[delta.name]) < index:
                line.download[delta.name].append(0)
                line.upload[delta.name].append(0)
            line.download[delta.name].append(delta.download)
            line.upload[delta.name].append(delta.upload)
            line.storage[delta.name] = delta.storage_now
            line.objects[delta.name] = delta.objects_now
            if delta.counter_reset:
                line.reset_columns.add(index)
        # Buckets that vanished still need a cell in this column.
        for name in line.download:
            if name not in seen:
                line.download[name].append(0)
                line.upload[name].append(0)

    return line


def load_timeline(directory, alias: str = "", extra: Snapshot | None = None) -> Timeline:
    """Timeline over every stored snapshot, plus one held in memory.

    `extra` covers the run that has just fetched a snapshot: it belongs in the
    timeline even when --no-save keeps it off disk, and passing it avoids
    re-reading the file that was written a moment ago.
    """
    snapshots = []
    for path in list_snapshots(directory):
        try:
            snapshots.append(load_snapshot(path))
        except (ValueError, KeyError, OSError):
            continue
    if extra is not None and not any(
        s.taken_at == extra.taken_at for s in snapshots
    ):
        snapshots.append(extra)
    return build_timeline(snapshots, alias)


def diff_snapshots(previous: Snapshot, current: Snapshot) -> UsageDiff:
    """Per-bucket usage between two snapshots.

    The panel counters restart at each Jalali month, so a value that went
    down means the month rolled over: the current reading is then the whole
    delta, not a negative one.
    """
    out = UsageDiff(previous=previous, current=current)
    for name, now in current.buckets.items():
        before = previous.buckets.get(name)
        if before is None:
            out.deltas.append(
                BucketDelta(
                    name=name,
                    download=now.download,
                    upload=now.upload,
                    storage_change=now.storage,
                    storage_now=now.storage,
                    objects_now=now.objects,
                    objects_change=now.objects,
                    is_new=True,
                )
            )
            continue

        reset = now.download < before.download or now.upload < before.upload
        out.deltas.append(
            BucketDelta(
                name=name,
                download=now.download if reset else now.download - before.download,
                upload=now.upload if reset else now.upload - before.upload,
                storage_change=now.storage - before.storage,
                storage_now=now.storage,
                objects_now=now.objects,
                objects_change=now.objects - before.objects,
                counter_reset=reset,
            )
        )

    out.deltas.sort(key=lambda d: d.traffic, reverse=True)
    return out

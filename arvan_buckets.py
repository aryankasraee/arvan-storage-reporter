#!/usr/bin/env python3
"""Per-bucket usage report, via the Arvan panel API.

The public storage API answers report queries account-wide only, so per-bucket
numbers come from the panel endpoint. Its counters are Jalali-month-to-date,
which means:

    * a single run reports usage since the start of the current Jalali month
    * usage for a shorter span is the difference between two snapshots

So every run stores a snapshot, and a run that finds an earlier snapshot also
prints what happened in between. Take one today, take one tomorrow, and the
second run tells you what each bucket used in that day.

    export ARVAN_PANEL_TOKEN="Bearer xxxxxxxx"
    python3 arvan_buckets.py                  # snapshot + month-to-date report
    python3 arvan_buckets.py --html --csv     # same, plus files
    python3 arvan_buckets.py --list           # stored snapshots
    python3 arvan_buckets.py --diff A.json B.json
"""

from __future__ import annotations

import argparse
import datetime
import os
import pathlib
import sys

from arvan import panel, panel_render
from arvan.api import ApiError, AuthError

TOKEN_FILE = pathlib.Path.home() / ".arvan-panel-token"
AUTO = "\x00auto"


def read_token(cli_value: str | None) -> str:
    if cli_value:
        return cli_value.strip()
    for var in ("ARVAN_PANEL_TOKEN", "ARVAN_PANEL_BEARER"):
        value = os.environ.get(var)
        if value:
            return value.strip()
    if TOKEN_FILE.exists():
        return TOKEN_FILE.read_text(encoding="utf-8").strip()
    raise SystemExit(
        "توکن پنل پیدا نشد.\n"
        "  export ARVAN_PANEL_TOKEN='Bearer xxxxxxxx'\n"
        f"  یا در {TOKEN_FILE} بگذار، یا با --token بده.\n"
        "  از DevTools مرورگر روی panel.arvancloud.ir برش دار."
    )


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="arvan_buckets.py",
        description="گزارش مصرف به تفکیک باکت، از API پنل آروان",
    )
    p.add_argument("--token", help="توکن پنل (پیش‌فرض از ARVAN_PANEL_TOKEN)")
    p.add_argument("--base-url", default=os.environ.get("ARVAN_PANEL_URL")
                   or panel.DEFAULT_PANEL_URL)
    p.add_argument(
        "--outdir",
        default=os.environ.get("ARVAN_REPORT_OUTDIR", ""),
        help="پوشه‌ی خروجی برای مسیرهای نسبی",
    )
    p.add_argument(
        "--snapshot-dir",
        default=os.environ.get("ARVAN_SNAPSHOT_DIR", ""),
        help="پوشه‌ی snapshotها (پیش‌فرض: <outdir>/snapshots)",
    )
    p.add_argument("--no-save", action="store_true", help="snapshot ذخیره نکن")
    p.add_argument(
        "--no-diff",
        action="store_true",
        help="با snapshot قبلی مقایسه نکن",
    )
    p.add_argument(
        "--diff",
        nargs=2,
        metavar=("OLD", "NEW"),
        help="دو فایل snapshot را با هم مقایسه کن و از شبکه چیزی نگیر",
    )
    p.add_argument("--list", action="store_true", help="snapshotهای ذخیره‌شده")
    p.add_argument("--top", type=int, default=50, help="چند باکت در خروجی متنی (0=همه)")
    p.add_argument("--unit", choices=("B", "KB", "MB", "GB", "TB"))
    p.add_argument("--json", nargs="?", const=AUTO)
    p.add_argument("--csv", nargs="?", const=AUTO)
    p.add_argument("--html", nargs="?", const=AUTO)
    p.add_argument("--quiet", action="store_true", help="گزارش متنی را چاپ نکن")
    p.add_argument("--timeout", type=float, default=180.0)
    return p


def snapshot_dir(args) -> pathlib.Path:
    if args.snapshot_dir:
        return pathlib.Path(args.snapshot_dir).expanduser()
    base = pathlib.Path(args.outdir).expanduser() if args.outdir else pathlib.Path(".")
    return base / "snapshots"


def emit(target: str, content: str, label: str, ext: str, outdir: str, stem: str):
    if target == "-":
        sys.stdout.write(content if content.endswith("\n") else content + "\n")
        return
    name = f"{stem}.{ext}" if target == AUTO else target
    path = pathlib.Path(name).expanduser()
    if outdir and not path.is_absolute():
        path = pathlib.Path(outdir).expanduser() / path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    print(f"{label} نوشته شد: {path}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    snap_dir = snapshot_dir(args)

    if args.list:
        paths = panel.list_snapshots(snap_dir)
        if not paths:
            print(f"هیچ snapshotی در {snap_dir} نیست.")
            return 0
        for path in paths:
            snap = panel.load_snapshot(path)
            total = snap.totals
            print(
                f"{path.name}  {snap.taken_at:%Y-%m-%d %H:%M}"
                f"  باکت {len(snap.buckets):,}"
                f"  دانلود ماه {total.download / 1024 ** 3:,.1f} GB"
            )
        return 0

    if args.diff:
        old = panel.load_snapshot(args.diff[0])
        new = panel.load_snapshot(args.diff[1])
        return report_diff(panel.diff_snapshots(old, new), args)

    token = read_token(args.token)
    client = panel.PanelClient(token, base_url=args.base_url, timeout=args.timeout)

    print("گرفتن مصرف همه‌ی باکت‌ها از پنل...", file=sys.stderr)
    try:
        rows = client.bucket_usage()
    except AuthError as exc:
        print(
            f"توکن پنل قبول نشد ({exc.status}). توکن session پنل زود منقضی می‌شود؛"
            " یک بار دیگر از DevTools بردار.",
            file=sys.stderr,
        )
        return 2
    except ApiError as exc:
        print(f"خطای پنل: {exc}", file=sys.stderr)
        return 1

    snap = panel.snapshot_from_rows(rows, datetime.datetime.now())
    print(f"{len(snap.buckets):,} باکت گرفته شد.", file=sys.stderr)

    previous_path = None
    if not args.no_diff:
        previous_path = panel.latest_snapshot_before(snap_dir, snap.taken_at)

    if not args.no_save:
        saved = panel.save_snapshot(snap, snap_dir)
        print(f"snapshot ذخیره شد: {saved}", file=sys.stderr)

    stem = f"buckets_{snap.taken_at:%Y-%m-%d}"
    if not args.quiet:
        sys.stdout.write(panel_render.render_month_text(snap, args.top, args.unit))

    outputs = [
        (args.json, "json", "JSON", lambda: _json(panel_render.month_to_dict(snap))),
        (args.csv, "csv", "CSV", lambda: panel_render.month_to_csv(snap)),
        (
            args.html,
            "html",
            "HTML",
            lambda: panel_render.render_month_html(snap, max(args.top, 200), args.unit),
        ),
    ]
    for value, ext, label, body in outputs:
        if value:
            emit(value, body(), label, ext, args.outdir, stem)

    if previous_path:
        print(f"\nمقایسه با snapshot قبلی: {previous_path.name}\n", file=sys.stderr)
        diff = panel.diff_snapshots(panel.load_snapshot(previous_path), snap)
        report_diff(diff, args, stem=f"diff_{snap.taken_at:%Y-%m-%d}")
    elif not args.no_diff:
        print(
            "\nsnapshot قبلی‌ای نبود، پس مصرف بازه‌ای در کار نیست."
            " دفعه‌ی بعد که اجرا کنی، تفاضل همین snapshot را نشان می‌دهد.",
            file=sys.stderr,
        )

    return 0


def report_diff(diff, args, stem: str | None = None) -> int:
    stem = stem or f"diff_{diff.current.taken_at:%Y-%m-%d}"
    if not args.quiet:
        sys.stdout.write(panel_render.render_diff_text(diff, args.top, args.unit))
    outputs = [
        (args.json, "json", "JSON", lambda: _json(panel_render.diff_to_dict(diff))),
        (args.csv, "csv", "CSV", lambda: panel_render.diff_to_csv(diff)),
        (
            args.html,
            "html",
            "HTML",
            lambda: panel_render.render_diff_html(diff, max(args.top, 200), args.unit),
        ),
    ]
    for value, ext, label, body in outputs:
        if value:
            emit(value, body(), label, ext, args.outdir, stem)
    return 0


def _json(data: dict) -> str:
    import json

    return json.dumps(data, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    sys.exit(main())

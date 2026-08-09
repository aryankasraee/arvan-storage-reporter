#!/usr/bin/env python3
"""CLI for the Arvan Object Storage usage report.

    export ARVAN_API_KEY="Apikey xxxxxxxx"
    python3 arvan_report.py                       # last 7 complete days
    python3 arvan_report.py --week                # previous Sat..Fri
    python3 arvan_report.py --from 1404-05-10 --to 1404-05-16
    python3 arvan_report.py --html report.html --csv report.csv
"""

from __future__ import annotations

import argparse
import os
import pathlib
import sys

from arvan import dates, render
from arvan.api import ApiError, AuthError, Client, DEFAULT_BASE_URL
from arvan.report import build_report

KEY_FILE = pathlib.Path.home() / ".arvan-api-key"

# Sentinel for "--html" given without a value: the filename is derived from the
# report range so repeated runs accumulate instead of overwriting each other.
AUTO = "\x00auto"


def read_api_key(cli_value: str | None) -> str:
    if cli_value:
        return cli_value.strip()
    for var in ("ARVAN_API_KEY", "ARVAN_TOKEN", "ARVAN_STORAGE_API_KEY"):
        value = os.environ.get(var)
        if value:
            return value.strip()
    if KEY_FILE.exists():
        return KEY_FILE.read_text(encoding="utf-8").strip()
    raise SystemExit(
        "کلید API پیدا نشد.\n"
        "  export ARVAN_API_KEY='Apikey xxxxxxxx'\n"
        f"  یا کلید را در {KEY_FILE} بگذار، یا با --api-key بده."
    )


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="arvan_report.py",
        description="گزارش روزانه‌ی ترافیک و حجم باکت‌های ابر آروان",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--from", dest="date_from", help="شروع بازه (جلالی یا میلادی)")
    p.add_argument("--to", dest="date_to", help="پایان بازه (جلالی یا میلادی)")
    p.add_argument("--days", type=int, default=7, help="تعداد روزهای اخیر (پیش‌فرض ۷)")
    p.add_argument(
        "--week",
        action="store_true",
        help="هفته‌ی کامل قبل، شنبه تا جمعه",
    )
    p.add_argument(
        "--bucket",
        action="append",
        default=[],
        help="فقط این باکت (قابل تکرار)",
    )
    p.add_argument(
        "--json", nargs="?", const=AUTO, help="خروجی JSON (فایل، - برای stdout)"
    )
    p.add_argument(
        "--csv", nargs="?", const=AUTO, help="خروجی CSV (فایل، - برای stdout)"
    )
    p.add_argument("--html", nargs="?", const=AUTO, help="خروجی HTML (فایل)")
    p.add_argument(
        "--outdir",
        default=os.environ.get("ARVAN_REPORT_OUTDIR", ""),
        help="پوشه‌ی خروجی برای مسیرهای نسبی (پیش‌فرض از ARVAN_REPORT_OUTDIR)",
    )
    p.add_argument("--quiet", action="store_true", help="گزارش متنی را چاپ نکن")
    p.add_argument(
        "--calendar",
        choices=("jalali", "gregorian", "both"),
        default="both",
        help="تقویم تاریخ‌های خروجی",
    )
    p.add_argument(
        "--unit",
        choices=("B", "KB", "MB", "GB", "TB"),
        help="واحد ثابت برای همه‌ی اعداد (پیش‌فرض: خودکار)",
    )
    p.add_argument("--api-key", help="کلید API (پیش‌فرض از ARVAN_API_KEY)")
    p.add_argument(
        "--base-url", default=os.environ.get("ARVAN_BASE_URL") or DEFAULT_BASE_URL
    )
    p.add_argument("--timeout", type=float, default=30.0)
    p.add_argument("--workers", type=int, default=6, help="تعداد درخواست هم‌زمان")
    p.add_argument("--no-metrics", action="store_true", help="متریک باکت را نگیر")
    p.add_argument("--no-operations", action="store_true", help="عملیات‌ها را نگیر")
    p.add_argument(
        "--date-filter-style",
        choices=("bracket", "filter", "colon", "none"),
        default="bracket",
        help="نحوه‌ی ارسال فیلتر تاریخ به API (خروجی همیشه سمت کلاینت هم فیلتر می‌شود)",
    )
    return p


def resolve_range(args) -> tuple:
    if args.date_from or args.date_to:
        if not (args.date_from and args.date_to):
            raise SystemExit("--from و --to باید با هم بیایند.")
        start = dates.parse_date(args.date_from)
        end = dates.parse_date(args.date_to)
        if end < start:
            raise SystemExit("تاریخ پایان قبل از شروع است.")
        return start, end
    if args.week:
        return dates.last_jalali_week()
    if args.days < 1:
        raise SystemExit("--days باید حداقل ۱ باشد.")
    return dates.last_n_days(args.days)


def resolve_output(target: str, ext: str, outdir: str, start, end) -> str:
    """Turn a --json/--csv/--html value into a concrete path.

    AUTO becomes `arvan-report_<start>_<end>.<ext>`; relative paths land in
    --outdir when one is set. '-' means stdout and is passed through.
    """
    if target == "-":
        return "-"
    name = target
    if target == AUTO:
        name = f"arvan-report_{start.isoformat()}_{end.isoformat()}.{ext}"
    path = pathlib.Path(name).expanduser()
    if outdir and not path.is_absolute():
        path = pathlib.Path(outdir).expanduser() / path
    return str(path)


def emit(target: str, content: str, label: str) -> None:
    if target == "-":
        sys.stdout.write(content if content.endswith("\n") else content + "\n")
        return
    path = pathlib.Path(target)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    print(f"{label} نوشته شد: {path}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    start, end = resolve_range(args)
    api_key = read_api_key(args.api_key)

    client = Client(
        api_key=api_key,
        base_url=args.base_url,
        timeout=args.timeout,
        date_filter_style=args.date_filter_style,
    )

    try:
        report = build_report(
            client,
            start,
            end,
            only_buckets=args.bucket or None,
            with_metrics=not args.no_metrics,
            with_operations=not args.no_operations,
            workers=args.workers,
        )
    except AuthError as exc:
        print(f"کلید API قبول نشد (401): {exc.message}", file=sys.stderr)
        return 2
    except ApiError as exc:
        print(f"خطای API: {exc}", file=sys.stderr)
        return 1

    if not args.quiet:
        sys.stdout.write(render.render_text(report, args.calendar, args.unit))
    for value, ext, label, body in (
        (args.json, "json", "JSON", lambda: render.render_json(report)),
        (args.csv, "csv", "CSV", lambda: render.render_csv(report)),
        (
            args.html,
            "html",
            "HTML",
            lambda: render.render_html(report, args.calendar, args.unit),
        ),
    ):
        if value:
            emit(resolve_output(value, ext, args.outdir, start, end), body(), label)

    return 0


if __name__ == "__main__":
    sys.exit(main())

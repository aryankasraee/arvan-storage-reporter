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
import datetime
import os
import pathlib
import sys

from arvan import accounts as accounts_mod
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
    p.add_argument("--accounts", help="فایل accounts.json")
    p.add_argument(
        "--account",
        action="append",
        default=[],
        metavar="ALIAS",
        help="فقط این حساب (قابل تکرار). پیش‌فرض: همه‌ی حساب‌ها",
    )
    p.add_argument("--list-accounts", action="store_true", help="حساب‌های تعریف‌شده")
    p.add_argument(
        "--tag", default="", help="برچسب این اجرا؛ به اسم فایل‌ها اضافه می‌شود"
    )
    p.add_argument(
        "--base-url", default=os.environ.get("ARVAN_BASE_URL") or DEFAULT_BASE_URL
    )
    p.add_argument("--timeout", type=float, default=30.0)
    p.add_argument("--workers", type=int, default=6, help="تعداد درخواست هم‌زمان")
    p.add_argument("--no-metrics", action="store_true", help="متریک باکت را نگیر")
    p.add_argument("--no-operations", action="store_true", help="عملیات‌ها را نگیر")
    p.add_argument(
        "--date-filter-style",
        choices=("repeat", "bracket", "filter", "colon", "none"),
        default="repeat",
        help="نحوه‌ی ارسال فیلتر تاریخ به API؛ فقط repeat واقعاً کار می‌کند"
        " (خروجی همیشه سمت کلاینت هم فیلتر می‌شود)",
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


def slug(text: str) -> str:
    keep = [c if (c.isalnum() or c in "-_.") else "-" for c in text.strip()]
    return "".join(keep).strip("-")


def auto_name(
    ext: str, start, end, alias: str = "", tag: str = "", moment=None
) -> str:
    """Filename for a value-less --json/--csv/--html.

    Carries the account alias, the range, the run time down to the minute and
    an optional tag, so hourly runs and ad-hoc runs never overwrite each other.
    """
    parts = ["arvan-report"]
    if alias:
        parts.append(slug(alias))
    parts.append(f"{start.isoformat()}_{end.isoformat()}")
    parts.append((moment or datetime.datetime.now()).strftime("%H%M"))
    if tag:
        parts.append(slug(tag) or "tag")
    return "_".join(parts) + f".{ext}"


def resolve_output(
    target: str,
    ext: str,
    outdir: str,
    start,
    end,
    alias: str = "",
    tag: str = "",
    moment=None,
) -> str:
    """Turn a --json/--csv/--html value into a concrete path.

    Relative paths land in --outdir when one is set; '-' means stdout.
    """
    if target == "-":
        return "-"
    name = target
    if target == AUTO:
        name = auto_name(ext, start, end, alias, tag, moment)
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


def resolve_accounts(args) -> list:
    """Accounts to report on, newest-style accounts.json or the old single key."""
    if args.api_key:
        alias = args.account[0] if args.account else accounts_mod.DEFAULT_ALIAS
        return [accounts_mod.Account(alias=alias, api_key=args.api_key.strip())]
    found = accounts_mod.load_accounts(args.accounts)
    if not found:  # keep the old ARVAN_API_KEY / key-file path working
        return [
            accounts_mod.Account(
                alias=accounts_mod.DEFAULT_ALIAS, api_key=read_api_key(None)
            )
        ]
    return accounts_mod.select(found, args.account or None)


def run_account(account, args, start, end) -> int:
    client = Client(
        api_key=account.api_key,
        base_url=account.base_url or args.base_url,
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
        print(
            f"[{account.alias}] کلید API قبول نشد (401): {exc.message}",
            file=sys.stderr,
        )
        return 2
    except ApiError as exc:
        print(f"[{account.alias}] خطای API: {exc}", file=sys.stderr)
        return 1

    if not args.quiet:
        print(f"\n### {account.title}\n")
        sys.stdout.write(render.render_text(report, args.calendar, args.unit))

    alias = account.alias if account.alias != accounts_mod.DEFAULT_ALIAS else ""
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
            emit(
                resolve_output(
                    value, ext, args.outdir, start, end, alias, args.tag
                ),
                body(),
                label,
            )
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    try:
        selected = resolve_accounts(args)
    except accounts_mod.AccountsError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    if args.list_accounts:
        for a in selected:
            marks = [n for n, v in (("apiKey", a.api_key), ("panelToken", a.panel_token)) if v]
            print(f"{a.alias:24} {a.title:24} {', '.join(marks) or '-'}")
        return 0

    usable = accounts_mod.require(selected, "api")
    if not usable:
        print("هیچ حسابی کلید API ندارد.", file=sys.stderr)
        return 2
    skipped = [a.alias for a in selected if a not in usable]
    if skipped:
        print(f"بدون کلید API، رد شدند: {', '.join(skipped)}", file=sys.stderr)

    start, end = resolve_range(args)
    worst = 0
    for account in usable:
        worst = max(worst, run_account(account, args, start, end))
    return worst


if __name__ == "__main__":
    sys.exit(main())

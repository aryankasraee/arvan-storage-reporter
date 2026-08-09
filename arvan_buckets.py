#!/usr/bin/env python3
"""Per-bucket usage report, via the Arvan panel API.

The public storage API answers report queries account-wide only, so per-bucket
numbers come from the panel endpoint. Its counters are Jalali-month-to-date,
which means:

    * a single run reports usage since the start of the current Jalali month
    * usage for a shorter span is the difference between two snapshots

So every run stores a snapshot, and a run that finds an earlier snapshot also
prints what happened in between. Run it twice a day and you get the usage of
each half-day; run it hourly and you get hours.

    export ARVAN_PANEL_TOKEN="Bearer xxxxxxxx"
    python3 arvan_buckets.py                    # snapshot + month-to-date
    python3 arvan_buckets.py --html --csv       # same, plus files
    python3 arvan_buckets.py --tag before-deploy
    python3 arvan_buckets.py --account classeh --account other
    python3 arvan_buckets.py --list
    python3 arvan_buckets.py --diff OLD.json NEW.json
"""

from __future__ import annotations

import argparse
import datetime
import json
import pathlib
import sys

from arvan import accounts as accounts_mod
from arvan import panel, panel_render
from arvan.api import ApiError, AuthError

AUTO = "\x00auto"


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="arvan_buckets.py",
        description="گزارش مصرف به تفکیک باکت، از API پنل آروان",
    )
    p.add_argument("--accounts", help="فایل accounts.json")
    p.add_argument(
        "--account",
        action="append",
        default=[],
        metavar="ALIAS",
        help="فقط این حساب (قابل تکرار). پیش‌فرض: همه‌ی حساب‌ها",
    )
    p.add_argument("--list-accounts", action="store_true", help="حساب‌های تعریف‌شده")
    p.add_argument("--token", help="توکن پنل برای یک حساب تکی")
    p.add_argument("--base-url", help="آدرس API پنل")
    p.add_argument(
        "--outdir",
        default="",
        help="پوشه‌ی خروجی برای مسیرهای نسبی (پیش‌فرض از ARVAN_REPORT_OUTDIR)",
    )
    p.add_argument(
        "--snapshot-dir",
        default="",
        help="پوشه‌ی snapshotها (پیش‌فرض: <outdir>/snapshots/<alias>)",
    )
    p.add_argument(
        "--tag",
        default="",
        help="برچسب این اجرا؛ به اسم فایل‌ها اضافه می‌شود (مثلاً before-deploy)",
    )
    p.add_argument("--no-save", action="store_true", help="snapshot ذخیره نکن")
    p.add_argument("--no-diff", action="store_true", help="با snapshot قبلی مقایسه نکن")
    p.add_argument(
        "--diff",
        nargs=2,
        metavar=("OLD", "NEW"),
        help="دو فایل snapshot را مقایسه کن و از شبکه چیزی نگیر",
    )
    p.add_argument("--list", action="store_true", help="snapshotهای ذخیره‌شده")
    p.add_argument(
        "--timeline",
        action="store_true",
        help="فقط خط زمانی، از روی snapshotهای ذخیره‌شده"
        " (بدون شبکه، snapshot جدید نمی‌گیرد)",
    )
    p.add_argument(
        "--no-timeline",
        action="store_true",
        help="خط زمانی را در اجرای عادی نساز",
    )
    p.add_argument("--top", type=int, default=50, help="چند باکت در خروجی متنی (0=همه)")
    p.add_argument("--unit", choices=("B", "KB", "MB", "GB", "TB"))
    p.add_argument("--json", nargs="?", const=AUTO)
    p.add_argument("--csv", nargs="?", const=AUTO)
    p.add_argument("--html", nargs="?", const=AUTO)
    p.add_argument("--quiet", action="store_true", help="گزارش متنی را چاپ نکن")
    p.add_argument("--timeout", type=float, default=180.0)
    return p


# ------------------------------------------------------------------- naming


def stamp(moment: datetime.datetime) -> str:
    """Minute resolution, so several runs a day never share a filename."""
    return moment.strftime("%Y-%m-%d_%H%M")


def make_stem(kind: str, alias: str, moment: datetime.datetime, tag: str) -> str:
    parts = [kind, alias, stamp(moment)]
    if tag:
        parts.append(_slug(tag))
    return "_".join(parts)


def _slug(text: str) -> str:
    keep = [c if (c.isalnum() or c in "-_.") else "-" for c in text.strip()]
    return "".join(keep).strip("-") or "tag"


def outdir_for(args) -> str:
    import os

    return args.outdir or os.environ.get("ARVAN_REPORT_OUTDIR", "")


def snapshot_dir_for(args, alias: str) -> pathlib.Path:
    import os

    if args.snapshot_dir:
        return pathlib.Path(args.snapshot_dir).expanduser() / alias
    base = os.environ.get("ARVAN_SNAPSHOT_DIR", "")
    if base:
        return pathlib.Path(base).expanduser() / alias
    out = outdir_for(args)
    root = pathlib.Path(out).expanduser() if out else pathlib.Path(".")
    return root / "snapshots" / alias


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


def write_outputs(args, stem: str, outputs) -> None:
    outdir = outdir_for(args)
    for value, ext, label, body in outputs:
        if value:
            emit(value, body(), label, ext, outdir, stem)


# ------------------------------------------------------------------ reports


def report_month(snap, args, alias: str) -> None:
    if not args.quiet:
        sys.stdout.write(panel_render.render_month_text(snap, args.top, args.unit))
    write_outputs(
        args,
        make_stem("buckets", alias, snap.taken_at, args.tag),
        [
            (args.json, "json", "JSON", lambda: _json(panel_render.month_to_dict(snap))),
            (args.csv, "csv", "CSV", lambda: panel_render.month_to_csv(snap)),
            (
                args.html,
                "html",
                "HTML",
                # 0 = every bucket. --top trims the terminal only; a file is
                # meant to be the complete record.
                lambda: panel_render.render_month_html(snap, 0, args.unit),
            ),
        ],
    )


def report_diff(diff, args, alias: str) -> None:
    if not args.quiet:
        sys.stdout.write(panel_render.render_diff_text(diff, args.top, args.unit))
    stem = make_stem("diff", alias, diff.current.taken_at, args.tag)
    write_outputs(
        args,
        stem,
        [
            (args.json, "json", "JSON", lambda: _json(panel_render.diff_to_dict(diff))),
            (args.csv, "csv", "CSV", lambda: panel_render.diff_to_csv(diff)),
            (
                args.html,
                "html",
                "HTML",
                lambda: panel_render.render_diff_html(diff, 0, args.unit),
            ),
        ],
    )


def report_timeline(line, args, alias: str) -> None:
    if not args.quiet:
        sys.stdout.write(panel_render.render_timeline_text(line, args.top, args.unit))
    moment = line.intervals[-1].end if line.intervals else datetime.datetime.now()
    write_outputs(
        args,
        make_stem("timeline", alias, moment, args.tag),
        [
            (args.json, "json", "JSON", lambda: _json(panel_render.timeline_to_dict(line))),
            (args.csv, "csv", "CSV", lambda: panel_render.timeline_to_csv(line)),
            (
                args.html,
                "html",
                "HTML",
                lambda: panel_render.render_timeline_html(line, 0, args.unit),
            ),
        ],
    )


def run_account(account, args) -> int:
    print("\n" + "=" * 60, file=sys.stderr)
    print(f"حساب {account.title} — گرفتن مصرف باکت‌ها از پنل...", file=sys.stderr)

    client = panel.PanelClient(
        account.panel_token,
        base_url=args.base_url or account.panel_url or panel.DEFAULT_PANEL_URL,
        timeout=args.timeout,
    )
    try:
        rows = client.bucket_usage()
    except AuthError as exc:
        print(
            f"[{account.alias}] توکن پنل قبول نشد ({exc.status})."
            " توکن session پنل زود منقضی می‌شود؛ یک بار دیگر از DevTools بردار.",
            file=sys.stderr,
        )
        return 2
    except ApiError as exc:
        print(f"[{account.alias}] خطای پنل: {exc}", file=sys.stderr)
        return 1

    # Second precision: snapshots round-trip through isoformat(timespec="seconds"),
    # and microseconds would make a reloaded snapshot look like a different one.
    snap = panel.snapshot_from_rows(
        rows, datetime.datetime.now().replace(microsecond=0)
    )
    print(f"[{account.alias}] {len(snap.buckets):,} باکت گرفته شد.", file=sys.stderr)

    snap_dir = snapshot_dir_for(args, account.alias)
    previous_path = (
        None if args.no_diff else panel.latest_snapshot_before(snap_dir, snap.taken_at)
    )
    if not args.no_save:
        saved = panel.save_snapshot(snap, snap_dir)
        print(f"[{account.alias}] snapshot: {saved}", file=sys.stderr)

    if not args.quiet:
        print(f"\n### {account.title}\n")
    report_month(snap, args, account.alias)

    if previous_path:
        print(
            f"[{account.alias}] مقایسه با snapshot قبلی: {previous_path.name}",
            file=sys.stderr,
        )
        report_diff(
            panel.diff_snapshots(panel.load_snapshot(previous_path), snap),
            args,
            account.alias,
        )
    elif not args.no_diff:
        print(
            f"[{account.alias}] snapshot قبلی‌ای نبود؛ اجرای بعدی تفاضل را"
            " نشان می‌دهد.",
            file=sys.stderr,
        )

    if not args.no_timeline:
        # Every interval on record, including the one this run just closed.
        line = panel.load_timeline(snap_dir, account.alias, extra=snap)
        if line.intervals:
            print(
                f"[{account.alias}] خط زمانی روی {len(line.intervals)} بازه",
                file=sys.stderr,
            )
            report_timeline(line, args, account.alias)
    return 0


# --------------------------------------------------------------------- main


def resolve_accounts(args) -> list:
    if args.token:
        return [
            accounts_mod.Account(
                alias=(args.account[0] if args.account else accounts_mod.DEFAULT_ALIAS),
                panel_token=args.token,
                panel_url=args.base_url or "",
            )
        ]
    found = accounts_mod.load_accounts(args.accounts)
    return accounts_mod.select(found, args.account or None)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    try:
        selected = resolve_accounts(args)
    except accounts_mod.AccountsError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    if args.list_accounts:
        if not selected:
            print("هیچ حسابی تعریف نشده.")
            return 0
        for a in selected:
            marks = []
            if a.api_key:
                marks.append("apiKey")
            if a.panel_token:
                marks.append("panelToken")
            print(f"{a.alias:24} {a.title:24} {', '.join(marks) or '-'}")
        return 0

    if args.diff:
        alias = args.account[0] if args.account else accounts_mod.DEFAULT_ALIAS
        old = panel.load_snapshot(args.diff[0])
        new = panel.load_snapshot(args.diff[1])
        report_diff(panel.diff_snapshots(old, new), args, alias)
        return 0

    if args.timeline:
        aliases = [a.alias for a in selected] or [accounts_mod.DEFAULT_ALIAS]
        for alias in aliases:
            line = panel.load_timeline(snapshot_dir_for(args, alias), alias)
            if not args.quiet:
                print()
            report_timeline(line, args, alias)
        return 0

    if args.list:
        aliases = [a.alias for a in selected] or [accounts_mod.DEFAULT_ALIAS]
        empty = True
        for alias in aliases:
            paths = panel.list_snapshots(snapshot_dir_for(args, alias))
            for path in paths:
                empty = False
                snap = panel.load_snapshot(path)
                print(
                    f"{alias:20} {path.name:26} {snap.taken_at:%Y-%m-%d %H:%M}"
                    f"  باکت {len(snap.buckets):,}"
                    f"  دانلود ماه {snap.totals.download / 1024 ** 3:,.1f} GB"
                )
        if empty:
            print("هیچ snapshotی ذخیره نشده.")
        return 0

    usable = accounts_mod.require(selected, "panel")
    if not usable:
        print(
            "هیچ حسابی توکن پنل ندارد.\n"
            "  export ARVAN_PANEL_TOKEN='Bearer xxxx'\n"
            "  یا accounts.json بساز (نمونه: accounts.example.json)",
            file=sys.stderr,
        )
        return 2

    skipped = [a.alias for a in selected if a not in usable]
    if skipped:
        print(
            f"این حساب‌ها توکن پنل ندارند و رد شدند: {', '.join(skipped)}",
            file=sys.stderr,
        )

    worst = 0
    for account in usable:
        worst = max(worst, run_account(account, args))
    return worst


def _json(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    sys.exit(main())

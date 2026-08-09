"""Renderers: terminal text, JSON, CSV and a self-contained HTML page."""

from __future__ import annotations

import csv
import html
import io
import json

from . import dates
from .report import BucketReport, Report

ZWNJ = "‌"

OPERATION_LABELS = {
    "putObject": "آپلود آبجکت",
    "getObject": "دانلود آبجکت",
    "deleteObject": "حذف آبجکت",
    "postObject": "POST آبجکت",
    "headBucket": "HEAD باکت",
    "listBucket": "لیست باکت",
}


def human_bytes(value: float, unit: str | None = None) -> str:
    """Format bytes with a binary-prefix unit. Pass `unit` to force one."""
    value = float(value or 0)
    units = ["B", "KB", "MB", "GB", "TB", "PB"]
    if unit:
        idx = units.index(unit)
    else:
        idx = 0
        while value >= 1024 and idx < len(units) - 1:
            value /= 1024
            idx += 1
        return f"{value:,.2f} {units[idx]}"
    return f"{value / (1024 ** idx):,.2f} {units[idx]}"


def _width(text: str) -> int:
    return len(text.replace(ZWNJ, ""))


def _pad(text: str, width: int) -> str:
    return text + " " * max(0, width - _width(text))


def date_label(day, calendar: str) -> str:
    if calendar == "jalali":
        return dates.jalali_str(day)
    if calendar == "gregorian":
        return day.isoformat()
    return f"{dates.jalali_str(day)} / {day.isoformat()}"


# ------------------------------------------------------------------- text


def render_text(report: Report, calendar: str = "both", unit: str | None = None) -> str:
    out = io.StringIO()
    span = f"{date_label(report.start, calendar)}  تا  {date_label(report.end, calendar)}"
    out.write("=" * 78 + "\n")
    out.write(f"گزارش مصرف باکت‌های ابر آروان\nبازه: {span}\n")
    out.write("=" * 78 + "\n\n")

    if not report.buckets:
        out.write("هیچ باکتی پیدا نشد.\n\n")

    for bucket in report.buckets:
        head = f"باکت: {bucket.name}"
        if bucket.region:
            head += f"   ({bucket.region}"
            head += f" / {bucket.region_type})" if bucket.region_type else ")"
        out.write(head + "\n")

        if bucket.error:
            out.write(f"  ✗ خطا: {bucket.error}\n\n")
            continue

        out.write(
            "  "
            + _pad("روز", 10)
            + _pad("تاریخ", 24)
            + _pad("آپلود", 14)
            + _pad("bypass", 14)
            + _pad("cached", 14)
            + _pad("جمع ترافیک", 14)
            + "استوریج\n"
        )
        out.write("  " + "-" * 92 + "\n")

        for day in bucket.days:
            mark = " *" if day.missing else ""
            out.write(
                "  "
                + _pad(dates.weekday_fa(day.date), 10)
                + _pad(date_label(day.date, calendar), 24)
                + _pad(human_bytes(day.upload, unit), 14)
                + _pad(human_bytes(day.bypass, unit), 14)
                + _pad(human_bytes(day.cached, unit), 14)
                + _pad(human_bytes(day.total_traffic, unit), 14)
                + human_bytes(day.storage, unit)
                + mark
                + "\n"
            )

        out.write("  " + "-" * 92 + "\n")
        out.write(
            "  "
            + _pad("جمع", 10)
            + _pad("", 24)
            + _pad(human_bytes(bucket.total_upload, unit), 14)
            + _pad(human_bytes(bucket.total_bypass, unit), 14)
            + _pad(human_bytes(bucket.total_cached, unit), 14)
            + _pad(human_bytes(bucket.total_traffic, unit), 14)
            + f"اوج {human_bytes(bucket.peak_storage, unit)}"
            + "\n"
        )

        metrics = bucket.metrics or {}
        if metrics:
            out.write(
                "  وضعیت فعلی: "
                f"{metrics.get('totalObjects', 0):,} آبجکت"
                f" | حجم {human_bytes(metrics.get('bucketSize', 0), unit)}"
                f" | multipart {metrics.get('multiPartObjects', 0):,}"
                "\n"
            )
            by_type = metrics.get("requestsByType") or {}
            if by_type:
                parts = [
                    f"{OPERATION_LABELS.get(k, k)} {v:,}"
                    for k, v in by_type.items()
                    if v
                ]
                if parts:
                    out.write("  درخواست‌ها: " + " | ".join(parts) + "\n")

        if bucket.operations:
            parts = []
            for op in bucket.operations:
                cat = op.get("category", "")
                total = op.get("totalOpsCount", 0) or 0
                ok = op.get("successfulOpsCount", 0) or 0
                parts.append(f"{OPERATION_LABELS.get(cat, cat)} {ok:,}/{total:,}")
            out.write("  عملیات بازه (موفق/کل): " + " | ".join(parts) + "\n")

        out.write("\n")

    if any(d.missing for b in report.buckets for d in b.days):
        out.write("* روزهایی که API هیچ رکوردی برنگرداند، صفر در نظر گرفته شدند.\n\n")

    storage = report.account_storage or {}
    traffic = report.account_traffic or {}
    if storage or traffic:
        out.write("خلاصه‌ی کل حساب\n")
        out.write("-" * 78 + "\n")
    if storage:
        out.write(
            f"  حجم کل: {human_bytes(storage.get('storageBytes', 0), unit)}"
            f" | آبجکت: {storage.get('objectsCount', 0):,}"
            f" | باکت: {storage.get('bucketsCount', 0):,}"
            f" از {storage.get('maxBucketsCount', 0):,}\n"
        )
    if traffic:
        down = (traffic.get("bypassTrafficBytes", 0) or 0) + (
            traffic.get("cachedTrafficBytes", 0) or 0
        )
        out.write(
            f"  ترافیک بازه: آپلود {human_bytes(traffic.get('uploadBytes', 0), unit)}"
            f" | دانلود {human_bytes(down, unit)}"
            f"  (bypass {human_bytes(traffic.get('bypassTrafficBytes', 0), unit)}"
            f" / cached {human_bytes(traffic.get('cachedTrafficBytes', 0), unit)})\n"
        )

    for warning in report.warnings:
        out.write(f"  ! {warning}\n")

    return out.getvalue()


# ------------------------------------------------------------------- json


def report_to_dict(report: Report) -> dict:
    return {
        "range": {"from": report.start.isoformat(), "to": report.end.isoformat()},
        "rangeJalali": {
            "from": dates.jalali_str(report.start),
            "to": dates.jalali_str(report.end),
        },
        "buckets": [
            {
                "name": b.name,
                "region": b.region,
                "regionType": b.region_type,
                "error": b.error or None,
                "days": [
                    {
                        "date": d.date.isoformat(),
                        "dateJalali": dates.jalali_str(d.date),
                        "weekday": dates.weekday_fa(d.date),
                        "uploadBytes": d.upload,
                        "bypassTrafficBytes": d.bypass,
                        "cachedTrafficBytes": d.cached,
                        "downloadBytes": d.download,
                        "totalTrafficBytes": d.total_traffic,
                        "storageBytes": d.storage,
                        "noData": d.missing,
                    }
                    for d in b.days
                ],
                "totals": {
                    "uploadBytes": b.total_upload,
                    "bypassTrafficBytes": b.total_bypass,
                    "cachedTrafficBytes": b.total_cached,
                    "totalTrafficBytes": b.total_traffic,
                    "peakStorageBytes": b.peak_storage,
                    "lastStorageBytes": b.last_storage,
                },
                "metrics": b.metrics or {},
                "operations": b.operations or [],
            }
            for b in report.buckets
        ],
        "account": {
            "storage": report.account_storage or {},
            "traffic": report.account_traffic or {},
        },
        "warnings": report.warnings,
    }


def render_json(report: Report) -> str:
    return json.dumps(report_to_dict(report), ensure_ascii=False, indent=2)


# -------------------------------------------------------------------- csv


def render_csv(report: Report) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "bucket",
            "region",
            "date",
            "date_jalali",
            "weekday",
            "upload_bytes",
            "bypass_bytes",
            "cached_bytes",
            "download_bytes",
            "total_traffic_bytes",
            "storage_bytes",
            "no_data",
        ]
    )
    for bucket in report.buckets:
        for day in bucket.days:
            writer.writerow(
                [
                    bucket.name,
                    bucket.region,
                    day.date.isoformat(),
                    dates.jalali_str(day.date),
                    dates.weekday_fa(day.date),
                    day.upload,
                    day.bypass,
                    day.cached,
                    day.download,
                    day.total_traffic,
                    day.storage,
                    int(day.missing),
                ]
            )
    return buf.getvalue()


# ------------------------------------------------------------------- html

_CSS = """
:root{
  --bg:#f6f7f9; --card:#ffffff; --fg:#16181d; --muted:#666e7a; --line:#e3e6ea;
  --upload:#3b82f6; --bypass:#f59e0b; --cached:#10b981; --storage:#8b5cf6;
  --accent:#2563eb;
}
:root:not([data-theme="light"]){}
@media (prefers-color-scheme: dark){
  :root:not([data-theme="light"]){
    --bg:#0f1115; --card:#171a21; --fg:#e7e9ee; --muted:#9aa3b0; --line:#262b34;
    --upload:#60a5fa; --bypass:#fbbf24; --cached:#34d399; --storage:#a78bfa;
    --accent:#60a5fa;
  }
}
:root[data-theme="dark"]{
  --bg:#0f1115; --card:#171a21; --fg:#e7e9ee; --muted:#9aa3b0; --line:#262b34;
  --upload:#60a5fa; --bypass:#fbbf24; --cached:#34d399; --storage:#a78bfa;
  --accent:#60a5fa;
}
*{box-sizing:border-box}
body{margin:0;padding:24px;background:var(--bg);color:var(--fg);direction:rtl;
  font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Vazirmatn,Tahoma,sans-serif;
  font-size:14px;line-height:1.7}
h1{font-size:20px;margin:0 0 4px}
h2{font-size:16px;margin:0 0 2px}
.sub{color:var(--muted);font-size:13px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;
  padding:16px;margin:16px 0}
.legend{display:flex;gap:14px;flex-wrap:wrap;margin:10px 0 4px;font-size:12px;
  color:var(--muted)}
.dot{display:inline-block;width:10px;height:10px;border-radius:3px;
  margin-left:5px;vertical-align:-1px}
.wrap{overflow-x:auto}
table{border-collapse:collapse;width:100%;min-width:640px;font-size:13px}
th,td{padding:7px 10px;text-align:right;border-bottom:1px solid var(--line);
  white-space:nowrap}
th{color:var(--muted);font-weight:600;font-size:12px}
tfoot td{font-weight:700;border-top:2px solid var(--line);border-bottom:none}
tr.nodata td{opacity:.55}
.bar{display:flex;height:9px;border-radius:5px;overflow:hidden;
  background:var(--line);min-width:110px}
.bar i{display:block;height:100%}
.num{font-variant-numeric:tabular-nums;font-feature-settings:"tnum"}
.chips{display:flex;gap:8px;flex-wrap:wrap;margin-top:10px}
.chip{border:1px solid var(--line);border-radius:999px;padding:3px 11px;
  font-size:12px;color:var(--muted)}
.chip b{color:var(--fg);font-weight:600}
.err{color:#dc2626}
.warn{color:var(--bypass)}
footer{color:var(--muted);font-size:12px;margin-top:20px}
"""


def _bar(day, scale: int) -> str:
    if scale <= 0:
        return '<div class="bar"></div>'
    total_pct = min(100.0, day.total_traffic / scale * 100)
    if day.total_traffic <= 0:
        return '<div class="bar"></div>'
    parts = []
    for value, var in (
        (day.upload, "--upload"),
        (day.bypass, "--bypass"),
        (day.cached, "--cached"),
    ):
        share = value / day.total_traffic * total_pct
        if share > 0:
            parts.append(f'<i style="width:{share:.3f}%;background:var({var})"></i>')
    return '<div class="bar">' + "".join(parts) + "</div>"


def render_html(report: Report, calendar: str = "both", unit: str | None = None) -> str:
    esc = html.escape
    span = f"{date_label(report.start, calendar)} تا {date_label(report.end, calendar)}"
    scale = max(
        (d.total_traffic for b in report.buckets for d in b.days), default=0
    )

    body = [
        "<header>",
        "<h1>گزارش مصرف باکت‌های ابر آروان</h1>",
        f'<div class="sub">بازه: {esc(span)}</div>',
        "</header>",
    ]

    storage = report.account_storage or {}
    traffic = report.account_traffic or {}
    if storage or traffic:
        chips = []
        if storage:
            chips += [
                f"حجم کل <b>{human_bytes(storage.get('storageBytes', 0), unit)}</b>",
                f"آبجکت <b>{storage.get('objectsCount', 0):,}</b>",
                f"باکت <b>{storage.get('bucketsCount', 0):,}</b>"
                f" از {storage.get('maxBucketsCount', 0):,}",
            ]
        if traffic:
            down = (traffic.get("bypassTrafficBytes", 0) or 0) + (
                traffic.get("cachedTrafficBytes", 0) or 0
            )
            chips += [
                f"آپلود بازه <b>{human_bytes(traffic.get('uploadBytes', 0), unit)}</b>",
                f"دانلود بازه <b>{human_bytes(down, unit)}</b>",
            ]
        body.append('<div class="card"><h2>خلاصه‌ی حساب</h2>')
        body.append('<div class="chips">')
        body += [f'<span class="chip">{c}</span>' for c in chips]
        body.append("</div></div>")

    if not report.buckets:
        body.append('<div class="card">هیچ باکتی پیدا نشد.</div>')

    for bucket in report.buckets:
        region = bucket.region + (
            f" / {bucket.region_type}" if bucket.region_type else ""
        )
        body.append('<div class="card">')
        body.append(f"<h2>{esc(bucket.name)}</h2>")
        if region:
            body.append(f'<div class="sub">{esc(region)}</div>')

        if bucket.error:
            body.append(f'<div class="err">خطا: {esc(bucket.error)}</div></div>')
            continue

        body.append(
            '<div class="legend">'
            '<span><i class="dot" style="background:var(--upload)"></i>آپلود</span>'
            '<span><i class="dot" style="background:var(--bypass)"></i>bypass</span>'
            '<span><i class="dot" style="background:var(--cached)"></i>cached</span>'
            "</div>"
        )
        body.append('<div class="wrap"><table><thead><tr>')
        body.append(
            "<th>روز</th><th>تاریخ</th><th>آپلود</th><th>bypass</th>"
            "<th>cached</th><th>جمع ترافیک</th><th>استوریج</th><th>نمودار</th>"
        )
        body.append("</tr></thead><tbody>")

        for day in bucket.days:
            cls = ' class="nodata"' if day.missing else ""
            body.append(f"<tr{cls}>")
            body.append(f"<td>{esc(dates.weekday_fa(day.date))}</td>")
            body.append(f'<td class="num">{esc(date_label(day.date, calendar))}</td>')
            for value in (day.upload, day.bypass, day.cached, day.total_traffic,
                          day.storage):
                body.append(f'<td class="num">{human_bytes(value, unit)}</td>')
            body.append(f"<td>{_bar(day, scale)}</td>")
            body.append("</tr>")

        body.append("</tbody><tfoot><tr><td>جمع</td><td></td>")
        for value in (
            bucket.total_upload,
            bucket.total_bypass,
            bucket.total_cached,
            bucket.total_traffic,
        ):
            body.append(f'<td class="num">{human_bytes(value, unit)}</td>')
        body.append(
            f'<td class="num">اوج {human_bytes(bucket.peak_storage, unit)}</td><td></td>'
        )
        body.append("</tr></tfoot></table></div>")

        chips = []
        metrics = bucket.metrics or {}
        if metrics:
            chips += [
                f"آبجکت <b>{metrics.get('totalObjects', 0):,}</b>",
                f"حجم فعلی <b>{human_bytes(metrics.get('bucketSize', 0), unit)}</b>",
                f"multipart <b>{metrics.get('multiPartObjects', 0):,}</b>",
            ]
            for key, value in (metrics.get("requestsByType") or {}).items():
                if value:
                    chips.append(f"{esc(OPERATION_LABELS.get(key, key))} <b>{value:,}</b>")
        for op in bucket.operations or []:
            cat = OPERATION_LABELS.get(op.get("category", ""), op.get("category", ""))
            chips.append(
                f"{esc(cat)} <b>{op.get('successfulOpsCount', 0):,}</b>"
                f" / {op.get('totalOpsCount', 0):,}"
            )
        if chips:
            body.append('<div class="chips">')
            body += [f'<span class="chip">{c}</span>' for c in chips]
            body.append("</div>")
        body.append("</div>")

    if any(d.missing for b in report.buckets for d in b.days):
        body.append(
            '<footer>ردیف‌های کم‌رنگ روزهایی هستند که API رکوردی برنگرداند'
            " و صفر حساب شدند.</footer>"
        )
    for warning in report.warnings:
        body.append(f'<footer class="warn">! {esc(warning)}</footer>')

    return (
        "<!doctype html>\n<html lang='fa' dir='rtl'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>گزارش مصرف آروان — {esc(span)}</title>"
        f"<style>{_CSS}</style></head><body>" + "\n".join(body) + "</body></html>\n"
    )

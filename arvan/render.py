"""Renderers for the account-wide daily report: text, JSON, CSV, HTML."""

from __future__ import annotations

import csv
import html
import io
import json

from . import dates
from .report import Report

ZWNJ = "‌"


def human_bytes(value: float, unit: str | None = None) -> str:
    """Format bytes with a binary-prefix unit. Pass `unit` to force one."""
    value = float(value or 0)
    units = ["B", "KB", "MB", "GB", "TB", "PB"]
    if unit:
        return f"{value / (1024 ** units.index(unit)):,.2f} {unit}"
    idx = 0
    while value >= 1024 and idx < len(units) - 1:
        value /= 1024
        idx += 1
    return f"{value:,.2f} {units[idx]}"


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


SCOPE_NOTE = (
    "این گزارش کل حساب است، نه به تفکیک باکت — API عمومی تفکیک باکت نمی‌دهد.\n"
    "برای هر باکت جداگانه از arvan_buckets.py استفاده کن."
)


# ------------------------------------------------------------------- text


def render_text(report: Report, calendar: str = "both", unit: str | None = None) -> str:
    out = io.StringIO()
    span = f"{date_label(report.start, calendar)}  تا  {date_label(report.end, calendar)}"
    out.write("=" * 78 + "\n")
    out.write(f"مصرف کل حساب — ابر آروان\nبازه: {span}\n")
    out.write("=" * 78 + "\n")
    out.write(SCOPE_NOTE + "\n\n")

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

    for day in report.days:
        out.write(
            "  "
            + _pad(dates.weekday_fa(day.date), 10)
            + _pad(date_label(day.date, calendar), 24)
            + _pad(human_bytes(day.upload, unit), 14)
            + _pad(human_bytes(day.bypass, unit), 14)
            + _pad(human_bytes(day.cached, unit), 14)
            + _pad(human_bytes(day.total_traffic, unit), 14)
            + human_bytes(day.storage, unit)
            + (" *" if day.missing else "")
            + "\n"
        )

    out.write("  " + "-" * 92 + "\n")
    out.write(
        "  "
        + _pad("جمع", 10)
        + _pad("", 24)
        + _pad(human_bytes(report.total_upload, unit), 14)
        + _pad(human_bytes(report.total_bypass, unit), 14)
        + _pad(human_bytes(report.total_cached, unit), 14)
        + _pad(human_bytes(report.total_traffic, unit), 14)
        + f"اوج {human_bytes(report.peak_storage, unit)}\n\n"
    )

    if any(d.missing for d in report.days):
        out.write("* روزهایی که API رکوردی برنگرداند، صفر در نظر گرفته شدند.\n\n")

    if report.storage:
        s = report.storage
        out.write(
            f"  حجم فعلی: {human_bytes(s.get('storageBytes', 0), unit)}"
            f" | آبجکت: {s.get('objectsCount', 0):,}"
            f" | باکت: {s.get('bucketsCount', 0):,}"
            f" از {s.get('maxBucketsCount', 0):,}\n"
        )
    if report.operations:
        parts = [
            f"{op.get('category', '')} {op.get('successfulOpsCount', 0):,}"
            f"/{op.get('totalOpsCount', 0):,}"
            for op in report.operations
        ]
        out.write("  عملیات بازه (موفق/کل): " + " | ".join(parts) + "\n")

    for warning in report.warnings:
        out.write(f"  ! {warning}\n")

    return out.getvalue()


# ------------------------------------------------------------------- json


def report_to_dict(report: Report) -> dict:
    return {
        "scope": "account",
        "range": {"from": report.start.isoformat(), "to": report.end.isoformat()},
        "rangeJalali": {
            "from": dates.jalali_str(report.start),
            "to": dates.jalali_str(report.end),
        },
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
            for d in report.days
        ],
        "totals": {
            "uploadBytes": report.total_upload,
            "bypassTrafficBytes": report.total_bypass,
            "cachedTrafficBytes": report.total_cached,
            "totalTrafficBytes": report.total_traffic,
            "peakStorageBytes": report.peak_storage,
        },
        "storage": report.storage,
        "traffic": report.traffic,
        "operations": report.operations,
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
    for day in report.days:
        writer.writerow(
            [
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
.note{border-right:3px solid var(--accent);padding-right:10px;color:var(--muted);
  font-size:13px}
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
    if scale <= 0 or day.total_traffic <= 0:
        return '<div class="bar"></div>'
    total_pct = min(100.0, day.total_traffic / scale * 100)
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
    scale = max((d.total_traffic for d in report.days), default=0)

    body = [
        "<header>",
        "<h1>مصرف کل حساب — ابر آروان</h1>",
        f'<div class="sub">بازه: {esc(span)}</div>',
        "</header>",
        f'<div class="card note">{esc(SCOPE_NOTE)}</div>',
    ]

    chips = []
    if report.storage:
        s = report.storage
        chips += [
            f"حجم فعلی <b>{human_bytes(s.get('storageBytes', 0), unit)}</b>",
            f"آبجکت <b>{s.get('objectsCount', 0):,}</b>",
            f"باکت <b>{s.get('bucketsCount', 0):,}</b> از {s.get('maxBucketsCount', 0):,}",
        ]
    chips += [
        f"آپلود بازه <b>{human_bytes(report.total_upload, unit)}</b>",
        f"دانلود بازه <b>{human_bytes(report.total_bypass + report.total_cached, unit)}</b>",
    ]
    for op in report.operations:
        chips.append(
            f"{esc(str(op.get('category', '')))} "
            f"<b>{op.get('successfulOpsCount', 0):,}</b>"
            f" / {op.get('totalOpsCount', 0):,}"
        )
    body += ['<div class="card"><div class="chips">']
    body += [f'<span class="chip">{c}</span>' for c in chips]
    body.append("</div></div>")

    body.append('<div class="card">')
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

    for day in report.days:
        cls = ' class="nodata"' if day.missing else ""
        body.append(f"<tr{cls}>")
        body.append(f"<td>{esc(dates.weekday_fa(day.date))}</td>")
        body.append(f'<td class="num">{esc(date_label(day.date, calendar))}</td>')
        for value in (
            day.upload,
            day.bypass,
            day.cached,
            day.total_traffic,
            day.storage,
        ):
            body.append(f'<td class="num">{human_bytes(value, unit)}</td>')
        body.append(f"<td>{_bar(day, scale)}</td>")
        body.append("</tr>")

    body.append("</tbody><tfoot><tr><td>جمع</td><td></td>")
    for value in (
        report.total_upload,
        report.total_bypass,
        report.total_cached,
        report.total_traffic,
    ):
        body.append(f'<td class="num">{human_bytes(value, unit)}</td>')
    body.append(
        f'<td class="num">اوج {human_bytes(report.peak_storage, unit)}</td><td></td>'
    )
    body.append("</tr></tfoot></table></div></div>")

    if any(d.missing for d in report.days):
        body.append(
            "<footer>ردیف‌های کم‌رنگ روزهایی هستند که API رکوردی برنگرداند"
            " و صفر حساب شدند.</footer>"
        )
    for warning in report.warnings:
        body.append(f'<footer class="warn">! {esc(warning)}</footer>')

    return (
        "<!doctype html>\n<html lang='fa' dir='rtl'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>مصرف کل حساب — {esc(span)}</title>"
        f"<style>{_CSS}</style></head><body>" + "\n".join(body) + "</body></html>\n"
    )

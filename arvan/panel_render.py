"""Renderers for the per-bucket panel report (snapshot and snapshot diff)."""

from __future__ import annotations

import csv
import html
import io
import json

from . import dates
from .panel import Snapshot, UsageDiff
from .render import _CSS, _pad, human_bytes


def _month_label(snap: Snapshot) -> str:
    jy, jm, _ = dates.to_jalali(snap.month_start)
    return f"{dates.PERSIAN_MONTHS[jm - 1]} {jy}"


def _stamp(snap: Snapshot) -> str:
    return (
        f"{dates.jalali_str(snap.date)} / {snap.date.isoformat()}"
        f" ساعت {snap.taken_at.strftime('%H:%M')}"
    )


# ------------------------------------------------------------ month-to-date


def render_month_text(snap: Snapshot, top: int = 50, unit: str | None = None) -> str:
    out = io.StringIO()
    active = [b for b in snap.buckets.values() if b.traffic or b.storage]
    active.sort(key=lambda b: (b.traffic, b.storage), reverse=True)
    total = snap.totals

    out.write("=" * 78 + "\n")
    out.write(f"مصرف باکت‌ها — از اول {_month_label(snap)} تا {_stamp(snap)}\n")
    out.write("=" * 78 + "\n\n")
    out.write(
        f"  باکت: {len(snap.buckets):,} (فعال: {len(active):,})"
        f" | آبجکت: {total.objects:,}\n"
        f"  حجم کل: {human_bytes(total.storage, unit)}"
        f" | دانلود ماه: {human_bytes(total.download, unit)}"
        f" | آپلود ماه: {human_bytes(total.upload, unit)}\n\n"
    )

    shown = active if top <= 0 else active[:top]
    out.write(
        "  " + _pad("#", 6) + _pad("باکت", 42) + _pad("دانلود ماه", 14)
        + _pad("آپلود ماه", 14) + _pad("حجم", 13) + "آبجکت\n"
    )
    out.write("  " + "-" * 96 + "\n")
    for i, b in enumerate(shown, 1):
        out.write(
            "  " + _pad(f"{i}", 6) + _pad(b.name[:40], 42)
            + _pad(human_bytes(b.download, unit), 14)
            + _pad(human_bytes(b.upload, unit), 14)
            + _pad(human_bytes(b.storage, unit), 13)
            + f"{b.objects:,}\n"
        )

    if len(active) > len(shown):
        rest = active[len(shown):]
        out.write("  " + "-" * 96 + "\n")
        out.write(
            f"  و {len(rest):,} باکت فعال دیگر"
            f" (جمعاً {human_bytes(sum(b.traffic for b in rest), unit)} ترافیک)"
            " — همه‌شان در خروجی CSV و JSON هستند\n"
        )
    idle = len(snap.buckets) - len(active)
    if idle:
        out.write(f"  {idle:,} باکت خالی و بدون مصرف، نشان داده نشدند\n")
    return out.getvalue()


# -------------------------------------------------------------------- diff


def render_diff_text(diff: UsageDiff, top: int = 50, unit: str | None = None) -> str:
    out = io.StringIO()
    moved = [d for d in diff.deltas if d.traffic or d.storage_change]
    hours = diff.hours

    out.write("=" * 78 + "\n")
    out.write("مصرف باکت‌ها بین دو snapshot\n")
    out.write(f"  از: {_stamp(diff.previous)}\n")
    out.write(f"  تا: {_stamp(diff.current)}\n")
    out.write(f"  فاصله: {hours:.1f} ساعت\n")
    out.write("=" * 78 + "\n\n")

    if diff.crossed_month:
        out.write(
            "  ! بین این دو snapshot ماه شمسی عوض شده. شمارنده‌های پنل سر ماه\n"
            "    صفر می‌شوند، پس برای باکت‌هایی که شمارنده‌شان ریست شده عددِ\n"
            "    فعلی به عنوان مصرف حساب شده و ممکن است کمتر از واقعیت باشد.\n\n"
        )

    out.write(
        f"  جمع دانلود: {human_bytes(diff.total_download, unit)}"
        f" | جمع آپلود: {human_bytes(diff.total_upload, unit)}"
        f" | باکت‌های دارای مصرف: {len(moved):,}\n\n"
    )

    shown = moved if top <= 0 else moved[:top]
    out.write(
        "  " + _pad("#", 6) + _pad("باکت", 42) + _pad("دانلود", 14)
        + _pad("آپلود", 14) + _pad("تغییر حجم", 14) + "حجم فعلی\n"
    )
    out.write("  " + "-" * 100 + "\n")
    for i, d in enumerate(shown, 1):
        sign = "+" if d.storage_change > 0 else ""
        mark = " (جدید)" if d.is_new else (" (ریست)" if d.counter_reset else "")
        out.write(
            "  " + _pad(f"{i}", 6) + _pad(d.name[:40], 42)
            + _pad(human_bytes(d.download, unit), 14)
            + _pad(human_bytes(d.upload, unit), 14)
            + _pad(sign + human_bytes(d.storage_change, unit), 14)
            + human_bytes(d.storage_now, unit) + mark + "\n"
        )

    if len(moved) > len(shown):
        out.write("  " + "-" * 100 + "\n")
        out.write(
            f"  و {len(moved) - len(shown):,} باکت دیگر با مصرف کمتر"
            " — در CSV و JSON هستند\n"
        )
    if not moved:
        out.write("  هیچ باکتی در این بازه مصرفی نداشت.\n")
    return out.getvalue()


# -------------------------------------------------------------------- data


def month_to_dict(snap: Snapshot) -> dict:
    total = snap.totals
    return {
        "kind": "month-to-date",
        "takenAt": snap.taken_at.isoformat(timespec="seconds"),
        "monthStart": snap.month_start.isoformat(),
        "monthStartJalali": dates.jalali_str(snap.month_start),
        "monthLabel": _month_label(snap),
        "totals": {
            "buckets": len(snap.buckets),
            "objects": total.objects,
            "storageBytes": total.storage,
            "downloadTrafficBytes": total.download,
            "uploadTrafficBytes": total.upload,
        },
        "buckets": [
            {
                "name": b.name,
                "storageBytes": b.storage,
                "downloadTrafficBytes": b.download,
                "uploadTrafficBytes": b.upload,
                "totalObjects": b.objects,
            }
            for b in sorted(
                snap.buckets.values(), key=lambda b: b.traffic, reverse=True
            )
        ],
    }


def diff_to_dict(diff: UsageDiff) -> dict:
    return {
        "kind": "diff",
        "from": diff.previous.taken_at.isoformat(timespec="seconds"),
        "to": diff.current.taken_at.isoformat(timespec="seconds"),
        "hours": round(diff.hours, 2),
        "crossedJalaliMonth": diff.crossed_month,
        "totals": {
            "downloadTrafficBytes": diff.total_download,
            "uploadTrafficBytes": diff.total_upload,
        },
        "buckets": [
            {
                "name": d.name,
                "downloadTrafficBytes": d.download,
                "uploadTrafficBytes": d.upload,
                "storageChangeBytes": d.storage_change,
                "storageBytes": d.storage_now,
                "totalObjects": d.objects_now,
                "objectsChange": d.objects_change,
                "isNew": d.is_new,
                "counterReset": d.counter_reset,
            }
            for d in diff.deltas
        ],
    }


def month_to_csv(snap: Snapshot) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(
        ["bucket", "download_bytes", "upload_bytes", "storage_bytes", "objects"]
    )
    for b in sorted(snap.buckets.values(), key=lambda b: b.traffic, reverse=True):
        w.writerow([b.name, b.download, b.upload, b.storage, b.objects])
    return buf.getvalue()


def diff_to_csv(diff: UsageDiff) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(
        [
            "bucket",
            "download_bytes",
            "upload_bytes",
            "storage_change_bytes",
            "storage_bytes",
            "objects",
            "objects_change",
            "is_new",
            "counter_reset",
        ]
    )
    for d in diff.deltas:
        w.writerow(
            [
                d.name,
                d.download,
                d.upload,
                d.storage_change,
                d.storage_now,
                d.objects_now,
                d.objects_change,
                int(d.is_new),
                int(d.counter_reset),
            ]
        )
    return buf.getvalue()


# -------------------------------------------------------------------- html


def _table(headers: list[str], rows: list[list[str]], bars: list[float]) -> str:
    parts = ['<div class="wrap"><table><thead><tr>']
    parts += [f"<th>{h}</th>" for h in headers]
    parts.append("<th>سهم</th></tr></thead><tbody>")
    for row, share in zip(rows, bars):
        parts.append("<tr>")
        parts += [f'<td class="num">{c}</td>' for c in row]
        parts.append(
            '<td><div class="bar">'
            f'<i style="width:{max(0.0, min(100.0, share)):.2f}%;'
            'background:var(--bypass)"></i></div></td></tr>'
        )
    parts.append("</tbody></table></div>")
    return "".join(parts)


def render_month_html(snap: Snapshot, top: int = 200, unit: str | None = None) -> str:
    esc = html.escape
    active = sorted(
        (b for b in snap.buckets.values() if b.traffic or b.storage),
        key=lambda b: (b.traffic, b.storage),
        reverse=True,
    )
    shown = active if top <= 0 else active[:top]
    peak = max((b.traffic for b in shown), default=0)
    total = snap.totals
    title = f"مصرف باکت‌ها — {_month_label(snap)}"

    chips = [
        f"باکت <b>{len(snap.buckets):,}</b>",
        f"فعال <b>{len(active):,}</b>",
        f"آبجکت <b>{total.objects:,}</b>",
        f"حجم کل <b>{human_bytes(total.storage, unit)}</b>",
        f"دانلود ماه <b>{human_bytes(total.download, unit)}</b>",
        f"آپلود ماه <b>{human_bytes(total.upload, unit)}</b>",
    ]
    rows = [
        [
            str(i),
            esc(b.name),
            human_bytes(b.download, unit),
            human_bytes(b.upload, unit),
            human_bytes(b.storage, unit),
            f"{b.objects:,}",
        ]
        for i, b in enumerate(shown, 1)
    ]
    bars = [(b.traffic / peak * 100 if peak else 0) for b in shown]

    body = [
        f"<header><h1>{esc(title)}</h1>",
        f'<div class="sub">تا {esc(_stamp(snap))}</div></header>',
        '<div class="card"><div class="chips">',
        *[f'<span class="chip">{c}</span>' for c in chips],
        "</div></div>",
        '<div class="card">',
        _table(
            ["#", "باکت", "دانلود ماه", "آپلود ماه", "حجم", "آبجکت"], rows, bars
        ),
    ]
    if len(active) > len(shown):
        body.append(
            f'<footer>{len(active) - len(shown):,} باکت فعال دیگر در این جدول'
            " نیامده‌اند؛ خروجی CSV و JSON کامل است.</footer>"
        )
    body.append("</div>")
    return _page(title, body)


def render_diff_html(diff: UsageDiff, top: int = 200, unit: str | None = None) -> str:
    esc = html.escape
    moved = [d for d in diff.deltas if d.traffic or d.storage_change]
    shown = moved if top <= 0 else moved[:top]
    peak = max((d.traffic for d in shown), default=0)
    title = "مصرف باکت‌ها بین دو snapshot"

    chips = [
        f"از <b>{esc(_stamp(diff.previous))}</b>",
        f"تا <b>{esc(_stamp(diff.current))}</b>",
        f"فاصله <b>{diff.hours:.1f} ساعت</b>",
        f"جمع دانلود <b>{human_bytes(diff.total_download, unit)}</b>",
        f"جمع آپلود <b>{human_bytes(diff.total_upload, unit)}</b>",
        f"باکت دارای مصرف <b>{len(moved):,}</b>",
    ]
    rows = []
    for i, d in enumerate(shown, 1):
        sign = "+" if d.storage_change > 0 else ""
        note = "جدید" if d.is_new else ("ریست ماه" if d.counter_reset else "")
        rows.append(
            [
                str(i),
                esc(d.name),
                human_bytes(d.download, unit),
                human_bytes(d.upload, unit),
                sign + human_bytes(d.storage_change, unit),
                human_bytes(d.storage_now, unit),
                note,
            ]
        )
    bars = [(d.traffic / peak * 100 if peak else 0) for d in shown]

    body = [
        f"<header><h1>{esc(title)}</h1></header>",
        '<div class="card"><div class="chips">',
        *[f'<span class="chip">{c}</span>' for c in chips],
        "</div></div>",
    ]
    if diff.crossed_month:
        body.append(
            '<div class="card warn">بین این دو snapshot ماه شمسی عوض شده؛'
            " شمارنده‌های پنل سر ماه صفر می‌شوند، پس عدد باکت‌های ریست‌شده"
            " ممکن است کمتر از واقعیت باشد.</div>"
        )
    body.append('<div class="card">')
    body.append(
        _table(
            ["#", "باکت", "دانلود", "آپلود", "تغییر حجم", "حجم فعلی", ""], rows, bars
        )
    )
    if len(moved) > len(shown):
        body.append(
            f'<footer>{len(moved) - len(shown):,} باکت دیگر با مصرف کمتر'
            " در CSV و JSON هستند.</footer>"
        )
    body.append("</div>")
    return _page(title, body)


def _page(title: str, body: list[str]) -> str:
    return (
        "<!doctype html>\n<html lang='fa' dir='rtl'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{html.escape(title)}</title><style>{_CSS}</style></head><body>"
        + "\n".join(body)
        + "</body></html>\n"
    )


# ---------------------------------------------------------------- timeline


def _column_label(interval, multiday: bool) -> str:
    end = interval.end
    if multiday:
        jy, jm, jd = dates.to_jalali(end.date())
        return f"{jm:02d}/{jd:02d} {end:%H:%M}"
    return f"{end:%H:%M}"


def _spans_days(line) -> bool:
    days = {i.end.date() for i in line.intervals}
    return len(days) > 1


def render_timeline_text(line, top: int = 30, unit: str | None = None) -> str:
    out = io.StringIO()
    title = f"خط زمانی مصرف باکت‌ها — {line.alias}" if line.alias else "خط زمانی مصرف باکت‌ها"
    out.write("=" * 78 + "\n" + title + "\n" + "=" * 78 + "\n")

    if not line.intervals:
        out.write(
            "  برای خط زمانی حداقل دو snapshot لازم است."
            " یک بار دیگر گزارش بگیر تا اولین بازه ساخته شود.\n"
        )
        return out.getvalue()

    multiday = _spans_days(line)
    first, last = line.intervals[0].start, line.intervals[-1].end
    out.write(
        f"  از {dates.jalali_str(first.date())} {first:%H:%M}"
        f" تا {dates.jalali_str(last.date())} {last:%H:%M}"
        f"  |  {len(line.intervals)} بازه  |  جمع {human_bytes(line.grand_total, unit)}\n\n"
    )

    labels = [_column_label(i, multiday) for i in line.intervals]
    width = max(12, max(len(x) for x in labels) + 2)
    header = "  " + _pad("باکت", 34) + "".join(_pad(x, width) for x in labels)
    out.write(header + _pad("جمع", width) + "\n")
    out.write("  " + "-" * (len(header) + width) + "\n")

    active = line.active_buckets
    shown = active if top <= 0 else active[:top]
    for name in shown:
        cells = line.traffic(name)
        out.write(
            "  "
            + _pad(name[:32], 34)
            + "".join(
                _pad("-" if not v else human_bytes(v, unit), width) for v in cells
            )
            + human_bytes(line.total(name), unit)
            + "\n"
        )

    out.write("  " + "-" * (len(header) + width) + "\n")
    out.write(
        "  "
        + _pad("جمع ستون", 34)
        + "".join(_pad(human_bytes(v, unit), width) for v in line.column_totals())
        + human_bytes(line.grand_total, unit)
        + "\n"
    )

    if len(active) > len(shown):
        out.write(f"  و {len(active) - len(shown):,} باکت دیگر — در CSV و JSON\n")
    if line.reset_columns:
        out.write(
            "  ! در بعضی بازه‌ها شمارنده‌ی ماه صفر شده؛ عدد آن ستون‌ها"
            " ممکن است کمتر از واقعیت باشد.\n"
        )
    return out.getvalue()


def timeline_to_dict(line) -> dict:
    return {
        "kind": "timeline",
        "account": line.alias,
        "intervals": [
            {
                "from": i.start.isoformat(timespec="seconds"),
                "to": i.end.isoformat(timespec="seconds"),
                "hours": round(i.hours, 2),
                "monthCounterReset": index in line.reset_columns,
            }
            for index, i in enumerate(line.intervals)
        ],
        "buckets": [
            {
                "name": name,
                "downloadTrafficBytes": line.download.get(name, []),
                "uploadTrafficBytes": line.upload.get(name, []),
                "totalTrafficBytes": line.total(name),
                "storageBytes": line.storage.get(name, 0),
                "totalObjects": line.objects.get(name, 0),
            }
            for name in line.buckets
        ],
        "columnTotals": line.column_totals(),
        "grandTotal": line.grand_total,
    }


def timeline_to_csv(line) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    labels = [i.end.isoformat(timespec="minutes") for i in line.intervals]
    w.writerow(["bucket", *labels, "total_bytes", "storage_bytes", "objects"])
    for name in line.buckets:
        w.writerow(
            [
                name,
                *line.traffic(name),
                line.total(name),
                line.storage.get(name, 0),
                line.objects.get(name, 0),
            ]
        )
    return buf.getvalue()


def render_timeline_html(line, top: int = 200, unit: str | None = None) -> str:
    esc = html.escape
    title = f"خط زمانی مصرف باکت‌ها — {line.alias}" if line.alias else "خط زمانی مصرف باکت‌ها"

    if not line.intervals:
        return _page(
            title,
            [
                f"<header><h1>{esc(title)}</h1></header>",
                '<div class="card">برای خط زمانی حداقل دو snapshot لازم است.'
                " یک بار دیگر گزارش بگیر تا اولین بازه ساخته شود.</div>",
            ],
        )

    multiday = _spans_days(line)
    active = line.active_buckets
    shown = active if top <= 0 else active[:top]
    peak = max((max(line.traffic(b), default=0) for b in shown), default=0)
    first, last = line.intervals[0].start, line.intervals[-1].end

    chips = [
        f"بازه‌ها <b>{len(line.intervals)}</b>",
        f"باکت دارای مصرف <b>{len(active):,}</b>",
        f"جمع ترافیک <b>{human_bytes(line.grand_total, unit)}</b>",
        f"از <b>{esc(dates.jalali_str(first.date()))} {first:%H:%M}</b>",
        f"تا <b>{esc(dates.jalali_str(last.date()))} {last:%H:%M}</b>",
    ]

    head = ["<th>باکت</th>"]
    head += [
        f"<th>{esc(_column_label(i, multiday))}</th>" for i in line.intervals
    ]
    head.append("<th>جمع</th>")

    rows = []
    for name in shown:
        cells = [f"<td>{esc(name)}</td>"]
        for value in line.traffic(name):
            share = (value / peak * 100) if peak else 0
            label = "—" if not value else human_bytes(value, unit)
            cells.append(
                f'<td class="num">{label}'
                f'<div class="bar" style="margin-top:3px">'
                f'<i style="width:{share:.2f}%;background:var(--bypass)"></i>'
                "</div></td>"
            )
        cells.append(f'<td class="num">{human_bytes(line.total(name), unit)}</td>')
        rows.append("<tr>" + "".join(cells) + "</tr>")

    foot = ["<td>جمع ستون</td>"]
    foot += [f'<td class="num">{human_bytes(v, unit)}</td>' for v in line.column_totals()]
    foot.append(f'<td class="num">{human_bytes(line.grand_total, unit)}</td>')

    body = [
        f"<header><h1>{esc(title)}</h1></header>",
        '<div class="card"><div class="chips">',
        *[f'<span class="chip">{c}</span>' for c in chips],
        "</div></div>",
        '<div class="card"><div class="wrap"><table><thead><tr>',
        *head,
        "</tr></thead><tbody>",
        *rows,
        "</tbody><tfoot><tr>",
        *foot,
        "</tr></tfoot></table></div>",
    ]
    if len(active) > len(shown):
        body.append(
            f'<footer>{len(active) - len(shown):,} باکت دیگر در CSV و JSON هستند.</footer>'
        )
    if line.reset_columns:
        body.append(
            '<footer class="warn">در بعضی بازه‌ها شمارنده‌ی ماه شمسی صفر شده؛'
            " عدد آن ستون‌ها ممکن است کمتر از واقعیت باشد.</footer>"
        )
    body.append("</div>")
    return _page(title, body)

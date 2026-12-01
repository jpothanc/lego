"""Branded HTML email shells (Lego mark + professional layout)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

_MARK_PATH = Path(__file__).resolve().parent.parent / "assets" / "lego-mark.png"
_MARK_BYTES: bytes | None = None
LOGO_CID = "lego-mark"


def lego_mark_png() -> bytes:
    global _MARK_BYTES
    if _MARK_BYTES is None:
        _MARK_BYTES = _MARK_PATH.read_bytes()
    return _MARK_BYTES


def esc(v: Any) -> str:
    if v is None or v == "":
        return "—"
    s = str(v)
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def logo_src(*, for_preview: bool = False, base_url: str = "") -> str:
    """Image src for the Lego mark. Preview uses data-URI; send uses CID."""
    if for_preview:
        import base64
        b64 = base64.b64encode(lego_mark_png()).decode("ascii")
        return f"data:image/png;base64,{b64}"
    return f"cid:{LOGO_CID}"


def _shell(*, title: str, intro: str, body_inner: str, base_url: str, logo: str, cta_href: str = "",
           cta_label: str = "Open in Lego", subtitle: str = "Risk Control Tower") -> str:
    cta = ""
    if cta_href:
        cta = (
            f'<table role="presentation" cellpadding="0" cellspacing="0" style="margin:24px 0 0;">'
            f'<tr><td style="border-radius:6px;background:#e60000;">'
            f'<a href="{esc(cta_href)}" style="display:inline-block;padding:11px 18px;'
            f'font-size:13px;font-weight:600;color:#ffffff;text-decoration:none;">{esc(cta_label)}</a>'
            f"</td></tr></table>"
        )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>{esc(title)}</title>
</head>
<body style="margin:0;padding:0;background:#eef1f4;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;color:#1a1f26;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#eef1f4;padding:24px 12px;">
<tr><td align="center">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:720px;background:#ffffff;border-radius:10px;overflow:hidden;border:1px solid #e2e6ea;">
  <tr>
    <td style="background:#e60000;padding:18px 22px;">
      <table role="presentation" cellpadding="0" cellspacing="0">
        <tr>
          <td style="vertical-align:middle;padding-right:12px;">
            <img src="{logo}" width="36" height="36" alt="Lego" style="display:block;border:0;border-radius:8px;"/>
          </td>
          <td style="vertical-align:middle;">
            <div style="font-size:17px;font-weight:700;color:#ffffff;letter-spacing:-0.01em;line-height:1.2;">Lego</div>
            <div style="font-size:12px;color:rgba(255,255,255,0.85);line-height:1.3;">{esc(subtitle)}</div>
          </td>
        </tr>
      </table>
    </td>
  </tr>
  <tr>
    <td style="padding:24px 22px 8px;">
      <h1 style="margin:0 0 8px;font-size:20px;font-weight:700;letter-spacing:-0.02em;color:#111827;">{esc(title)}</h1>
      <p style="margin:0 0 16px;font-size:14px;line-height:1.5;color:#4b5563;">{esc(intro)}</p>
      {body_inner}
      {cta}
    </td>
  </tr>
  <tr>
    <td style="padding:18px 22px 22px;border-top:1px solid #eef1f4;">
      <p style="margin:0;font-size:11px;line-height:1.5;color:#9ca3af;">
        Sent by Lego. Please do not reply to this message.
        {f' <a href="{esc(base_url)}" style="color:#c40000;text-decoration:none;">Open Lego</a>' if base_url else ''}
      </p>
    </td>
  </tr>
</table>
</td></tr>
</table>
</body>
</html>"""


def _mini_table(columns: list[str], rows: list[list[str]]) -> str:
    head = "".join(
        f'<th style="padding:10px 12px;text-align:left;font-size:12px;font-weight:600;'
        f'color:#5c6570;background:#f4f6f8;border-bottom:1px solid #e2e6ea;">{esc(c)}</th>'
        for c in columns
    )
    body = []
    for i, row in enumerate(rows):
        bg = "#ffffff" if i % 2 == 0 else "#fafbfc"
        cells = "".join(
            f'<td style="padding:9px 12px;font-size:13px;color:#1a1f26;'
            f'border-bottom:1px solid #eef1f4;">{cell}</td>'
            for cell in row
        )
        body.append(f'<tr style="background:{bg};">{cells}</tr>')
    if not body:
        body.append(
            f'<tr><td colspan="{max(1, len(columns))}" style="padding:16px 12px;color:#6b7280;'
            f'font-size:13px;text-align:center;">Nothing to show.</td></tr>'
        )
    return (
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        f'style="border:1px solid #e5e7eb;border-radius:8px;overflow:hidden;border-collapse:separate;">'
        f'<thead><tr>{head}</tr></thead><tbody>{"".join(body)}</tbody></table>'
    )


def tower_digest_html(
    *,
    title: str,
    intro: str,
    as_of: str,
    kpis: list[dict],
    by_severity: list[dict],
    top_apps: list[dict],
    upcoming: list[dict],
    base_url: str = "",
    for_preview: bool = False,
) -> str:
    """Control Tower digest — KPIs + severity + apps + upcoming deadlines."""
    logo = logo_src(for_preview=for_preview, base_url=base_url)
    open_url = f"{base_url.rstrip('/')}/" if base_url else ""

    kpi_cells = []
    for i, k in enumerate(kpis):
        pad = "0" if i == len(kpis) - 1 else "0 10px 0 0"
        kpi_cells.append(
            f'<td style="padding:{pad};width:{100 // max(1, len(kpis))}%;">'
            f'<div style="padding:12px 12px;background:#f8fafc;border:1px solid #e5e7eb;border-radius:8px;">'
            f'<div style="font-size:11px;font-weight:600;color:#6b7280;text-transform:uppercase;'
            f'letter-spacing:0.04em;">{esc(k.get("label"))}</div>'
            f'<div style="font-size:22px;font-weight:700;color:#111827;line-height:1.2;">{esc(k.get("value"))}</div>'
            f"</div></td>"
        )
    kpi_row = (
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin:0 0 20px;">'
        f'<tr>{"".join(kpi_cells)}</tr></table>'
        if kpi_cells else ""
    )

    sev_rows = [
        [esc(s.get("label")), str(int(s.get("count") or 0))]
        for s in by_severity
    ]
    app_rows = []
    for a in top_apps[:8]:
        name = esc(a.get("name"))
        swci = esc(a.get("swci"))
        label = f"{swci} · {name}" if a.get("swci") else name
        if base_url and a.get("id"):
            href = f"{base_url.rstrip('/')}/applications/{a['id']}"
            label = f'<a href="{esc(href)}" style="color:#c40000;text-decoration:none;font-weight:600;">{label}</a>'
        app_rows.append([label, str(int(a.get("open") or 0)), str(int(a.get("overdue") or 0))])

    up_rows = []
    for u in upcoming[:8]:
        rk = esc(u.get("risk_key"))
        if base_url and u.get("id"):
            href = f"{base_url.rstrip('/')}/risks/{u['id']}"
            rk = f'<a href="{esc(href)}" style="color:#c40000;text-decoration:none;font-weight:600;">{rk}</a>'
        days = u.get("days_to_due")
        due_lbl = f"in {days}d" if isinstance(days, int) and days >= 0 else (f"{-days}d overdue" if isinstance(days, int) else esc(u.get("due_date")))
        up_rows.append([rk, esc(u.get("title")), esc(u.get("severity_code")), due_lbl])

    sections = [
        kpi_row,
        f'<p style="margin:0 0 8px;font-size:12px;color:#8a939e;">As of {esc(as_of)}</p>',
        '<div style="margin:0 0 6px;font-size:13px;font-weight:700;color:#111827;">Open by severity</div>',
        _mini_table(["Severity", "Open"], sev_rows),
        '<div style="margin:18px 0 6px;font-size:13px;font-weight:700;color:#111827;">Top applications</div>',
        _mini_table(["Application", "Open", "Overdue"], app_rows),
        '<div style="margin:18px 0 6px;font-size:13px;font-weight:700;color:#111827;">Upcoming deadlines</div>',
        _mini_table(["Risk", "Title", "Severity", "Due"], up_rows),
    ]
    return _shell(
        title=title, intro=intro, body_inner="".join(sections),
        base_url=base_url, logo=logo, cta_href=open_url, cta_label="Open Control Tower",
    )


def report_html(
    *,
    title: str,
    intro: str,
    total: int,
    columns: list[dict],
    rows: list[dict],
    base_url: str = "",
    sample: bool = False,
    for_preview: bool = False,
    path: str = "risks",
) -> str:
    """Professional multipart-friendly HTML for list reports."""
    logo = logo_src(for_preview=for_preview, base_url=base_url)
    open_url = f"{base_url.rstrip('/')}/{path}" if base_url else ""
    shown = rows[:50]
    more = max(0, total - len(shown))

    head_cells = "".join(
        f'<th style="padding:10px 12px;text-align:left;font-size:12px;font-weight:600;'
        f'color:#5c6570;background:#f4f6f8;border-bottom:1px solid #e2e6ea;'
        f'white-space:nowrap;">{esc(c.get("label") or c["key"])}</th>'
        for c in columns
    )
    body_rows = []
    for i, r in enumerate(shown):
        bg = "#ffffff" if i % 2 == 0 else "#fafbfc"
        cells = []
        for c in columns:
            key = c["key"]
            val = esc(r.get(key))
            if key == "risk_key" and r.get("_id") and base_url:
                href = f"{base_url.rstrip('/')}/risks/{r['_id']}"
                val = f'<a href="{esc(href)}" style="color:#c40000;text-decoration:none;font-weight:600;">{val}</a>'
            elif key == "swci" and r.get("_path") and base_url:
                val = f'<a href="{esc(base_url.rstrip("/") + r["_path"])}" style="color:#c40000;text-decoration:none;font-weight:600;">{val}</a>'
            cells.append(
                f'<td style="padding:9px 12px;font-size:13px;color:#1a1f26;'
                f'border-bottom:1px solid #eef1f4;white-space:nowrap;">{val}</td>'
            )
        body_rows.append(f'<tr style="background:{bg};">{"".join(cells)}</tr>')
    if not body_rows:
        body_rows.append(
            f'<tr><td colspan="{max(1, len(columns))}" style="padding:18px 12px;color:#6b7280;'
            f'font-size:13px;text-align:center;">Nothing to report.</td></tr>'
        )

    sample_note = (
        '<p style="margin:0 0 16px;font-size:12px;color:#8a939e;">Preview sample — '
        "the sent message includes up to 50 rows.</p>"
        if sample else ""
    )
    more_note = (
        f'<p style="margin:12px 0 0;font-size:12px;color:#6b7280;">…and {more} more not shown in this message.</p>'
        if more else ""
    )
    count_block = (
        f'<table role="presentation" cellpadding="0" cellspacing="0" style="margin:0 0 18px;">'
        f'<tr><td style="padding:12px 16px;background:#f8fafc;border:1px solid #e5e7eb;border-radius:8px;">'
        f'<div style="font-size:11px;font-weight:600;color:#6b7280;text-transform:uppercase;letter-spacing:0.04em;">In scope</div>'
        f'<div style="font-size:22px;font-weight:700;color:#111827;line-height:1.2;">{total}</div>'
        f"</td></tr></table>"
    )
    table = (
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        f'style="border:1px solid #e5e7eb;border-radius:8px;overflow:hidden;border-collapse:separate;">'
        f'<thead><tr>{head_cells}</tr></thead><tbody>{"".join(body_rows)}</tbody></table>'
    )
    inner = f"{sample_note}{count_block}{table}{more_note}"
    return _shell(
        title=title, intro=intro, body_inner=inner,
        base_url=base_url, logo=logo, cta_href=open_url,
    )

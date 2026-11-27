/** Branded HTML share card for a risk (paste into Outlook / Teams / mail). */
import type { Risk } from '$lib/types';

function esc(v: unknown): string {
  if (v === null || v === undefined || v === '') return '—';
  return String(v)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

/** Inline Lego brick mark (same geometry as the app shell). */
const LOGO_SVG =
  '<svg xmlns="http://www.w3.org/2000/svg" width="36" height="36" viewBox="0 0 32 32">' +
  '<rect width="32" height="32" rx="7" fill="#ffffff"/>' +
  '<rect x="7" y="13" width="18" height="11" rx="2" fill="#e60000"/>' +
  '<circle cx="12" cy="11" r="2.6" fill="#e60000"/>' +
  '<circle cx="20" cy="11" r="2.6" fill="#e60000"/>' +
  '</svg>';

function logoDataUri(): string {
  try {
    return `data:image/svg+xml;base64,${btoa(LOGO_SVG)}`;
  } catch {
    return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(LOGO_SVG)}`;
  }
}

export interface RiskShareLabels {
  severity: string;
  status: string;
  category: string;
  owner: string;
  due: string;
  link: string;
}

export function riskSharePlain(risk: Risk, labels: RiskShareLabels): string {
  return [
    `${risk.risk_key} · ${risk.title}`,
    `Severity: ${labels.severity}`,
    `Status: ${labels.status}`,
    `Category: ${labels.category}`,
    `Due: ${labels.due}`,
    `Remediation owner: ${labels.owner}`,
    '',
    labels.link,
  ].join('\n');
}

export function riskShareHtml(risk: Risk, labels: RiskShareLabels): string {
  const logo =
    `<img src="${logoDataUri()}" width="36" height="36" alt="Lego" style="display:block;border:0;border-radius:8px;"/>`;
  const rows: [string, string][] = [
    ['Key', risk.risk_key],
    ['Severity', labels.severity],
    ['Status', labels.status],
    ['Category', labels.category],
    ['Due', labels.due],
    ['Remediation owner', labels.owner],
  ];
  const tableRows = rows.map(([k, v], i) => {
    const bg = i % 2 === 0 ? '#f8fafc' : '#ffffff';
    return (
      `<tr>` +
      `<td style="padding:9px 12px;font-size:12px;color:#6b7280;width:140px;border-bottom:1px solid #eef1f4;background:${bg};">${esc(k)}</td>` +
      `<td style="padding:9px 12px;font-size:13px;color:#111827;font-weight:500;border-bottom:1px solid #eef1f4;background:${bg};">${esc(v)}</td>` +
      `</tr>`
    );
  }).join('');

  return `<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"/><title>${esc(risk.risk_key)}</title></head>
<body style="margin:0;padding:0;background:#eef1f4;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;color:#1a1f26;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#eef1f4;padding:16px 8px;">
<tr><td align="center">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:560px;background:#ffffff;border-radius:10px;overflow:hidden;border:1px solid #e2e6ea;">
  <tr>
    <td style="background:#e60000;padding:16px 20px;">
      <table role="presentation" cellpadding="0" cellspacing="0"><tr>
        <td style="vertical-align:middle;padding-right:12px;">${logo}</td>
        <td style="vertical-align:middle;">
          <div style="font-size:16px;font-weight:700;color:#ffffff;letter-spacing:-0.01em;line-height:1.2;">Lego</div>
          <div style="font-size:12px;color:rgba(255,255,255,0.88);line-height:1.3;">Risk Control Tower</div>
        </td>
      </tr></table>
    </td>
  </tr>
  <tr>
    <td style="padding:20px 20px 8px;">
      <div style="font-size:12px;font-weight:600;color:#e60000;letter-spacing:0.04em;text-transform:uppercase;margin-bottom:6px;">${esc(risk.risk_key)}</div>
      <h1 style="margin:0 0 14px;font-size:18px;font-weight:700;letter-spacing:-0.02em;color:#111827;line-height:1.3;">${esc(risk.title)}</h1>
      <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border:1px solid #e2e6ea;border-radius:8px;overflow:hidden;">
        ${tableRows}
      </table>
      <table role="presentation" cellpadding="0" cellspacing="0" style="margin:20px 0 4px;">
        <tr><td style="border-radius:6px;background:#e60000;">
          <a href="${esc(labels.link)}" style="display:inline-block;padding:11px 18px;font-size:13px;font-weight:600;color:#ffffff;text-decoration:none;">Open in Lego</a>
        </td></tr>
      </table>
      <p style="margin:12px 0 0;font-size:11px;color:#9ca3af;word-break:break-all;">${esc(labels.link)}</p>
    </td>
  </tr>
  <tr>
    <td style="padding:14px 20px 18px;border-top:1px solid #eef1f4;">
      <p style="margin:0;font-size:11px;line-height:1.5;color:#9ca3af;">Shared from Lego Risk Control Tower.</p>
    </td>
  </tr>
</table>
</td></tr></table>
</body></html>`;
}

export function riskShareSubject(risk: Risk, severityLabel: string): string {
  return `[${severityLabel}] ${risk.risk_key} · ${risk.title}`;
}

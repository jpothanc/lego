// Shared grid types + clipboard / CSV helpers.

export interface GridColumn<T = any> {
  key: string;
  label: string;
  width?: number;              // px; user can resize
  align?: 'left' | 'right' | 'center';
  sortable?: boolean;          // default true
  filterable?: boolean;        // default true (client mode)
  sortKey?: string;            // server sort key (defaults to key)
  /** Raw value for sorting/filtering. Defaults to row[key]. */
  value?: (row: T) => unknown;
  /** Plain text for display fallback, copy and CSV. Defaults to String(value). */
  text?: (row: T) => string;
  editable?: (row: T) => boolean;
}

export function colValue<T>(c: GridColumn<T>, r: T): unknown {
  return c.value ? c.value(r) : (r as any)[c.key];
}

export function colText<T>(c: GridColumn<T>, r: T): string {
  if (c.text) return c.text(r) ?? '';
  const v = colValue(c, r);
  if (v === null || v === undefined) return '';
  if (Array.isArray(v)) return v.join(', ');
  if (typeof v === 'boolean') return v ? 'Yes' : 'No';
  return String(v);
}

// One collator for all comparisons: localeCompare with options builds a new one every time, about 20 times slower.
const NATURAL = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' });
export const natural = (a: string, b: string) => NATURAL.compare(a, b);

export function compare(a: unknown, b: unknown): number {
  const ea = a === null || a === undefined || a === '';
  const eb = b === null || b === undefined || b === '';
  if (ea || eb) return ea && eb ? 0 : ea ? 1 : -1; // empties last
  if (typeof a === 'number' && typeof b === 'number') return a - b;
  if (typeof a === 'boolean' && typeof b === 'boolean') return Number(a) - Number(b);
  return natural(String(a), String(b));
}

/** Column filter: plain text = contains; >, <, >=, <=, = for numbers/dates; !x = not contains. */
export function matches(text: string, raw: unknown, f: string): boolean {
  const q = f.trim();
  if (!q) return true;
  const m = q.match(/^(>=|<=|>|<|=)\s*(.+)$/);
  if (m) {
    const [, op, rhs] = m;
    const n = Number(rhs), v = typeof raw === 'number' ? raw : Number(raw);
    const cmp = !isNaN(n) && !isNaN(v) ? v - n : natural(String(raw ?? ''), rhs);
    return op === '>' ? cmp > 0 : op === '<' ? cmp < 0 : op === '>=' ? cmp >= 0 : op === '<=' ? cmp <= 0 : cmp === 0;
  }
  if (q.startsWith('!')) return !text.toLowerCase().includes(q.slice(1).toLowerCase());
  return text.toLowerCase().includes(q.toLowerCase());
}

export function toTSV(rows: string[][]): string {
  return rows.map((r) => r.map((c) => (/[\t\n"]/.test(c) ? '"' + c.replace(/"/g, '""') + '"' : c)).join('\t')).join('\n');
}

export function toCSV(rows: string[][]): string {
  return '﻿' + rows.map((r) => r.map((c) => (/[",\n\r]/.test(c) ? '"' + c.replace(/"/g, '""') + '"' : c)).join(',')).join('\r\n');
}

export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand('copy');
    ta.remove();
    return ok;
  }
}

/** Copy HTML + plain-text fallback (Outlook / Teams paste richly when supported). */
export async function copyHtml(html: string, plain: string): Promise<boolean> {
  try {
    if (typeof ClipboardItem !== 'undefined' && navigator.clipboard?.write) {
      await navigator.clipboard.write([
        new ClipboardItem({
          'text/html': new Blob([html], { type: 'text/html' }),
          'text/plain': new Blob([plain], { type: 'text/plain' }),
        }),
      ]);
      return true;
    }
  } catch { /* fall through */ }
  return copyText(plain);
}

export function download(name: string, content: string, type = 'text/csv;charset=utf-8') {
  const url = URL.createObjectURL(new Blob([content], { type }));
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

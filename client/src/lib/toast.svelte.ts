export interface Toast { id: number; kind: 'ok' | 'error' | 'info' | 'live'; text: string; href?: string; linkText?: string }

export const toasts = $state<Toast[]>([]);
let seq = 0;

export function toast(text: string, kind: Toast['kind'] = 'ok', ms = 3800, link?: { href: string; text: string }) {
  const id = ++seq;
  // Live pop-ups: at most three at a time, the oldest gives way.
  if (kind === 'live') { const live = toasts.filter((t) => t.kind === 'live'); if (live.length >= 3) toasts.splice(toasts.indexOf(live[0]), 1); }
  toasts.push({ id, kind, text, href: link?.href, linkText: link?.text });
  setTimeout(() => {
    const i = toasts.findIndex((t) => t.id === id);
    if (i >= 0) toasts.splice(i, 1);
  }, link ? Math.max(ms, 6000) : ms);
}

export interface Toast { id: number; kind: 'ok' | 'error' | 'info'; text: string; href?: string; linkText?: string }

export const toasts = $state<Toast[]>([]);
let seq = 0;

export function toast(text: string, kind: Toast['kind'] = 'ok', ms = 3800, link?: { href: string; text: string }) {
  const id = ++seq;
  toasts.push({ id, kind, text, href: link?.href, linkText: link?.text });
  setTimeout(() => {
    const i = toasts.findIndex((t) => t.id === id);
    if (i >= 0) toasts.splice(i, 1);
  }, link ? Math.max(ms, 6000) : ms);
}

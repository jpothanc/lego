// Usage for Administration > Usage: the screens someone opens, their active minutes and the features they use.
// A "beat" is one active minute: the tab was visible and they clicked, typed or scrolled in it.
// Sent in small batches (every 30 s, and when the tab is hidden), never while an Admin views Lego as someone else.
import { viewAs, viewAsHeaders } from './viewas';

const BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? '';
type Ev = { kind: 'view' | 'beat' | 'feature'; screen: string; name?: string; t: number };

const visit = (globalThis.crypto?.randomUUID?.() ?? `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`).slice(0, 40);
let queue: Ev[] = [];
let screen = '';
let on = false;
let lastInput = Date.now();
let timers: ReturnType<typeof setInterval>[] = [];

const touch = () => { lastInput = Date.now(); };
function push(e: Omit<Ev, 't'>) {
  if (!on || viewAs()) return;
  queue.push({ ...e, t: Date.now() });
  if (queue.length >= 40) flush();
}

function flush(leaving = false) {
  if (!queue.length) return;
  const now = Date.now(), batch = queue.splice(0, 200);
  const body = JSON.stringify({ visit, events: batch.map(({ t, ...e }) => ({ ...e, ago_ms: now - t })) });
  fetch(BASE + '/api/v1/usage', { method: 'POST', body, keepalive: leaving || body.length < 60000, credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', ...viewAsHeaders() } }).catch(() => { if (!leaving) queue.unshift(...batch.slice(0, 100)); });
}

function beat() {
  if (document.visibilityState === 'visible' && Date.now() - lastInput < 60_000) push({ kind: 'beat', screen });
}
const hidden = () => { if (document.visibilityState === 'hidden') flush(true); };

/** Called once signed in; harmless to call again. */
export function startUsage(): void {
  if (on || typeof window === 'undefined') return;
  on = true;
  for (const ev of ['pointerdown', 'keydown', 'wheel', 'touchstart']) window.addEventListener(ev, touch, { passive: true, capture: true });
  document.addEventListener('visibilitychange', hidden);
  window.addEventListener('pagehide', () => flush(true));
  timers = [setInterval(beat, 60_000), setInterval(() => flush(), 30_000)];
}
export function stopUsage(): void {
  if (!on) return;
  flush(true);
  on = false;
  timers.forEach(clearInterval); timers = [];
  for (const ev of ['pointerdown', 'keydown', 'wheel', 'touchstart']) window.removeEventListener(ev, touch, { capture: true });
  document.removeEventListener('visibilitychange', hidden);
}

/** A screen was opened: the route (e.g. /initiatives/[id]), with ?tab= when the screen has tabs. */
export function usageView(route: string | null | undefined, tab?: string | null): void {
  const s = (route || '/') + (tab ? `?tab=${tab}` : '');
  if (s === screen) return;
  screen = s;
  touch();
  push({ kind: 'view', screen: s });
}

/** A feature was used, e.g. track('Menu', 'Pull back…'). Numbers and codes are dropped so the same feature counts as one. */
export function track(kind: string, name: string): void {
  const clean = name.replace(/\S*\d\S*/g, '#').replace(/[“”"].*?[“”"]/g, '…').replace(/\s+/g, ' ').trim().slice(0, 140);
  if (clean) push({ kind: 'feature', screen, name: `${kind} · ${clean}` });
}

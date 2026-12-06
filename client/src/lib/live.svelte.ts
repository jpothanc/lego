// Live updates: GET /api/v1/events (Server-Sent Events, server: services/live.py).
//
// One stream for all of a person's Lego tabs: the tab holding a Web Lock reads it and passes events to the others over
// a BroadcastChannel (browsers allow ~6 connections per site; a stream per tab would use them up). When that tab
// closes, the next one takes the lock and the stream. fetch, not EventSource, so the stream carries the same headers
// as every API call (View as, acting level). It reconnects with back-off, restarts a stream that went silent, and on
// every (re)connect re-reads the inbox count, so nothing is missed while it was away. The bell's slow poll stays as
// a safety net.
import { pollGate, refreshInbox } from './inbox.svelte';
import { toast } from './toast.svelte';
import { viewAsHeaders } from './viewas';

const BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? '';
const SILENT_MS = 65_000;            // two heartbeats (25 s) and some: the stream is dead, start again
const MAX_BACKOFF_MS = 30_000;
const DESKTOP_KEY = 'lego.desktopAlerts';
const POPUPS_KEY = 'lego.popups';

export interface LiveEvent { type: string; kind?: string; title?: string; actor?: string | null; at?: string }
type Status = 'off' | 'connecting' | 'live' | 'retrying';

export const live = $state({ status: 'off' as Status, since: null as string | null, desktop: false, popups: true });
pollGate.live = () => live.status === 'live';

const listeners = new Set<(e: LiveEvent) => void>();
/** Screens that show work call this to reload when something arrives. Returns the unsubscribe. */
export function onLive(fn: (e: LiveEvent) => void): () => void {
  listeners.add(fn);
  return () => { listeners.delete(fn); };
}

let identity = '';
let stopper: AbortController | null = null;
let channel: BroadcastChannel | null = null;
let leader = false;

const sleep = (ms: number, signal: AbortSignal) => new Promise<void>((ok) => {
  const t = setTimeout(ok, ms);
  signal.addEventListener('abort', () => { clearTimeout(t); ok(); }, { once: true });
});

function setStatus(s: Status, since: string | null = live.since) {
  live.status = s; live.since = since;
  if (leader) channel?.postMessage({ id: identity, status: s, since });
}

/** Start (or keep) the live stream for this person; a different person or view restarts it. */
export function startLive(who: string): void {
  if (typeof window === 'undefined' || who === identity) return;
  stopLive();
  identity = who;
  stopper = new AbortController();
  const signal = stopper.signal;
  try {
    live.desktop = localStorage.getItem(DESKTOP_KEY) === '1' && 'Notification' in window && Notification.permission === 'granted';
    live.popups = localStorage.getItem(POPUPS_KEY) !== '0';
  } catch { /* storage blocked */ }
  if ('BroadcastChannel' in window) {
    channel = new BroadcastChannel('lego-live');
    channel.onmessage = (m: MessageEvent) => {
      const d = m.data;
      if (!d || d.id !== identity) return;
      if (d.ask && leader) channel?.postMessage({ id: identity, status: live.status, since: live.since });
      else if (d.status && !leader) { live.status = d.status; live.since = d.since; }
      else if (d.event && !leader) arrived(d.event, false);
    };
  }
  setStatus('connecting');
  if ('locks' in navigator && channel) {
    channel.postMessage({ id: identity, ask: true });          // someone may already hold the stream
    navigator.locks.request('lego-live:' + who, { signal }, async () => {
      leader = true;
      try { await connect(signal); } finally { leader = false; }
    }).catch(() => { /* aborted while waiting */ });
  } else {
    leader = true;
    connect(signal).finally(() => { leader = false; });
  }
}

export function stopLive(): void {
  stopper?.abort();
  stopper = null;
  channel?.close();
  channel = null;
  identity = '';
  leader = false;
  live.status = 'off';
}

async function connect(signal: AbortSignal): Promise<void> {
  let backoff = 1000;
  while (!signal.aborted) {
    setStatus(live.status === 'live' ? 'retrying' : 'connecting');
    const one = new AbortController();
    const stopOne = () => one.abort();
    signal.addEventListener('abort', stopOne, { once: true });
    let watchdog = setTimeout(stopOne, SILENT_MS);
    const alive = () => { clearTimeout(watchdog); watchdog = setTimeout(stopOne, SILENT_MS); };
    try {
      const res = await fetch(BASE + '/api/v1/events', {
        headers: { ...viewAsHeaders(), Accept: 'text/event-stream' }, credentials: 'same-origin', cache: 'no-store', signal: one.signal,
      });
      if (res.status === 401 || res.status === 403) {          // signed out, or not allowed: try again much later
        setStatus('off');
        clearTimeout(watchdog);
        await sleep(60_000, signal);
        continue;
      }
      if (!res.ok || !res.body) throw new Error('HTTP ' + res.status);
      const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
      let buf = '';
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        alive();
        buf += value;
        let cut: number;
        while ((cut = buf.indexOf('\n\n')) >= 0) {
          const block = buf.slice(0, cut);
          buf = buf.slice(cut + 2);
          const ev = parse(block);
          if (!ev) continue;
          if (ev.name === 'hello') {
            backoff = 1000;
            setStatus('live', new Date().toISOString());
            refreshInbox();                                      // whatever came while we were away
          } else {
            arrived({ type: ev.name, ...ev.data }, true);
          }
        }
      }
    } catch { /* dropped, timed out or stopped: below */ }
    finally {
      clearTimeout(watchdog);
      signal.removeEventListener('abort', stopOne);
    }
    if (signal.aborted) break;
    setStatus('retrying');
    await sleep(backoff + Math.random() * 500, signal);
    backoff = Math.min(backoff * 2, MAX_BACKOFF_MS);
  }
}

function parse(block: string): { name: string; data: Record<string, unknown> } | null {
  let name = 'message';
  const data: string[] = [];
  for (const line of block.split('\n')) {
    if (!line || line.startsWith(':')) continue;               // heartbeat comment
    const i = line.indexOf(':');
    const field = i < 0 ? line : line.slice(0, i);
    const value = i < 0 ? '' : line.slice(i + 1).replace(/^ /, '');
    if (field === 'event') name = value;
    else if (field === 'data') data.push(value);
  }
  if (!data.length) return name === 'message' ? null : { name, data: {} };
  try { return { name, data: JSON.parse(data.join('\n')) }; } catch { return null; }
}

let quiet: ReturnType<typeof setTimeout> | null = null;
let pending: LiveEvent[] = [];

function arrived(e: LiveEvent, fromStream: boolean): void {
  if (fromStream) channel?.postMessage({ id: identity, event: e });
  if (e.type === 'inbox') {
    refreshInbox();
    if (document.visibilityState === 'visible') { if (live.popups) popup(e); }
    else if (fromStream && live.desktop) desktop(e);
  } else if (e.type !== 'changed') return;            // "changed": someone changed work: the screen reloads, quietly
  // Screens reload once for a burst (a batch of items lands as several events at the same moment).
  pending.push(e);
  if (quiet) clearTimeout(quiet);
  quiet = setTimeout(() => { const batch = pending; pending = []; quiet = null; for (const f of listeners) { try { f(batch[batch.length - 1]); } catch { /* one screen must not stop others */ } } }, 500);
}

// Pop-ups: one small card for a burst ("3 new · …"), not one per notice.
let burst: LiveEvent[] = [];
let burstTimer: ReturnType<typeof setTimeout> | null = null;
function popup(e: LiveEvent): void {
  burst.push(e);
  if (burstTimer) return;
  burstTimer = setTimeout(() => {
    const xs = burst; burst = []; burstTimer = null;
    const first = xs[0].title || 'Something new for you';
    toast(xs.length === 1 ? first : `${xs.length} new · ${first}`, 'live', 5000, { href: '/inbox', text: 'Open' });
  }, 900);
}

/** Pop-up notifications on or off (the bell and the lists keep updating either way). Kept per browser. */
export function setPopups(on: boolean): void {
  live.popups = on;
  try { localStorage.setItem(POPUPS_KEY, on ? '1' : '0'); } catch { /* storage blocked */ }
}

function desktop(e: LiveEvent): void {
  try {
    const n = new Notification('Lego', { body: e.title || 'Something new for you', tag: 'lego-inbox', icon: '/favicon.svg' });
    n.onclick = () => { window.focus(); location.assign('/inbox'); n.close(); };
  } catch { /* not allowed here */ }
}

/** Ask the browser once; afterwards new items also pop up as desktop notifications while Lego is in the background. */
export async function setDesktopAlerts(on: boolean): Promise<boolean> {
  if (!('Notification' in window)) return false;
  if (on && Notification.permission !== 'granted') {
    if ((await Notification.requestPermission()) !== 'granted') { live.desktop = false; return false; }
  }
  live.desktop = on;
  try { localStorage.setItem(DESKTOP_KEY, on ? '1' : '0'); } catch { /* storage blocked */ }
  return on;
}
export const desktopPossible = () => typeof window !== 'undefined' && 'Notification' in window && Notification.permission !== 'denied';

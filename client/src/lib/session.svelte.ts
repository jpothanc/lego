// App-wide session state: who I am + metadata (lookups and field definitions).
// Loaded once by the layout; admin screens call reloadMeta() after changes so
// every screen picks up new fields / tags / statuses without a refresh.
import { api, forgetKept, qs } from './api';
import { chosenStream, dropViewAs, setStream, usePasswordViewAs, viewAs } from './viewas';
import type { Me, Meta } from './types';

export const session = $state({
  me: null as Me | null,
  meta: null as Meta | null,
  error: null as string | null,
  /** 'not_registered' | 'deactivated' when the server refused this login. */
  denied: null as null | { reason: string; message: string },
  /** Password sign-in is on and nobody is signed in (or their sign-in ended). */
  signin: false,
  loading: true
});

if (typeof window !== 'undefined') window.addEventListener('lego:signin', () => { session.signin = true; });

/** After signing in: who it is now, from scratch. */
export async function signedIn(): Promise<void> {
  forgetKept();
  session.signin = false;
  await loadSession();
}

export async function signOut(): Promise<void> {
  try { await api.post('/api/v1/auth/logout'); } catch { /* signed out anyway */ }
  forgetKept();
  session.me = null;
  session.signin = true;
}

export async function loadSession(): Promise<void> {
  session.loading = true;
  session.error = null;
  session.denied = null;
  try {
    const [me, meta] = await Promise.all([api.get<Me>('/api/v1/me'), api.get<Meta>('/api/v1/meta')]);
    // A stream that was closed, or that this person left: back to everything they have.
    if (chosenStream() && me.streams && !me.stream) { setStream(null); return; }
    usePasswordViewAs(!!me.signed_in_with_password);
    if (me.signed_in_with_password && viewAs() && !me.viewed_by) dropViewAs();     // no longer honoured: back to you
    session.me = me;
    session.meta = meta;
    if (!isRestricted()) { loadPeople(); loadMyTeams(); }
  } catch (e) {
    const d = (e as any)?.details;
    if ((e as any)?.status === 401 && d?.reason === 'signin') session.signin = true;
    else if ((e as any)?.status === 403 && d?.reason) session.denied = { reason: d.reason, message: (e as Error).message };
    else session.error = (e as Error).message;
  } finally {
    session.loading = false;
  }
}

export async function reloadMeta(): Promise<void> {
  session.meta = await api.get<Meta>('/api/v1/meta');
}

/** The restricted access level: My work is the whole app. The server enforces it (api/deps.py). */
export function isSwciLead(): boolean {
  return session.me?.role === 'swci_lead';
}

/** The Crew access level: risk team in their crews' streams, with the Crew view as home. */
export function isCrew(): boolean {
  return session.me?.role === 'crew';
}

/** An access level with a fixed, small shell (SWCI lead): no search, no quick add, no people lists. */
export function isRestricted(): boolean {
  return isSwciLead();
}

/** In a crew but in no stream (and not Crew access): the Crews screen (and their own SWCI work) is what they have. */
export function isCrewOnly(): boolean {
  const m = session.me;
  return !!m && m.role !== 'crew' && m.role !== 'swci_lead' && !!m.crews?.length && !m.streams?.length && !m.sees_all_streams;
}

/** Risk team access level (and Crew, which is risk team plus a crew view): same view as a risk lead; drives assigned initiatives. */
export function isRiskMember(): boolean {
  return session.me?.role === 'risk_member' || session.me?.role === 'crew';
}

/** The risk register's screens (config: features.risks). Hidden, not removed. */
export function risksOn(): boolean {
  return !!session.me?.features?.risks;
}

/** Administration > Settings > Support, as a link: a web page, or an email address. */
export function supportLink(): string | null {
  const s = session.me?.support?.trim();
  return !s ? null : /^https?:\/\//i.test(s) || s.startsWith('mailto:') ? s : `mailto:${s}?subject=${encodeURIComponent('Lego support')}`;
}

export function can(perm: string): boolean {
  return !!session.me?.permissions.includes(perm);
}

/** Users & access: Admins for everyone, a stream admin for the people of their streams (server: UserService._scope). */
export function managesUsers(): boolean {
  return can('admin.users') || !!session.me?.admin_of?.length;
}

// Lookup helpers — tolerate unknown codes (deactivated or deleted later).
export function sev(code: string | null | undefined) {
  return session.meta?.severities.find((s) => s.code === code);
}
export function stat(code: string | null | undefined) {
  return session.meta?.statuses.find((s) => s.code === code);
}
export function cat(code: string | null | undefined) {
  return session.meta?.categories.find((c) => c.code === code);
}
export function tagOf(code: string) {
  return session.meta?.tags.find((t) => t.code === code);
}
export function riskFields(categoryCode?: string | null) {
  return (session.meta?.fields ?? []).filter(
    (f) => f.entity === 'risk' && f.active && (!categoryCode || !f.categories || f.categories.includes(categoryCode))
  );
}
export function appFields() {
  return (session.meta?.fields ?? []).filter((f) => f.entity === 'application' && f.active);
}

// ── theme ──────────────────────────────────────────────────────────────
// Light is the house default; dark is an explicit, remembered choice.
export const theme = $state({ mode: 'light' as 'light' | 'dark', effective: 'light' as 'light' | 'dark' });

export function initTheme() {
  let saved: string | null = null;
  try { saved = localStorage.getItem('lego.theme'); } catch { /* storage blocked */ }
  theme.mode = saved === 'dark' ? 'dark' : 'light';
  applyTheme();
}

export function setTheme(mode: 'light' | 'dark') {
  theme.mode = mode;
  try { localStorage.setItem('lego.theme', mode); } catch { /* storage blocked */ }
  applyTheme();
}

function applyTheme() {
  theme.effective = theme.mode;
  if (theme.mode === 'dark') document.documentElement.dataset.theme = 'dark';
  else delete document.documentElement.dataset.theme;
}

// ── admin-managed value lists ──────────────────────────────────────────
export function valueList(key: string) {
  return session.meta?.lists?.[key];
}
/** Picker options for a list; keeps `current` visible even if it was deactivated. */
export function listOptions(key: string, current?: string | null) {
  const l = valueList(key);
  const opts = (l?.items ?? []).filter((i) => i.active || i.value === current)
    .map((i) => ({ value: i.value, label: i.label, color: i.color }));
  if (current && !opts.some((o) => o.value === current)) opts.push({ value: current, label: current, color: null });
  return opts;
}
export function listLabel(key: string, value: string | null | undefined) {
  if (!value) return '';
  return valueList(key)?.items.find((i) => i.value === value)?.label ?? value;
}

// ── people (active users + directory hits) for owner pickers ───────────
export const people = $state({ items: [] as { user_id: string; display_name: string; email?: string | null }[] });
export async function loadPeople() {
  try { people.items = (await api.get<{ items: { user_id: string; display_name: string }[] }>('/api/v1/users')).items; }
  catch { people.items = []; }
}
function rememberPeople(rows: { user_id: string; display_name: string; email?: string | null }[]) {
  if (!rows.length) return;
  const map = new Map(people.items.map((u) => [u.user_id.toLowerCase(), u]));
  for (const r of rows) {
    const key = r.user_id.toLowerCase();
    const prev = map.get(key);
    map.set(key, { user_id: r.user_id, display_name: r.display_name || r.user_id, email: r.email ?? prev?.email });
  }
  people.items = [...map.values()].sort((a, b) => a.display_name.localeCompare(b.display_name));
}
/** Owner picker options; keeps an unregistered current owner visible. */
export function userOptions(current?: string | null) {
  const opts = people.items.map((u) => ({
    value: u.user_id,
    label: u.display_name,
    hint: u.display_name !== u.user_id ? u.user_id : undefined,
  }));
  if (current && !opts.some((o) => o.value === current)) {
    opts.push({ value: current, label: current, hint: 'not in directory cache' });
  }
  return opts;
}
/** Live directory search (AD when configured, else Lego users). */
export async function searchPeople(q: string) {
  const r = await api.get<{
    items: { user_id: string; display_name: string; email?: string | null; department?: string | null; source?: string }[];
  }>('/api/v1/directory/people' + qs({ q, limit: 25 }));
  rememberPeople(r.items);
  return r.items.map((u) => ({
    value: u.user_id,
    label: u.display_name,
    hint: [u.user_id !== u.display_name ? u.user_id : '', u.department, u.source === 'ldap' ? 'AD' : '']
      .filter(Boolean).join(' · ') || undefined,
  }));
}
export function personName(id: string | null | undefined) {
  if (!id) return '';
  return people.items.find((u) => u.user_id.toLowerCase() === id.toLowerCase())?.display_name ?? id;
}

// ── teams ──────────────────────────────────────────────────────────────
/** Ids of the teams the signed-in user belongs to. */
export const myTeams = $state({ ids: [] as number[] });
export async function loadMyTeams() {
  try { myTeams.ids = (await api.get<{ mine: number[] }>('/api/v1/teams')).mine; } catch { myTeams.ids = []; }
}
export function teamOf(id: number | null | undefined) {
  return session.meta?.teams?.find((t) => t.id === id);
}
/** Team picker options (active teams; keeps a deactivated current team visible). */
export function teamOptions(current?: number | null) {
  const opts = (session.meta?.teams ?? []).filter((t) => t.active || t.id === current)
    .map((t) => ({ value: String(t.id), label: t.name, color: t.color, hint: myTeams.ids.includes(t.id) ? 'your stream' : undefined }));
  return opts;
}
/** Absolute, shareable short link for a risk key, e.g. https://lego/r/RSK-00012 */
export function riskLink(key: string) {
  return `${location.origin}/r/${encodeURIComponent(key)}`;
}

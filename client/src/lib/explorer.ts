// One status per initiative row, shared by Control Tower, Explorer and the initiative grid.
import { api } from './api';
import { natural } from './grid';
import type { Lead } from './work';

export const STAGE: Record<string, { label: string; color: string }> = {
  unprioritised: { label: 'Not prioritised', color: '#7cc4ec' }, not_started: { label: 'Not started', color: '#94a3b8' },
  in_progress: { label: 'In progress', color: '#4f6bed' }, blocked: { label: 'Blocked', color: '#f0653e' },
  signoff: { label: 'To sign off', color: '#f2b632' }, verify: { label: 'Verify', color: '#14b8a6' },
  done: { label: 'Done', color: '#2ea56f' },
};
export const STAGES = Object.entries(STAGE).map(([value, s]) => ({ value, ...s }));

// The plain groups people count in. They add up to the total.
export const GROUPS = [
  { k: 'todo', label: 'Not done', stages: ['unprioritised', 'not_started'], color: STAGE.unprioritised.color, hint: 'Not prioritised or not started' },
  { k: 'prog', label: 'In progress', stages: ['in_progress'], color: STAGE.in_progress.color, hint: 'Being worked on' },
  { k: 'block', label: 'Blocked', stages: ['blocked'], color: STAGE.blocked.color, hint: 'The SWCI lead reported it blocked' },
  { k: 'wait', label: 'To sign off', stages: ['signoff', 'verify'], color: STAGE.signoff.color, hint: 'Reported finished; waiting for sign-off or verification' },
  { k: 'done', label: 'Completed', stages: ['done'], color: STAGE.done.color, hint: 'Signed off, or agreed not needed' },
];

export interface Row {
  id: number; initiative: { id: number; name: string; color: string }; application: { id: number; swci: string; name: string; crew?: string | null }; stream_id: number | null;
  item: string; detail: string; attributes: Record<string, any>; lead: string | null; stage: string; status: string | null; overdue: boolean;
  due_date: string | null; row_due: string | null; rank: number | null; note: string | null; last_comment: string | null;
  work_id: number | null; work_version: number | null; can_sign: boolean; can_verify?: boolean; can_complete?: boolean;
  external_status?: string | null; external_note?: string | null; can_manage: boolean; mine?: boolean; updated_at: string;
}
export interface Rows { items: Row[]; truncated: boolean; leads: Record<number, Lead[]>; can_manage_any: boolean }
export type Cell = Record<string, number>;
export interface TowerSwci { id: number; swci: string; name: string; stream_id: number | null; crew?: string | null; leads: Lead[]; next_due: string | null; cells: Record<number, Cell>; due?: number[]; due_open?: number[]; fin?: number[] }
export interface Health { health: 'off' | 'risk' | 'good' | 'done' | 'empty'; label: string; rank: number; reasons: string[]; finished: number; total: number; finished_pct: number; expected_pct: number | null; days_left: number | null }
export interface Tower { initiatives: { id: number; name: string; color: string; target_date: string | null; total: number; done: number; health?: Health }[]; swcis: TowerSwci[]; truncated: boolean; as_of: string; week?: string }

// What holds an initiative up, per SWCI. Scales to any number: the page shows counts, the dialog lists them.
export type HeldKind = 'overdue' | 'blocked' | 'unprioritised';
export interface HeldRow { id: number; swci: string; name: string; lead: string; overdue: number; blocked: number; unprioritised: number; finished: number; total: number; pct: number }
export const HELD: { key: HeldKind; label: string; color: string }[] = [
  { key: 'overdue', label: 'Overdue', color: 'var(--error)' }, { key: 'blocked', label: 'Blocked', color: 'var(--blocked)' }, { key: 'unprioritised', label: 'Not prioritised', color: 'var(--text-3)' },
];
export function heldUp(d: Tower, ini: number): HeldRow[] {
  const out: HeldRow[] = [];
  for (const a of d.swcis) {
    const c = a.cells[ini];
    if (!c || !(c.overdue || c.blocked || c.unprioritised)) continue;
    const finished = (c.done ?? 0) + (c.signoff ?? 0) + (c.verify ?? 0);
    out.push({ id: a.id, swci: a.swci, name: a.name, lead: a.leads.find((l) => l.is_default)?.display_name ?? 'No lead', overdue: c.overdue ?? 0, blocked: c.blocked ?? 0, unprioritised: c.unprioritised ?? 0, finished, total: c.total, pct: c.total ? finished / c.total : 0 });
  }
  return out.sort((x, y) => y.overdue - x.overdue || y.blocked - x.blocked || y.unprioritised - x.unprioritised || natural(x.swci, y.swci));
}

export function explorerLink(q: Record<string, string | number | undefined | null>): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(q)) if (v !== undefined && v !== null && v !== '') p.set(k, String(v));
  const s = p.toString();
  return '/explorer' + (s ? '?' + s : '');
}

// ── the rows, as the server packs them: each key and each repeated text once ──
export interface Packed { v: 1; flags: string[]; plain: string[]; initiatives: Record<string, { name: string; color: string }>; applications: Record<string, { swci: string; name: string; stream_id: number | null; crew?: string | null }>; keys: Record<string, string[]>; rows: any[][]; people: Record<string, string>; leads: Record<string, [string, number][]>; truncated: boolean; can_manage_any: boolean }
const opened = new WeakMap<Packed, Rows>();       // the same answer is only unpacked once
export function unpack(p: Packed): Rows {
  const have = opened.get(p);
  if (have) return have;
  const inis = new Map(Object.entries(p.initiatives).map(([id, x]) => [Number(id), { id: Number(id), ...x }]));
  const apps = new Map(Object.entries(p.applications).map(([id, x]) => [Number(id), { id: Number(id), swci: x.swci, name: x.name, crew: x.crew ?? null }]));
  const items = p.rows.map((x): Row => {
    const keys = p.keys[x[1]] ?? [], attributes: Record<string, any> = {};
    x[3].forEach((v: unknown, n: number) => { if (v !== null && v !== undefined) attributes[keys[n]] = v; });
    const r: any = { id: x[0], initiative: inis.get(x[1])!, application: apps.get(x[2])!, stream_id: p.applications[x[2]].stream_id, attributes };
    for (let n = 0; n < p.flags.length; n++) r[p.flags[n]] = !!(x[4] & (1 << n));
    for (let n = 0; n < p.plain.length; n++) r[p.plain[n]] = x[5 + n];
    return r;
  });
  const leads: Record<number, Lead[]> = {};
  for (const [a, xs] of Object.entries(p.leads)) leads[Number(a)] = xs.map(([u, f]) => ({ user_id: u, display_name: p.people[u], is_default: !!(f & 1), active: !!(f & 2), has_email: !!(f & 4) }));
  const out = { items, truncated: p.truncated, leads, can_manage_any: p.can_manage_any };
  opened.set(p, out);
  return out;
}
const part = (p: 'todo' | 'open' | 'done') => '/api/v1/explorer?packed=1&part=' + p;
export const rowsOf = async (p: 'todo' | 'open' | 'done') => unpack(await api.get<Packed>(part(p)));
export const lastRows = (p: 'todo' | 'open' | 'done'): Rows | null => { const x = api.last<Packed>(part(p)); return x ? unpack(x) : null; };
const joined = new WeakMap<Rows, { done: Rows; all: Rows }>();
/** The open rows and the done ones as one list. The same two give the same list, so nothing is drawn again. */
export function join(open: Rows, done: Rows | null): Rows {
  if (!done) return open;
  const have = joined.get(open);
  if (have?.done === done) return have.all;
  const all = { ...open, items: [...open.items, ...done.items].sort((a, b) => natural(a.application.swci, b.application.swci)), leads: { ...done.leads, ...open.leads }, truncated: open.truncated || done.truncated };
  joined.set(open, { done, all });
  return all;
}

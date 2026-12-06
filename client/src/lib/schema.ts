// Initiative schemas: user-defined columns shared by initiatives and templates.
import type { FieldDef } from '$lib/types';

export type ColType = 'text' | 'number' | 'date' | 'boolean' | 'dropdown' | 'multiselect' | 'url' | 'user';
export interface SchemaColumn { key?: string; label: string; type: ColType; required: boolean; options: string[]; help?: string | null; active: boolean }
export interface Schema { columns: SchemaColumn[]; key_column: string | null; key_columns?: string[]; template_name: string | null; version: number; can_define?: boolean; can_edit?: boolean }
export interface Template { id: number; name: string; description: string | null; columns: SchemaColumn[]; key_column: string | null; key_columns?: string[]; version: number; updated_by: string; updated_at: string }
export interface Item {
  id: number; status: string; stage: string; work_id: number | null; work_open: boolean; owner: string | null; due_date: string | null; is_overdue: boolean;
  external_status?: string | null; external_checked_at?: string | null; external_checked_by?: string | null; external_note?: string | null;
  application: { id: number; swci: string; name: string; crew?: string | null } | null; stream_id: number | null;
  risk: { id: number; risk_key: string } | null; attributes: Record<string, any>; version: number; updated_at: string; updated_by: string;
}
export interface Items {
  items: Item[]; total: number; truncated: boolean; counts: Record<string, number>; stages: Record<string, number>; overdue: number; statuses: Record<string, string>;
  can_edit: boolean; can_define: boolean; can_resync?: boolean; schema_version: number;
}

export const TYPES: { value: ColType; label: string; hint?: string }[] = [
  { value: 'text', label: 'Text' }, { value: 'number', label: 'Number' }, { value: 'date', label: 'Date' },
  { value: 'boolean', label: 'Yes / No' }, { value: 'dropdown', label: 'Choice', hint: 'one of a list' },
  { value: 'multiselect', label: 'Multiple choice', hint: 'several of a list' },
  { value: 'url', label: 'Link' }, { value: 'user', label: 'Person', hint: 'login or name' },
];
export const typeLabel = (t: string) => TYPES.find((x) => x.value === t)?.label ?? t;
export const STATUS: Record<string, { label: string; color: string }> = {
  todo: { label: 'To do', color: '#8c8c8c' }, in_progress: { label: 'In progress', color: '#2563eb' },
  blocked: { label: 'Blocked', color: '#d97706' }, done: { label: 'Done', color: '#15803d' },
};
export const STATUS_OPTIONS = Object.entries(STATUS).map(([value, s]) => ({ value, label: s.label, color: s.color }));

/** By hand a row is only open or done; everything between comes from its prioritised work. */
export const HAND_OPTIONS = [{ value: 'todo', label: 'Not prioritised', color: '#7cc4ec' }, { value: 'done', label: 'Done', color: '#15803d' }];

/** Editable row in the schema editor. Choices are edited as text, one per line. */
export interface Draft { uid: number; key?: string; label: string; type: ColType; required: boolean; optText: string; help: string; active: boolean; isKey: boolean }
let uid = 0;
export function draft(c: Partial<SchemaColumn> = {}, isKey = false): Draft {
  return { uid: ++uid, key: c.key, label: c.label ?? '', type: c.type ?? 'text', required: c.required ?? false,
    optText: (c.options ?? []).join('\n'), help: c.help ?? '', active: c.active ?? true, isKey };
}
/** The columns that together identify a row ("host,os" is two of them). */
export const keyList = (key: string | null | undefined): string[] => (key ?? '').split(',').filter(Boolean);
export function drafts(columns: SchemaColumn[], key: string | null): Draft[] {
  const keys = keyList(key);
  // A proposed key is a label, which may itself hold a comma.
  return columns.map((c) => draft(c, !!key && (c.key ? keys.includes(c.key) : c.label === key || keys.includes(c.label))));
}
/** What the API expects. Rows the user left completely blank are dropped; ``index`` maps errors back. */
export function payload(rows: Draft[]) {
  const kept = rows.filter((r) => r.key || r.label.trim());
  const ks = kept.filter((r) => r.isKey && r.active);
  return {
    columns: kept.map((r) => ({ ...(r.key ? { key: r.key } : {}), label: r.label.trim(), type: r.type, required: r.required,
      options: r.optText.split('\n').map((x) => x.trim()).filter(Boolean), help: r.help.trim() || null, active: r.active })),
    key_column: ks.length ? ks.map((k) => k.key ?? k.label.trim()) : null,
    uids: kept.map((r) => r.uid),
  };
}
/** {"columns.2.type": msg} from the API → {uid: msg}, plus whole-schema messages under 0. */
export function errorsByRow(errs: Record<string, string>, uids: number[]): Record<number, string> {
  const out: Record<number, string> = {};
  for (const [f, m] of Object.entries(errs)) {
    const hit = /^columns\.(\d+)\./.exec(f);
    out[hit ? uids[Number(hit[1])] ?? 0 : 0] = m;
  }
  return out;
}

export function toFieldDef(c: SchemaColumn): FieldDef {
  return { id: 0, entity: 'risk', key: c.key!, label: c.label, help_text: c.help ?? null, data_type: c.type, required: c.required,
    default_value: null, validation: {}, options: c.options.map((value) => ({ value })), categories: null, sort_order: 0,
    searchable: false, filterable: true, show_in_grid: true, active: c.active, version: 1 };
}

// Prioritised work per application (SWCI).
export interface Lead { user_id: string; display_name: string; has_email: boolean; active: boolean; is_default: boolean }
export interface WorkItem {
  id: number; application: { id: number; swci: string; name: string; crew: string | null }; stream_id: number | null;
  kind: 'risk' | 'item'; ref_id: number; label: string; title: string; rank: number; assignee: string | null; due_date: string; note: string | null;
  state: 'open' | 'done'; status: string; overdue: boolean; assigned_by: string; assigned_at: string; status_by: string | null;
  status_at: string | null; signed_by: string | null; signed_at: string | null; version: number;
  external_status?: string | null; external_checked_at?: string | null; external_checked_by?: string | null; external_note?: string | null;
  initiative_id?: number | null; mine?: boolean;
  /** What the SWCI lead reported while it waits in Verify (and kept once done); chases by the Risk team. */
  reported_status?: string | null; can_chase?: boolean; can_undo_verify?: boolean; chased?: number; chased_at?: string | null;
  can_manage: boolean; can_report: boolean; can_ack?: boolean; can_sign: boolean; can_verify?: boolean; can_complete?: boolean; last_comment: string | null;
}
export interface WorkDetail extends WorkItem {
  leads: Lead[]; names: Record<string, string>;
  updates: { at: string; actor: string; action: string; status: string | null; comment: string | null }[];
  /** Who can be @mentioned in a comment: the people who can see this item and work on it. */
  mentionable?: { user_id: string; display_name: string }[];
  subject: { title: string; href: string | null; description: string | null; fields: { label: string; value: string }[] } | null;
}
export interface Candidate { kind: 'risk' | 'item'; ref_id: number; label: string; title: string; source: string; severity: string | null; score: number | null; status: string; due_date: string | null }
export interface AppWork { application: { id: number; swci: string; name: string; crew: string | null; stream_id: number | null; email_group: string | null }; leads: Lead[]; can_manage: boolean; i_lead: boolean; candidates: Candidate[]; items: WorkItem[] }
export interface AppRow { id: number; swci: string; name: string; crew: string | null; stream_id: number | null; leads: Lead[]; has_group: boolean; can_manage: boolean; i_lead: boolean; risks: number; rows: number; todo: number; open: number; signoff: number; verify?: number; blocked: number; overdue: number; done: number; next_due: string | null }
/** An open initiative and where its work stands (Priorities, Initiatives tab). */
export interface IniRow {
  id: number; name: string; color: string; stream_id: number | null; target_date: string | null; owners: string[]; mine: boolean;
  swcis: number; todo: number; todo_late: number; to_accept: number; in_progress: number; blocked: number; to_sign: number; overdue: number; done: number; next_due: string | null;
}
export interface Contact { id: number; swci: string; name: string; owner: string | null; crew: string | null; stream_id: number | null; leads: Lead[]; email_group: { id: number; name: string; active: boolean } | null; can_manage: boolean; version: number; updated_at: string; updated_by: string }

export const WORK: Record<string, { label: string; color: string }> = {
  assigned: { label: 'Not started', color: '#8c8c8c' }, in_progress: { label: 'In progress', color: '#4f6bed' },
  blocked: { label: 'Blocked', color: '#f0653e' }, completed: { label: 'Completed', color: '#15803d' },
  affirmed: { label: 'Affirmed', color: '#0f766e' },
  closed: { label: 'Closed (not needed)', color: '#57534e' },
  verify: { label: 'Verify externally', color: '#0d9488' },
};
/** Statuses SWCI leads can pick when reporting (not verify). */
export const REPORT = Object.fromEntries(Object.entries(WORK).filter(([k]) => k !== 'verify'));
export const REPORTED = ['completed', 'affirmed', 'closed'];
/** The SWCI (application id) and initiative filters of a work list; empty means any. */
export const workFits = (w: WorkItem, swcis: string[], inis: string[]) =>
  (!swcis.length || swcis.includes(String(w.application.id))) && (!inis.length || inis.includes(w.label));
export const needsComment = (s: string) => ['blocked', 'closed'].includes(s);
/** What to show: sign-off / verify are states of their own for everyone reading the list. */
export function stage(w: WorkItem): string {
  if (w.state === 'done') {
    const how = w.kind === 'item' && w.external_status === 'closed' ? 'verified' : 'signed off';
    return w.status === 'closed' ? `Not needed, ${how}` : w.status === 'affirmed' ? `Affirmed, ${how}` : `Done, ${how}`;
  }
  if (w.status === 'verify') {
    if (w.external_status === 'closed') return 'Verify · external closed';
    return w.reported_status ? `${WORK[w.reported_status]?.label ?? 'Reported'} · to verify` : 'Verify externally';
  }
  return REPORTED.includes(w.status) ? `${WORK[w.status].label} · awaiting sign-off` : WORK[w.status]?.label ?? w.status;
}
/** Combo options for an application's SWCI leads; the default comes first and is marked. */
export function leadOptions(leads: Lead[], current?: string | null) {
  const o = leads.filter((l) => l.active).map((l) => ({ value: l.user_id, label: l.display_name,
    hint: [l.is_default ? 'lead' : 'delegate', l.has_email ? '' : 'no email'].filter(Boolean).join(' · ') || undefined }));
  return current && !o.some((x) => x.value === current) ? [...o, { value: current, label: current, hint: 'no longer a lead' }] : o;
}
export const defaultLead = (leads: Lead[]) => leads.find((l) => l.is_default && l.active)?.user_id ?? null;
export function isoIn(days: number): string {
  const d = new Date(); d.setDate(d.getDate() + days);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}
/** Friday of next week: the usual "these are for next week" date. */
export const nextFriday = () => isoIn(((5 - new Date().getDay() + 7) % 7 || 7) + (new Date().getDay() === 0 || new Date().getDay() === 6 ? 0 : new Date().getDay() === 5 ? 0 : 7));

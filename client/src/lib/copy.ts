// Copy and export for lists that are not a DataGrid: one item as text, a whole list as a table.
import { goto } from '$app/navigation';
import { copyText, download, toCSV, toTSV } from './grid';
import { openMenu } from './menu.svelte';
import { fmtDate } from './format';
import { personName } from './session.svelte';
import { toast } from './toast.svelte';
import { stage, type WorkItem } from './work';

export async function copyOut(text: string, what = '') {
  const ok = await copyText(text);
  toast(ok ? `Copied${what ? ' ' + what : ''}` : 'Copy failed: your browser blocked clipboard access', ok ? 'ok' : 'error', 1800);
}

/** A table (header row first) as tab-separated text, which pastes into Excel and Teams as a table. */
export const copyTable = (rows: string[][]) => copyOut(toTSV(rows), `${rows.length - 1} row${rows.length === 2 ? '' : 's'}`);

export function exportCsv(name: string, rows: string[][]) {
  const stamp = new Date().toISOString().slice(0, 16).replace(/[-:T]/g, '');
  download(`${name}-${stamp}.csv`, toCSV(rows));
  toast(`Exported ${rows.length - 1} row${rows.length === 2 ? '' : 's'}`, 'ok', 2200);
}

const who = (u: string | null) => (u ? personName(u) : '');
const day = (d: string | null) => (d ? fmtDate(d) : '');

export const WORK_HEAD = ['SWCI', 'Application', 'Initiative', 'Item', 'SWCI lead', 'Status', 'Due', 'Overdue', 'Prioritised by', 'Prioritised',
  'Last update by', 'Last update', 'Signed off by', 'Signed off', 'Note', 'Last comment'];
export const workRow = (w: WorkItem): string[] => [w.application.swci, w.application.name, w.label, w.title, w.assignee ? who(w.assignee) : 'All leads',
  stage(w), w.due_date, w.overdue ? 'Yes' : '', who(w.assigned_by), day(w.assigned_at), who(w.status_by), day(w.status_at),
  who(w.signed_by), day(w.signed_at), w.note ?? '', w.last_comment ?? ''];
export const workTable = (items: WorkItem[]) => [WORK_HEAD, ...items.map(workRow)];

/** One item as a few readable lines, for pasting into an email or a chat. */
export function workText(w: WorkItem): string {
  return [`${w.application.swci} ${w.application.name} · ${w.label}`, w.title,
    `${stage(w)} · ${w.state === 'done' ? `signed off ${day(w.signed_at)}${w.signed_by ? ' by ' + who(w.signed_by) : ''}` : `due ${fmtDate(w.due_date)}${w.overdue ? ' (overdue)' : ''}`}`,
    w.assignee ? `SWCI lead: ${who(w.assignee)}` : '', w.note ? `${who(w.assigned_by)}: ${w.note}` : '',
    w.last_comment && w.last_comment !== w.note ? `${who(w.status_by)}: ${w.last_comment}` : ''].filter(Boolean).join('\n');
}
export const copyWork = (w: WorkItem) => copyOut(workText(w));

/** Right-click on one work item in a list: open it, go to its SWCI, copy it. */
export function itemMenu(e: MouseEvent, w: WorkItem, onopen: () => void) {
  openMenu(e, [
    { head: true, label: `${w.application.swci} · ${w.label}` },
    { label: 'Open', icon: 'external', hint: 'Enter', act: onopen },
    { label: `Go to ${w.application.swci}`, icon: 'apps', act: () => goto('/work/' + w.application.id) },
    { label: 'Copy', icon: 'copy', sep: true, act: () => copyWork(w) },
    { label: 'Copy title', icon: 'copy', act: () => copyOut(w.title) },
  ]);
}

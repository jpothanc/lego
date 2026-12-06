// Crews: groups of SWCIs inside a stream (server: services/crews.py). Loaded once per screen that needs them.
import { api } from './api';

export interface CrewPerson { user_id: string; role: 'crew_lead' | 'member'; display_name: string }
export interface Crew {
  id: number; stream_id: number; stream_name: string | null; name: string; description: string | null; email: string | null; color: string | null;
  active: boolean; members: CrewPerson[]; swci_count: number; my_role: string | null; can_manage: boolean; version: number;
}
export const CREW_ROLE: Record<string, string> = { crew_lead: 'Crew lead', member: 'Member' };

export const crews = $state({ items: [] as Crew[], manage: [] as number[], loaded: false });

export async function loadCrews(): Promise<void> {
  const r = await api.get<{ items: Crew[]; manage_streams: number[] }>('/api/v1/crews');
  crews.items = r.items; crews.manage = r.manage_streams; crews.loaded = true;
}

export const crewLeads = (c: Crew) => c.members.filter((m) => m.role === 'crew_lead').map((m) => m.display_name).join(', ');

/** Choices for a SWCI of this stream: its active crews, by name (the server resolves the name in the stream). */
export function crewOptions(streamId: number | null | undefined, current?: string | null) {
  const opts = crews.items.filter((c) => c.stream_id === streamId && c.active)
    .map((c) => ({ value: c.name, label: c.name, hint: crewLeads(c) || undefined, color: c.color }));
  if (current && !opts.some((o) => o.value === current)) opts.unshift({ value: current, label: current, hint: undefined, color: null });
  return opts;
}

// ── Crew filter: the same on every list of SWCIs (Control Tower, Explorer, Scorecard, Priorities, SWCIs, My work, Inbox) ──
/** Value of "No crew" in a Crew filter and its link (?crew=Crew%20Red,-). */
export const NO_CREW = '-';
/** The crews found on these SWCIs, by name, with "No crew" when some have none. Show the filter when there are two or more. */
export function crewFilterOptions(names: (string | null | undefined)[]): { value: string; label: string }[] {
  const have = [...new Set(names.filter((n): n is string => !!n))].sort((a, b) => a.localeCompare(b, undefined, { numeric: true, sensitivity: 'base' }));
  const opts = have.map((n) => ({ value: n, label: n }));
  return opts.length && names.some((n) => !n) ? [...opts, { value: NO_CREW, label: 'No crew' }] : opts;
}
/** A report's crew choice: a crew inside one stream (stream null: "No crew"). */
export interface CrewChoice { value: string; label: string; stream: string | null }
/** Crew filter of a report: only the crews of the chosen streams (a crew is part of a stream); all the caller's when no stream is chosen.
 *  Names repeated across those streams show once, labelled with their streams. */
export function crewsInStreams(choices: CrewChoice[], streams: string[], streamName: (id: string) => string): { value: string; label: string }[] {
  const inside = choices.filter((c) => c.stream === null || !streams.length || streams.includes(c.stream));
  const multi = new Set(inside.filter((c) => c.stream !== null).map((c) => c.stream)).size > 1;
  const by = new Map<string, string[]>();
  for (const c of inside) by.set(c.value, [...(by.get(c.value) ?? []), ...(c.stream ? [c.stream] : [])]);
  const out = [...by].map(([v, ss]) => ({ value: v, label: v === NO_CREW ? 'No crew' : multi && ss.length ? `${v} · ${ss.map(streamName).join(', ')}` : v }));
  return inside.some((c) => c.stream !== null) ? out : [];
}
/** Does a SWCI of this crew pass the chosen crews? Nothing chosen: every SWCI. */
export const crewFits = (chosen: string[], crew: string | null | undefined) => !chosen.length || chosen.includes(crew || NO_CREW);

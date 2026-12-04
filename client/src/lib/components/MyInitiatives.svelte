<script lang="ts">
  // The risk team's start: the initiatives they look after, and where each one stands. What is still to give
  // the SWCI leads, what the leads have yet to start, are doing, are stuck on or say is finished.
  // A click on the name prioritises; a click on a number shows those items.
  import DataGrid from './DataGrid.svelte';
  import Icon from './Icon.svelte';
  import Kpi from './Kpi.svelte';
  import { fmtDate } from '$lib/format';
  import type { GridColumn } from '$lib/grid';
  import { personName, teamOf } from '$lib/session.svelte';
  import type { IniRow } from '$lib/work';

  let { rows, team, onprioritise, onshow }: {
    rows: IniRow[]; team: boolean;
    onprioritise: (id: number) => void; onshow: (id: number, kind: string) => void;
  } = $props();

  const sum = (k: keyof IniRow) => rows.reduce((n, r) => n + (Number(r[k]) || 0), 0);
  const who = (r: IniRow) => (r.owners.length ? r.owners.map(personName).join(', ') : 'Nobody');
  // Numbers that open the Prioritised list on the matching chip.
  const SHOWS: Record<string, string> = { to_accept: 'new', in_progress: 'open', blocked: 'blocked', to_sign: 'sign', overdue: 'late', done: 'done' };
  const cols = $derived<GridColumn<IniRow>[]>([
    { key: 'name', label: 'Initiative', width: 240 },
    ...(team ? [{ key: 'owners', label: 'Risk team', width: 170, value: who, text: who }] : []),
    { key: 'todo', label: 'To prioritise', width: 130, align: 'right' as const },
    { key: 'swcis', label: 'SWCIs', width: 80, align: 'right' as const },
    { key: 'to_accept', label: 'Not started', width: 110, align: 'right' as const },
    { key: 'in_progress', label: 'In progress', width: 110, align: 'right' as const },
    { key: 'blocked', label: 'Blocked', width: 90, align: 'right' as const },
    { key: 'to_sign', label: 'Finished, to check', width: 140, align: 'right' as const },
    { key: 'overdue', label: 'Overdue', width: 90, align: 'right' as const },
    { key: 'done', label: 'Done · 90 days', width: 120, align: 'right' as const },
    { key: 'next_due', label: 'Next due', width: 110 },
    { key: 'target_date', label: 'Target', width: 110 },
    { key: 'stream', label: 'Stream', width: 140, value: (r) => teamOf(r.stream_id)?.name ?? 'All streams', text: (r) => teamOf(r.stream_id)?.name ?? 'All streams' },
  ]);
</script>

<div class="kpis">
  <Kpi label="To prioritise" value={sum('todo')} hint="Initiative rows no SWCI lead has a date for yet" />
  <Kpi label="Not started" value={sum('to_accept')} hint="Given to a SWCI lead, not started yet" />
  <Kpi label="Blocked" value={sum('blocked')} tone="warn" />
  <Kpi label="Overdue" value={sum('overdue')} tone="danger" />
  <Kpi label="Finished, to check" value={sum('to_sign')} tone="warn" hint="The SWCI lead says it is done: sign off or verify" />
</div>
<div class="card">
  <DataGrid {rows} columns={cols} rowKey={(r) => r.id} onrowopen={(r) => (r.todo ? onprioritise(r.id) : onshow(r.id, 'open'))} storageKey={team ? 'work-inis-team' : 'work-inis'} exportName="lego-initiatives" height="max(240px, calc(100vh - 400px))">
    {#snippet empty()}{#if team}<strong>No open initiatives</strong>Initiatives of your streams show here.{:else}<strong>No initiatives assigned to you</strong>When a risk lead assigns you an initiative, it shows here. Switch to Team to see everyone's.{/if}{/snippet}
    {#snippet cell(r: IniRow, c: GridColumn<IniRow>)}
      {#if c.key === 'name'}<button class="nm" onclick={() => (r.todo ? onprioritise(r.id) : onshow(r.id, 'open'))} title={r.todo ? `Prioritise ${r.name}` : `What is prioritised in ${r.name}`}><u style="background:{r.color}"></u><span>{r.name}</span>{#if r.mine && team}<small>yours</small>{/if}</button>
      {:else if c.key === 'todo'}{#if r.todo}<button class="go" onclick={() => onprioritise(r.id)}>{#if r.todo_late}<em title="{r.todo_late} past their own date">{r.todo_late}</em>{/if}{r.todo}<Icon name="flag" size={12} /></button>{:else}<span class="ok"><Icon name="check" size={13} /></span>{/if}
      {:else if c.key in SHOWS}{@const v = (r as any)[c.key] as number}{#if v}<button class="n" class:late={c.key === 'overdue'} class:amber={c.key === 'blocked' || c.key === 'to_sign'} onclick={() => onshow(r.id, SHOWS[c.key])}>{v}</button>{:else}<span class="zero">·</span>{/if}
      {:else if c.key === 'next_due' || c.key === 'target_date'}{(r as any)[c.key] ? fmtDate((r as any)[c.key]) : ''}
      {:else if c.key === 'swcis'}{r.swcis || ''}
      {:else}{c.text ? c.text(r) : ''}{/if}
    {/snippet}
  </DataGrid>
</div>

<style>
  .kpis { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 10px; margin-bottom: 12px; }
  .nm { display: inline-flex; align-items: center; gap: 8px; max-width: 100%; border: 0; padding: 0; background: none; color: var(--text-1); font: inherit; font-weight: 600; cursor: pointer; text-align: left; }
  .nm:hover span { color: var(--accent); } .nm span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .nm small { flex: none; padding: 1px 7px; border-radius: 999px; background: var(--sel); color: var(--sel-fg); font-size: 11px; font-weight: 600; }
  u { flex: none; width: 9px; height: 9px; border-radius: 3px; }
  .go { display: inline-flex; align-items: center; gap: 6px; height: 24px; padding: 0 10px; border: 0; border-radius: 999px; background: var(--mark); color: var(--mark-fg); font: inherit; font-size: 12.5px; font-weight: 640; font-variant-numeric: tabular-nums; cursor: pointer; }
  .go em { display: inline-flex; align-items: center; justify-content: center; min-width: 16px; height: 16px; padding: 0 4px; border-radius: 999px; background: color-mix(in srgb, var(--error) 80%, transparent); color: #fff; font-size: 10.5px; font-style: normal; }
  .n { border: 0; padding: 2px 6px; border-radius: 6px; background: none; color: var(--text-1); font: inherit; font-weight: 600; font-variant-numeric: tabular-nums; cursor: pointer; }
  .n:hover { background: var(--wash-2); color: var(--accent); }
  .late { color: var(--error); } .amber { color: #b45309; } .zero { color: var(--border-3); font-size: 16px; } .ok :global(svg) { color: var(--success); }
</style>

<script lang="ts">
  // What is prioritised, as one compact list to filter: status chips, SWCI, initiative, lead and text.
  // For one SWCI (its page) and for hundreds (Priorities).
  import type { Snippet } from 'svelte';
  import FilterMenu from './FilterMenu.svelte';
  import Icon from './Icon.svelte';
  import SearchBox from './SearchBox.svelte';
  import ListTools from './ListTools.svelte';
  import WorkRow from './WorkRow.svelte';
  import AlertDialog from './AlertDialog.svelte';
  import ChaseDialog from './ChaseDialog.svelte';
  import { copyOut, copyWork, workTable } from '$lib/copy';
  import { crewFilterOptions, crewFits } from '$lib/crews.svelte';
  import { openMenu } from '$lib/menu.svelte';
  import { goto } from '$app/navigation';
  import { personName, session } from '$lib/session.svelte';
  import { isoIn, REPORTED, type WorkItem } from '$lib/work';

  let { items, one = false, mine, height, onopen, onchanged, lead: before, none = 'Nothing is prioritised yet.', start = 'open', startInis = [], startSwcis = [], byCrew = true }:
    { items: WorkItem[]; one?: boolean; mine?: (w: WorkItem) => boolean; height: string; onopen: (id: number) => void; onchanged?: () => void; lead?: Snippet<[WorkItem]>; none?: string; start?: string; startInis?: string[]; startSwcis?: string[]; byCrew?: boolean } = $props();

  const today = isoIn(0);
  const week = isoIn((7 - new Date().getDay()) % 7);
  const me = $derived(session.me?.user_id.toLowerCase() ?? '');
  const open = (w: WorkItem) => w.state === 'open';
  const theirs = (w: WorkItem) => REPORTED.includes(w.status) || w.status === 'verify';
  const midnight = new Date().setHours(0, 0, 0, 0);
  const KINDS: { k: string; label: string; c?: string; is: (w: WorkItem) => boolean }[] = [
    { k: 'open', label: 'All open', is: open },
    { k: 'today', label: 'Prioritised today', c: '#2c6bd6', is: (w) => open(w) && Date.parse(w.assigned_at) >= midnight },
    { k: 'late', label: 'Overdue', c: '#d92d3a', is: (w) => w.overdue },
    { k: 'week', label: 'Due this week', c: '#e07b1a', is: (w) => open(w) && !theirs(w) && w.due_date >= today && w.due_date <= week },
    { k: 'new', label: 'Not started', c: '#8c8c8c', is: (w) => open(w) && w.status === 'assigned' },
    { k: 'blocked', label: 'Blocked', c: '#d9480f', is: (w) => open(w) && w.status === 'blocked' },
    { k: 'sign', label: 'To sign off', c: '#a87400', is: (w) => open(w) && REPORTED.includes(w.status) },
    { k: 'verify', label: 'To verify', c: '#0d9488', is: (w) => open(w) && w.status === 'verify' },
    { k: 'done', label: 'Done, 90 days', c: '#1f8a5b', is: (w) => w.state === 'done' },
  ];
  // svelte-ignore state_referenced_locally
  let kind = $state(KINDS.some((x) => x.k === start) ? start : 'open');
  let q = $state('');
  // svelte-ignore state_referenced_locally
  let swcis = $state<string[]>(startSwcis);
  // svelte-ignore state_referenced_locally
  let inis = $state<string[]>(startInis);
  let leads = $state<string[]>([]);
  let crewSel = $state<string[]>([]);
  let whose = $state<'' | 'mine' | 'by'>('');
  const swciOpts = $derived([...new Map(items.map((w) => [String(w.application.id), `${w.application.swci} ${w.application.name}`]))].map(([value, label]) => ({ value, label })).sort((a, b) => a.label.localeCompare(b.label)));
  const iniOpts = $derived([...new Set(items.map((w) => w.label))].sort().map((x) => ({ value: x, label: x })));
  const leadOpts = $derived([...new Set(items.map((w) => w.assignee?.toLowerCase()).filter(Boolean) as string[])].map((x) => ({ value: x, label: personName(x) })).sort((a, b) => a.label.localeCompare(b.label)));
  // A Crew filter where the page has none of its own (Priorities has; one SWCI needs none).
  const crewOpts = $derived(byCrew && !one ? crewFilterOptions([...new Map(items.map((w) => [w.application.id, w.application.crew])).values()]) : []);
  const filtered = $derived(!!(q.trim() || swcis.length || inis.length || leads.length || crewSel.length || whose));
  function clear() { q = ''; swcis = []; inis = []; leads = []; crewSel = []; whose = ''; }
  const hit = $derived.by(() => {
    const ws = q.trim().toLowerCase().split(/\s+/).filter(Boolean);
    return items.filter((w) => (!swcis.length || swcis.includes(String(w.application.id))) && (!inis.length || inis.includes(w.label)) && (!leads.length || leads.includes(w.assignee?.toLowerCase() ?? '')) && crewFits(crewSel, w.application.crew)
      && (!whose || (whose === 'mine' ? !!mine?.(w) : w.assigned_by.toLowerCase() === me))
      && ws.every((x) => `${w.title} ${w.label} ${w.note ?? ''} ${w.application.swci} ${w.application.name} ${w.application.crew ?? ''} ${w.assignee ? personName(w.assignee) : ''}`.toLowerCase().includes(x)));
  });
  const n = $derived(Object.fromEntries(KINDS.map((x) => [x.k, hit.filter(x.is).length])));
  const byRank = $derived(one || swcis.length === 1);
  const list = $derived(hit.filter(KINDS.find((x) => x.k === kind)!.is).toSorted((a, b) => kind === 'done' ? (b.signed_at ?? '').localeCompare(a.signed_at ?? '')
    : byRank ? a.rank - b.rank : a.due_date.localeCompare(b.due_date) || a.application.swci.localeCompare(b.application.swci) || a.rank - b.rank));
  const inSwcis = $derived(new Set(list.map((w) => w.application.id)).size);
  // Moving up and down only makes sense while the whole order is in view.
  const ordered = $derived(one && kind === 'open' && !filtered);
  // Only draw what can be read; more comes while scrolling.
  const STEP = 60;
  let cap = $state(STEP);
  let box = $state<HTMLElement | null>(null);
  $effect(() => { void kind; void q; void swcis; void inis; void leads; void crewSel; void whose; cap = STEP; picks = []; box?.scrollTo(0, 0); });

  // Chase the SWCI leads of work they still owe: tick rows (or right-click), then Chase. Only rows the server says I may chase.
  let picks = $state<number[]>([]);
  let chasing = $state<WorkItem[] | null>(null);
  const pickable = $derived(list.filter((w) => w.can_chase));
  const picked = $derived(list.filter((w) => picks.includes(w.id) && w.can_chase));
  // Alert: the leads of these SWCIs, about everything they have open there.
  let alerting = $state<{ apps: { id: number; swci: string }[]; items: number[] } | null>(null);
  const alertRows = (rows: WorkItem[]) => rows.filter((x) => x.can_manage && x.state === 'open' && !REPORTED.includes(x.status) && x.status !== 'verify');
  const alertApps = (rows: WorkItem[]) => [...new Map(alertRows(rows).map((x) => [x.application.id, { id: x.application.id, swci: x.application.swci }])).values()];
  const toggle = (w: WorkItem) => (picks = picks.includes(w.id) ? picks.filter((x) => x !== w.id) : [...picks, w.id]);
  function menu(e: MouseEvent, w: WorkItem) {
    const many = picks.includes(w.id) && picks.length > 1;
    const rows = many ? picked : [w];
    const chase = rows.filter((x) => x.can_chase);
    openMenu(e, [
      { head: true, label: many ? `${rows.length} selected` : `${w.application.swci} · ${w.label}` },
      !many && { label: 'Open', icon: 'external', hint: 'Enter', act: () => onopen(w.id) },
      (pickable.length > 0) && { label: chase.length > 1 ? `Chase ${chase.length}…` : 'Chase the SWCI lead…', icon: 'bell', disabled: !chase.length,
        hint: chase.length ? undefined : w.state === 'done' ? 'Done' : 'With the risk team', act: () => { picks = chase.map((x) => x.id); chasing = chase; } },
      w.can_manage && { label: alertApps(rows).length > 1 ? `Send alert to ${alertApps(rows).length} SWCIs…` : `Send alert to ${w.application.swci}…`, icon: 'message',
        disabled: !alertApps(rows).length, act: () => (alerting = { apps: alertApps(rows), items: alertRows(rows).map((x) => x.id) }) },
      w.can_chase && { label: picks.includes(w.id) ? 'Unselect' : 'Select', icon: picks.includes(w.id) ? 'x' : 'check', sep: true, act: () => toggle(w) },
      pickable.length > 1 && { label: `Select all ${pickable.length} to chase`, icon: 'list', sep: !w.can_chase, act: () => (picks = pickable.map((x) => x.id)) },
      picks.length > 0 && { label: 'Clear selection', icon: 'x', act: () => (picks = []) },
      !many && !one && { label: `Go to ${w.application.swci}`, icon: 'apps', sep: true, act: () => goto('/work/' + w.application.id) },
      !many && { label: 'Copy', icon: 'copy', sep: one, act: () => copyWork(w) },
      !many && { label: 'Copy title', icon: 'copy', act: () => copyOut(w.title) },
    ]);
  }
  function more(e: Event) { const x = e.currentTarget as HTMLElement; if (x.scrollHeight - x.scrollTop - x.clientHeight < 400 && cap < list.length) cap += STEP; }
</script>

<div class="bar">
  <div class="fchips row1">{#each KINDS as x (x.k)}{#if n[x.k] || x.k === kind || x.k === 'open'}<button style={x.c ? `--c:${x.c}` : undefined} class:on={kind === x.k} aria-pressed={kind === x.k} onclick={() => (kind = kind === x.k ? 'open' : x.k)}>{x.label}<em>{n[x.k]}</em></button>{/if}{/each}</div>
  {#if items.length}<div class="flt">
    {#if items.length > 5 || filtered}<div class="find"><SearchBox size="sm" bind:value={q} placeholder={one ? 'Find an item…' : 'Find a SWCI, item or person…'} ariaLabel="Find" /></div>
    {#if !one}<FilterMenu label="SWCI" bind:selected={swcis} options={swciOpts} />{/if}
    {#if crewOpts.length > 1 || crewSel.length}<FilterMenu label="Crew" bind:selected={crewSel} options={crewOpts} />{/if}
<FilterMenu label="Initiative" bind:selected={inis} options={iniOpts} />
    {#if leadOpts.length > 1}<FilterMenu label="SWCI lead" bind:selected={leads} options={leadOpts} />{/if}
    {#if !one && items.some((w) => w.assigned_by.toLowerCase() === me)}<button class="lk" class:on={whose === 'by'} aria-pressed={whose === 'by'} title="Only what you prioritised yourself" onclick={() => (whose = whose === 'by' ? '' : 'by')}>By me</button>{/if}
    {#if mine && items.some(mine) && !items.every(mine)}<button class="lk" class:on={whose === 'mine'} aria-pressed={whose === 'mine'} title="Only SWCIs you are the lead or delegate of" onclick={() => (whose = whose === 'mine' ? '' : 'mine')}>My SWCIs</button>{/if}
    {#if filtered}<button class="btn ghost sm" onclick={clear}><Icon name="x" size={13} />Clear</button>{/if}{/if}
    {#if !one}<span class="cnt">{list.length} item{list.length === 1 ? '' : 's'} in {inSwcis} SWCI{inSwcis === 1 ? '' : 's'}</span>{/if}
    {#if list.length}<span class="tools"><ListTools rows={() => workTable(list)} name={one ? `lego-${list[0].application.swci}-work` : 'lego-prioritised'} /></span>{/if}
  </div>{/if}
  {#if picked.length}<div class="sel"><b>{picked.length} selected</b>
    <button class="btn sm primary" onclick={() => (chasing = picked)} title="Email the SWCI leads with your note and tell them in Lego; kept in history and on the scorecard"><Icon name="bell" size={13} />Chase · {picked.length}</button>
    {#if picked.length < pickable.length}<button class="btn ghost sm" onclick={() => (picks = pickable.map((x) => x.id))}>Select all {pickable.length}</button>{/if}
    <button class="btn ghost sm" onclick={() => (picks = [])}><Icon name="x" size={13} />Clear</button></div>{/if}
</div>
<div class="rows" style="max-height:{height}" bind:this={box} onscroll={more}>
  {#each list.slice(0, cap) as w (w.id)}<WorkRow {w} swci={!one} onopen={() => onopen(w.id)} onmenu={(e) => menu(e, w)} picked={pickable.length ? (w.can_chase ? picks.includes(w.id) : null) : undefined} onpick={() => toggle(w)}>{#snippet lead()}{#if ordered}{@render before?.(w)}{/if}{/snippet}</WorkRow>
  {:else}<div class="none">{filtered ? 'Nothing matches these filters.' : kind === 'open' ? none : 'Nothing here.'}{#if filtered}<button class="btn sm" onclick={clear}>Clear filters</button>{/if}</div>{/each}
</div>
{#if alerting}<AlertDialog apps={alerting.apps} items={alerting.items} onclose={() => (alerting = null)} ondone={() => { alerting = null; onchanged?.(); }} />{/if}
{#if chasing}<ChaseDialog rows={chasing} onclose={() => (chasing = null)} ondone={() => { chasing = null; picks = []; onchanged?.(); }} />{/if}

<style>
  .bar { display: flex; flex-direction: column; gap: 6px; padding: 6px 10px 4px; } .bar .fchips { gap: 5px; } .bar .fchips > :global(button) { height: 24px; padding: 0 9px; font-size: 11.5px; } .flt { display: flex; align-items: center; flex-wrap: wrap; gap: 5px; } .find { display: flex; width: 220px; } .find > :global(*) { flex: 1; min-width: 0; } .cnt { margin-left: auto; color: var(--text-4); font-size: var(--text-sm); } .tools { margin-left: auto; } .cnt + .tools { margin-left: 4px; } .rows { overflow-y: auto; padding: 0 6px 6px; }
  .lk { flex: none; height: 26px; padding: 0 10px; border: 0; border-radius: 999px; background: none; color: var(--text-3); font: inherit; font-size: 12px; font-weight: 600; cursor: pointer; } .lk:hover { background: var(--wash); } .lk.on { background: var(--sel); color: var(--sel-fg); } .none { display: flex; align-items: center; justify-content: center; gap: 14px; padding: 26px 16px; color: var(--text-3); }
  .sel { display: flex; align-items: center; gap: 6px; padding: 4px 8px; border-radius: 10px; background: var(--accent-soft); font-size: var(--text-sm); } .sel b { margin-right: 4px; color: var(--accent-muted); }
  @media (max-width: 760px) { .find { width: 100%; } .cnt { margin-left: 0; } }
</style>

<script lang="ts">
  // What is prioritised, as one compact list to filter: status chips, SWCI, initiative, lead and text.
  // For one SWCI (its page) and for hundreds (Priorities).
  import type { Snippet } from 'svelte';
  import FilterMenu from './FilterMenu.svelte';
  import Icon from './Icon.svelte';
  import SearchBox from './SearchBox.svelte';
  import WorkRow from './WorkRow.svelte';
  import { personName, session } from '$lib/session.svelte';
  import { isoIn, REPORTED, type WorkItem } from '$lib/work';

  let { items, one = false, mine, height, onopen, lead: before, none = 'Nothing is prioritised yet.', start = 'open', startInis = [] }:
    { items: WorkItem[]; one?: boolean; mine?: (w: WorkItem) => boolean; height: string; onopen: (id: number) => void; lead?: Snippet<[WorkItem]>; none?: string; start?: string; startInis?: string[] } = $props();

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
  let swcis = $state<string[]>([]);
  // svelte-ignore state_referenced_locally
  let inis = $state<string[]>(startInis);
  let leads = $state<string[]>([]);
  let whose = $state<'' | 'mine' | 'by'>('');
  const swciOpts = $derived([...new Map(items.map((w) => [String(w.application.id), `${w.application.swci} ${w.application.name}`]))].map(([value, label]) => ({ value, label })).sort((a, b) => a.label.localeCompare(b.label)));
  const iniOpts = $derived([...new Set(items.map((w) => w.label))].sort().map((x) => ({ value: x, label: x })));
  const leadOpts = $derived([...new Set(items.map((w) => w.assignee?.toLowerCase()).filter(Boolean) as string[])].map((x) => ({ value: x, label: personName(x) })).sort((a, b) => a.label.localeCompare(b.label)));
  const filtered = $derived(!!(q.trim() || swcis.length || inis.length || leads.length || whose));
  function clear() { q = ''; swcis = []; inis = []; leads = []; whose = ''; }
  const hit = $derived.by(() => {
    const ws = q.trim().toLowerCase().split(/\s+/).filter(Boolean);
    return items.filter((w) => (!swcis.length || swcis.includes(String(w.application.id))) && (!inis.length || inis.includes(w.label)) && (!leads.length || leads.includes(w.assignee?.toLowerCase() ?? ''))
      && (!whose || (whose === 'mine' ? !!mine?.(w) : w.assigned_by.toLowerCase() === me))
      && ws.every((x) => `${w.title} ${w.label} ${w.note ?? ''} ${w.application.swci} ${w.application.name} ${w.assignee ? personName(w.assignee) : ''}`.toLowerCase().includes(x)));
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
  $effect(() => { void kind; void q; void swcis; void inis; void leads; void whose; cap = STEP; box?.scrollTo(0, 0); });
  function more(e: Event) { const x = e.currentTarget as HTMLElement; if (x.scrollHeight - x.scrollTop - x.clientHeight < 400 && cap < list.length) cap += STEP; }
</script>

<div class="bar">
  <div class="fchips row1">{#each KINDS as x (x.k)}{#if n[x.k] || x.k === kind || x.k === 'open'}<button style={x.c ? `--c:${x.c}` : undefined} class:on={kind === x.k} aria-pressed={kind === x.k} onclick={() => (kind = kind === x.k ? 'open' : x.k)}>{x.label}<em>{n[x.k]}</em></button>{/if}{/each}</div>
  {#if items.length > 5 || filtered}<div class="flt">
    <div class="find"><SearchBox size="sm" bind:value={q} placeholder={one ? 'Find an item…' : 'Find a SWCI, item or person…'} ariaLabel="Find" /></div>
    {#if !one && swciOpts.length > 1}<FilterMenu label="SWCI" bind:selected={swcis} options={swciOpts} />{/if}
    {#if iniOpts.length > 1}<FilterMenu label="Initiative" bind:selected={inis} options={iniOpts} />{/if}
    {#if leadOpts.length > 1}<FilterMenu label="SWCI lead" bind:selected={leads} options={leadOpts} />{/if}
    {#if !one && items.some((w) => w.assigned_by.toLowerCase() === me)}<button class="lk" class:on={whose === 'by'} aria-pressed={whose === 'by'} title="Only what you prioritised yourself" onclick={() => (whose = whose === 'by' ? '' : 'by')}>By me</button>{/if}
    {#if mine && items.some(mine) && !items.every(mine)}<button class="lk" class:on={whose === 'mine'} aria-pressed={whose === 'mine'} title="Only SWCIs you are the lead or delegate of" onclick={() => (whose = whose === 'mine' ? '' : 'mine')}>My SWCIs</button>{/if}
    {#if filtered}<button class="btn ghost sm" onclick={clear}><Icon name="x" size={13} />Clear</button>{/if}
    {#if !one}<span class="cnt">{list.length} item{list.length === 1 ? '' : 's'} in {inSwcis} SWCI{inSwcis === 1 ? '' : 's'}</span>{/if}
  </div>{/if}
</div>
<div class="rows" style="max-height:{height}" bind:this={box} onscroll={more}>
  {#each list.slice(0, cap) as w (w.id)}<WorkRow {w} swci={!one} onopen={() => onopen(w.id)}>{#snippet lead()}{#if ordered}{@render before?.(w)}{/if}{/snippet}</WorkRow>
  {:else}<div class="none">{filtered ? 'Nothing matches these filters.' : kind === 'open' ? none : 'Nothing here.'}{#if filtered}<button class="btn sm" onclick={clear}>Clear filters</button>{/if}</div>{/each}
</div>

<style>
  .bar { display: flex; flex-direction: column; gap: 8px; padding: 10px 14px 6px; } .bar .fchips { gap: 6px; } .bar .fchips > :global(button) { padding: 0 10px; } .flt { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; } .find { display: flex; width: 240px; } .find > :global(*) { flex: 1; min-width: 0; } .cnt { margin-left: auto; color: var(--text-4); font-size: var(--text-md); } .rows { overflow-y: auto; padding: 2px 8px 8px; }
  .lk { flex: none; height: 30px; padding: 0 12px; border: 0; border-radius: 999px; background: none; color: var(--text-3); font: inherit; font-size: 12.5px; font-weight: 600; cursor: pointer; } .lk:hover { background: var(--wash); } .lk.on { background: var(--sel); color: var(--sel-fg); } .none { display: flex; align-items: center; justify-content: center; gap: 14px; padding: 26px 16px; color: var(--text-3); }
  @media (max-width: 760px) { .find { width: 100%; } .cnt { margin-left: 0; } }
</style>

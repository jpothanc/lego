<script lang="ts">
  import { natural } from '$lib/grid';
  // What is not prioritised yet, in three steps side by side: the initiative, the SWCI, then its items and a date.
  import DataGrid from './DataGrid.svelte';
  import Icon from './Icon.svelte';
  import PrioritiseDialog, { type PrioItem } from './PrioritiseDialog.svelte';
  import QuickPrioritise from './QuickPrioritise.svelte';
  import SearchBox from './SearchBox.svelte';
  import { fmtDate } from '$lib/format';
  import { lastRows, rowsOf, type Row, type Rows } from '$lib/explorer';
  import type { GridColumn } from '$lib/grid';
  import { personName, session } from '$lib/session.svelte';
  import type { AppRow } from '$lib/work';

  // mine: only the initiatives assigned to the caller. Otherwise all of them, the caller's first and marked, then the
  // team's with whose they are, so anyone can stand in. owners: whose each initiative is.
  let { apps, onchanged, mine = false, pick = null, owners = {} }:
    { apps: AppRow[]; onchanged: () => void; mine?: boolean; pick?: number | null; owners?: Record<number, string[]> } = $props();
  let d = $state.raw<Rows | null>(lastRows('todo'));
  let error = $state('');
  // Opens on the first initiative that has something to prioritise.
  // svelte-ignore state_referenced_locally
  let fresh = pick === null;
  async function load() { try { d = await rowsOf('todo'); error = ''; if (fresh && !ini) { fresh = false; ini = inis[0]?.id ?? null; } } catch (e) { error = (e as Error).message; } }
  $effect(() => { load(); });
  // svelte-ignore state_referenced_locally
  let ini = $state<number | null>(pick);
  let app = $state<number | null>(null);
  let findI = $state('');
  let findA = $state('');
  const STEP = 80;
  let capA = $state(STEP);
  const known = $derived(new Map(apps.map((a) => [a.id, a])));       // the page's stream and crew filters
  const lead = (r: Row) => d!.leads[r.application.id]?.find((l) => l.is_default && l.active)?.user_id ?? '';
  const mineToGive = $derived((d?.items ?? []).filter((r) => r.can_manage && known.has(r.application.id) && (!mine || r.mine)));
  const ownerOf = (id: number) => (owners[id] ?? []).map((u) => personName(u).split(' ')[0]).join(', ');
  const todo = $derived(mineToGive.filter((r) => r.stage === 'unprioritised'));
  const words = (x: string) => x.trim().toLowerCase().split(/\s+/).filter(Boolean);

  // 1. Initiatives, in their own order (priority). The chosen one stays in view when nothing is left.
  const rank = $derived(new Map((session.meta?.initiatives ?? []).map((x, i) => [x.id, i])));
  const inis = $derived.by(() => {
    const m = new Map<number, { id: number; name: string; color: string; n: number; late: number; own: boolean }>();
    for (const r of mineToGive) {
      const x = m.get(r.initiative.id) ?? { ...r.initiative, n: 0, late: 0, own: !!r.mine };
      if (r.stage === 'unprioritised') { x.n++; if (r.overdue) x.late++; }
      m.set(x.id, x);
    }
    const ws = words(findI);
    return [...m.values()].filter((x) => (x.n || x.id === ini) && ws.every((w) => x.name.toLowerCase().includes(w)))
      .sort((a, b) => Number(b.own) - Number(a.own) || (rank.get(a.id) ?? 999) - (rank.get(b.id) ?? 999) || a.name.localeCompare(b.name));
  });
  // Headings only when there are both: yours, then the team's.
  const split = $derived(!mine && inis.some((x) => x.own) && inis.some((x) => !x.own));
  const ofIni = $derived(todo.filter((r) => ini === null || r.initiative.id === ini));
  // 2. The SWCIs that have something to prioritise in it. The chosen one stays too.
  const apl = $derived.by(() => {
    const m = new Map<number, { id: number; swci: string; name: string; n: number; late: number }>();
    for (const r of ofIni) { const x = m.get(r.application.id) ?? { ...r.application, n: 0, late: 0 }; x.n++; if (r.overdue) x.late++; m.set(x.id, x); }
    const cur = app !== null && !m.has(app) ? known.get(app) : null;
    if (cur) m.set(cur.id, { id: cur.id, swci: cur.swci, name: cur.name, n: 0, late: 0 });
    const ws = words(findA);
    return [...m.values()].filter((x) => ws.every((w) => `${x.swci} ${x.name} ${(d?.leads[x.id] ?? []).map((l) => l.display_name).join(' ')}`.toLowerCase().includes(w)))
      .sort((a, b) => natural(a.swci, b.swci));
  });
  // 3. Their items.
  const inApl = $derived(new Set(apl.map((a) => a.id)));
  const rows = $derived(ofIni.filter((r) => (app === null ? inApl.has(r.application.id) : r.application.id === app)));
  function pickIni(id: number | null) { ini = id; app = null; findA = ''; sel = []; capA = STEP; }
  function pickApp(id: number | null) { app = id; sel = []; }
  const iniNow = $derived(inis.find((x) => x.id === ini));
  const appNow = $derived(app === null ? null : known.get(app) ?? null);
  const next = $derived.by(() => {
    if (app === null) return null;
    const i = apl.findIndex((a) => a.id === app), n = [...apl.slice(i + 1), ...apl.slice(0, Math.max(0, i))].find((a) => a.n > 0);
    return n ? { label: `Next: ${n.swci}`, go: () => pickApp(n.id) } : null;
  });

  let sel = $state<(string | number)[]>([]);
  // Only what is still in view counts: never prioritise something a filter has hidden.
  const chosen = $derived(rows.filter((r) => sel.includes(r.id)));
  const items = $derived<PrioItem[]>(chosen.map((r) => ({ app: r.application, kind: 'item', ref_id: r.id, title: [r.item, r.detail].filter(Boolean).join(' · '), sub: r.initiative.name, color: r.initiative.color, due: r.row_due })));
  let more = $state<PrioItem[] | null>(null);
  function done() { sel = []; load(); onchanged(); }
  const ALL: GridColumn<Row>[] = [
    { key: 'swci', label: 'SWCI', width: 100, value: (r) => r.application.swci, text: (r) => r.application.swci }, { key: 'name', label: 'Name', width: 140, value: (r) => r.application.name, text: (r) => r.application.name },
    { key: 'item', label: 'Item', width: 290, value: (r) => `${r.item} ${r.detail}`, text: (r) => [r.item, r.detail].filter(Boolean).join(' · ') },
    { key: 'initiative', label: 'Initiative', width: 170, value: (r) => r.initiative.name, text: (r) => r.initiative.name },
    { key: 'lead', label: 'Lead', width: 120, value: (r) => (lead(r) ? personName(lead(r)) : ''), text: (r) => (lead(r) ? personName(lead(r)) : 'No lead') },
    { key: 'row_due', label: 'Own date', width: 115 },
  ];
  // No column for what is already chosen on the left.
  const cols = $derived(ALL.filter((c) => !(ini !== null && c.key === 'initiative') && !(app !== null && ['swci', 'name', 'lead'].includes(c.key))));
</script>

{#if error && !d}<div class="card empty"><strong>Couldn't load the items</strong>{error}<br /><br /><button class="btn sm" onclick={load}>Retry</button></div>
{:else if !d}<div class="skeleton" style="height:320px"></div>
{:else}
  <div class="steps card">
    <nav aria-label="Initiative"><h4><i>1</i>Initiative</h4>
      {#if inis.length > 8 || findI}<div class="find"><SearchBox size="sm" bind:value={findI} placeholder="Find an initiative…" ariaLabel="Find an initiative" /></div>{/if}
      <div class="ls"><button class:on={ini === null} aria-pressed={ini === null} onclick={() => pickIni(null)}><span>All initiatives</span><b>{todo.length}</b></button>
        {#each inis as x, i (x.id)}{#if split && (i === 0 || inis[i - 1].own !== x.own)}<div class="grp">{x.own ? 'Yours' : 'Team'}</div>{/if}<button class:on={ini === x.id} class:own={!mine && x.own} aria-pressed={ini === x.id} title="{x.name}: {x.n} to prioritise{x.late ? `, ${x.late} past their own date` : ''}{!mine && owners[x.id]?.length ? ` · ${ownerOf(x.id)}` : ''}" onclick={() => pickIni(x.id)}><u style="background:{x.color}"></u><span>{x.name}{#if !mine && !x.own && owners[x.id]?.length}<small class="ow">{ownerOf(x.id)}</small>{/if}</span>{#if !mine && x.own}<small class="me">Mine</small>{/if}{#if x.late}<em>{x.late}</em>{/if}{#if x.n}<b>{x.n}</b>{:else}<Icon name="check" size={13} />{/if}</button>
        {:else}<p>{findI ? 'No initiative matches.' : mine ? 'Nothing to prioritise in your initiatives.' : 'Nothing to prioritise.'}</p>{/each}</div></nav>
    <nav aria-label="SWCI"><h4><i>2</i>SWCI<small>{apl.length}</small></h4>
      {#if apl.length > 8 || findA}<div class="find"><SearchBox size="sm" bind:value={findA} placeholder="Find a SWCI or lead…" ariaLabel="Find a SWCI" /></div>{/if}
      <div class="ls" onscroll={(e) => { const x = e.currentTarget; if (x.scrollHeight - x.scrollTop - x.clientHeight < 300 && capA < apl.length) capA += STEP; }}>
        <button class:on={app === null} aria-pressed={app === null} onclick={() => pickApp(null)}><span>All SWCIs</span><b>{apl.reduce((n, a) => n + a.n, 0)}</b></button>
        {#each apl.slice(0, capA) as a (a.id)}<button class:on={app === a.id} aria-pressed={app === a.id} title="{a.name}: {a.n} to prioritise{a.late ? `, ${a.late} past their own date` : ''}" onclick={() => pickApp(a.id)}><s>{a.swci}</s><span>{a.name}</span>{#if a.late}<em>{a.late}</em>{/if}{#if a.n}<b>{a.n}</b>{:else}<Icon name="check" size={13} />{/if}</button>
        {:else}<p>{findA ? 'No SWCI matches.' : 'Nothing left in this initiative.'}</p>{/each}</div></nav>
    <section>
      <h4><i>3</i><span class="ti">{iniNow?.name ?? 'All initiatives'}{#if appNow}, <s>{appNow.swci}</s> {appNow.name}{:else}, {apl.length} SWCI{apl.length === 1 ? '' : 's'}{/if}</span>{#if appNow}<a class="small" href="/work/{appNow.id}">Open SWCI</a>{/if}</h4>
      <div class="bar">{#if rows.length && !chosen.length}<button class="all" onclick={() => (sel = rows.map((r) => r.id))}><Icon name="check" size={13} />{rows.length === 1 ? 'The item' : `All ${rows.length} items`}</button>{/if}
        <QuickPrioritise {items} leads={d.leads} onmore={() => (more = items)} ondone={done} {next} />{#if chosen.length}<button class="btn ghost sm" onclick={() => (sel = [])}>Untick</button>{/if}</div>
      <DataGrid {rows} columns={cols} rowKey={(r) => r.id} selectable bind:selected={sel} onrowopen={(r) => (sel = sel.includes(r.id) ? sel.filter((x) => x !== r.id) : [...sel, r.id])} storageKey="work-todo" exportName="lego-to-prioritise" height="max(240px, calc(100vh - 390px))">
        {#snippet empty()}<strong>{todo.length ? 'Nothing left here' : 'Everything is prioritised'}</strong>{todo.length ? 'Choose another SWCI or initiative.' : 'New items of your initiatives come here.'}{/snippet}
        {#snippet cell(r: Row, c: GridColumn<Row>)}
          {#if c.key === 'swci'}<a class="mono" href="/work/{r.application.id}">{r.application.swci}</a>
          {:else if c.key === 'lead' && !lead(r)}<span class="chip warn">no lead</span>
          {:else if c.key === 'row_due'}<span class:late={r.overdue}>{r.row_due ? fmtDate(r.row_due) : ''}</span>
          {:else}{c.text!(r)}{/if}
        {/snippet}
      </DataGrid>
      {#if d.truncated}<p>There are more items than can be shown at once. Prioritise some and the rest follow.</p>{/if}
    </section>
  </div>
{/if}
{#if more && d}<PrioritiseDialog items={more} leads={d.leads} groups={apps.filter((a) => a.has_group).map((a) => a.id)} onclose={() => (more = null)} ondone={done} />{/if}

<style>
  .steps { display: grid; grid-template-columns: 232px 244px minmax(0, 1fr); padding: 0; overflow: hidden; } nav { display: flex; flex-direction: column; min-width: 0; border-right: 1px solid var(--line-soft); max-height: calc(100vh - 232px); } section { min-width: 0; } h4 { display: flex; align-items: center; gap: 8px; min-height: 30px; margin: 0; padding: 10px 14px 6px; font-size: 13.5px; } h4 i { flex: none; display: grid; place-items: center; width: 20px; height: 20px; border-radius: 50%; background: var(--mark); color: var(--mark-fg); font-size: 11px; font-style: normal; font-weight: 700; line-height: 1; } h4 small { color: var(--text-4); font-weight: 500; } h4 .ti { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } h4 a { margin-left: auto; white-space: nowrap; } s { flex: none; text-decoration: none; font-family: var(--font-mono); font-size: var(--text-id); font-weight: 600; color: var(--accent); }
  .grp { padding: 8px 10px 3px; color: var(--text-4); font-size: 11px; font-weight: 700; letter-spacing: .04em; text-transform: uppercase; } .ls button.own:not(.on) { font-weight: 600; } .me { flex: none; padding: 1px 7px; border-radius: 999px; background: var(--sel); color: var(--sel-fg); font-size: 10.5px; font-weight: 650; } .ls .on .me { background: color-mix(in srgb, currentColor 16%, transparent); color: inherit; }
  .ow { margin-left: 6px; color: var(--text-4); font-size: 11.5px; } .ls .on .ow { color: inherit; opacity: .75; }
  .find { display: flex; padding: 0 10px 6px; } .find > :global(*) { flex: 1; min-width: 0; } .ls { flex: 1; min-height: 0; overflow-y: auto; padding: 0 6px 8px; } .ls button { display: flex; align-items: center; gap: 8px; width: 100%; height: 32px; padding: 0 8px 0 10px; border: 0; border-radius: 10px; background: none; color: var(--text-1); font: inherit; text-align: left; cursor: pointer; } .ls button:hover { background: var(--wash-2); } .ls button.on { background: var(--sel); color: var(--sel-fg); } .ls span { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } u { flex: none; width: 9px; height: 9px; border-radius: 3px; } .ls b { flex: none; color: var(--text-3); font-weight: 640; font-variant-numeric: tabular-nums; } .ls .on b { color: inherit; } em { flex: none; display: inline-flex; align-items: center; justify-content: center; min-width: 18px; height: 18px; padding: 0 5px; border-radius: 999px; background: color-mix(in srgb, var(--error) 13%, transparent); color: var(--error); font-size: 11px; font-style: normal; font-weight: 700; line-height: 1; } .ls :global(svg) { flex: none; color: var(--success); }
  .bar { display: flex; align-items: center; flex-wrap: wrap; gap: 6px 10px; padding: 2px 14px 4px; } .all { display: inline-flex; align-items: center; gap: 6px; height: 30px; padding: 0 13px; border: 0; border-radius: 999px; background: var(--mark); color: var(--mark-fg); font: inherit; font-size: 12.5px; font-weight: 640; cursor: pointer; } .late { color: var(--error); font-weight: 600; } p { padding: 8px 12px; margin: 0; color: var(--text-4); }
  @media (max-width: 1180px) { .steps { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); } nav { max-height: 300px; } nav:nth-child(2) { border-right: 0; } section { grid-column: 1 / -1; border-top: 1px solid var(--line-soft); } }
  @media (max-width: 640px) { .steps { display: block; } nav { max-height: 220px; border-right: 0; border-bottom: 1px solid var(--line-soft); } .ls button { height: 40px; } }
</style>

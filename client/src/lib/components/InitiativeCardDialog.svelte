<script lang="ts" module>
  export type CardTab = 'swcis' | 'rows' | 'crews' | 'overdue';
</script>

<script lang="ts">
  // A board card's numbers, opened in place: every SWCI, every row, the crews behind them (change them here),
  // and what is overdue. The lists are the app's DataGrid: virtual scroll for thousands of rows, sort, filter,
  // copy and CSV export. Nothing here needs a trip to another screen.
  import DataGrid from './DataGrid.svelte';
  import Icon from './Icon.svelte';
  import Modal from './Modal.svelte';
  import Select from './Select.svelte';
  import WorkItemDialog from './WorkItemDialog.svelte';
  import { api, ApiError } from '$lib/api';
  import { glide } from '$lib/glide';
  import { STAGE, STAGES } from '$lib/explorer';
  import { CREW_ROLE } from '$lib/crews.svelte';
  import { fmtDate } from '$lib/format';
  import type { GridColumn } from '$lib/grid';
  import type { MenuItem } from '$lib/menu.svelte';
  import { searchPeople, session, userOptions } from '$lib/session.svelte';
  import { toast } from '$lib/toast.svelte';

  interface Line { id: number; item: string; detail: string; stage: string; due_date: string | null; overdue: boolean; lead: string | null; lead_name: string | null; work_id: number | null }
  interface App { id: number; swci: string; name: string; stream_id: number | null }
  interface Swci { application: App; crew_id: number | null; crew: string | null; leads: string[];
    rows: number; stages: Record<string, number>; overdue: number; next_due: string | null; items: Line[] }
  interface Member { user_id: string; role: 'crew_lead' | 'member'; display_name: string }
  interface Crew { id: number; stream_id: number; stream_name: string | null; name: string; color: string | null; active: boolean; email: string | null;
    members: Member[]; can_manage: boolean; swci_count: number; swcis: number[]; rows: number; overdue: number }
  interface Card { swcis: Swci[]; crews: Crew[]; no_crew: number[]; can_manage_crews: boolean; new_crew_streams: number[] }
  /** One row of the initiative, with its SWCI and crew, for the Rows and Overdue grids. */
  interface Row extends Line { application: App; crew: string | null; crew_id: number | null; days: number | null }

  let { ini, tab: start = 'swcis', onclose, onchanged }: {
    ini: { id: number; name: string; color: string }; tab?: CardTab; onclose: () => void; onchanged?: () => void;
  } = $props();

  // svelte-ignore state_referenced_locally
  let tab = $state<CardTab>(start);
  let d = $state<Card | null>(null);
  let error = $state('');
  let busy = $state(false);
  let workId = $state<number | null>(null);
  let selected = $state<(string | number)[]>([]);

  async function load() {
    try { d = await api.get<Card>(`/api/v1/initiatives/${ini.id}/card`); error = ''; }
    catch (e) { error = e instanceof ApiError ? e.message : String(e); }
  }
  $effect(() => { load(); });
  async function changed() { await load(); onchanged?.(); }

  const DAY = 86400000;
  const today = new Date(new Date().toISOString().slice(0, 10) + 'T00:00:00Z').getTime();
  const appById = $derived(new Map((d?.swcis ?? []).map((s) => [s.application.id, s])));
  const crewById = $derived(new Map((d?.crews ?? []).map((c) => [c.id, c])));
  const allRows = $derived<Row[]>((d?.swcis ?? []).flatMap((s) => s.items.map((x) => ({
    ...x, application: s.application, crew: s.crew, crew_id: s.crew_id,
    days: x.overdue && x.due_date ? Math.round((today - new Date(x.due_date + 'T00:00:00Z').getTime()) / DAY) : null }))));

  // ── narrowing: one SWCI, one crew, or no crew (from a crew card, or opening a SWCI) ─────
  type Focus = { kind: 'swci' | 'crew' | 'nocrew'; id: number | null; label: string };
  let focus = $state<Focus | null>(null);
  const fits = (crewId: number | null, appId: number) => !focus ? true
    : focus.kind === 'swci' ? appId === focus.id : focus.kind === 'crew' ? crewId === focus.id : !crewId;
  const swcis = $derived((d?.swcis ?? []).filter((s) => fits(s.crew_id, s.application.id)));
  const rows = $derived(allRows.filter((r) => fits(r.crew_id, r.application.id)));
  const late = $derived(rows.filter((r) => r.overdue).sort((a, b) => (b.days ?? 0) - (a.days ?? 0)));
  const lateTotal = $derived(allRows.filter((r) => r.overdue).length);
  function go(t: CardTab, f: Focus | null = focus) { focus = f; tab = t; selected = []; }

  // ── grids ───────────────────────────────────────────────────────
  const stageCols = STAGES.map((s): GridColumn<Swci> => ({ key: 'st.' + s.value, label: s.label, width: 96, align: 'right', value: (r) => r.stages[s.value] ?? 0 }));
  const pctDone = (s: Swci) => (s.rows ? Math.round(100 * (s.stages.done ?? 0) / s.rows) : 0);
  const swciCols: GridColumn<Swci>[] = [
    { key: 'swci', label: 'SWCI', width: 110, value: (r) => r.application.swci },
    { key: 'name', label: 'Name', width: 200, value: (r) => r.application.name },
    { key: 'crew', label: 'Crew', width: 140, value: (r) => r.crew ?? '', text: (r) => r.crew ?? 'No crew' },
    { key: 'leads', label: 'Leads', width: 190, value: (r) => r.leads.join(', ') },
    { key: 'rows', label: 'Rows', width: 70, align: 'right' },
    { key: 'done', label: 'Done', width: 130, value: pctDone, text: (r) => `${pctDone(r)}%` },
    { key: 'overdue', label: 'Overdue', width: 84, align: 'right' },
    { key: 'next_due', label: 'Next due', width: 108, text: (r) => (r.next_due ? fmtDate(r.next_due) : '') },
    ...stageCols,
  ];
  const rowCols: GridColumn<Row>[] = [
    { key: 'swci', label: 'SWCI', width: 110, value: (r) => r.application.swci },
    { key: 'item', label: 'Row', width: 170 },
    { key: 'detail', label: 'Details', width: 200 },
    { key: 'crew', label: 'Crew', width: 130, value: (r) => r.crew ?? '', text: (r) => r.crew ?? 'No crew' },
    { key: 'lead', label: 'Lead', width: 140, value: (r) => r.lead_name ?? '', text: (r) => r.lead_name ?? '' },
    { key: 'stage', label: 'Stage', width: 140, value: (r) => STAGES.findIndex((s) => s.value === r.stage), text: (r) => STAGE[r.stage]?.label ?? r.stage },
    { key: 'due_date', label: 'Due', width: 108, text: (r) => (r.due_date ? fmtDate(r.due_date) : '') },
    { key: 'days', label: 'Days late', width: 90, align: 'right', text: (r) => (r.days ? String(r.days) : '') },
  ];
  const openRow = (r: Row) => { if (r.work_id) workId = r.work_id; else toast(`${r.item} isn't prioritised yet: prioritise it from the initiative or Explorer.`, 'info', 4000); };
  const rowMenu = (r: Row): MenuItem[] => [
    { label: 'Open', icon: 'external', disabled: !r.work_id, act: () => openRow(r) },
    { label: `Only ${r.application.swci}`, icon: 'filter', act: () => go(tab, { kind: 'swci', id: r.application.id, label: r.application.swci }) },
    { label: `Open ${r.application.swci}'s work`, icon: 'search', act: () => { location.href = `/work/${r.application.id}`; } },
  ];

  // ── crew changes ─────────────────────────────────────────────────
  const manageable = $derived((d?.crews ?? []).filter((c) => c.active && c.can_manage));
  const crewsFor = (streamIds: Set<number | null>) => manageable.filter((c) => streamIds.size === 1 && streamIds.has(c.stream_id));
  async function moveTo(apps: Swci[], target: number | null) {
    const todo = apps.filter((s) => s.crew_id !== target);
    if (!todo.length) return;
    busy = true;
    try {
      if (target) {
        const r = await api.put<{ changed: number }>(`/api/v1/crews/${target}/swcis`, { application_ids: todo.map((s) => s.application.id), mode: 'add' });
        toast(`${r.changed} ${r.changed === 1 ? 'SWCI' : 'SWCIs'} put in ${crewById.get(target)?.name}`, 'ok', 2400);
      } else {
        const byCrew = new Map<number, number[]>();
        for (const s of todo) if (s.crew_id) byCrew.set(s.crew_id, [...(byCrew.get(s.crew_id) ?? []), s.application.id]);
        for (const [cid, ids] of byCrew) await api.put(`/api/v1/crews/${cid}/swcis`, { application_ids: ids, mode: 'remove' });
        toast(`${todo.length} ${todo.length === 1 ? 'SWCI' : 'SWCIs'} taken out of their crew`, 'ok', 2400);
      }
      selected = []; await changed();
    } catch (e) { toast(e instanceof ApiError ? e.message : String(e), 'error'); } finally { busy = false; }
  }
  const picked = $derived(selected.map((k) => appById.get(Number(k))).filter(Boolean) as Swci[]);
  const pickedCrews = $derived(crewsFor(new Set(picked.map((s) => s.application.stream_id))));
  const swciMenu = (s: Swci): MenuItem[] => {
    const choices = crewsFor(new Set([s.application.stream_id]));
    return [
      { label: 'Show its rows', icon: 'list', act: () => go('rows', { kind: 'swci', id: s.application.id, label: s.application.swci }) },
      ...(choices.length ? [{ label: 'Put in crew', icon: 'team', items: choices.map((c) => ({ label: c.name, checked: c.id === s.crew_id, act: () => moveTo([s], c.id) })) }] : []),
      ...(s.crew_id && crewById.get(s.crew_id)?.can_manage ? [{ label: `Take out of ${s.crew}`, icon: 'x', act: () => moveTo([s], null) }] : []),
      { label: `Open ${s.application.swci}'s work`, icon: 'search', sep: true, act: () => { location.href = `/work/${s.application.id}`; } },
    ];
  };

  let adding = $state<number | null>(null);
  let pick = $state<string | null>(null);
  let role = $state<'crew_lead' | 'member'>('member');
  function startAdd(c: Crew) { adding = c.id; pick = null; role = c.members.some((m) => m.role === 'crew_lead') ? 'member' : 'crew_lead'; }
  async function addPerson(c: Crew) {
    if (!pick) return;
    busy = true;
    try {
      await api.post(`/api/v1/crews/${c.id}/members`, { user_id: pick, role });
      toast(`Added to ${c.name} as ${CREW_ROLE[role].toLowerCase()}`, 'ok', 2200);
      adding = null; await changed();
    } catch (e) { toast(e instanceof ApiError ? e.message : String(e), 'error'); } finally { busy = false; }
  }
  async function setRole(c: Crew, m: Member) {
    const to = m.role === 'crew_lead' ? 'member' : 'crew_lead';
    try { await api.post(`/api/v1/crews/${c.id}/members`, { user_id: m.user_id, role: to }); toast(`${m.display_name} is now ${CREW_ROLE[to].toLowerCase()}`, 'ok', 2000); await changed(); }
    catch (e) { toast(e instanceof ApiError ? e.message : String(e), 'error'); }
  }
  async function dropPerson(c: Crew, m: Member) {
    try { await api.del(`/api/v1/crews/${c.id}/members/${encodeURIComponent(m.user_id)}`); toast(`${m.display_name} removed from ${c.name}`, 'ok', 2000); await changed(); }
    catch (e) { toast(e instanceof ApiError ? e.message : String(e), 'error'); }
  }
  const personOpts = (c: Crew) => userOptions().filter((o) => !c.members.some((m) => m.user_id === o.value.toLowerCase()));

  let newName = $state('');
  let newStream = $state<string | null>(null);
  let making = $state(false);
  const streamLabel = (id: number) => session.me?.streams?.find((s) => s.id === id)?.name ?? `Stream ${id}`;
  async function createCrew() {
    const sid = d?.new_crew_streams.length === 1 ? d.new_crew_streams[0] : Number(newStream);
    if (!newName.trim() || !sid) return;
    busy = true;
    try {
      const c = await api.post<{ name: string }>('/api/v1/crews', { stream_id: sid, name: newName.trim() });
      toast(`${c.name} created. Tick SWCIs on the SWCIs tab and put them in it.`, 'ok', 3200);
      newName = ''; making = false; await changed();
    } catch (e) { toast(e instanceof ApiError ? e.message : String(e), 'error'); } finally { busy = false; }
  }

  const CHIPS = 12;
  const plural = (n: number, one: string, many = one + 's') => `${n} ${n === 1 ? one : many}`;
  const totalRows = $derived(allRows.length);
  const title = $derived({ swcis: 'SWCIs', rows: 'Rows', crews: 'Crews', overdue: 'Overdue' }[tab]);
  const H = 'min(58vh, 560px)';
</script>

<Modal title="{ini.name} · {title}" feature="Initiative card · {title}" {onclose} width={1180}>
  <div class="top">
    <div class="seg" use:glide role="tablist" aria-label="What to show">
      <button type="button" role="tab" class:on={tab === 'swcis'} aria-selected={tab === 'swcis'} onclick={() => go('swcis')}>SWCIs <b>{d ? swcis.length : '…'}</b></button>
      <button type="button" role="tab" class:on={tab === 'rows'} aria-selected={tab === 'rows'} onclick={() => go('rows')}>Rows <b>{d ? rows.length : '…'}</b></button>
      <button type="button" role="tab" class:on={tab === 'crews'} aria-selected={tab === 'crews'} onclick={() => go('crews', null)}>Crews <b>{d ? d.crews.filter((c) => c.swcis.length).length : '…'}</b></button>
      <button type="button" role="tab" class="toned" class:on={tab === 'overdue'} style="--c:var(--error)" aria-selected={tab === 'overdue'} onclick={() => go('overdue')}><i class="dot"></i>Overdue <b>{d ? late.length : '…'}</b></button>
    </div>
    {#if focus && tab !== 'crews'}<span class="focus">{focus.kind === 'swci' ? 'SWCI' : focus.kind === 'crew' ? 'Crew' : ''} <b>{focus.label}</b>
      <button aria-label="Show everything" title="Show everything" onclick={() => (focus = null)}><Icon name="x" size={12} /></button></span>{/if}
    <span class="sum">{#if d}{plural(totalRows, 'row')} across {plural(d.swcis.length, 'SWCI')}{#if lateTotal} · <span class="od">{lateTotal} overdue</span>{/if}{/if}</span>
  </div>

  {#if error}<div class="empty"><strong>Couldn't load this initiative</strong>{error}<button class="btn sm" onclick={load}>Retry</button></div>
  {:else if !d}<div class="skeleton" style="height:420px"></div>
  {:else if tab === 'swcis'}
    <DataGrid rows={swcis} columns={swciCols} rowKey={(r) => r.application.id} selectable={d.can_manage_crews} bind:selected height={H} fullscreen={false}
      storageKey="card-swcis" exportName="{ini.name} SWCIs" title="SWCIs" countLabel="SWCIs" rowMenu={swciMenu}
      onrowopen={(s) => go('rows', { kind: 'swci', id: s.application.id, label: s.application.swci })}>
      {#snippet toolbar()}
        {#if picked.length}
          {#if pickedCrews.length}<div class="w"><Select size="sm" value={null} disabled={busy} options={pickedCrews.map((c) => ({ value: String(c.id), label: c.name }))}
            placeholder="Put {picked.length} in crew…" onchange={(v) => v && moveTo(picked, Number(v))} /></div>
          {:else}<span class="hint">{new Set(picked.map((s) => s.application.stream_id)).size > 1 ? 'Pick SWCIs of one stream to move them' : 'No crew you can put these in'}</span>{/if}
          {#if picked.some((s) => s.crew_id && crewById.get(s.crew_id)?.can_manage)}<button class="btn sm" disabled={busy} onclick={() => moveTo(picked, null)}>Take out of crew</button>{/if}
        {:else}<span class="hint">Double-click a SWCI for its rows · right-click for more</span>{/if}
      {/snippet}
      {#snippet cell(r: Swci, c: GridColumn<Swci>)}
        {#if c.key === 'swci'}<span class="mono code">{r.application.swci}</span>
        {:else if c.key === 'crew'}{#if r.crew}{r.crew}{:else}<span class="muted">No crew</span>{/if}
        {:else if c.key === 'done'}<span class="pc"><span class="bar">{#each STAGES as s}{#if r.stages[s.value]}<i style="flex:{r.stages[s.value]};background:{s.color}" title="{r.stages[s.value]} {s.label}"></i>{/if}{/each}</span><b>{pctDone(r)}%</b></span>
        {:else if c.key === 'overdue'}{#if r.overdue}<span class="od">{r.overdue}</span>{:else}<span class="muted">–</span>{/if}
        {:else if c.key === 'next_due'}{r.next_due ? fmtDate(r.next_due) : ''}
        {:else if c.key.startsWith('st.')}{@const n = r.stages[c.key.slice(3)] ?? 0}{#if n}{n}{:else}<span class="muted">–</span>{/if}
        {:else}{c.text ? c.text(r) : (c.value ? c.value(r) : (r as any)[c.key]) ?? ''}{/if}
      {/snippet}
      {#snippet empty()}<div class="empty"><strong>No SWCIs{focus ? ' here' : ' yet'}</strong>{focus ? '' : 'Rows you add name their SWCI; they show up here.'}</div>{/snippet}
    </DataGrid>
  {:else if tab === 'rows' || tab === 'overdue'}
    <DataGrid rows={tab === 'rows' ? rows : late} columns={rowCols} rowKey={(r) => r.id} height={H} fullscreen={false}
      storageKey="card-rows" exportName="{ini.name} {tab === 'rows' ? 'rows' : 'overdue'}" title={tab === 'rows' ? 'Rows' : 'Overdue'} countLabel="rows"
      onrowopen={openRow} {rowMenu} rowClass={(r) => (r.overdue && tab === 'rows' ? 'late' : '')}>
      {#snippet toolbar()}<span class="hint">Double-click a prioritised row to open it</span>{/snippet}
      {#snippet cell(r: Row, c: GridColumn<Row>)}
        {#if c.key === 'swci'}<span class="mono code" title={r.application.name}>{r.application.swci}</span>
        {:else if c.key === 'crew'}{#if r.crew}{r.crew}{:else}<span class="muted">No crew</span>{/if}
        {:else if c.key === 'lead'}{#if r.lead_name}{r.lead_name}{:else}<span class="muted">Nobody</span>{/if}
        {:else if c.key === 'stage'}<span class="st"><i style="background:{STAGE[r.stage]?.color}"></i>{STAGE[r.stage]?.label ?? r.stage}</span>
        {:else if c.key === 'due_date'}<span class:od={r.overdue}>{r.due_date ? fmtDate(r.due_date) : ''}</span>
        {:else if c.key === 'days'}{#if r.days}<b class="od">{r.days}d</b>{/if}
        {:else}{c.text ? c.text(r) : (r as any)[c.key] ?? ''}{/if}
      {/snippet}
      {#snippet empty()}{#if tab === 'overdue'}<div class="empty"><span class="ok"><Icon name="check" size={18} /></span><strong>Nothing overdue</strong>Every open row is within its date.</div>
        {:else}<div class="empty"><strong>No rows{focus ? ' here' : ' yet'}</strong></div>{/if}{/snippet}
    </DataGrid>
  {:else}
    <div class="crews" style="max-height:{H}">
      {#each d.crews as c (c.id)}
        <section class="cr" class:idle={!c.swcis.length}>
          <header>
            <i class="cdot" style="background:{c.color ?? 'var(--text-4)'}"></i><h4>{c.name}</h4>
            {#if c.stream_name && d.new_crew_streams.length > 1}<span class="muted">{c.stream_name}</span>{/if}
            {#if !c.active}<em class="tag">Inactive</em>{/if}
            <span class="nums">
              <button class="lk" disabled={!c.swcis.length} onclick={() => go('swcis', { kind: 'crew', id: c.id, label: c.name })}><b>{c.swcis.length}</b> {c.swcis.length === 1 ? 'SWCI' : 'SWCIs'}</button>
              <button class="lk" disabled={!c.rows} onclick={() => go('rows', { kind: 'crew', id: c.id, label: c.name })}><b>{c.rows}</b> {c.rows === 1 ? 'row' : 'rows'}</button>
              {#if c.overdue}<button class="lk od" onclick={() => go('overdue', { kind: 'crew', id: c.id, label: c.name })}><b>{c.overdue}</b> overdue</button>{/if}
            </span>
          </header>
          <div class="ppl">
            {#each c.members as m (m.user_id)}
              <span class="who" class:lead={m.role === 'crew_lead'}>{#if m.role === 'crew_lead'}<Icon name="award" size={13} />{/if}{m.display_name}<small>{CREW_ROLE[m.role]}</small>
                {#if c.can_manage}<button title={m.role === 'crew_lead' ? 'Make member' : 'Make crew lead'} aria-label="Change role of {m.display_name}" onclick={() => setRole(c, m)}><Icon name="refresh" size={12} /></button>
                  <button title="Remove" aria-label="Remove {m.display_name}" onclick={() => dropPerson(c, m)}><Icon name="x" size={12} /></button>{/if}</span>
            {:else}<span class="muted">Nobody in this crew yet.</span>{/each}
            {#if c.can_manage && adding !== c.id}<button class="btn ghost sm" onclick={() => startAdd(c)}><Icon name="plus" size={12} />Person</button>{/if}
          </div>
          {#if adding === c.id}
            <div class="add">
              <div class="grow"><Select size="sm" bind:value={pick} options={personOpts(c)} remoteSearch={searchPeople} allowCustom autoOpen placeholder="Find a person…" /></div>
              <div class="seg mini" role="radiogroup" aria-label="Role">{#each ['crew_lead', 'member'] as r}<button type="button" role="radio" aria-checked={role === r} class:on={role === r} onclick={() => (role = r as typeof role)}>{CREW_ROLE[r]}</button>{/each}</div>
              <button class="btn primary sm" disabled={!pick || busy} onclick={() => addPerson(c)}>Add</button>
              <button class="btn ghost sm" onclick={() => (adding = null)}>Cancel</button>
            </div>
          {/if}
          {#if c.swcis.length}
            <div class="apps">
              {#each c.swcis.slice(0, CHIPS) as a}{@const s = appById.get(a)}{#if s}<span class="app" title={s.application.name}><span class="mono">{s.application.swci}</span>{plural(s.rows, 'row')}{#if s.overdue}<b class="od">· {s.overdue} late</b>{/if}
                {#if c.can_manage}<button title="Take out of {c.name}" aria-label="Take {s.application.swci} out of {c.name}" onclick={() => moveTo([s], null)}><Icon name="x" size={12} /></button>{/if}</span>{/if}{/each}
              {#if c.swcis.length > CHIPS}<button class="btn ghost sm" onclick={() => go('swcis', { kind: 'crew', id: c.id, label: c.name })}>+{c.swcis.length - CHIPS} more</button>{/if}
            </div>
          {/if}
        </section>
      {/each}
      {#if d.no_crew.length}
        <section class="cr none">
          <header><i class="cdot"></i><h4>No crew</h4>
            <span class="nums"><button class="lk" onclick={() => go('swcis', { kind: 'nocrew', id: null, label: 'No crew' })}><b>{d.no_crew.length}</b> {d.no_crew.length === 1 ? 'SWCI' : 'SWCIs'}</button></span></header>
          <div class="apps">
            {#each d.no_crew.slice(0, CHIPS) as a}{@const s = appById.get(a)}{#if s}<span class="app plain" title={s.application.name}><span class="mono">{s.application.swci}</span>{plural(s.rows, 'row')}</span>{/if}{/each}
            {#if d.no_crew.length > CHIPS}<span class="muted">+{d.no_crew.length - CHIPS} more</span>{/if}
          </div>
          {#if manageable.length}<button class="btn sm primary as" onclick={() => go('swcis', { kind: 'nocrew', id: null, label: 'No crew' })}><Icon name="team" size={13} />Give them a crew</button>{/if}
        </section>
      {/if}
      {#if !d.crews.length && !d.no_crew.length}<div class="empty"><strong>No crews in these streams yet</strong></div>{/if}
      {#if d.new_crew_streams.length}
        {#if making}
          <div class="add newc">
            {#if d.new_crew_streams.length > 1}<div class="w"><Select size="sm" bind:value={newStream} options={d.new_crew_streams.map((s) => ({ value: String(s), label: streamLabel(s) }))} placeholder="Stream…" /></div>{/if}
            <input class="grow" bind:value={newName} maxlength="120" placeholder="Crew name, e.g. Linux hosts" onkeydown={(e) => e.key === 'Enter' && createCrew()} />
            <button class="btn primary sm" disabled={busy || !newName.trim() || (d.new_crew_streams.length > 1 && !newStream)} onclick={createCrew}>Create</button>
            <button class="btn ghost sm" onclick={() => (making = false)}>Cancel</button>
          </div>
        {:else}<button class="btn sm newbtn" onclick={() => (making = true)}><Icon name="plus" size={12} />New crew</button>{/if}
      {/if}
    </div>
  {/if}

  {#snippet footer()}
    <a class="btn ghost sm" href="/initiatives/{ini.id}" onclick={onclose}><Icon name="external" size={12} />Open initiative</a>
    <a class="btn ghost sm" href="/explorer?ini={ini.id}" onclick={onclose}><Icon name="search" size={12} />Explorer</a>
    <span class="spacer"></span>
    <button class="btn" onclick={onclose}>Close</button>
  {/snippet}
</Modal>

{#if workId !== null}<WorkItemDialog id={workId} onclose={() => (workId = null)} onchanged={changed} />{/if}

<style>
  .top { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 10px; }
  .top .seg button { font-size: var(--text-md); }
  .sum { margin-left: auto; color: var(--text-3); font-size: var(--text-md); }
  .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--c); }
  .focus { display: inline-flex; align-items: center; gap: 6px; height: 28px; padding: 0 4px 0 11px; border-radius: 999px; background: var(--sel); color: var(--sel-fg); font-size: var(--text-md); }
  .focus button { display: grid; place-items: center; width: 22px; height: 22px; padding: 0; border: 0; border-radius: 50%; background: none; color: inherit; cursor: pointer; }
  .focus button:hover { background: color-mix(in srgb, var(--sel-fg) 14%, transparent); }
  .hint { color: var(--text-4); font-size: var(--text-sm); }
  .w { width: 220px; }
  .od { color: var(--error); font-weight: 650; }
  .code { color: var(--accent); font-weight: 650; }
  .pc { display: flex; align-items: center; gap: 8px; width: 100%; } .pc b { min-width: 34px; text-align: right; font-variant-numeric: tabular-nums; font-weight: 600; }
  .bar { flex: 1; display: flex; gap: 1px; height: 6px; border-radius: 6px; overflow: hidden; background: var(--bg-3); } .bar i { min-width: 3px; }
  .st { display: inline-flex; align-items: center; gap: 6px; } .st i { width: 8px; height: 8px; border-radius: 50%; flex: none; }
  :global(.late) .code { color: var(--error); }
  .crews { display: flex; flex-direction: column; gap: 8px; overflow: auto; font-size: var(--text-md); }
  .cr { display: flex; flex-direction: column; gap: 9px; padding: 12px 14px; border-radius: 12px; background: var(--wash-2); } .cr.idle { opacity: .78; }
  .cr header { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; } .cr h4 { margin: 0; font-size: 14px; }
  .cdot { width: 10px; height: 10px; border-radius: 50%; background: var(--text-4); flex: none; }
  .tag { padding: 1px 7px; border-radius: 999px; background: var(--wash); color: var(--text-3); font-style: normal; font-size: 11px; font-weight: 650; }
  .nums { display: flex; gap: 4px; margin-left: auto; }
  .lk { height: 26px; padding: 0 9px; border: 0; border-radius: 8px; background: none; color: var(--text-3); font: inherit; cursor: pointer; } .lk b { color: var(--text-1); }
  .lk:hover:not(:disabled) { background: var(--sel); color: var(--sel-fg); } .lk:disabled { cursor: default; } .lk.od, .lk.od b { color: var(--error); }
  .ppl, .apps { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
  .who, .app { display: inline-flex; align-items: center; gap: 6px; height: 28px; padding: 0 4px 0 10px; border-radius: 999px; background: var(--bg-elev); }
  .app.plain { padding-right: 10px; }
  .who small { color: var(--text-4); font-size: var(--text-sm); } .who.lead { font-weight: 650; } .who.lead :global(svg) { color: var(--mark, var(--accent)); }
  .who button, .app button { display: grid; place-items: center; width: 22px; height: 22px; padding: 0; border: 0; border-radius: 50%; background: none; color: var(--text-4); cursor: pointer; }
  .who button:hover, .app button:hover { background: var(--wash); color: var(--text-1); }
  .app .mono { color: var(--accent); font-weight: 650; } .app b.od { font-weight: 600; }
  .as { align-self: flex-start; }
  .add { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; } .add .grow { flex: 1; min-width: 200px; }
  .seg.mini button { height: 26px; font-size: var(--text-sm); }
  .newbtn { align-self: flex-start; } .newc input { height: 30px; }
  .empty { display: flex; flex-direction: column; align-items: center; gap: 6px; padding: 40px 16px; color: var(--text-3); text-align: center; font-size: var(--text-md); } .empty strong { color: var(--text-1); }
  .ok { display: grid; place-items: center; width: 36px; height: 36px; border-radius: 12px; background: var(--success-soft); color: var(--success); }
  .spacer { flex: 1; }
  @media (max-width: 760px) { .sum { width: 100%; margin-left: 0; } }
</style>

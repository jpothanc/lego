<script lang="ts">
  import { onLive } from '$lib/live.svelte';
  // Crews: how a crew's SWCIs are doing, the Crew access level's home. Items open in the same dialog as everywhere,
  // with whatever the person may do to them (Crew access works as risk team in their crews' streams).
  import { goto } from '$app/navigation';
  import { page } from '$app/state';
  import { api, ApiError } from '$lib/api';
  import type { Crew } from '$lib/crews.svelte';
  import { crewLeads } from '$lib/crews.svelte';
  import DataGrid from '$lib/components/DataGrid.svelte';
  import Icon from '$lib/components/Icon.svelte';
  import Kpi from '$lib/components/Kpi.svelte';
  import WorkItemDialog from '$lib/components/WorkItemDialog.svelte';
  import Select from '$lib/components/Select.svelte';
  import WorkList from '$lib/components/WorkList.svelte';
  import ScoreMark from '$lib/components/ScoreMark.svelte';
  import { glide } from '$lib/glide';
  import TowerHome from '$lib/components/TowerHome.svelte';
  import { fmtDate } from '$lib/format';
  import type { GridColumn } from '$lib/grid';
  import { isCrew, isSwciLead, session } from '$lib/session.svelte';
  import type { IniRow, WorkItem } from '$lib/work';

  interface SwciRow {
    id: number; swci: string; name: string; crew_id: number; stream_id: number; lead: string | null; lead_name: string | null; todo: number; open: number;
    to_accept: number; in_progress: number; blocked: number; to_sign: number; overdue: number; done: number; next_due: string | null;
  }
  interface Progress { crews: Crew[]; crew: number | null; swcis: SwciRow[]; initiatives: IniRow[]; items: WorkItem[]; truncated: boolean; done_days: number }

  // Your own crew first: with one crew of your own, the screen opens on it (?crew=all shows every crew you can see).
  const ownOne = $derived(session.me?.crews?.length === 1 ? session.me.crews[0].id : null);
  const crewRaw = $derived(page.url.searchParams.get('crew'));
  const crewAsked = $derived(crewRaw === 'all' ? null : Number(crewRaw) || ownOne);
  const tab = $derived(page.url.searchParams.get('tab') ?? 'tower');
  const showAsked = $derived(page.url.searchParams.get('show') ?? 'open');
  const swciAsked = $derived(page.url.searchParams.get('swci'));
  const iniAsked = $derived(page.url.searchParams.get('ini'));

  let d = $state<Progress | null>(null);
  let error = $state<string | null>(null);
  let ms = $state<number | null>(null);
  async function load() {
    error = null;
    const t = performance.now();
    try { d = await api.get<Progress>('/api/v1/crews/progress' + (crewAsked ? `?crew=${crewAsked}` : '')); ms = Math.round(performance.now() - t); }
    catch (e) { error = e instanceof ApiError ? e.message : String(e); }
  }
  $effect(() => { void crewAsked; if (session.me) load(); });
  // Something new arrived (live updates): reload at once.
  $effect(() => onLive(() => load()));

  function go(p: Record<string, string | number | null>) {
    const u = new URL(page.url);
    for (const [k, v] of Object.entries(p)) v === null || v === '' ? u.searchParams.delete(k) : u.searchParams.set(k, String(v));
    goto(u.pathname + u.search, { keepFocus: true, noScroll: true });
  }
  function link(p: Record<string, string | number | null>) {
    const u = new URL(page.url);
    for (const [k, v] of Object.entries(p)) v === null || v === '' ? u.searchParams.delete(k) : u.searchParams.set(k, String(v));
    return u.pathname + u.search;
  }
  const showHref = (k: string) => link({ tab: 'work', show: k, swci: null, ini: null });
  const show = (k: string, extra: Record<string, string | number | null> = {}) => go({ tab: 'work', show: k, swci: null, ini: null, ...extra });

  const crews = $derived(d?.crews ?? []);
  const one = $derived(crews.find((c) => c.id === crewAsked) ?? (crews.length === 1 ? crews[0] : null));
  const many = $derived(crews.length > 1);
  const crewName = $derived(new Map(crews.map((c) => [c.id, c.name])));
  const sum = (k: keyof SwciRow) => (d?.swcis ?? []).reduce((n, r) => n + (Number(r[k]) || 0), 0);
  const crewOpts = $derived([{ value: '', label: 'All crews', hint: undefined as string | undefined },
    ...crews.toSorted((a, b) => Number(!!b.my_role) - Number(!!a.my_role)).map((c) => ({ value: String(c.id), label: c.name,
      hint: c.my_role ? `Yours · ${c.my_role === 'crew_lead' ? 'Crew lead' : 'Member'}` : c.stream_name ?? undefined }))]);

  const SHOWS: Record<string, string> = { to_accept: 'new', in_progress: 'open', blocked: 'blocked', to_sign: 'sign', overdue: 'late', done: 'done' };
  const NUMS = (w = 110) => [
    { key: 'todo', label: 'To prioritise', width: 115, align: 'right' as const },
    { key: 'to_accept', label: 'Not started', width: w, align: 'right' as const },
    { key: 'in_progress', label: 'In progress', width: w, align: 'right' as const },
    { key: 'blocked', label: 'Blocked', width: 90, align: 'right' as const },
    { key: 'to_sign', label: 'Finished, to check', width: 140, align: 'right' as const },
    { key: 'overdue', label: 'Overdue', width: 90, align: 'right' as const },
    { key: 'done', label: 'Done · 90 days', width: 120, align: 'right' as const },
    { key: 'next_due', label: 'Next due', width: 110 },
  ];
  const swciCols = $derived<GridColumn<SwciRow>[]>([
    { key: 'swci', label: 'SWCI', width: 120 },
    { key: 'name', label: 'Name', width: 220 },
    ...(!one && many ? [{ key: 'crew', label: 'Crew', width: 150, value: (r: SwciRow) => crewName.get(r.crew_id) ?? '', text: (r: SwciRow) => crewName.get(r.crew_id) ?? '' }] : []),
    { key: 'lead', label: 'SWCI lead', width: 160, value: (r) => r.lead_name ?? '', text: (r) => r.lead_name ?? '' },
    ...NUMS(),
  ]);
  const iniCols = $derived<GridColumn<IniRow>[]>([
    { key: 'name', label: 'Initiative', width: 240 },
    { key: 'swcis', label: 'SWCIs', width: 80, align: 'right' as const },
    ...NUMS(),
    { key: 'target_date', label: 'Target', width: 110 },
  ]);
  let openId = $state<number | null>(null);

  // Scorecard: this quarter so far and the last one, per SWCI. No ranking, as for SWCI leads.
  interface ScoreRow { application: { id: number; swci: string; name: string }; crew_id: number | null; lead: { display_name: string } | null;
    score: number | null; grade: string | null; items: number; late: number; previous: number | null }
  let sc = $state<{ period: { label: string; min_items?: number }; items: ScoreRow[] } | null>(null);
  let scErr = $state<string | null>(null);
  $effect(() => {
    if (tab !== 'scores' || !session.me) return;
    const want = crewAsked;
    sc = null; scErr = null;
    api.get<typeof sc>('/api/v1/crews/scores' + (want ? `?crew=${want}` : '')).then((x) => { if (want === crewAsked) sc = x; })
      .catch((e) => (scErr = e instanceof ApiError ? e.message : String(e)));
  });
  const scoreCols = $derived<GridColumn<ScoreRow>[]>([
    { key: 'swci', label: 'SWCI', width: 120, value: (r) => r.application.swci, text: (r) => r.application.swci },
    { key: 'name', label: 'Name', width: 220, value: (r) => r.application.name, text: (r) => r.application.name },
    ...(!one && many ? [{ key: 'crew', label: 'Crew', width: 150, value: (r: ScoreRow) => crewName.get(r.crew_id ?? -1) ?? '', text: (r: ScoreRow) => crewName.get(r.crew_id ?? -1) ?? '' }] : []),
    { key: 'lead', label: 'SWCI lead', width: 160, value: (r) => r.lead?.display_name ?? '', text: (r) => r.lead?.display_name ?? '' },
    { key: 'score', label: 'Score', width: 150, align: 'right' as const, value: (r) => r.score ?? -1 },
    { key: 'on_time', label: 'On time', width: 110, align: 'right' as const, value: (r) => (r.items ? (r.items - r.late) / r.items : -1), text: (r) => (r.items ? `${r.items - r.late} of ${r.items}` : '') },
    { key: 'previous', label: 'Last quarter', width: 120, align: 'right' as const, value: (r) => r.previous ?? -1, text: (r) => (r.previous === null ? '' : String(r.previous)) },
  ]);
  // Control Tower numbers open the crew's own lists: what is prioritised (by status), or the SWCIs still to prioritise.
  const CHIP: Record<string, string> = { overdue: 'late', blocked: 'blocked', signoff: 'sign', verify: 'sign', done: 'done', in_progress: 'open', not_started: 'new' };
  const iniName = (id: number | string) => d?.initiatives.find((i) => i.id === Number(id))?.name ?? null;
  function drill(q: Record<string, string | number>) {
    const stages = String(q.stage ?? '').split(',').filter(Boolean);
    const sw = q.swci ?? null, ini = q.ini !== undefined ? iniName(q.ini) : null;
    if (stages.length && stages.every((s) => s === 'unprioritised')) return link({ tab: q.swci ? 'swcis' : 'inis', show: null, swci: null, ini: null });
    const chip = stages.map((s) => CHIP[s]).find(Boolean) ?? 'open';
    return link({ tab: 'work', show: chip, swci: sw, ini });
  }
  const TABS = $derived<[string, string, string, number | null][]>([
    ['tower', 'Control Tower', 'dashboard', null],
    ['swcis', 'SWCIs', 'apps', d?.swcis.length ?? 0], ['inis', 'Initiatives', 'flag', d?.initiatives.length ?? 0],
    ['work', 'Prioritised', 'check', d?.items.filter((w) => w.state === 'open').length ?? 0], ['scores', 'Scorecard', 'award', null]]);
</script>

<div class="page dense">
  <div class="page-head">
    <div>
      <h1>{one ? one.name : 'Crews'}</h1>
      <div class="sub">
        {#if one}{one.stream_name ?? ''}{#if crewLeads(one)}&nbsp;· Crew lead <b>{crewLeads(one)}</b>{/if}{#if one.my_role}&nbsp;· <span class="chip accent">You: {one.my_role === 'crew_lead' ? 'Crew lead' : 'Member'}</span>{/if}
        {:else}How your crews' SWCIs are doing: what is prioritised to their SWCI leads and where it stands{/if}
        {#if ms !== null}<span class="ms" title="Server and network time">&nbsp;· {ms} ms</span>{/if}
      </div>
    </div>
    <div class="row">
      {#if many}<div class="pick"><Select value={crewAsked ? String(crewAsked) : ''} options={crewOpts} label="Crew" onchange={(v) => go({ crew: v || (ownOne ? 'all' : null), swci: null })} /></div>{/if}
      {#if one && !isSwciLead() && !isCrew()}<a class="btn sm" href="/work" title="Prioritise work for these SWCIs' leads"><Icon name="check" size={14} />Priorities</a>{/if}
      <button class="btn sm" onclick={load} title="Refresh"><Icon name="refresh" size={14} /></button>
    </div>
  </div>

  {#if error}
    <div class="card empty"><strong>Crews aren't available</strong>{error}<br /><br /><button class="btn" onclick={load}><Icon name="refresh" size={14} />Retry</button></div>
  {:else if !d}
    <div class="kpis">{#each Array(6) as _}<div class="skeleton" style="height:74px"></div>{/each}</div>
    <div class="skeleton" style="height:320px"></div>
  {:else if !crews.length}
    <div class="card empty"><strong>No crews to show</strong>
      {session.me?.leads_stream ? 'Add crews to your stream on its Streams page, then put SWCIs and a crew lead in each.' : "You aren't in a crew yet, and your streams have none. A stream lead or admin adds crews."}</div>
  {:else}
    {#if !one && many}
      <div class="cards">
        {#each crews as c (c.id)}
          <button class="cc" onclick={() => go({ crew: c.id })} title="Only {c.name}">
            <span class="dot" style="background:{c.color ?? 'var(--border-3)'}"></span>
            <span class="t"><b>{c.name}</b><small>{c.stream_name}{crewLeads(c) ? ` · ${crewLeads(c)}` : ''}</small></span>
            <span class="n">{c.swci_count}<small>SWCIs</small></span>
            {#if c.my_role}<span class="me">{c.my_role === 'crew_lead' ? 'Lead' : 'Mine'}</span>{/if}
          </button>
        {/each}
      </div>
    {/if}
    {#if tab !== 'tower'}<div class="kpis">
      <Kpi label="SWCIs" value={d.swcis.length} href={link({ tab: 'swcis', show: null, swci: null, ini: null })} />
      <Kpi label="To prioritise" value={sum('todo')} hint="Initiative rows on these SWCIs no SWCI lead has a date for yet" />
      <Kpi label="Not started" value={sum('to_accept')} href={showHref('new')} />
      <Kpi label="In progress" value={sum('in_progress')} tone="accent" href={showHref('open')} />
      <Kpi label="Blocked" value={sum('blocked')} tone="warn" href={showHref('blocked')} />
      <Kpi label="Overdue" value={sum('overdue')} tone="danger" href={showHref('late')} />
      <Kpi label="Finished, to check" value={sum('to_sign')} tone="warn" hint="The SWCI lead says it is done; the risk team signs off" href={showHref('sign')} />
      <Kpi label="Done · {d.done_days} days" value={sum('done')} tone="ok" href={showHref('done')} />
    </div>{/if}

    <div class="tabs" use:glide>{#each TABS as [k, label, icon, n] (k)}<button class:on={tab === k} aria-pressed={tab === k} onclick={() => go({ tab: k, show: null, swci: null, ini: null })}><Icon name={icon} size={15} />{label}{#if n}<em>{n}</em>{/if}</button>{/each}</div>

    {#if tab === 'tower'}
      <TowerHome embedded src={'/api/v1/crews/tower' + (crewAsked ? `?crew=${crewAsked}` : '')} {drill}
        swciHref={(id) => link({ tab: 'work', show: 'open', swci: id, ini: null })} iniHref={(id) => link({ tab: 'work', show: 'open', swci: null, ini: iniName(id) })} />
    {:else if tab === 'swcis'}
      <div class="card">
        <DataGrid rows={d.swcis} columns={swciCols} rowKey={(r) => r.id} onrowopen={(r) => show('open', { swci: r.id })} storageKey="crew-swcis" exportName="lego-crew-swcis" height="max(240px, calc(100vh - 470px))">
          {#snippet empty()}<strong>No SWCIs in {one ? one.name : 'these crews'} yet</strong>A stream lead puts SWCIs in a crew on the stream's page.{/snippet}
          {#snippet cell(r: SwciRow, c: GridColumn<SwciRow>)}
            {#if c.key === 'swci'}<a class="mono" href={link({ tab: 'work', show: 'open', swci: r.id, ini: null })} onclick={(e) => e.stopPropagation()} title="What is prioritised to {r.swci}">{r.swci}</a>
            {:else if c.key === 'name'}{r.name}
            {:else if c.key in SHOWS}{@const v = (r as any)[c.key] as number}{#if v}<button class="n" class:late={c.key === 'overdue'} class:amber={c.key === 'blocked' || c.key === 'to_sign'} onclick={(e) => { e.stopPropagation(); show(SHOWS[c.key], { swci: r.id }); }}>{v}</button>{:else}<span class="zero">·</span>{/if}
            {:else if c.key === 'todo'}{#if r.todo}<span class="todo">{r.todo}</span>{:else}<span class="zero">·</span>{/if}
            {:else if c.key === 'next_due'}{r.next_due ? fmtDate(r.next_due) : ''}
            {:else}{c.text ? c.text(r) : ''}{/if}
          {/snippet}
        </DataGrid>
      </div>
    {:else if tab === 'inis'}
      <div class="card">
        <DataGrid rows={d.initiatives} columns={iniCols} rowKey={(r) => r.id} onrowopen={(r) => show('open', { ini: r.name })} storageKey="crew-inis" exportName="lego-crew-initiatives" height="max(240px, calc(100vh - 470px))">
          {#snippet empty()}<strong>No initiatives touch these SWCIs</strong>When the stream runs an initiative with rows on them, it shows here.{/snippet}
          {#snippet cell(r: IniRow, c: GridColumn<IniRow>)}
            {#if c.key === 'name'}<span class="ini"><u style="background:{r.color}"></u><b>{r.name}</b></span>
            {:else if c.key in SHOWS}{@const v = (r as any)[c.key] as number}{#if v}<button class="n" class:late={c.key === 'overdue'} class:amber={c.key === 'blocked' || c.key === 'to_sign'} onclick={(e) => { e.stopPropagation(); show(SHOWS[c.key], { ini: r.name }); }}>{v}</button>{:else}<span class="zero">·</span>{/if}
            {:else if c.key === 'todo'}{#if r.todo}<span class="todo">{r.todo}</span>{:else}<span class="zero">·</span>{/if}
            {:else if c.key === 'next_due' || c.key === 'target_date'}{(r as any)[c.key] ? fmtDate((r as any)[c.key]) : ''}
            {:else if c.key === 'swcis'}{r.swcis || ''}
            {:else}{c.text ? c.text(r) : ''}{/if}
          {/snippet}
        </DataGrid>
      </div>
    {:else if tab === 'scores'}
      {#if scErr}<div class="card empty"><strong>Scores aren't available</strong>{scErr}</div>
      {:else if !sc}<div class="skeleton" style="height:240px"></div>
      {:else}
        <div class="card">
          <DataGrid rows={sc.items} columns={scoreCols} rowKey={(r) => r.application.id} storageKey="crew-scores" exportName="lego-crew-scores" height="max(240px, calc(100vh - 470px))"
            countLabel="SWCIs">
            {#snippet empty()}<strong>No SWCIs to score</strong>Scores show once these SWCIs have items due.{/snippet}
            {#snippet cell(r: ScoreRow, c: GridColumn<ScoreRow>)}
              {#if c.key === 'swci'}<a class="mono" href={link({ tab: 'work', show: 'open', swci: r.application.id, ini: null })} title="What is prioritised to {r.application.swci}">{r.application.swci}</a>
              {:else if c.key === 'score'}<ScoreMark score={r.score} grade={r.grade} change={r.score !== null && r.previous !== null ? r.score - r.previous : null} />
              {:else}{c.text ? c.text(r) : ''}{/if}
            {/snippet}
          </DataGrid>
        </div>
        <p class="muted small note"><b>{sc.period.label} so far.</b> Scores count items due this quarter that were finished on time. A dash means too few were due to judge.</p>
      {/if}
    {:else}
      {#key `${showAsked}:${swciAsked}:${iniAsked}:${crewAsked}`}
        <div class="card"><WorkList items={d.items} start={showAsked} startSwcis={swciAsked ? [swciAsked] : []} startInis={iniAsked ? [iniAsked] : []}
          none="Nothing is prioritised to these SWCIs yet." height="max(260px, calc(100vh - 470px))" onopen={(id) => (openId = id)} onchanged={load} /></div>
      {/key}
      {#if d.truncated}<p class="muted small">Showing the first {d.items.length} items.</p>{/if}
    {/if}
  {/if}
</div>

{#if openId !== null}<WorkItemDialog id={openId} onclose={() => (openId = null)} onchanged={load} />{/if}

<style>
  .sub b { color: var(--text-1); font-weight: 600; } .ms { color: var(--text-4); margin-left: 4px; }
  .pick { width: 220px; }
  .cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(210px, 1fr)); gap: 6px; margin-bottom: 10px; }
  .cc { position: relative; display: flex; align-items: center; gap: 8px; height: 44px; padding: 0 10px 0 14px; border: 0; border-radius: 10px; background: var(--tile-bg); box-shadow: inset 0 0 0 1px var(--line-card); color: var(--text-1); font: inherit; text-align: left; cursor: pointer; transition: background .12s, box-shadow .12s, transform .12s; }
  .cc:hover { box-shadow: inset 0 0 0 1px var(--border-3); transform: translateY(-1px); }
  .dot { position: absolute; left: 5px; top: 10px; bottom: 10px; width: 3px; height: auto; border-radius: 3px; }
  .cc .t { flex: 1; min-width: 0; display: flex; flex-direction: column; line-height: 1.25; }
  .cc .t b { font-weight: 630; font-size: var(--text-md); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } .cc .t small { color: var(--text-4); font-size: var(--text-sm); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .cc .n { flex: none; font-size: var(--text-md); font-weight: 680; font-variant-numeric: tabular-nums; } .cc .n small { margin-left: 3px; font-weight: 400; color: var(--text-4); font-size: var(--text-sm); }
  .me { flex: none; padding: 0 6px; border-radius: 6px; background: var(--sel); color: var(--sel-fg); font-size: 10.5px; font-weight: 650; line-height: 18px; }
  .kpis { display: grid; grid-template-columns: repeat(auto-fill, minmax(124px, 1fr)); gap: 6px; margin-bottom: 10px; }
  .note { margin: 8px 2px 0; }
  .n { border: 0; padding: 2px 6px; border-radius: 6px; background: none; color: var(--text-1); font: inherit; font-weight: 600; font-variant-numeric: tabular-nums; cursor: pointer; }
  .n:hover { background: var(--wash-2); color: var(--accent); }
  .late { color: var(--error); } .amber { color: #b45309; } .zero { color: var(--border-3); font-size: 16px; }
  .todo { font-weight: 600; font-variant-numeric: tabular-nums; color: var(--text-2); }
  .ini { display: inline-flex; align-items: center; gap: 8px; } .ini u { flex: none; width: 9px; height: 9px; border-radius: 3px; } .ini b { font-weight: 600; }
  @media (max-width: 700px) { .pick { width: 160px; } }
</style>

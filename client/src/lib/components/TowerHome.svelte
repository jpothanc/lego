<script lang="ts">
  import { onLive } from '$lib/live.svelte';
  import { natural } from '$lib/grid';
  // Control Tower: where every item stands, then SWCI by initiative. Every number opens Explorer on exactly those items.
  // Crews use it too (embedded, read-only): their crews' SWCIs from src, and numbers open their own lists through drill.
  import { page } from '$app/state';
  import { goto } from '$app/navigation';
  import { api } from '$lib/api';
  import ChartCard from './ChartCard.svelte';
  import FilterMenu from './FilterMenu.svelte';
  import { crewFilterOptions, crewFits } from '$lib/crews.svelte';
  import SwciCounts from './SwciCounts.svelte';
  import InitiativeCounts from './InitiativeCounts.svelte';
  import ScoreDialog from './ScoreDialog.svelte';
  import ScorePanel from './ScorePanel.svelte';
  import { keyFor, type Scorecard } from '$lib/score';
  import type { ChartTheme } from './Chart.svelte';
  import { explorerLink, STAGE, STAGES, type Tower, type TowerSwci } from '$lib/explorer';
    import { session, teamOf, theme } from '$lib/session.svelte';

  let { src = '/api/v1/tower', embedded = false, drill, swciHref, iniHref }: {
    src?: string; embedded?: boolean; drill?: (q: Record<string, string | number>) => string;
    swciHref?: (id: number) => string; iniHref?: (id: number) => string;
  } = $props();
  // svelte-ignore state_referenced_locally
  let d = $state.raw<Tower | null>(api.last<Tower>(src));
  let error = $state('');
  async function load() {
    const want = src;
    try { const x = await api.get<Tower>(want); if (want === src) { d = x; error = ''; } } catch (e) { error = (e as Error).message; }
  }
  $effect(() => {
    if (!session.me) return;
    void src;
    load();
    const t = setInterval(() => { if (document.visibilityState === 'visible') load(); }, 60000);
    return () => clearInterval(t);
  });
  // Something new arrived (live updates): reload at once.
  $effect(() => onLive(() => load()));

  // The scores, for those who may compare. Early in a quarter hardly anything is due yet: show the last one until at least half as many SWCIs can be judged.
  let card = $state.raw<Scorecard | null>(null);
  let scoreId = $state<number | null>(null);
  async function loadScores() {
    try {
      const now = await api.get<Scorecard>(`/api/v1/scores?period=${keyFor(new Date(), 'quarter')}`);
      const before = await api.get<Scorecard>(`/api/v1/scores?period=${now.period.previous}`);
      const judged = (c: Scorecard) => c.items.filter((x) => x.score !== null).length;
      card = judged(now) * 2 < judged(before) ? before : now;
    } catch { card = null; }
  }
  // After the page itself: both at once would make each slower.
  const ready = $derived(!!d);
  $effect(() => { if (session.me?.can_rank && ready && !drill) loadScores(); });

  const list = (k: string) => (page.url.searchParams.get(k) ?? '').split(',').filter(Boolean);
  const streams = $derived(list('stream'));
  const leads = $derived(list('lead'));
  const crewSel = $derived(list('crew'));
  function set(k: string, v: string[]) {
    const p = new URLSearchParams(page.url.searchParams);
    if (v.length) p.set(k, v.join(',')); else p.delete(k);
    goto(page.url.pathname + (p.size ? '?' + p : ''), { replaceState: true, keepFocus: true, noScroll: true });
  }
  function clearFilters() {
    const p = new URLSearchParams(page.url.searchParams);
    p.delete('stream'); p.delete('lead'); p.delete('crew');
    goto(page.url.pathname + (p.size ? '?' + p : ''), { replaceState: true, keepFocus: true, noScroll: true });
  }
  const leadOf = (a: TowerSwci) => a.leads.find((l) => l.is_default) ?? null;
  const streamOpts = $derived([...new Set((d?.swcis ?? []).map((a) => a.stream_id).filter((x) => x !== null))].map((x) => ({ value: String(x), label: teamOf(x)?.name ?? '?' })));
  const leadOpts = $derived([...new Map((d?.swcis ?? []).flatMap((a) => { const l = leadOf(a); return l ? [[l.user_id, l.display_name] as [string, string]] : []; }))].map(([value, label]) => ({ value, label })));
  const crewOpts = $derived(crewFilterOptions((d?.swcis ?? []).map((a) => a.crew)));
  const swcis = $derived((d?.swcis ?? []).filter((a) => (!streams.length || streams.includes(String(a.stream_id))) && (!leads.length || leads.includes(leadOf(a)?.user_id ?? '')) && crewFits(crewSel, a.crew)));
  const sum = (k: string, ini?: number) => swcis.reduce((n, a) => n + (ini === undefined ? Object.values(a.cells) : a.cells[ini] ? [a.cells[ini]] : []).reduce((m, c) => m + (c[k] ?? 0), 0), 0);
  // Filters travel into Explorer, so a number and the list behind it always agree.
  const link = (q: Record<string, string | number>) => (drill ? drill(q) : explorerLink({ stream: streams.join(','), owner: leads.join(','), crew: crewSel.join(','), ...q }));
  const TILES = [...STAGES.filter((s) => s.value !== 'done'), { value: 'overdue', label: 'Overdue', color: 'var(--error)' }];
  const totalItems = $derived(sum('total'));

  // ── charts (filtered swcis) ──────────────────────────────────────────
  const axis = (t: ChartTheme) => ({
    axisLine: { lineStyle: { color: t.grid } }, axisTick: { show: false },
    axisLabel: { color: t.muted, fontSize: 10 }, splitLine: { lineStyle: { color: t.grid, type: 'dashed' as const } },
  });

  // Shapes: soft in light; neighbours are parted by a gap in the card's own colour, in both themes.
  const edge = (t: ChartTheme) => ({ borderColor: t.edge, borderWidth: 1.5 });
  const soft = 1;
  const lead = (a: TowerSwci) => leadOf(a)?.display_name ?? 'No lead';
  const cell = (a: TowerSwci, k: string) => Object.values(a.cells).reduce((m, c) => m + (c[k] ?? 0), 0);

  const statusOpt = $derived((t: ChartTheme) => {
    const rows = STAGES.map((s) => ({ name: s.label, value: sum(s.value), stage: s.value, itemStyle: { color: s.color } })).filter((r) => r.value > 0);
    const n = new Map(rows.map((r) => [r.name, r.value]));
    const pct = totalItems ? Math.round((100 * sum('done')) / totalItems) : 0;
    return {
      tooltip: { trigger: 'item', formatter: '{b}: <b>{c}</b> ({d}%)' },
      legend: { orient: 'vertical', right: 0, top: 'middle', itemGap: 11, itemWidth: 10, itemHeight: 10, textStyle: { color: t.text, fontSize: 12 },
        formatter: (name: string) => `${name}  ${n.get(name) ?? 0}` },
      series: [{
        type: 'pie', radius: ['58%', '76%'], center: ['34%', '50%'], avoidLabelOverlap: true,
        label: { show: true, position: 'center', formatter: () => `{a|${pct}%}\n{b|done of ${totalItems}}`,
          rich: { a: { fontSize: 26, fontWeight: 600, color: t.text, lineHeight: 32 }, b: { fontSize: 11, color: t.muted } } },
        itemStyle: { ...edge(t), borderRadius: 4, opacity: soft }, data: rows,
      }],
    };
  });

  // When the open work falls due, and how much of it nobody has been asked to do yet.
  const arr = (k: 'due' | 'due_open' | 'fin', n: number) => swcis.reduce((m, a) => { (a[k] ?? []).forEach((v, i) => (m[i] += v)); return m; }, Array(n).fill(0) as number[]);
  const weekLabel = (n: number) => { const x = new Date((d?.week ?? d!.as_of) + 'T00:00:00'); x.setDate(x.getDate() + 7 * n); return x.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' }); };
  const dueOpt = $derived((t: ChartTheme) => {
    const all = arr('due', 10), open = arr('due_open', 10);
    const label = all.map((_, i) => (i === 0 ? 'Overdue' : i === 1 ? 'This week' : i === 9 ? 'Later' : weekLabel(i - 1)));
    const bar = (name: string, color: string, v: number[], late: string) => ({ name, type: 'bar', stack: 'x', barMaxWidth: 34, itemStyle: { color, opacity: soft, ...edge(t), borderRadius: 4 },
      data: v.map((x) => x || null).map((value, i) => (i === 0 ? { value, itemStyle: { color: late, opacity: soft, ...edge(t), borderRadius: 4 } } : value)) });
    return {
      grid: { left: 4, right: 8, top: 34, bottom: 4, containLabel: true },
      legend: { top: 0, right: 0, textStyle: { color: t.text, fontSize: 11 }, itemWidth: 9, itemHeight: 9 },
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
      xAxis: { type: 'category', data: label, ...axis(t), axisLabel: { color: t.muted, fontSize: 10, interval: 0, hideOverlap: true } }, yAxis: { type: 'value', minInterval: 1, ...axis(t) },
      series: [bar('Prioritised', STAGE.in_progress.color, all.map((v, i) => v - open[i]), '#e5484d'), bar('Not prioritised', STAGE.unprioritised.color, open, '#f2a0a3')],
    };
  });
  const finOpt = $derived((t: ChartTheme) => {
    const v = arr('fin', 8);
    return {
      grid: { left: 4, right: 8, top: 24, bottom: 4, containLabel: true }, tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
      xAxis: { type: 'category', data: v.map((_, i) => (i === 7 ? 'This week' : weekLabel(i - 7))), ...axis(t), axisLabel: { color: t.muted, fontSize: 10, interval: 0, hideOverlap: true } }, yAxis: { type: 'value', minInterval: 1, ...axis(t) },
      series: [{ name: 'Finished', type: 'bar', barMaxWidth: 34, itemStyle: { color: STAGE.done.color, opacity: soft, ...edge(t), borderRadius: 4 }, label: { show: true, position: 'top', color: t.text, fontSize: 11, formatter: (p: any) => p.value || '' }, data: v.map((x) => x || null) }],
    };
  });

  // Who carries the open work. The bar is one lead; overdue is in the name.
  const LEAD_MAX = 12;
  const LOAD = ['blocked', 'in_progress', 'not_started', 'unprioritised'];
  const byLead = $derived.by(() => {
    const m = new Map<string, { id: string; name: string; late: number; n: Record<string, number>; total: number; swcis: number }>();
    for (const a of swcis) {
      const id = leadOf(a)?.user_id ?? '', x = m.get(id) ?? { id, name: lead(a), late: 0, n: {}, total: 0, swcis: 0 };
      for (const k of LOAD) { const v = cell(a, k); x.n[k] = (x.n[k] ?? 0) + v; x.total += v; }
      x.late += cell(a, 'overdue'); x.swcis++;
      m.set(id, x);
    }
    return [...m.values()].filter((x) => x.total).sort((a, b) => b.late - a.late || b.total - a.total);
  });
  const leadOpt = $derived((t: ChartTheme) => {
    const rows = byLead.slice(0, LEAD_MAX);
    return {
      grid: { left: 8, right: 16, top: 34, bottom: 4, containLabel: true },
      legend: { top: 0, right: 0, textStyle: { color: t.text, fontSize: 11 }, itemWidth: 9, itemHeight: 9 },
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, formatter: (ps: any[]) => { const r = rows[ps[0].dataIndex]; return `<b>${r.name}</b> · ${r.swcis} SWCI${r.swcis === 1 ? '' : 's'}<br/>` + ps.filter((x) => x.value).map((x) => `${x.marker}${x.seriesName}: <b>${x.value}</b>`).join('<br/>') + `<br/>Overdue: <b>${r.late}</b>`; } },
      yAxis: { type: 'category', inverse: true, data: rows.map((r) => (r.late ? `${r.name}  (${r.late} overdue)` : r.name)), ...axis(t), axisLabel: { color: t.text, fontSize: 11, width: 190, overflow: 'truncate' } },
      xAxis: { type: 'value', minInterval: 1, ...axis(t) },
      series: LOAD.map((k) => ({ name: STAGE[k].label, type: 'bar', stack: 'l', barMaxWidth: 16, itemStyle: { color: STAGE[k].color, opacity: soft, ...edge(t), borderRadius: 3 },
        data: rows.map((r) => ({ value: r.n[k] || null, who: r.id, stage: k })) })),
    };
  });

  // The order everything on this page uses for SWCIs: overdue, blocked, waiting for the risk team, most left to do.
  const attention = $derived.by(() => swcis.map((a) => ({ a, o: cell(a, 'overdue'), b: cell(a, 'blocked'), s: cell(a, 'signoff') + cell(a, 'verify'), l: cell(a, 'total') - cell(a, 'done') }))
    .sort((x, y) => y.o - x.o || y.b - x.b || y.s - x.s || y.l - x.l || natural(x.a.swci, y.a.swci)));
  const HEAT_MAX = 25;
  const heatOpen = $derived(attention.filter((x) => x.l > 0));
  const heatApps = $derived(heatOpen.slice(0, HEAT_MAX).map((x) => x.a));
  // Colour = status, depth = how many. Every shade is dark enough for white numbers.
  const HEAT = [
    { k: 'overdue', label: 'Overdue', c: ['#e5484d', '#c9353b', '#a0262c'] }, { k: 'blocked', label: 'Blocked', c: ['#d9480f', '#b93c0c', '#922f0a'] },
    { k: 'unprioritised', label: 'Not prioritised', c: ['#1f86c0', '#17699a', '#114f76'] }, { k: 'not_started', label: 'Not started', c: ['#6b7a90', '#566377', '#434e5f'] },
    { k: 'in_progress', label: 'In progress', c: ['#4f6bed', '#3d57d1', '#2f43a8'] }, { k: 'signoff', label: 'To sign off', c: ['#a87400', '#8a5f00', '#6b4a00'] },
    { k: 'verify', label: 'Verify', c: ['#0f766e', '#115e59', '#134e4a'] },
  ];
  const heatOpt = $derived((t: ChartTheme) => {
    const apps = heatApps;
    const raw = apps.flatMap((a, y) => HEAT.map((h, x) => [x, y, cell(a, h.k)])).filter((c) => c[2]);
    const max = Math.max(1, ...raw.map((c) => c[2]));
    const cells = raw.map(([x, y, n]) => [x, y, n, x * 3 + (max < 3 ? 0 : Math.min(2, Math.floor((3 * (n - 1)) / max)))]);
    return {
      grid: { left: 8, right: 12, top: 28, bottom: 8, containLabel: true },
      tooltip: { formatter: (p: any) => { const a = apps[p.value[1]], h = HEAT[p.value[0]]; return a && h ? `<b>${a.swci}</b> ${a.name}<br/>${lead(a)}<br/>${h.label}: <b>${p.value[2]}</b>` : ''; } },
      xAxis: { type: 'category', position: 'top', data: HEAT.map((h) => h.label), ...axis(t), splitArea: { show: false }, axisLabel: { color: t.text, fontSize: 11, interval: 0, width: 80, overflow: 'truncate' } },
      yAxis: { type: 'category', inverse: true, data: apps.map((a) => `${a.swci}  ${a.name}`), ...axis(t), splitLine: { show: true, lineStyle: { color: t.grid } }, axisLabel: { color: t.text, fontSize: 11, width: 190, overflow: 'truncate' } },
      visualMap: { show: false, type: 'piecewise', dimension: 3, pieces: HEAT.flatMap((h, i) => h.c.map((color, l) => ({ value: i * 3 + l, color }))) },
      series: [{ type: 'heatmap', data: cells, label: { show: true, color: '#fff', fontSize: 12, fontWeight: 600, formatter: (p: any) => p.value[2] },
        itemStyle: { borderColor: t.edge, borderWidth: 3, borderRadius: 6 } }],
    };
  });

  function pickStatus(p: any) {
    const stage = p.data?.stage;
    if (stage) goto(link({ stage }));
  }
  function pickHeat(p: any) {
    const a = heatApps[p.value?.[1]], h = HEAT[p.value?.[0]];
    if (a && h) goto(link({ swci: a.id, stage: h.k }));
  }
  function pickDue(p: any) { if (p.dataIndex === 0) goto(link({ stage: 'overdue' })); }
  function pickLead(p: any) { if (p.data?.who) goto(drill ? drill(p.data.value ? { stage: p.data.stage } : {}) : explorerLink({ stream: streams.join(','), owner: p.data.who, stage: p.data.value ? p.data.stage : undefined })); }
</script>

<div class:page={!embedded} class:dense={!embedded}>
  <div class="page-head" class:emb={embedded}>
    <div class="hl">{#if !embedded}<h1>Control Tower</h1>{/if}<div class="hrow"><div class="sub">{#if d}{sum('total')} items · {swcis.length} SWCIs · {sum('total') ? Math.round((100 * sum('done')) / sum('total')) : 0}% done{/if}</div>
    <!-- Filters sit with the summary on the left, not pushed to the far edge where they get cut off. -->
    <div class="flt">
      {#if streamOpts.length > 1}<FilterMenu label="Stream" selected={streams} options={streamOpts} onchange={(v) => set('stream', v)} />{/if}
      {#if !drill && (crewOpts.length > 1 || crewSel.length)}<FilterMenu label="Crew" selected={crewSel} options={crewOpts} onchange={(v) => set('crew', v)} />{/if}
      {#if leadOpts.length > 1}<FilterMenu label="Lead" selected={leads} options={leadOpts} onchange={(v) => set('lead', v)} />{/if}
      {#if streams.length || leads.length || crewSel.length}<button class="btn ghost sm" onclick={clearFilters}>Clear</button>{/if}
    </div></div></div>
  </div>

  {#if error && !d}<div class="card empty"><strong>Couldn't load the Control Tower</strong>{error}<br /><br /><button class="btn sm" onclick={load}>Retry</button></div>
  {:else if !d}<div class="skeleton" style="height:90px;margin-bottom:12px"></div><div class="skeleton" style="height:220px;margin-bottom:12px"></div><div class="skeleton" style="height:300px"></div>
  {:else if !d.swcis.length}<div class="card empty"><strong>No SWCIs yet</strong>{drill ? 'Nothing to show until the crew has SWCIs with initiative rows on them.' : 'Add SWCIs under Administration → SWCIs, then put initiative rows on them.'}</div>
  {:else}
    <div class="tiles">
      {#each TILES as t (t.value)}{@const n = sum(t.value)}
        <a class="card tile" style="--k:{t.color}" href={t.value === 'verify' ? '/work?tab=verify' : link({ stage: t.value })} title={t.value === 'verify' ? 'Signed off, waiting for the Risk team to close them externally' : undefined}><i style="background:{t.color}"></i><b class:zero={!n} class:hot={n && (t.value === 'overdue' || t.value === 'blocked')} style="--c:{t.color}">{n}</b><span>{t.label}</span></a>
      {/each}
    </div>
    {#if d.truncated}<p class="muted small">There are more rows than can be counted at once, so these numbers are incomplete.</p>{/if}

    <InitiativeCounts {d} {swcis} {link} filtered={!!(streams.length || leads.length || crewSel.length)} nameHref={iniHref} />
    {#if totalItems > 0}
      <div class="charts">
        <ChartCard cls="half" title="Status mix" option={statusOpt} height={210} onpick={pickStatus} />
        {#if d.week}
          <ChartCard cls="half" title="Due in the coming weeks" option={dueOpt} height={200} onpick={pickDue} />
          {#if arr('fin', 8).some(Boolean)}<ChartCard cls="half" title="Finished per week" option={finOpt} height={200} />
          {:else}<div class="card half nofin"><div class="card-head"><h3>Finished per week</h3></div><div class="empty"><strong>Nothing finished in the last 8 weeks</strong>Items appear here once they are signed off and done.</div></div>{/if}
        {/if}
        {#if byLead.length}<ChartCard cls="half" title="Open work by lead{byLead.length > LEAD_MAX ? ` · ${LEAD_MAX} of ${byLead.length}, most overdue first` : ''}" option={leadOpt} height={Math.max(200, 50 + Math.min(LEAD_MAX, byLead.length) * 26)} onpick={pickLead} />{/if}
        {#if heatApps.length}<ChartCard cls="full" title="SWCIs needing attention{heatOpen.length > HEAT_MAX ? ` · ${HEAT_MAX} of ${heatOpen.length}` : ''}" option={heatOpt} height={40 + heatApps.length * 24} onpick={pickHeat} />{/if}
      </div>
    {/if}

    {#if card}<ScorePanel {card} ids={new Set(swcis.map((a) => a.id))} onopen={(id) => (scoreId = id)} />{/if}
    <SwciCounts {d} {swcis} {link} scores={card} onscore={(id) => (scoreId = id)} nameHref={swciHref} readOnly={!!drill} />
  {/if}
</div>
{#if scoreId !== null}<ScoreDialog id={scoreId} period={card?.period.key} onclose={() => (scoreId = null)} />{/if}

<style>
  .emb { margin-top: -4px; } .emb .sub { margin: 0; }
  .hl { min-width: 0; } .hrow { display: flex; align-items: center; gap: 6px 14px; flex-wrap: wrap; margin-top: 3px; } .hrow .sub { margin: 0; }
  .flt { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; } .flt:empty { display: none; }
  .tiles { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px; }
  .tile { display: inline-flex; align-items: center; gap: 7px; height: 30px; padding: 0 12px 0 10px; border-radius: 9px; color: inherit; text-decoration: none; }
  .tile:hover { text-decoration: none; }
  .tile span { color: var(--text-3); font-size: var(--text-md); font-weight: 500; white-space: nowrap; }
  .tile i { width: 7px; height: 7px; border-radius: 50%; flex: none; display: inline-block; }
  .tile b { font-size: 14px; font-weight: 700; line-height: 1; font-variant-numeric: tabular-nums; } .tile b.zero { color: var(--text-4); } .tile b.hot { color: var(--c); }
  .charts {
    display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; margin-bottom: 10px;
  }
  .charts :global(.half) { min-width: 0; }
  .nofin { display: flex; flex-direction: column; } .nofin .empty { margin: auto; }
  .charts :global(.full) { grid-column: 1 / -1; }
  @media (max-width: 900px) {
    .charts { grid-template-columns: minmax(0, 1fr); }
  }
</style>

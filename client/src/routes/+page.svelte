<script lang="ts">
  // Risk Control Tower. One filter set drives every KPI and chart; every
  // number drills into the Explorer with exactly the filters that produced it.
  import { goto } from '$app/navigation';
  import { page } from '$app/state';
  import { api, ApiError } from '$lib/api';
  import Badge from '$lib/components/Badge.svelte';
  import Chart, { type ChartTheme } from '$lib/components/Chart.svelte';
  import ChartCard from '$lib/components/ChartCard.svelte';
  import Fullscreen from '$lib/components/Fullscreen.svelte';
  import FilterMenu from '$lib/components/FilterMenu.svelte';
  import Icon from '$lib/components/Icon.svelte';
  import Kpi from '$lib/components/Kpi.svelte';
  import { explorerHref, readFilters, toQuery, type Filters } from '$lib/filters';
  import { fmtDate, relDays } from '$lib/format';
  import { can, myTeams, personName, session, sev } from '$lib/session.svelte';
  import type { Summary } from '$lib/types';
  import RiskMatrix from '$lib/components/RiskMatrix.svelte';

  const DASH_KEYS = ['category', 'severity', 'tag', 'region', 'business_area'];

  let data = $state<Summary | null>(null);
  let error = $state<string | null>(null);
  let loading = $state(true);
  let ms = $state<number | null>(null);
  let matrixKind = $state<"inherent" | "residual">("inherent");
  let facets = $state<{ regions: string[]; business_areas: string[] }>({ regions: [], business_areas: [] });

  const filters = $derived.by(() => {
    const all = readFilters(page.url.searchParams);
    const f: Filters = {};
    for (const k of DASH_KEYS) if (all[k]) f[k] = all[k];
    return f;
  });
  const sel = (k: string) => (filters[k] as string[] | undefined) ?? [];

  function setFilter(k: string, v: string[]) {
    const f = { ...filters, [k]: v };
    goto('/' + toQuery(f), { replaceState: true, keepFocus: true, noScroll: true });
  }
  /** Explorer link = dashboard filters + the tile's own filter. */
  function drill(extra: Filters) {
    return explorerHref({ ...filters, ...extra });
  }

  $effect(() => {
    const q = toQuery(filters);
    const ctl = new AbortController();
    loading = true;
    error = null;
    api.timed<Summary>('/api/v1/dashboard/summary' + q, ctl.signal)
      .then((r) => { data = r.data; ms = r.ms; })
      .catch((e) => { if (e.name !== 'AbortError') error = e instanceof ApiError ? e.message : String(e); })
      .finally(() => { if (!ctl.signal.aborted) loading = false; });
    return () => ctl.abort();
  });

  $effect(() => {
    api.get<{ facets: typeof facets }>('/api/v1/applications?page_size=1').then((r) => (facets = r.facets)).catch(() => {});
  });

  const meta = $derived(session.meta!);
  // Admins can slice by any stream; others by the streams they belong to (a stream lead with several).
  const streamOpts = $derived((meta.teams ?? []).filter((t) => t.active && (can('risk.read_all') || myTeams.ids.includes(t.id)))
    .map((t) => ({ value: String(t.id), label: t.name, color: t.color ?? undefined })));
  const k = $derived(data?.kpis);
  const top = $derived(k?.by_top_severity ?? []);

  // ── chart options ─────────────────────────────────────────────────────
  const axis = (t: ChartTheme) => ({
    axisLine: { lineStyle: { color: t.grid } }, axisTick: { show: false },
    axisLabel: { color: t.muted, fontSize: 10 }, splitLine: { lineStyle: { color: t.grid, type: 'dashed' as const } }
  });

  const trendOpt = $derived((t: ChartTheme) => ({
    grid: { left: 36, right: 40, top: 30, bottom: 24 },
    legend: { top: 0, right: 0, textStyle: { color: t.text, fontSize: 11 }, itemWidth: 10, itemHeight: 10 },
    tooltip: { trigger: 'axis' },
    xAxis: { type: 'category', data: (data?.trend ?? []).map((m) => m.month.slice(2)), ...axis(t) },
    yAxis: [{ type: 'value', ...axis(t), minInterval: 1 }, { type: 'value', ...axis(t), splitLine: { show: false }, minInterval: 1 }],
    series: [
      { name: 'Raised', type: 'bar', data: (data?.trend ?? []).map((m) => m.raised), itemStyle: { color: '#9e9e9e', borderRadius: [1, 1, 0, 0] }, barMaxWidth: 14 },
      { name: 'Closed', type: 'bar', data: (data?.trend ?? []).map((m) => m.closed), itemStyle: { color: '#00a37a', borderRadius: [1, 1, 0, 0] }, barMaxWidth: 14 },
      { name: 'Open backlog', type: 'line', yAxisIndex: 1, smooth: true, symbol: 'none', data: (data?.trend ?? []).map((m) => m.open), lineStyle: { color: t.neutral, width: 2 }, itemStyle: { color: t.neutral }, areaStyle: { color: t.neutral, opacity: 0.07 } },
      { name: 'Overdue', type: 'line', yAxisIndex: 1, smooth: true, symbol: 'none', data: (data?.trend ?? []).map((m) => m.overdue), lineStyle: { color: t.accent, width: 1.5, type: 'dashed' }, itemStyle: { color: t.accent } }
    ]
  }));

  const sevOpt = $derived((t: ChartTheme) => ({
    tooltip: { trigger: 'item', formatter: '{b}: {c} ({d}%)' },
    legend: { orient: 'vertical', right: 0, top: 'middle', textStyle: { color: t.text, fontSize: 11 }, itemWidth: 10, itemHeight: 10 },
    series: [{
      type: 'pie', radius: ['52%', '78%'], center: ['36%', '50%'], avoidLabelOverlap: true,
      label: { show: true, position: 'center', formatter: () => String(k?.open ?? ''), fontSize: 22, fontWeight: 650, color: t.text },
      itemStyle: { borderColor: t.bg, borderWidth: 2 },
      data: (data?.by_severity ?? []).map((b) => ({ name: b.label, value: b.count, code: b.key, itemStyle: { color: b.color } }))
    }]
  }));

  function barOpt(rows: { label: string; count: number; color?: string | null }[], horizontal = true, color?: string) {
    return (t: ChartTheme) => ({
      grid: { left: horizontal ? 8 : 30, right: 30, top: 6, bottom: horizontal ? 6 : 22, containLabel: horizontal },
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
      [horizontal ? 'yAxis' : 'xAxis']: { type: 'category', data: rows.map((r) => r.label), inverse: horizontal, ...axis(t), axisLabel: { color: t.text, fontSize: 11, width: 130, overflow: 'truncate' } },
      [horizontal ? 'xAxis' : 'yAxis']: { type: 'value', minInterval: 1, ...axis(t) },
      series: [{ type: 'bar', barMaxWidth: 16, data: rows.map((r) => ({ value: r.count, itemStyle: { color: r.color || color || t.neutral, borderRadius: horizontal ? [0, 1, 1, 0] : [1, 1, 0, 0] } })),
        label: { show: true, position: horizontal ? 'right' : 'top', color: t.muted, fontSize: 10 } }]
    });
  }

  const heat = $derived(data?.by_application);
  const heatOpt = $derived((t: ChartTheme) => {
    const apps = heat?.applications ?? [];
    const sevs = heat?.severities ?? [];
    const cells = (heat?.cells ?? []).map((c) => [sevs.findIndex((s) => s.code === c.severity_code),
      apps.findIndex((a) => a.id === c.application_id), c.count]);
    const max = Math.max(1, ...cells.map((c) => c[2] as number));
    return {
      grid: { left: 8, right: 12, top: 26, bottom: 8, containLabel: true },
      tooltip: { formatter: (p: any) => `${apps[p.value[1]]?.swci} · ${sevs[p.value[0]]?.label}: <b>${p.value[2]}</b> open` },
      xAxis: { type: 'category', position: 'top', data: sevs.map((s) => s.label), ...axis(t), splitArea: { show: false } },
      yAxis: { type: 'category', inverse: true, data: apps.map((a) => `${a.swci}  ${a.name}`), ...axis(t), axisLabel: { color: t.text, fontSize: 11, width: 190, overflow: 'truncate' } },
      visualMap: { show: false, min: 0, max, inRange: { color: ['#f0c2c2', '#ff6b6b', t.accent] } },
      series: [{ type: 'heatmap', data: cells, label: { show: true, color: '#fff', fontSize: 11 }, itemStyle: { borderColor: t.bg, borderWidth: 2, borderRadius: 1 } }]
    };
  });

  function pickSeverity(p: any) { if (p.data?.code) goto(drill({ open: 'true', severity: [p.data.code] })); }
  function pickStatus(p: any) { const b = data?.by_status[p.dataIndex]; if (b?.key) goto(drill({ status: [b.key] })); }
  function pickCategory(p: any) { const b = data?.by_category[p.dataIndex]; if (b?.key) goto(drill({ open: 'true', category: [b.key] })); }
  function pickOwner(p: any) {
    const b = data?.by_owner[p.dataIndex];
    if (!b) return;
    goto(b.key ? drill({ open: 'true', remediation_owner: b.key }) : drill({ open: 'true', unassigned: 'true' }));
  }
  function pickHeat(p: any) {
    const a = heat?.applications[p.value[1]]; const s = heat?.severities[p.value[0]];
    if (a && s) goto(drill({ open: 'true', application_id: [String(a.id)], severity: [s.code] }));
  }
  const anyFilter = $derived(Object.values(filters).some((v) => (Array.isArray(v) ? v.length : v)));
</script>

<div class="page">
  <div class="page-head">
    <div>
      <h1>Risk Control Tower</h1>
      <div class="sub">
        {#if data}As of {fmtDate(data.as_of)}{#if ms !== null}&nbsp;· {ms} ms{/if}{:else}&nbsp;{/if}
      </div>
    </div>
    <div class="row filters">
      <Icon name="filter" size={14} />
      {#if streamOpts.length > 1}
        <FilterMenu label="Stream" selected={sel('team')} onchange={(v) => setFilter('team', v)} options={streamOpts} />
      {/if}
      <FilterMenu label="Category" selected={sel('category')} onchange={(v) => setFilter('category', v)}
        options={meta.categories.map((c) => ({ value: c.code, label: c.label }))} />
      <FilterMenu label="Severity" selected={sel('severity')} onchange={(v) => setFilter('severity', v)}
        options={meta.severities.map((s) => ({ value: s.code, label: s.label, color: s.color }))} />
      <FilterMenu label="Tag" selected={sel('tag')} onchange={(v) => setFilter('tag', v)}
        options={meta.tags.filter((t) => t.active).map((t) => ({ value: t.code, label: t.label, color: t.color }))} />
      <FilterMenu label="Region" selected={sel('region')} onchange={(v) => setFilter('region', v)}
        options={facets.regions.map((r) => ({ value: r, label: r }))} />
      <FilterMenu label="Business area" selected={sel('business_area')} onchange={(v) => setFilter('business_area', v)}
        options={facets.business_areas.map((r) => ({ value: r, label: r }))} />
      {#if anyFilter}<button class="btn ghost sm" onclick={() => goto('/', { replaceState: true })}>Reset</button>{/if}
    </div>
  </div>

  {#if error}
    <div class="card empty"><strong>Dashboard failed to load</strong>{error}</div>
  {:else}
    <section class="kpis">
      <Kpi label="Open risks" value={k?.open} loading={!k} tone="accent" href={drill({ open: 'true' })}
        hint={k ? `${k.total.toLocaleString()} total` : ''} />
      {#each top as s}
        <Kpi label={`${s.label} open`} value={s.open} loading={!k} tone={s.code === top[0]?.code ? 'danger' : 'warn'}
          href={drill({ open: 'true', severity: [s.code] })} />
      {/each}
      <Kpi label="Overdue" value={k?.overdue} loading={!k} tone="danger" href={drill({ overdue: 'true' })}
        hint={k && k.open ? `${Math.round((k.overdue / k.open) * 100)}% of open` : ''} />
      {#each k?.due_windows ?? [] as w}
        <Kpi label={`Due ≤ ${w.days}d`} value={w.count} loading={!k} tone="warn" href={drill({ due_within: String(w.days) })} />
      {/each}
      <Kpi label="Unassigned" value={k?.unassigned} loading={!k} href={drill({ open: 'true', unassigned: 'true' })}
        hint="no remediation owner" />
      <Kpi label="Score ≥ 15" value={k?.high_inherent} loading={!k} tone="danger" href={drill({ open: 'true', score_min: '15' })}
        hint={k ? `${(k.scored_open ?? 0).toLocaleString()} of ${k.open.toLocaleString()} open scored` : ''} />
      <Kpi label="Acceptances ending" value={k?.acceptances_ending_30d} loading={!k} tone="warn" href={drill({ accepted_within: '30' })}
        hint={k ? `next 30 days · ${(k.accepted ?? 0).toLocaleString()} active` : ''} />
      <Kpi label="Closed · 30d" value={k?.closed_30d} loading={!k} tone="ok" href={drill({ closed_within: '30' })} />
      <Kpi label="Avg. days to close" value={k?.avg_days_to_close ?? '—'} loading={!k} hint="last 12 months" />
      <Kpi label="Applications at risk" value={k ? `${k.applications_with_open ?? 0} / ${k.applications ?? 0}` : null}
        loading={!k} href="/applications" />
    </section>

    <section class="grid">
      <ChartCard cls="span-2" title="Open vs closed · 12 months" option={trendOpt} height={250} loading={!data} />
      <ChartCard title="Open by severity" option={sevOpt} height={250} onpick={pickSeverity} loading={!data} />

      {#if data && !heat?.applications.length}
        <div class="card span-2"><div class="card-head"><h3>Application risk heatmap</h3></div>
          <div class="card-body"><div class="empty"><strong>No open risks</strong>Nothing matches these filters.</div></div></div>
      {:else}
        <ChartCard cls="span-2" title="Application risk heatmap" option={heatOpt} onpick={pickHeat} loading={!data}
          height={Math.max(160, 30 + (heat?.applications.length ?? 8) * 26)}>
          {#snippet extra()}<a class="small" href="/applications">All applications →</a>{/snippet}
        </ChartCard>
      {/if}
      <div class="card">
        <div class="card-head"><h3>Upcoming deadlines</h3><a class="small" href={drill({ open: 'true', sort: '' })}>Explorer →</a></div>
        <div class="card-body list">
          {#if !data}<div class="skeleton" style="height:300px"></div>
          {:else}
            {#each data.upcoming as u (u.id)}
              <a class="due-row" href="/risks/{u.id}">
                <span class="when" class:late={u.days_to_due < 0} class:soon={u.days_to_due >= 0 && u.days_to_due <= 7}>
                  {relDays(u.days_to_due)}
                </span>
                <span class="t"><b class="mono">{u.risk_key}</b> {u.title}</span>
                <Badge kind="severity" code={u.severity_code} />
              </a>
            {:else}<div class="empty"><strong>Nothing due</strong>No open risks with a due date.</div>{/each}
          {/if}
        </div>
      </div>

      <div class="card matrix-card">
        <div class="card-head">
          <h3>Risk matrix</h3>
          <div class="seg">
            <button class:on={matrixKind === 'inherent'} onclick={() => (matrixKind = 'inherent')}>Inherent</button>
            <button class:on={matrixKind === 'residual'} onclick={() => (matrixKind = 'residual')}>Residual</button>
          </div>
        </div>
        <div class="card-body mx">
          {#if !data}<div class="skeleton" style="height:240px"></div>
          {:else}
            <RiskMatrix cells={data.scoring?.[matrixKind] ?? []} kind={matrixKind} baseQuery={toQuery(filters).replace(/^\?/, '')} />
          {/if}
        </div>
      </div>

      <ChartCard title="By status" option={barOpt(data?.by_status ?? [])} height={230} onpick={pickStatus} loading={!data} />
      <ChartCard title="Open by category" option={barOpt(data?.by_category ?? [])} height={230} onpick={pickCategory} loading={!data} />
      <ChartCard title="Open by stream" option={barOpt(data?.by_team ?? [])} height={230} loading={!data}
        onpick={(p) => { const b = data?.by_team?.[p.dataIndex]; if (b) goto(drill({ open: 'true', team: [b.key === null ? 'none' : String(b.key)] })); }} />
      <ChartCard title="Open by remediation owner" option={barOpt((data?.by_owner ?? []).map((b) => ({ ...b, label: b.key ? personName(b.key) : 'Unassigned' })))} height={230} onpick={pickOwner} loading={!data} />

      <ChartCard title="Open risk age" option={barOpt(data?.aging ?? [], false, '#8c8c8c')} height={200} loading={!data}>
        {#snippet extra()}<span class="muted small">since raised</span>{/snippet}
      </ChartCard>
      <ChartCard title="How late are overdue items" option={barOpt(data?.overdue_aging ?? [], false, '#e60000')} height={200} loading={!data} />
      <div class="card">
        <div class="card-head"><h3>Top applications</h3></div>
        <div class="card-body tight">
          {#if data}
            <table class="grid">
              <thead><tr><th>SWCI</th><th class="r">Open</th><th class="r">Overdue</th></tr></thead>
              <tbody>
                {#each (heat?.applications ?? []).slice(0, 7) as a (a.id)}
                  <tr class="clickable" onclick={() => goto(`/applications/${a.id}`)}>
                    <td><b class="mono">{a.swci}</b> <span class="muted">{a.name}</span></td>
                    <td class="r num">{a.open}</td>
                    <td class="r num" class:late={a.overdue > 0}>{a.overdue}</td>
                  </tr>
                {/each}
              </tbody>
            </table>
          {:else}<div class="skeleton" style="height:200px"></div>{/if}
        </div>
      </div>
    </section>
    {#if loading && data}<div class="refreshing">Updating…</div>{/if}
  {/if}
</div>

<style>
  .filters { flex-wrap: wrap; color: var(--text-4); }
  .kpis { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 10px; margin-bottom: 14px; }
  .grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; grid-auto-flow: row dense; }
  /* :global so it also reaches ChartCard's root element */
  .grid > :global(.span-2) { grid-column: span 2; }
  .matrix-card { display: flex; flex-direction: column; }
  .matrix-card .mx { flex: 1; min-height: 260px; }
  .seg { display: inline-flex; border: 1px solid var(--border-2); border-radius: var(--radius-sm); overflow: hidden; }
  .seg button { border: 0; background: none; padding: 2px 9px; font: inherit; font-size: var(--text-sm); color: var(--text-2); cursor: pointer; }
  .seg button + button { border-left: 1px solid var(--border-2); }
  .seg button.on { background: var(--row-selected); color: var(--text-1); font-weight: 600; }
  .list { display: flex; flex-direction: column; gap: 2px; max-height: 340px; overflow: auto; }
  .tight { padding-top: 8px; overflow-x: auto; }
  .grid > * { min-width: 0; }
  .due-row { display: grid; grid-template-columns: 82px 1fr auto; align-items: center; gap: 8px; padding: 6px 4px; border-radius: var(--radius-sm); color: var(--text-1); text-decoration: none; font-size: var(--text-md); }
  .due-row:hover { background: var(--row-hover); text-decoration: none; }
  .due-row .t { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .due-row .t b { color: var(--text-3); font-weight: 500; }
  .when { font-size: var(--text-sm); color: var(--text-3); font-weight: 600; }
  .when.soon { color: var(--warning); }
  .when.late, td.late { color: var(--error); }
  .r { text-align: right; }
  .refreshing { position: fixed; bottom: 18px; left: 50%; transform: translateX(-50%); background: var(--bg-elev); border: 1px solid var(--border-2); padding: 6px 12px; border-radius: 999px; font-size: var(--text-sm); color: var(--text-3); box-shadow: var(--shadow-md); }
  @media (max-width: 1100px) { .grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
  @media (max-width: 720px) { .grid { grid-template-columns: 1fr; } .grid > :global(.span-2) { grid-column: auto; } }
</style>

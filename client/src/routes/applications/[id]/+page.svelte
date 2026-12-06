<script lang="ts">
  // Application 360 — one SWCI's risk profile, with drill-down into its risks.
  import { goto } from '$app/navigation';
  import { page } from '$app/state';
  import { api, ApiError } from '$lib/api';
  import Badge from '$lib/components/Badge.svelte';
  import { type ChartTheme } from '$lib/components/Chart.svelte';
  import ChartCard from '$lib/components/ChartCard.svelte';
  import FieldInput from '$lib/components/FieldInput.svelte';
  import Icon from '$lib/components/Icon.svelte';
  import Kpi from '$lib/components/Kpi.svelte';
  import Modal from '$lib/components/Modal.svelte';
  import { explorerHref, type Filters } from '$lib/filters';
  import { ago, fmtValue, relDays } from '$lib/format';
  import { appFields, listLabel, listOptions, personName, searchPeople, stat, teamOf, teamOptions, userOptions, valueList, sev } from '$lib/session.svelte';
  import DataGrid from '$lib/components/DataGrid.svelte';
  import AuditLog from '$lib/components/AuditLog.svelte';
  import Select from '$lib/components/Select.svelte';
  import type { GridColumn } from '$lib/grid';
  import { toast } from '$lib/toast.svelte';
  import { openQuickAdd, quick } from '$lib/quickadd.svelte';
  import { can } from '$lib/session.svelte';
  import { crewOptions, loadCrews } from '$lib/crews.svelte';
  import type { Application, Page, Risk, Summary } from '$lib/types';

  interface Overview {
    application: Application; summary: Summary;
    recently_closed: { id: number; risk_key: string; title: string; severity_code: string; status_code: string; closed_at: string; updated_by: string }[];
    remediation_owners: { owner: string | null; open: number }[];
    risk_owners: { owner: string | null; open: number }[];
  }

  const id = $derived(Number(page.params.id));
  let o = $state<Overview | null>(null);
  let openRisks = $state<Risk[]>([]);
  let error = $state<string | null>(null);

  async function load() {
    error = null;
    try {
      const [ov, rs] = await Promise.all([
        api.get<Overview>(`/api/v1/applications/${id}/overview`),
        api.get<Page<Risk>>(`/api/v1/risks?application_id=${id}&open=true&sort=-severity,due_date&page_size=500`)
      ]);
      o = ov; openRisks = rs.items;
    } catch (e) { error = e instanceof ApiError ? e.message : String(e); }
  }
  $effect(() => { void id; o = null; load(); });
  // refresh after a quick add from this page
  let seenSaved = quick.saved;
  $effect(() => { if (quick.saved !== seenSaved) { seenSaved = quick.saved; load(); } });

  const app = $derived(o?.application);
  const riskCols: GridColumn<Risk>[] = [
    { key: 'risk_key', label: 'ID', width: 100 },
    { key: 'title', label: 'Title', width: 330 },
    { key: 'severity_code', label: 'Severity', width: 110, text: (r) => sev(r.severity_code)?.label ?? r.severity_code },
    { key: 'status_code', label: 'Status', width: 150, text: (r) => stat(r.status_code)?.label ?? r.status_code },
    { key: 'due_date', label: 'Due', width: 120, text: (r) => r.due_date ?? '' },
    { key: 'remediation_owner', label: 'Owner', width: 120 }
  ];
  const s = $derived(o?.summary);
  const drill = (f: Filters) => explorerHref({ application_id: [String(id)], ...f });

  const axis = (t: ChartTheme) => ({ axisLine: { lineStyle: { color: t.grid } }, axisTick: { show: false },
    axisLabel: { color: t.muted, fontSize: 10 }, splitLine: { lineStyle: { color: t.grid, type: 'dashed' as const } } });
  const trendOpt = $derived((t: ChartTheme) => ({
    grid: { left: 30, right: 12, top: 28, bottom: 22 },
    legend: { top: 0, right: 0, textStyle: { color: t.text, fontSize: 11 }, itemWidth: 10, itemHeight: 10 },
    tooltip: { trigger: 'axis' },
    xAxis: { type: 'category', data: (s?.trend ?? []).map((m) => m.month.slice(2)), ...axis(t) },
    yAxis: { type: 'value', minInterval: 1, ...axis(t) },
    series: [
      { name: 'Open', type: 'line', smooth: true, symbol: 'none', data: (s?.trend ?? []).map((m) => m.open), lineStyle: { color: t.neutral, width: 2 }, itemStyle: { color: t.neutral }, areaStyle: { color: t.neutral, opacity: 0.08 } },
      { name: 'Overdue', type: 'line', smooth: true, symbol: 'none', data: (s?.trend ?? []).map((m) => m.overdue), lineStyle: { color: t.accent, type: 'dashed' }, itemStyle: { color: t.accent } },
      { name: 'Closed', type: 'bar', barMaxWidth: 10, data: (s?.trend ?? []).map((m) => m.closed), itemStyle: { color: '#00a37a', borderRadius: [1, 1, 0, 0] } }
    ]
  }));
  const sevOpt = $derived((t: ChartTheme) => ({
    tooltip: { trigger: 'item' },
    series: [{ type: 'pie', radius: ['55%', '80%'], label: { show: true, position: 'center', formatter: () => String(s?.kpis.open ?? 0), fontSize: 20, fontWeight: 650, color: t.text },
      itemStyle: { borderColor: t.bg, borderWidth: 2 },
      data: (s?.by_severity ?? []).map((b) => ({ name: b.label, value: b.count, code: b.key, itemStyle: { color: b.color } })) }]
  }));
  const progress = $derived.by(() => {
    if (!s) return null;
    const closed = s.by_status.filter((b) => stat(b.key)?.is_closed).reduce((a, b) => a + b.count, 0);
    return s.kpis.total ? Math.round((closed / s.kpis.total) * 100) : 0;
  });

  // ── edit profile ─────────────────────────────────────────────────────
  let editing = $state(false);
  let f = $state<Record<string, any>>({});
  let attrs = $state<Record<string, any>>({});
  let errs = $state<Record<string, string>>({});
  const fCrews = $derived(crewOptions(f.stream_id ? Number(f.stream_id) : null, f.stream_id && Number(f.stream_id) === app?.stream_id ? app?.crew : null));
  // A crew is part of a stream: in another stream the crew no longer applies.
  $effect(() => { if (editing && f.crew && !fCrews.some((o) => o.value === f.crew)) f.crew = null; });
  function startEdit() {
    if (!app) return;
    f = { name: app.name, owner: app.owner, engineering_team: app.engineering_team, business_area: app.business_area,
          region: app.region, criticality: app.criticality, lifecycle: app.lifecycle, description: app.description,
          crew: app.crew, stream_id: app.stream_id ? String(app.stream_id) : null };
    attrs = { ...app.attributes }; errs = {}; editing = true; loadCrews().catch(() => {});
  }
  async function save() {
    if (!app) return;
    try {
      const attributes: Record<string, any> = {};
      for (const d of appFields()) attributes[d.key] = attrs[d.key] === '' ? null : (attrs[d.key] ?? null);
      await api.patch(`/api/v1/applications/${app.id}`, { ...f, stream_id: f.stream_id ? Number(f.stream_id) : null, attributes, version: app.version });
      toast('Application updated'); editing = false; load();
    } catch (e) {
      if (e instanceof ApiError) { errs = e.fieldErrors; if (!Object.keys(errs).length) toast(e.message, 'error'); }
    }
  }
</script>

<div class="page dense">
  <a class="small back" href="/applications"><Icon name="arrowLeft" size={13} />Applications</a>
  {#if error}
    <div class="card empty"><strong>Application not available</strong>{error}</div>
  {:else if !o || !app || !s}
    <div class="skeleton" style="height:32px;width:40%;margin:10px 0 16px"></div><div class="skeleton" style="height:300px"></div>
  {:else}
    <div class="page-head">
      <div>
        <div class="row small muted"><b class="mono">{app.swci}</b>{#if app.criticality}<span class="chip">{app.criticality}</span>{/if}<span class="chip">{app.lifecycle}</span></div>
        <h1>{app.name}</h1>
        <div class="sub">{app.description ?? ''}</div>
      </div>
      <div class="row">
        {#if can('risk.create')}<button class="btn sm primary" onclick={() => openQuickAdd({ application: { id: app.id, swci: app.swci, name: app.name } })}><Icon name="plus" size={14} />Add risk</button>{/if}
        <a class="btn sm" href="/work/{app.id}"><Icon name="check" size={14} />Priorities</a>
        <a class="btn sm" href={drill({})}><Icon name="list" size={14} />All {s.kpis.total} risks</a>
        {#if app.can_edit}<button class="btn sm" onclick={startEdit}><Icon name="edit" size={13} />Edit profile</button>{/if}
      </div>
    </div>

    <div class="profile card">
      {#each [['Stream', teamOf(app.stream_id)?.name], ['Owner', personName(app.owner)], ['Crew', app.crew], ['Engineering team', app.engineering_team], ['Business area', app.business_area], ['Region', app.region], ['Criticality', listLabel('criticality', app.criticality)], ['Lifecycle', listLabel('app_lifecycle', app.lifecycle)]] as [l, v]}
        <div><span>{l}</span><b>{v ?? '—'}</b></div>
      {/each}
      {#each appFields() as d (d.key)}
        <div><span>{d.label}</span><b>{#if d.data_type === 'url' && app.attributes[d.key]}<a href={app.attributes[d.key]} target="_blank" rel="noreferrer">link ↗</a>{:else}{fmtValue(app.attributes[d.key])}{/if}</b></div>
      {/each}
    </div>

    <section class="kpis">
      <Kpi label="Open" value={s.kpis.open} tone="accent" href={drill({ open: 'true' })} hint={`${s.kpis.total} total`} />
      {#each s.kpis.by_top_severity as t, i}
        <Kpi label={`${t.label} open`} value={t.open} tone={i === 0 ? 'danger' : 'warn'} href={drill({ open: 'true', severity: [t.code] })} />
      {/each}
      <Kpi label="Overdue" value={s.kpis.overdue} tone="danger" href={drill({ overdue: 'true' })} />
      {#each s.kpis.due_windows.slice(0, 2) as w}<Kpi label={`Due ≤ ${w.days}d`} value={w.count} tone="warn" href={drill({ due_within: String(w.days) })} />{/each}
      <Kpi label="Remediated" value={progress !== null ? progress + '%' : '—'} tone="ok" hint="closed or accepted" />
      <Kpi label="Avg. days to close" value={s.kpis.avg_days_to_close ?? '—'} />
    </section>

    <div class="grid">
      <ChartCard cls="span-2" title="Risk trend · 12 months" option={trendOpt} height={220} />
      <ChartCard title="Open by severity" option={sevOpt} height={220} onpick={(p) => p.data?.code && goto(drill({ open: 'true', severity: [p.data.code] }))} />

      <div class="card span-2">
        <div class="card-head"><h3>Open risk items</h3><a class="small" href={drill({ open: 'true' })}>Open in Explorer →</a></div>
        <div class="tight">
          <DataGrid rows={openRisks} columns={riskCols} rowKey={(r) => r.id} onrowopen={(r) => goto(`/risks/${r.id}`)}
            exportName={`lego-${app.swci}-open-risks`} storageKey="app360" height="340px">
            {#snippet empty()}<strong>No open risks</strong>This application is clear.{/snippet}
            {#snippet cell(r: Risk, c: GridColumn<Risk>)}
              {#if c.key === 'risk_key'}<a class="mono muted" href="/risks/{r.id}">{r.risk_key}</a>
              {:else if c.key === 'title'}<a class="t" href="/risks/{r.id}">{r.title}</a>
              {:else if c.key === 'severity_code'}<Badge kind="severity" code={r.severity_code} />
              {:else if c.key === 'status_code'}<Badge kind="status" code={r.status_code} />
              {:else if c.key === 'due_date'}<span class:late={r.is_overdue}>{relDays(r.days_to_due) || '—'}</span>
              {:else}{r.remediation_owner ?? '—'}{/if}
            {/snippet}
          </DataGrid>
        </div>
      </div>
      <div class="col">
        <div class="card">
          <div class="card-head"><h3>Who owns the work</h3></div>
          <div class="card-body owners">
            {#each o.remediation_owners as w}
              <a href={w.owner ? drill({ open: 'true', remediation_owner: w.owner }) : drill({ open: 'true', unassigned: 'true' })}>
                <span>{w.owner ?? 'Unassigned'}</span><b class="num">{w.open}</b></a>
            {:else}<span class="muted small">No open items.</span>{/each}
          </div>
        </div>
        <div class="card">
          <div class="card-head"><h3>Recently closed</h3></div>
          <div class="card-body owners">
            {#each o.recently_closed as c (c.id)}
              <a href="/risks/{c.id}"><span class="t"><span class="mono muted">{c.risk_key}</span> {c.title}</span><span class="muted small">{ago(c.closed_at)}</span></a>
            {:else}<span class="muted small">Nothing closed yet.</span>{/each}
          </div>
        </div>
      </div>
    </div>
    {#if can('admin.audit')}
      <div class="history">
        <div class="hh"><h3>Change history</h3><span class="muted small">Every change to this application's profile</span></div>
        <AuditLog entityType="application" entityId={app.id} compact height="300px" />
      </div>
    {/if}
  {/if}
</div>

{#if editing}
  <Modal title={`Edit ${app?.swci}`} onclose={() => (editing = false)} width={620}>
    <div class="form">
      <label class="field">Name<input bind:value={f.name} class:invalid={!!errs.name} /></label>
      <div class="field">Application owner<div class="mt"><Select bind:value={f.owner} options={userOptions(f.owner)} remoteSearch={searchPeople} allowCustom clearable placeholder="Choose a person…" /></div></div>
      <div class="field">Stream<div class="mt"><Select bind:value={f.stream_id} options={teamOptions(app?.stream_id)} clearable placeholder="No stream" invalid={!!errs.stream_id} /></div>
        {#if errs.stream_id}<span class="field-error">{errs.stream_id}</span>{:else}<span class="muted small">New risks go to this stream. To move existing risks too, use Applications → Assign to stream.</span>{/if}</div>
      <div class="field">Crew<div class="mt"><Select bind:value={f.crew} options={fCrews} clearable disabled={!f.stream_id} invalid={!!errs.crew}
        placeholder={!f.stream_id ? 'Put it in a stream first' : fCrews.length ? 'No crew' : 'This stream has no crews yet'} /></div>
        {#if errs.crew}<span class="field-error">{errs.crew}</span>{/if}</div>
      {#each [['engineering_team', 'engineering_team', 'Engineering team'], ['business_area', 'business_area', 'Business area'], ['region', 'region', 'Region'], ['criticality', 'criticality', 'Criticality'], ['lifecycle', 'app_lifecycle', 'Lifecycle']] as [col, lk, label]}
        <div class="field">{label}
          <div class="mt"><Select bind:value={f[col]} options={listOptions(lk, f[col])} allowCustom={!valueList(lk)?.strict}
            clearable={col !== 'lifecycle'} invalid={!!errs[col]} placeholder="Choose…" /></div>
          {#if errs[col]}<span class="field-error">{errs[col]}</span>{/if}
        </div>
      {/each}
      <label class="field span">Description<textarea bind:value={f.description} rows="2"></textarea></label>
      {#each appFields() as d (d.key)}<FieldInput def={d} bind:value={attrs[d.key]} error={errs['attributes.' + d.key]} />{/each}
    </div>
    {#snippet footer()}
      <button class="btn" onclick={() => (editing = false)}>Cancel</button>
      <button class="btn primary" onclick={save}>Save</button>
    {/snippet}
  </Modal>
{/if}

<style>
  .back { display: inline-flex; align-items: center; gap: 4px; color: var(--text-3); margin-bottom: 10px; }
  .profile { display: flex; flex-wrap: wrap; gap: 6px 28px; padding: 12px 14px; margin-bottom: 12px; }
  .profile div { display: flex; flex-direction: column; gap: 2px; min-width: 120px; }
  .profile span { font-size: var(--text-sm); color: var(--text-4); text-transform: uppercase; letter-spacing: 0.04em; font-weight: 600; }
  .profile b { font-weight: 500; font-size: var(--text-md); }
  .kpis { display: grid; grid-template-columns: repeat(auto-fill, minmax(140px, 1fr)); gap: 10px; margin-bottom: 12px; }
  .grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; align-items: start; }
  /* :global so it also reaches ChartCard's root element */
  .grid > :global(.span-2) { grid-column: span 2; }
  .col { display: flex; flex-direction: column; gap: 12px; }
  .tight { padding-top: 6px; overflow: hidden; }
  .mt { margin-top: 4px; }
  .history { margin-top: 12px; }
  .hh { display: flex; align-items: baseline; gap: 10px; margin: 0 0 8px; }
  .hh h3 { font-size: var(--text-md); text-transform: uppercase; letter-spacing: 0.04em; color: var(--text-2); }
  .t { color: var(--text-1); }
  .grid > *, .col > * { min-width: 0; }
  .t { max-width: 360px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .late { color: var(--error); }
  .owners { display: flex; flex-direction: column; gap: 2px; }
  .owners a { display: flex; justify-content: space-between; gap: 8px; padding: 6px 6px; border-radius: var(--radius-sm); color: var(--text-1); font-size: var(--text-md); text-decoration: none; }
  .owners a:hover { background: var(--row-hover); }
  .owners .t { display: block; }
  .form { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
  .span { grid-column: span 2; }
  @media (max-width: 1100px) { .grid { grid-template-columns: 1fr; } .grid > :global(.span-2) { grid-column: auto; } }
</style>

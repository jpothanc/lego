<script lang="ts">
  import { goto } from '$app/navigation';
  import { page } from '$app/state';
  import { api, ApiError } from '$lib/api';
  import Badge from '$lib/components/Badge.svelte';
  import DataGrid from '$lib/components/DataGrid.svelte';
  import Icon from '$lib/components/Icon.svelte';
  import Kpi from '$lib/components/Kpi.svelte';
  import { explorerHref } from '$lib/filters';
  import { fmtDate, relDays } from '$lib/format';
  import type { GridColumn } from '$lib/grid';
  import { personName, sev, stat } from '$lib/session.svelte';
  import type { Initiative, InitiativeRisk, Summary } from '$lib/types';

  interface AppRow { id: number; swci: string; name: string; risks: number; open_risks: number }
  interface Overview {
    initiative: Initiative;
    kpis: { total: number; open: number; closed: number; blocked: number; overdue: number; apps: number; progress_pct: number };
    summary: Summary;
    applications: AppRow[];
    risks: (InitiativeRisk & { is_open: boolean; risk_owner?: string | null })[];
  }

  const id = $derived(Number(page.params.id));
  let o = $state<Overview | null>(null);
  let error = $state<string | null>(null);

  $effect(() => {
    void id;
    o = null; error = null;
    api.get<Overview>(`/api/v1/initiatives/${id}/overview`)
      .then((r) => (o = r))
      .catch((e) => (error = e instanceof ApiError ? e.message : String(e)));
  });

  const ini = $derived(o?.initiative);
  const k = $derived(o?.kpis);
  const drill = $derived(explorerHref({ initiative: [String(id)] }));

  const riskCols: GridColumn<Overview['risks'][number]>[] = [
    { key: 'risk_key', label: 'ID', width: 100 },
    { key: 'title', label: 'Title', width: 280 },
    { key: 'severity_code', label: 'Severity', width: 110, text: (r) => sev(r.severity_code)?.label ?? r.severity_code },
    { key: 'status_code', label: 'Status', width: 140, text: (r) => stat(r.status_code)?.label ?? r.status_code },
    { key: 'due_date', label: 'Due', width: 130, text: (r) => r.due_date ?? '' },
    { key: 'remediation_owner', label: 'Remediation', width: 140, text: (r) => personName(r.remediation_owner) },
  ];
  const appCols: GridColumn<AppRow>[] = [
    { key: 'swci', label: 'SWCI', width: 120 },
    { key: 'name', label: 'Application', width: 260 },
    { key: 'open_risks', label: 'Open', width: 80, align: 'right' },
    { key: 'risks', label: 'Total', width: 80, align: 'right' },
  ];

  function targetLabel(d: string | null | undefined) {
    if (!d) return null;
    return new Date(d + 'T00:00:00').toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' });
  }
</script>

<div class="page">
  <a class="small back" href="/initiatives"><Icon name="arrowLeft" size={13} />Initiatives</a>

  {#if error}
    <div class="card empty"><strong>Initiative not available</strong>{error}</div>
  {:else if !o || !ini || !k}
    <div class="skeleton" style="height:32px;width:40%;margin:10px 0 16px"></div>
    <div class="skeleton" style="height:120px;margin-bottom:12px"></div>
    <div class="skeleton" style="height:280px"></div>
  {:else}
    <div class="page-head">
      <div>
        <div class="eyebrow">
          <i class="dot" style="background:{ini.color}"></i>
          <span class="pri p{ini.priority}">{ini.priority_label}</span>
          {#if ini.target_date}<span class="target"><Icon name="clock" size={12} />Target {targetLabel(ini.target_date)}</span>{/if}
        </div>
        <h1>{ini.name}</h1>
        {#if ini.note}<p class="note">{ini.note}</p>{/if}
      </div>
      <a class="btn sm" href={drill}>Open in Explorer</a>
    </div>

    <div class="progress card">
      <div class="prog-copy">
        <strong>{k.progress_pct}% remediated</strong>
        <span class="muted">{k.closed} closed · {k.open} still open{#if k.blocked} · {k.blocked} blocked{/if}</span>
      </div>
      <div class="bar" aria-hidden="true"><span style="width:{k.progress_pct}%"></span></div>
    </div>

    <div class="kpis">
      <Kpi label="Risks" value={k.total} href={drill} />
      <Kpi label="Open" value={k.open} href={explorerHref({ initiative: [String(id)], open: 'true' })} />
      <Kpi label="Blocked" value={k.blocked} tone={k.blocked ? 'warn' : undefined}
        href={explorerHref({ initiative: [String(id)], status: ['BLOCKED'] })} />
      <Kpi label="Overdue" value={k.overdue} tone={k.overdue ? 'danger' : undefined}
        href={explorerHref({ initiative: [String(id)], overdue: 'true' })} />
      <Kpi label="Applications" value={k.apps} />
      <Kpi label="Closed" value={k.closed} tone="ok" />
    </div>

    <div class="status-row">
      {#each o.summary.by_status ?? [] as b}
        <div class="stat-chip" style="--c:{b.color || 'var(--text-4)'}">
          <b>{b.count}</b>
          <span>{b.label}</span>
        </div>
      {/each}
    </div>

    <div class="grid2">
      <div class="card">
        <div class="card-head"><h3>Applications (SWCIs)</h3><span class="muted small">{o.applications.length}</span></div>
        {#if !o.applications.length}
          <div class="empty pad"><p class="muted">No applications yet — attach this initiative on risks that have SWCIs.</p></div>
        {:else}
          <DataGrid rows={o.applications} columns={appCols} rowKey={(a) => a.id}
            onrowopen={(a) => goto(`/applications/${a.id}`)} height="320px" storageKey={`ini-${id}-apps`} exportName={`initiative-${ini.code}-apps`}>
            {#snippet cell(a: AppRow, c: GridColumn<AppRow>)}
              {#if c.key === 'swci'}<span class="mono">{a.swci}</span>
              {:else if c.key === 'name'}{a.name}
              {:else if c.key === 'open_risks'}<b class:od={a.open_risks > 0}>{a.open_risks}</b>
              {:else if c.key === 'risks'}{a.risks}{/if}
            {/snippet}
          </DataGrid>
        {/if}
      </div>

      <div class="card">
        <div class="card-head"><h3>Severity (open mix)</h3></div>
        <div class="sev-list">
          {#each (o.summary.by_severity ?? []).filter((b) => b.count) as b}
            <div class="sev">
              <span class="sw" style="background:{b.color}"></span>
              <span class="l">{b.label}</span>
              <b>{b.count}</b>
            </div>
          {:else}
            <p class="muted pad">No open risks in severity mix.</p>
          {/each}
        </div>
      </div>
    </div>

    <div class="card" style="margin-top:12px">
      <div class="card-head">
        <h3>Risks on this initiative</h3>
        <span class="muted small">{o.risks.length}{#if o.risks.length >= 500}+{/if}</span>
      </div>
      {#if !o.risks.length}
        <div class="empty pad">
          <p class="muted">Tag risks from Edit risk → Focused initiatives.</p>
        </div>
      {:else}
        <DataGrid rows={o.risks} columns={riskCols} rowKey={(r) => r.id}
          onrowopen={(r) => goto(`/risks/${r.id}`)} height="420px" storageKey={`ini-${id}-risks`} exportName={`initiative-${ini.code}-risks`}>
          {#snippet cell(r: Overview['risks'][number], c: GridColumn<Overview['risks'][number]>)}
            {#if c.key === 'risk_key'}<span class="mono">{r.risk_key}</span>
            {:else if c.key === 'title'}<span class="title" class:dim={!r.is_open}>{r.title}</span>
            {:else if c.key === 'severity_code'}<Badge kind="severity" code={r.severity_code} />
            {:else if c.key === 'status_code'}<Badge kind="status" code={r.status_code} />
            {:else if c.key === 'due_date'}
              {#if r.due_date}
                <span class:od={r.is_overdue}>{fmtDate(r.due_date)}{#if r.days_to_due != null} · {relDays(r.days_to_due)}{/if}</span>
              {:else}<span class="muted">—</span>{/if}
            {:else if c.key === 'remediation_owner'}{personName(r.remediation_owner) || '—'}
            {/if}
          {/snippet}
        </DataGrid>
      {/if}
    </div>
  {/if}
</div>

<style>
  .back { display: inline-flex; align-items: center; gap: 4px; color: var(--text-3); margin-bottom: 10px; }
  .page-head { display: flex; justify-content: space-between; gap: 12px; align-items: flex-start; flex-wrap: wrap; margin-bottom: 14px; }
  .eyebrow { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-bottom: 6px; }
  .dot { width: 8px; height: 8px; border-radius: 50%; }
  .pri {
    font-size: 10px; font-weight: 700; letter-spacing: 0.04em; text-transform: uppercase;
    padding: 2px 6px; border-radius: 999px; background: var(--bg-3); color: var(--text-3);
  }
  .pri.p1 { background: var(--error-soft); color: var(--error); }
  .pri.p2 { background: var(--due-soft); color: var(--due); }
  .target { display: inline-flex; align-items: center; gap: 4px; font-size: var(--text-sm); color: var(--text-3); font-weight: 600; }
  .note { margin: 6px 0 0; color: var(--text-3); font-size: var(--text-md); max-width: 640px; white-space: pre-wrap; }
  .progress { padding: 12px 14px; margin-bottom: 12px; }
  .prog-copy { display: flex; justify-content: space-between; gap: 10px; flex-wrap: wrap; margin-bottom: 8px; font-size: var(--text-sm); }
  .bar { height: 6px; border-radius: 999px; background: var(--bg-3); overflow: hidden; }
  .bar span { display: block; height: 100%; background: var(--success); border-radius: 999px; }
  .kpis { display: grid; grid-template-columns: repeat(auto-fill, minmax(140px, 1fr)); gap: 10px; margin-bottom: 12px; }
  .status-row { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 12px; }
  .stat-chip {
    display: flex; align-items: baseline; gap: 6px; padding: 6px 10px; border-radius: var(--radius-sm);
    border: 1px solid var(--border-1); background: var(--bg-1); font-size: var(--text-sm);
  }
  .stat-chip b { color: var(--c); font-variant-numeric: tabular-nums; }
  .stat-chip span { color: var(--text-3); }
  .grid2 { display: grid; grid-template-columns: 1.4fr 1fr; gap: 12px; align-items: start; }
  .card-head { display: flex; justify-content: space-between; align-items: center; padding: 12px 14px 0; }
  .card-head h3 { margin: 0; font-size: var(--text-base); }
  .pad { padding: 16px; }
  .sev-list { padding: 10px 14px 14px; display: flex; flex-direction: column; gap: 6px; }
  .sev { display: flex; align-items: center; gap: 8px; font-size: var(--text-md); }
  .sev .sw { width: 8px; height: 8px; border-radius: 50%; flex: none; }
  .sev .l { flex: 1; color: var(--text-2); }
  .title.dim { color: var(--text-4); }
  .od { color: var(--error); }
  @media (max-width: 900px) { .grid2 { grid-template-columns: 1fr; } }
</style>

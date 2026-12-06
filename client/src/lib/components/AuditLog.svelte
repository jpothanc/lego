<script lang="ts">
  import DatePicker from './DatePicker.svelte';
  // Audit log: every change across Lego — who, when, what, old → new, why,
  // from where. Server-side search and paging; export to CSV/Excel with one
  // line per changed field. Pass entityType/entityId to show one record's
  // history (e.g. on Application 360).
  import { api, ApiError, qs } from '$lib/api';
  import DataGrid from './DataGrid.svelte';
  import Icon from './Icon.svelte';
  import Modal from './Modal.svelte';
  import SearchBox from './SearchBox.svelte';
  import Select from './Select.svelte';
  import FilterMenu from './FilterMenu.svelte';
  import { ago, fmtDateTime, humanize } from '$lib/format';
  import type { GridColumn } from '$lib/grid';
  import { cat, personName, sev, stat } from '$lib/session.svelte';

  interface Change { field: string; old: any; new: any }
  interface Entry {
    id: number; at: string; actor: string; acted_by?: string | null; entity_type: string; entity_kind: string; entity_id: string;
    entity_label: string; href: string | null; action: string; changes: Change[]; reason: string | null;
    correlation_id: string | null; client_ip: string | null; user_agent: string | null;
  }
  interface Facets {
    entity_types: { value: string; label: string }[]; actions: string[]; actors: string[];
    total: number; last_7d: number; last_14d: number; last_30d: number;
  }

  let { entityType = null, entityId = null, compact = false, height = 'calc(100vh - 330px)' }:
    { entityType?: string | null; entityId?: string | number | null; compact?: boolean; height?: string } = $props();

  let q = $state('');
  let types = $state<string[]>([]);
  let actions = $state<string[]>([]);
  let actors = $state<string[]>([]);
  let range = $state<string | null>(null);
  let from = $state('');
  let to = $state('');
  let page = $state(1);
  const pageSize = 200;

  let data = $state<{ items: Entry[]; total: number } | null>(null);
  let facets = $state<Facets | null>(null);
  let error = $state<string | null>(null);
  let loading = $state(false);
  let detail = $state<Entry | null>(null);

  function setRange(v: string | null) {
    range = v;
    const d = (n: number) => { const x = new Date(); x.setDate(x.getDate() - n); return x.toISOString().slice(0, 10); };
    if (v === 'today') { from = d(0); to = ''; }
    else if (v === '7d') { from = d(7); to = ''; }
    else if (v === '14d') { from = d(14); to = ''; }
    else if (v === '30d') { from = d(30); to = ''; }
    else if (!v) { from = ''; to = ''; }
  }

  function applyWindow(days: number) {
    setRange(`${days}d`);
    page = 1;
  }

  const params = $derived({
    q: q.trim(), entity_type: entityType ? [entityType] : types, entity_id: entityId ?? undefined,
    action: actions, actor: actors, from, to
  });

  let qTimer: ReturnType<typeof setTimeout>;
  let qLive = $state('');
  function onQ() { clearTimeout(qTimer); qTimer = setTimeout(() => { q = qLive; page = 1; }, 300); }

  $effect(() => {
    const p = params; const pg = page;
    const ctl = new AbortController();
    loading = true;
    api.get<{ items: Entry[]; total: number }>('/api/v1/audit' + qs({ ...p, page: pg, page_size: pageSize }), ctl.signal)
      .then((r) => { data = r; error = null; })
      .catch((e) => { if (e.name !== 'AbortError') error = e instanceof ApiError ? e.message : String(e); })
      .finally(() => { if (!ctl.signal.aborted) loading = false; });
    return () => ctl.abort();
  });
  $effect(() => { if (!compact) api.get<Facets>('/api/v1/audit/facets').then((f) => (facets = f)).catch(() => {}); });
  $effect(() => { void types; void actions; void actors; void from; void to; page = 1; });

  const pages = $derived(data ? Math.max(1, Math.ceil(data.total / pageSize)) : 1);
  const exportHref = (fmt: string) => api.href('/api/v1/audit/export' + qs({ ...params, format: fmt }));

  // ── presentation ─────────────────────────────────────────────────────
  const ACTION_LABEL: Record<string, string> = {
    created: 'Created', updated: 'Updated', deleted: 'Deleted', status_changed: 'Status changed', owner_changed: 'Owner changed',
    due_date_changed: 'Due date changed', commented: 'Commented', comment_removed: 'Comment removed',
    role_changed: 'Role changed', activated: 'Reactivated',
    deactivated: 'Deactivated', permissions_changed: 'Permissions changed', item_added: 'Value added', item_updated: 'Value updated',
    item_deleted: 'Value deleted', reordered: 'Reordered', imported: 'Imported', notified: 'Notified',
    archived: 'Archived', restored: 'Restored', purged: 'Permanently deleted',
  };
  const tone = (a: string) => (a === 'deleted' || a === 'item_deleted' || a === 'deactivated' || a === 'archived' || a === 'purged' ? 'del'
    : a === 'created' || a === 'item_added' || a === 'imported' || a === 'activated' || a === 'restored' ? 'add'
    : a === 'permissions_changed' || a === 'role_changed' ? 'sec' : 'chg');
  function show(field: string, v: any): string {
    if (v === null || v === undefined || v === '') return '∅';
    if (field === 'status_code') return stat(v)?.label ?? String(v);
    if (field === 'severity_code') return sev(v)?.label ?? String(v);
    if (field === 'category_code') return cat(v)?.label ?? String(v);
    if (/owner$/.test(field)) return personName(v);
    if (Array.isArray(v)) return v.length ? v.join(', ') : '∅';
    if (typeof v === 'boolean') return v ? 'Yes' : 'No';
    if (typeof v === 'object') return JSON.stringify(v);
    return String(v);
  }
  const fieldName = (f: string) => humanize(f.replace(/^attributes\./, ''));
  const summary = (e: Entry) => e.changes.map((c) => `${fieldName(c.field)}: ${c.old === null || c.old === undefined ? '' : show(c.field, c.old) + ' → '}${show(c.field, c.new)}`).join('; ');
  const browser = (ua: string | null) => !ua ? '' : /Edg\//.test(ua) ? 'Edge' : /Chrome\//.test(ua) ? 'Chrome' : /Firefox\//.test(ua) ? 'Firefox'
    : /Safari\//.test(ua) ? 'Safari' : /python|httpx|curl/i.test(ua) ? 'API client' : 'Other';

  const cols = $derived<GridColumn<Entry>[]>([
    { key: 'at', label: 'When', width: 150, text: (e) => fmtDateTime(e.at) },
    { key: 'actor', label: 'Who', width: 210, text: (e) => personName(e.actor) + (e.acted_by ? ` (by ${personName(e.acted_by)})` : '') },
    ...(entityId ? [] : [{ key: 'entity_kind', label: 'Record type', width: 120 } as GridColumn<Entry>,
      { key: 'entity_label', label: 'Record', width: 280 } as GridColumn<Entry>]),
    { key: 'action', label: 'Action', width: 150, text: (e) => ACTION_LABEL[e.action] ?? humanize(e.action) },
    { key: 'changes', label: 'What changed', width: 460, sortable: false, text: summary },
    { key: 'reason', label: 'Reason', width: 220, text: (e) => e.reason ?? '' },
    ...(compact ? [] : [{ key: 'client_ip', label: 'From', width: 150, text: (e) => [e.client_ip, browser(e.user_agent)].filter(Boolean).join(' · ') } as GridColumn<Entry>])
  ]);
  const activeFilters = $derived(!!(q || types.length || actions.length || actors.length || from || to));
  function clearAll() { q = ''; qLive = ''; types = []; actions = []; actors = []; setRange(null); }
</script>

{#if !compact && facets}
  <div class="stats">
    <button type="button" class="stat card" class:on={range === '7d'} onclick={() => applyWindow(7)}>
      <span>Last 7 days</span><b>{facets.last_7d.toLocaleString()}</b>
    </button>
    <button type="button" class="stat card" class:on={range === '14d'} onclick={() => applyWindow(14)}>
      <span>Last 14 days</span><b>{facets.last_14d.toLocaleString()}</b>
    </button>
    <button type="button" class="stat card" class:on={range === '30d'} onclick={() => applyWindow(30)}>
      <span>Last 30 days</span><b>{facets.last_30d.toLocaleString()}</b>
    </button>
    <div class="stat card"><span>All time</span><b>{facets.total.toLocaleString()}</b>
      <em>{facets.actors.length} people · append-only</em></div>
  </div>
{/if}

<div class="card">
  {#if !compact}
    <div class="filters">
      <SearchBox bind:value={qLive} oninput={onQ} onclear={() => { clearTimeout(qTimer); q = ''; qLive = ''; page = 1; }}
        placeholder="Search: RSK-00012, SWCI, field, value, reason, correlation id…" ariaLabel="Search audit" size="sm" />
      {#if facets}
        <FilterMenu label="Record type" bind:selected={types} options={facets.entity_types} />
        <FilterMenu label="Action" bind:selected={actions} options={facets.actions.map((a) => ({ value: a, label: ACTION_LABEL[a] ?? humanize(a) }))} />
        <FilterMenu label="Who" bind:selected={actors} options={facets.actors.map((a) => ({ value: a, label: personName(a) }))} />
      {/if}
      <div class="rng"><Select size="sm" value={range} onchange={setRange} placeholder="Any time" clearable label="Time range"
        options={[{ value: 'today', label: 'Today' }, { value: '7d', label: 'Last 7 days' }, { value: '14d', label: 'Last 14 days' },
                  { value: '30d', label: 'Last 30 days' }, { value: 'custom', label: 'Custom range…' }]} /></div>
      {#if range === 'custom'}
        <span class="dt"><DatePicker size="sm" bind:value={from} label="From" /></span><span class="muted small">to</span><span class="dt"><DatePicker size="sm" bind:value={to} label="To" /></span>
      {/if}
      {#if activeFilters}<button class="btn ghost sm" onclick={clearAll}>Clear</button>{/if}
      <span class="spacer"></span>
      <a class="btn sm" href={exportHref('csv')} download title="All matching entries, one line per changed field"><Icon name="download" size={14} />Export CSV</a>
      <a class="btn sm" href={exportHref('xlsx')} download><Icon name="download" size={14} />Excel</a>
    </div>
  {/if}

  {#if error}
    <div class="empty"><strong>Couldn't load the audit log</strong>{error}</div>
  {:else if !data}
    <div style="padding:14px">{#each Array(6) as _}<div class="skeleton" style="height:26px;margin-bottom:6px"></div>{/each}</div>
  {:else}
    <DataGrid rows={data.items} columns={cols} rowKey={(e) => e.id} mode="server" sort="" onsort={() => {}} {loading}
      onrowopen={(e) => (detail = e)} exportName="lego-audit-page" storageKey={compact ? 'audit-compact' : 'audit'} {height}
      countLabel={`of ${data.total.toLocaleString()}`}>
      {#snippet toolbar()}<span class="hint">Double-click or Enter for full details · newest first</span>{/snippet}
      {#snippet empty()}<strong>No changes recorded{activeFilters ? ' for these filters' : ' yet'}</strong>{/snippet}
      {#snippet cell(e: Entry, c: GridColumn<Entry>)}
        {#if c.key === 'at'}<span title={fmtDateTime(e.at)}>{fmtDateTime(e.at)}</span>
        {:else if c.key === 'actor'}<span title={e.acted_by ? `${e.actor}, done by ${e.acted_by} acting for them (View as)` : e.actor}>{personName(e.actor)}{#if e.acted_by}<small class="by"> · by {personName(e.acted_by)}</small>{/if}</span>
        {:else if c.key === 'entity_label'}{#if e.href}<a href={e.href}>{e.entity_label}</a>{:else}{e.entity_label}{/if}
        {:else if c.key === 'action'}<span class="act {tone(e.action)}">{ACTION_LABEL[e.action] ?? humanize(e.action)}</span>
        {:else if c.key === 'changes'}
          <span class="chg-cell">
            {#each e.changes.slice(0, 3) as ch}
              <span class="ch"><b>{fieldName(ch.field)}</b>
                {#if ch.old !== null && ch.old !== undefined && e.action !== 'created'}<s>{show(ch.field, ch.old)}</s> →{/if}
                <i>{show(ch.field, ch.new)}</i></span>
            {/each}
            {#if e.changes.length > 3}<span class="muted">+{e.changes.length - 3} more</span>{/if}
          </span>
        {:else if c.key === 'reason'}{#if e.reason}<span class="reason">“{e.reason}”</span>{/if}
        {:else if c.key === 'client_ip'}<span class="muted">{[e.client_ip, browser(e.user_agent)].filter(Boolean).join(' · ')}</span>
        {:else}{(e as any)[c.key] ?? ''}{/if}
      {/snippet}
    </DataGrid>
    {#if pages > 1}
      <div class="pager">
        <span class="muted small">{((page - 1) * pageSize + 1).toLocaleString()}–{Math.min(data.total, page * pageSize).toLocaleString()} of {data.total.toLocaleString()}</span>
        <span class="spacer"></span>
        <button class="btn sm" disabled={page <= 1} onclick={() => page--}>Newer</button>
        <span class="small">Page {page} of {pages}</span>
        <button class="btn sm" disabled={page >= pages} onclick={() => page++}>Older</button>
      </div>
    {/if}
  {/if}
</div>

{#if detail}
  {@const d = detail}
  <Modal title={`${ACTION_LABEL[d.action] ?? humanize(d.action)} · ${d.entity_kind}`} onclose={() => (detail = null)} width={680}>
    <dl class="meta">
      <dt>Record</dt><dd>{#if d.href}<a href={d.href}>{d.entity_label}</a>{:else}{d.entity_label}{/if}</dd>
      <dt>When</dt><dd>{fmtDateTime(d.at)} <span class="muted small">({ago(d.at)})</span></dd>
      <dt>Who</dt><dd>{personName(d.actor)} <span class="muted small mono">{d.actor}</span></dd>
      {#if d.acted_by}<dt>Done by</dt><dd>{personName(d.acted_by)} <span class="muted small mono">{d.acted_by}</span> <span class="muted small">acting for {personName(d.actor)} (View as)</span></dd>{/if}
      {#if d.reason}<dt>Reason</dt><dd class="reason">“{d.reason}”</dd>{/if}
      <dt>From</dt><dd>{d.client_ip ?? '—'}{#if d.user_agent} · <span class="muted small" title={d.user_agent}>{browser(d.user_agent)}</span>{/if}</dd>
      <dt>Correlation id</dt><dd class="mono small">{d.correlation_id ?? '—'}</dd>
    </dl>
    {#if d.changes.length}
      <table class="diff">
        <thead><tr><th>Field</th><th>Before</th><th>After</th></tr></thead>
        <tbody>
          {#each d.changes as ch}
            <tr><td><b>{fieldName(ch.field)}</b></td>
              <td class="old">{d.action === 'created' ? '—' : show(ch.field, ch.old)}</td>
              <td class="new">{show(ch.field, ch.new)}</td></tr>
          {/each}
        </tbody>
      </table>
    {:else}<p class="muted small">No field-level details for this entry.</p>{/if}
    {#snippet footer()}<button class="btn" onclick={() => (detail = null)}>Close</button>{/snippet}
  </Modal>
{/if}

<style>
  .dt { width: 140px; }
  .stats { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; margin-bottom: 12px; }
  .stat { padding: 12px 14px; display: flex; flex-direction: column; gap: 2px; text-align: left; font: inherit; color: inherit; border: 0; background: var(--tile-bg); border-radius: 20px; }
  button.stat { cursor: pointer; }
  button.stat:hover { border-color: var(--border-3); background: var(--bg-2); }
  button.stat.on { border-color: color-mix(in srgb, var(--accent) 45%, var(--border-2)); background: var(--nav-active-bg); }
  .stat span { font-size: var(--text-sm); color: var(--text-3); text-transform: uppercase; letter-spacing: 0.04em; font-weight: 600; }
  .stat b { font-size: 22px; font-weight: 650; }
  .stat em { font-style: normal; font-size: var(--text-sm); color: var(--text-4); }
  .filters { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; padding: 10px; border-bottom: 1px solid var(--border-1); }
  .filters :global(.sb) { flex: 1 1 300px; min-width: 220px; }
  .rng { width: 150px; }
  .hint { font-size: var(--text-sm); color: var(--text-4); }
  .act { display: inline-flex; height: 20px; align-items: center; padding: 0 8px; border-radius: 999px; font-size: var(--text-sm); font-weight: 600; background: var(--bg-3); color: var(--text-2); }
  .act.add { background: var(--success-soft); color: var(--success); }
  .act.del { background: var(--error-soft); color: var(--error); }
  .act.sec { background: var(--warning-soft); color: var(--warning); }
  .chg-cell { display: inline-flex; gap: 12px; overflow: hidden; }
  .ch { white-space: nowrap; }
  .ch b { font-weight: 600; color: var(--text-3); margin-right: 4px; }
  .ch s { color: var(--text-4); }
  .ch i { font-style: normal; color: var(--text-1); font-weight: 500; }
  .reason { font-style: italic; color: var(--text-2); }
  .pager { display: flex; align-items: center; gap: 8px; padding: 8px 12px; border-top: 1px solid var(--border-1); }
  .meta { display: grid; grid-template-columns: 130px 1fr; gap: 6px 12px; margin: 0 0 14px; font-size: var(--text-md); }
  .meta dt { color: var(--text-3); }
  .meta dd { margin: 0; overflow-wrap: anywhere; }
  .diff { width: 100%; border-collapse: separate; border-spacing: 0; font-size: var(--text-md); }
  .diff th { text-align: left; padding: 7px 10px; border-bottom: 1px solid var(--border-2); color: var(--text-3); font-size: var(--text-sm); text-transform: uppercase; letter-spacing: 0.03em; }
  .diff td { padding: 7px 10px; border-bottom: 1px solid var(--border-1); vertical-align: top; overflow-wrap: anywhere; }
  .diff .old { color: var(--text-3); text-decoration: line-through; }
  .diff .new { color: var(--text-1); font-weight: 500; }
  .empty { padding: 36px 16px; text-align: center; color: var(--text-3); }
  @media (max-width: 800px) { .stats { grid-template-columns: 1fr 1fr; } }
  .by { color: var(--warning); font-weight: 600; }
</style>

<script lang="ts">
  // Soft-deleted risks — restore to active work or permanently erase.
  import { api, ApiError, qs } from '$lib/api';
  import Badge from '$lib/components/Badge.svelte';
  import DataGrid from '$lib/components/DataGrid.svelte';
  import Icon from '$lib/components/Icon.svelte';
  import SearchBox from '$lib/components/SearchBox.svelte';
  import { ago, fmtDateTime } from '$lib/format';
  import type { GridColumn } from '$lib/grid';
  import { personName } from '$lib/session.svelte';
  import { askConfirm } from '$lib/confirm.svelte';
  import { toast } from '$lib/toast.svelte';
  import type { Risk } from '$lib/types';

  let items = $state<Risk[]>([]);
  let total = $state(0);
  let loading = $state(true);
  let error = $state<string | null>(null);
  let q = $state('');
  let busyId = $state<number | null>(null);

  async function load() {
    loading = true; error = null;
    try {
      const r = await api.get<{ items: Risk[]; total: number }>(
        '/api/v1/admin/archive/risks' + qs({ q: q.trim() || undefined, page_size: 200 }));
      items = r.items;
      total = r.total;
    } catch (e) {
      error = e instanceof ApiError ? e.message : String(e);
    } finally { loading = false; }
  }
  $effect(() => { void q; const t = setTimeout(load, q ? 250 : 0); return () => clearTimeout(t); });

  async function restore(r: Risk) {
    if (!await askConfirm({
      title: `Restore ${r.risk_key}`,
      message: 'Put this risk back on the active risk list?',
      detail: 'It will show again in Explorer, My work and dashboards.',
      confirmLabel: 'Restore',
    })) return;
    busyId = r.id;
    try {
      const restored = await api.post<Risk>(`/api/v1/admin/archive/risks/${r.id}/restore`);
      items = items.filter((x) => x.id !== r.id);
      total = Math.max(0, total - 1);
      toast(`${restored.risk_key} restored`, 'ok', 4000, { href: `/risks/${restored.id}`, text: 'Open' });
    } catch (e) {
      toast(e instanceof ApiError ? e.message : String(e), 'error');
    } finally { busyId = null; }
  }

  async function purge(r: Risk) {
    if (!await askConfirm({
      title: `Delete ${r.risk_key} forever`,
      message: 'Permanently erase this archived risk?',
      detail: 'This cannot be undone. Comments, evidence files and related records for this risk will be removed.',
      tone: 'danger',
      confirmLabel: 'Delete forever',
      requireText: r.risk_key,
    })) return;
    busyId = r.id;
    try {
      await api.del(`/api/v1/admin/archive/risks/${r.id}`);
      items = items.filter((x) => x.id !== r.id);
      total = Math.max(0, total - 1);
      toast(`${r.risk_key} permanently deleted`);
    } catch (e) {
      toast(e instanceof ApiError ? e.message : String(e), 'error');
    } finally { busyId = null; }
  }

  const cols: GridColumn<Risk>[] = [
    { key: 'risk_key', label: 'Key', width: 110 },
    { key: 'title', label: 'Title', width: 280 },
    { key: 'severity_code', label: 'Severity', width: 110 },
    { key: 'status_code', label: 'Status', width: 130 },
    { key: 'archived_at', label: 'Archived', width: 160, text: (r) => r.archived_at ? ago(r.archived_at) : '' },
    { key: 'archived_by', label: 'By', width: 140, text: (r) => personName(r.archived_by) || r.archived_by || '' },
    { key: 'actions', label: '', width: 200, sortable: false, filterable: false, text: () => '' },
  ];
</script>

<div class="card">
  <div class="card-head">
    <div>
      <h3>Risk archive</h3>
      <div class="sub muted">Soft-deleted risks. Restore them to Explorer, or erase permanently.</div>
    </div>
    <div class="row gap">
      <SearchBox bind:value={q} placeholder="Search key, title, who archived…" ariaLabel="Search archive" size="sm" />
      <button class="btn sm" disabled={loading} onclick={load}><Icon name="refresh" size={13} />Refresh</button>
    </div>
  </div>

  {#if error}
    <div class="pad"><strong>Couldn’t load archive</strong><div class="muted">{error}</div></div>
  {:else if loading && !items.length}
    <div class="pad">{#each Array(5) as _}<div class="skeleton" style="height:28px;margin-bottom:6px"></div>{/each}</div>
  {:else if !items.length}
    <div class="empty pad">
      <Icon name="check" size={22} />
      <strong>Archive is empty</strong>
      <p class="muted">When someone archives a risk, it shows up here.</p>
    </div>
  {:else}
    <div class="meta muted small">{total} archived</div>
    <DataGrid rows={items} columns={cols} rowKey={(r) => r.id} exportName="lego-archive" storageKey="admin-archive" height="calc(100vh - 320px)">
      {#snippet cell(r: Risk, c: GridColumn<Risk>)}
        {#if c.key === 'risk_key'}<span class="mono">{r.risk_key}</span>
        {:else if c.key === 'title'}<span class="title">{r.title}</span>
        {:else if c.key === 'severity_code'}<Badge kind="severity" code={r.severity_code} />
        {:else if c.key === 'status_code'}<Badge kind="status" code={r.status_code} />
        {:else if c.key === 'archived_at'}
          <span title={fmtDateTime(r.archived_at)}>{r.archived_at ? ago(r.archived_at) : '—'}</span>
        {:else if c.key === 'archived_by'}{personName(r.archived_by) || r.archived_by || '—'}
        {:else if c.key === 'actions'}
          <span class="acts">
            <button class="btn sm" disabled={busyId === r.id} onclick={() => restore(r)}>Restore</button>
            <button class="btn sm danger" disabled={busyId === r.id} onclick={() => purge(r)}>Delete forever</button>
          </span>
        {/if}
      {/snippet}
    </DataGrid>
  {/if}
</div>

<style>
  .card-head { display: flex; justify-content: space-between; gap: 12px; align-items: flex-start; flex-wrap: wrap; }
  .sub { font-size: var(--text-sm); margin-top: 2px; }
  .row.gap { display: flex; gap: 6px; align-items: center; }
  .row.gap :global(.sb) { flex: 0 1 260px; min-width: 200px; height: 30px; }
  .pad { padding: 16px; }
  .meta { padding: 8px 14px 0; }
  .empty { display: flex; flex-direction: column; align-items: center; gap: 6px; text-align: center; padding: 36px 16px; }
  .acts { display: inline-flex; gap: 4px; }
  .title { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
</style>

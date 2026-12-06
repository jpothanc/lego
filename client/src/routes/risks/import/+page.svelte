<script lang="ts">
  import { viewAsHeaders } from '$lib/viewas';
  // Bulk import: drop a file (or paste cells from Excel) → check the mapping
  // and preview → import. Nothing is written until "Import".
  import { api, ApiError } from '$lib/api';
  import Icon from '$lib/components/Icon.svelte';
  import Select from '$lib/components/Select.svelte';
  import DataGrid from '$lib/components/DataGrid.svelte';
  import type { GridColumn } from '$lib/grid';
  import { ago } from '$lib/format';
  import { can } from '$lib/session.svelte';
  import { toast } from '$lib/toast.svelte';

  type Action = 'create' | 'update' | 'duplicate' | 'unchanged' | 'error';
  interface RowResult { row: number; action: Action; errors: { field: string; message: string }[]; title: string; swci: string;
    risk_id: number | null; risk_key: string | null; duplicate_of?: string; changes?: string[] }
  interface Summary { total: number; create: number; update: number; duplicate: number; unchanged: number; error: number }
  interface Target { key: string; label: string; required: boolean; custom?: boolean }
  interface Batch { id: number; filename: string; created_at: string; created_by: string; total: number; created: number;
    updated: number; skipped: number; failed: number; errors: { row: number; field: string; message: string }[] }

  let step = $state<'upload' | 'review' | 'done'>('upload');
  let busy = $state(false);
  let error = $state<string | null>(null);
  let filename = $state('');
  let headers = $state<string[]>([]);
  let rows = $state<string[][]>([]);
  let mapping = $state<Record<string, string>>({});
  let targets = $state<Target[]>([]);
  let dupMode = $state<'skip' | 'update'>('skip');
  let summary = $state<Summary | null>(null);
  let mappingError = $state<string | null>(null);
  let results = $state<RowResult[]>([]);
  let show = $state<'all' | Action>('all');
  let history = $state<Batch[]>([]);
  let committed = $state<{ summary: Summary; results: RowResult[]; batch_id: number } | null>(null);
  let dragging = $state(false);
  let paste = $state('');
  let fileInput = $state<HTMLInputElement | null>(null);

  async function loadHistory() { try { history = (await api.get<{ items: Batch[] }>('/api/v1/imports')).items; } catch { history = []; } }
  $effect(() => { loadHistory(); });

  async function upload(file: File) {
    busy = true; error = null;
    const fd = new FormData();
    fd.append('file', file);
    try {
      const res = await fetch(api.href('/api/v1/imports/parse'), { method: 'POST', headers: viewAsHeaders(), body: fd });
      const json = await res.json();
      if (!res.ok) throw new ApiError(res.status, json?.error?.code ?? 'error', json?.error?.message ?? 'Upload failed', json?.error?.details, null);
      filename = json.filename; headers = json.headers; rows = json.rows; mapping = json.mapping; targets = json.targets;
      summary = json.summary; results = json.results; mappingError = json.mapping_error ?? null;
      show = json.summary.error ? 'error' : 'all';
      step = 'review';
    } catch (e) {
      error = e instanceof ApiError ? e.message : 'Upload failed: ' + String(e);
    } finally { busy = false; }
  }
  function onFile(e: Event) { const f = (e.target as HTMLInputElement).files?.[0]; if (f) upload(f); }
  function onDrop(e: DragEvent) { e.preventDefault(); dragging = false; const f = e.dataTransfer?.files?.[0]; if (f) upload(f); }
  function usePaste() {
    const text = paste.trim();
    if (!text) return;
    upload(new File([text], 'pasted-cells.tsv', { type: 'text/tab-separated-values' }));
  }

  let vTimer: ReturnType<typeof setTimeout>;
  function revalidate() {
    clearTimeout(vTimer);
    vTimer = setTimeout(async () => {
      busy = true; error = null;
      try {
        const r = await api.post<{ summary: Summary; results: RowResult[]; mapping_error?: string }>('/api/v1/imports/validate',
          { filename, headers, rows, mapping, duplicate_mode: dupMode });
        summary = r.summary; results = r.results; mappingError = r.mapping_error ?? null;
      } catch (e) { error = e instanceof ApiError ? e.message : String(e); }
      finally { busy = false; }
    }, 250);
  }
  function setMap(h: string, t: string) {
    // a target can only be used once: unmap any other column using it
    const m = { ...mapping };
    if (t) for (const k of Object.keys(m)) if (m[k] === t) m[k] = '';
    m[h] = t; mapping = m; revalidate();
  }

  async function commit() {
    busy = true; error = null;
    try {
      committed = await api.post('/api/v1/imports/commit', { filename, headers, rows, mapping, duplicate_mode: dupMode });
      step = 'done';
      toast(`Imported ${committed!.summary.create} new, ${committed!.summary.update} updated`);
      loadHistory();
    } catch (e) { error = e instanceof ApiError ? e.message : String(e); }
    finally { busy = false; }
  }
  function reset() { step = 'upload'; committed = null; summary = null; results = []; paste = ''; error = null; if (fileInput) fileInput.value = ''; }

  const missingRequired = $derived(targets.filter((t) => t.required && !Object.values(mapping).includes(t.key))
    .filter(() => !Object.values(mapping).includes('risk_key')));
  const sample = (i: number) => rows.slice(0, 3).map((r) => r[i]).filter(Boolean).join(' · ');
  const visible = $derived(show === 'all' ? results : results.filter((r) => r.action === show));
  const toImport = $derived(summary ? summary.create + summary.update : 0);
  const detail = (r: RowResult) => r.action === 'error' ? r.errors.map((e) => e.message).join('; ')
    : r.action === 'duplicate' ? `matches ${r.duplicate_of}` : r.action === 'update' ? `${r.risk_key}: ${r.changes?.join(', ')}`
    : r.action === 'unchanged' ? `${r.risk_key} already matches` : 'will be created';
  const resultCols: GridColumn<RowResult>[] = [
    { key: 'row', label: 'Row', width: 64, align: 'right' },
    { key: 'action', label: 'Result', width: 110, text: (r) => LABEL[r.action] },
    { key: 'title', label: 'Title', width: 300 },
    { key: 'swci', label: 'SWCI', width: 130 },
    { key: 'detail', label: 'Details', width: 420, value: detail, text: detail }
  ];
  const histCols: GridColumn<Batch>[] = [
    { key: 'filename', label: 'File', width: 220 },
    { key: 'created_by', label: 'By', width: 120 },
    { key: 'created_at', label: 'When', width: 150, text: (b) => b.created_at.slice(0, 16).replace('T', ' ') },
    { key: 'total', label: 'Rows', width: 80, align: 'right' },
    { key: 'created', label: 'New', width: 80, align: 'right' },
    { key: 'updated', label: 'Updated', width: 90, align: 'right' },
    { key: 'skipped', label: 'Skipped', width: 90, align: 'right' },
    { key: 'failed', label: 'Failed', width: 80, align: 'right' },
    { key: 'errors', label: 'First errors', width: 360, sortable: false, text: (b) => b.errors.slice(0, 3).map((e) => `Row ${e.row}: ${e.message}`).join('; ') }
  ];
  const LABEL: Record<Action, string> = { create: 'New', update: 'Update', duplicate: 'Duplicate', unchanged: 'No change', error: 'Error' };
</script>

<div class="page dense">
  <div class="page-head">
    <div>
      <a class="small back" href="/risks"><Icon name="arrowLeft" size={13} />Risk Explorer</a>
      <h1>Import risks</h1>
      <div class="sub">Excel or CSV, up to 5,000 rows. You'll see a full preview before anything is saved.</div>
    </div>
    <a class="btn sm" href={api.href('/api/v1/imports/template')} download><Icon name="download" size={14} />Download template</a>
  </div>

  <ol class="steps">
    <li class:on={step === 'upload'} class:done={step !== 'upload'}><span>1</span>Upload</li>
    <li class:on={step === 'review'} class:done={step === 'done'}><span>2</span>Review</li>
    <li class:on={step === 'done'}><span>3</span>Done</li>
  </ol>

  {#if error}<div class="banner"><Icon name="alert" size={15} />{error}</div>{/if}

  {#if !can('risk.create')}
    <div class="card empty"><strong>You can't import risks</strong>Ask an administrator for the Risk Lead or Application Owner role.</div>
  {:else if step === 'upload'}
    <div class="up-grid">
      <label class="drop card" class:drag={dragging} class:busy
        ondragover={(e) => { e.preventDefault(); dragging = true; }} ondragleave={() => (dragging = false)} ondrop={onDrop}>
        <input bind:this={fileInput} type="file" accept=".xlsx,.xlsm,.csv,.tsv,.txt" onchange={onFile} hidden />
        <Icon name="download" size={30} />
        <b>{busy ? 'Reading file…' : 'Drop an Excel or CSV file here'}</b>
        <span class="muted small">or click to browse · .xlsx, .csv</span>
        <span class="muted small hint">Columns are matched automatically (Title, SWCI, Category, Severity, Owner, Due date…).
          Exports from the Explorer can be edited and re-imported — rows with a Risk ID update that risk.</span>
      </label>
      <div class="card paste">
        <div class="card-head"><h3>…or paste cells</h3></div>
        <div class="card-body">
          <textarea bind:value={paste} rows="7" placeholder={'Copy a block from Excel (including the header row) and paste it here.\nTitle\tSWCI\tCategory\tSeverity'}></textarea>
          <button class="btn primary sm" disabled={!paste.trim() || busy} onclick={usePaste}>Preview pasted rows</button>
        </div>
      </div>
    </div>

  {:else if step === 'review' && summary}
    <div class="sumbar card">
      <span class="file"><Icon name="layers" size={14} /><b>{filename}</b> · {summary.total} rows</span>
      {#each [['all', 'All', summary.total], ['create', 'New', summary.create], ['update', 'Update', summary.update], ['duplicate', 'Duplicate', summary.duplicate], ['unchanged', 'No change', summary.unchanged], ['error', 'Errors', summary.error]] as [k, l, n]}
        {#if k === 'all' || n}
          <button class="sum s-{k}" class:on={show === k} onclick={() => (show = k as any)}>{l} <b>{n}</b></button>
        {/if}
      {/each}
      <span class="spacer"></span>
      {#if busy}<span class="muted small">Checking…</span>{/if}
    </div>

    <div class="review">
      <div class="card map">
        <div class="card-head"><h3>Column mapping</h3></div>
        <div class="card-body">
          {#if mappingError || missingRequired.length}
            <div class="warn small">{mappingError ?? 'Map the required fields: ' + missingRequired.map((t) => t.label).join(', ')}
              — choose them in the dropdowns below.</div>
          {/if}
          {#each headers as h, i (h)}
            <div class="maprow">
              <div class="src"><b>{h}</b><span class="muted small">{sample(i) || '—'}</span></div>
              <Select size="sm" value={mapping[h] || ''} label={'Map ' + h} onchange={(v) => setMap(h, v ?? '')}
                options={[{ value: '', label: '— ignore —' }, ...targets.map((t) => ({ value: t.key, label: t.label + (t.required ? ' *' : ''), hint: t.custom ? 'custom' : undefined }))]} />
            </div>
          {/each}
          <div class="dup">
            <span class="small"><b>Duplicates</b> (same title on the same primary SWCI)</span>
            <label class="row small"><input type="radio" name="dup" value="skip" checked={dupMode === 'skip'} onchange={() => { dupMode = 'skip'; revalidate(); }} />Skip them</label>
            <label class="row small"><input type="radio" name="dup" value="update" checked={dupMode === 'update'} onchange={() => { dupMode = 'update'; revalidate(); }} />Update the existing risk</label>
          </div>
        </div>
      </div>

      <div class="card prev">
        <DataGrid rows={visible} columns={resultCols} rowKey={(r) => r.row} exportName="lego-import-preview"
          storageKey="import-preview" height="calc(100vh - 330px)" countLabel="rows">
          {#snippet empty()}<strong>{mappingError ? 'Finish the column mapping to see the preview.' : 'No rows in this view.'}</strong>{/snippet}
          {#snippet cell(r: RowResult, c: GridColumn<RowResult>)}
            {#if c.key === 'action'}<span class="act a-{r.action}">{LABEL[r.action]}</span>
            {:else if c.key === 'detail'}<span class:err={r.action === 'error'} class:muted={r.action !== 'error'} title={detail(r)}>{detail(r)}</span>
            {:else if c.key === 'swci'}<span class="mono small">{r.swci || '—'}</span>
            {:else if c.key === 'row'}<span class="muted num">{r.row}</span>
            {:else}{r.title || '—'}{/if}
          {/snippet}
        </DataGrid>
      </div>
    </div>

    <div class="actions">
      <button class="btn" onclick={reset}>Start over</button>
      <span class="spacer"></span>
      {#if summary.error}<span class="muted small">{summary.error} row{summary.error === 1 ? '' : 's'} with errors will be skipped.</span>{/if}
      <button class="btn primary" disabled={busy || !toImport || !!mappingError} onclick={commit}>
        {busy ? 'Working…' : `Import ${toImport} risk${toImport === 1 ? '' : 's'}`}</button>
    </div>

  {:else if step === 'done' && committed}
    <div class="card donecard">
      <Icon name="check" size={28} />
      <h2>Import complete</h2>
      <p class="muted">{committed.summary.create} created · {committed.summary.update} updated ·
        {committed.summary.duplicate + committed.summary.unchanged} skipped · {committed.summary.error} failed</p>
      <div class="keys">
        {#each committed.results.filter((r) => r.risk_id && (r.action === 'create' || r.action === 'update')).slice(0, 40) as r (r.row)}
          <a class="chip" href="/risks/{r.risk_id}">{r.risk_key}</a>
        {/each}
      </div>
      <div class="row">
        <a class="btn" href="/risks?sort=-updated_at">Open in Explorer</a>
        <button class="btn primary" onclick={reset}>Import another file</button>
      </div>
    </div>
  {/if}

  {#if step !== 'review'}
    <div class="card hist">
      <div class="card-head"><h3>Recent imports</h3></div>
      <div class="tight">
        {#if history.length}
          <DataGrid rows={history} columns={histCols} rowKey={(b) => b.id} exportName="lego-import-history"
            storageKey="import-history" height="300px" showToolbar={true} />
        {:else}<div class="muted small">No imports yet.</div>{/if}
      </div>
    </div>
  {/if}
</div>

<style>
  .back { display: inline-flex; align-items: center; gap: 4px; color: var(--text-3); margin-bottom: 6px; }
  .steps { display: flex; gap: 18px; list-style: none; padding: 0; margin: 0 0 10px; font-size: var(--text-md); color: var(--text-4); }
  .steps li { display: flex; align-items: center; gap: 7px; }
  .steps span { width: 20px; height: 20px; border-radius: 50%; display: grid; place-items: center; border: 1px solid var(--border-3); font-size: var(--text-xs); font-weight: 700; }
  .steps li.on { color: var(--text-1); font-weight: 600; }
  .steps li.on span { background: var(--accent-strong); border-color: var(--accent-strong); color: #fff; }
  .steps li.done span { background: var(--mark); border-color: var(--mark); color: var(--mark-fg); }
  .banner { display: flex; align-items: center; gap: 8px; padding: 10px 12px; margin-bottom: 12px; border-radius: var(--radius-md); background: var(--error-soft); color: var(--error); font-size: var(--text-md); }
  .up-grid { display: grid; grid-template-columns: 1.4fr 1fr; gap: 12px; margin-bottom: 14px; }
  .drop { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 6px; min-height: 160px; padding: 16px; text-align: center; cursor: pointer; border: 2px dashed var(--border-2); color: var(--text-2); }
  .drop:hover, .drop.drag { border-color: var(--accent); background: var(--accent-soft); }
  .drop.busy { opacity: 0.7; pointer-events: none; }
  .drop .hint { max-width: 460px; margin-top: 6px; }
  .paste textarea { width: 100%; font-family: var(--font-mono); font-size: var(--text-sm); margin-bottom: 8px; }
  .sumbar { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; padding: 8px 10px; margin-bottom: 10px; }
  .file { display: flex; align-items: center; gap: 6px; margin-right: 8px; font-size: var(--text-md); }
  .sum { height: 26px; padding: 0 10px; border-radius: 999px; border: 1px solid var(--border-2); background: var(--bg-1); color: var(--text-2); font: inherit; font-size: var(--text-sm); cursor: pointer; }
  .sum.on { border-color: var(--text-1); color: var(--text-1); font-weight: 600; }
  .s-error b { color: var(--error); }
  .s-create b { color: var(--success); }
  .review { display: grid; grid-template-columns: 340px minmax(0, 1fr); gap: 12px; align-items: start; }
  .map .card-body { display: flex; flex-direction: column; gap: 8px; max-height: calc(100vh - 330px); overflow: auto; }
  .maprow { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; align-items: center; padding-bottom: 8px; border-bottom: 1px solid var(--border-1); }
  .src { display: flex; flex-direction: column; min-width: 0; font-size: var(--text-md); }
  .src span { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .warn { padding: 8px 10px; border-radius: var(--radius-sm); background: var(--warning-soft); color: var(--warning); }
  .dup { display: flex; flex-direction: column; gap: 6px; padding-top: 4px; }
  .act { display: inline-block; padding: 1px 8px; border-radius: 999px; font-size: var(--text-sm); font-weight: 600; white-space: nowrap; }
  .a-create { background: var(--success-soft); color: var(--success); }
  .a-update { background: var(--accent-soft); color: var(--accent-muted); }
  .a-duplicate, .a-unchanged { background: var(--bg-3); color: var(--text-3); }
  .a-error { background: var(--error-soft); color: var(--error); }
  .err { color: var(--error); }
  .actions { display: flex; align-items: center; gap: 10px; margin-top: 12px; position: sticky; bottom: 0; padding: 10px 0; background: linear-gradient(transparent, var(--bg-0) 35%); }
  .donecard { display: flex; flex-direction: column; align-items: center; gap: 6px; padding: 18px; text-align: center; margin-bottom: 10px; }
  .donecard :global(svg) { color: var(--success); }
  .keys { display: flex; flex-wrap: wrap; gap: 5px; justify-content: center; max-width: 720px; margin: 6px 0 10px; }
  .hist { margin-top: 4px; }
  .tight { overflow: hidden; }
  .prev { overflow: hidden; }
  @media (max-width: 1000px) {
    .up-grid, .review { grid-template-columns: 1fr; }
    /* stacked layout: let the page scroll instead of nested scroll boxes */
    .map .card-body { max-height: none; }
    .actions { z-index: 3; }
  }
</style>

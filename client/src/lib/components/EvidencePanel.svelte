<script lang="ts">
  import { api, ApiError } from '$lib/api';
  import Icon from '$lib/components/Icon.svelte';
  import { ago } from '$lib/format';
  import { can, personName, session } from '$lib/session.svelte';
  import { askConfirm } from '$lib/confirm.svelte';
  import { toast } from '$lib/toast.svelte';
  import type { EvidenceItem } from '$lib/types';

  type LinkDraft = { label: string; url: string };

  let {
    riskId,
    compact = false,
    required = false,
    deferSave = false,
    pendingLinks = $bindable<{ label: string; url: string }[]>([]),
    onchange,
  }: {
    riskId: number;
    compact?: boolean;
    required?: boolean;
    /** When true, draft links are exposed via pendingLinks instead of saved immediately. */
    deferSave?: boolean;
    pendingLinks?: { label: string; url: string }[];
    onchange?: (items: EvidenceItem[]) => void;
  } = $props();

  let items = $state<EvidenceItem[]>([]);
  let loading = $state(true);
  let drafts = $state<LinkDraft[]>([{ label: '', url: '' }]);
  let savingLinks = $state(false);
  let uploading = $state(false);
  let dragOver = $state(false);
  let fileInput: HTMLInputElement | undefined = $state();
  let linkErr = $state<Record<string, string>>({});

  const myId = $derived((session.me?.user_id || '').toLowerCase());
  const canAttach = $derived(can('risk.update') || can('risk.transition'));
  const canUpload = $derived(can('risk.update'));

  function canRemove(e: EvidenceItem) {
    return can('risk.update') || (e.created_by || '').toLowerCase() === myId;
  }

  async function load() {
    loading = true;
    try {
      const r = await api.get<{ items: EvidenceItem[] }>(`/api/v1/risks/${riskId}/evidence`);
      items = r.items;
      onchange?.(items);
    } catch (e) {
      toast(e instanceof ApiError ? e.message : String(e), 'error');
    } finally {
      loading = false;
    }
  }
  $effect(() => { void riskId; load(); });

  function addDraftRow() {
    drafts = [...drafts, { label: '', url: '' }];
  }
  function removeDraftRow(i: number) {
    drafts = drafts.length <= 1 ? [{ label: '', url: '' }] : drafts.filter((_, idx) => idx !== i);
  }

  function filledDrafts(): LinkDraft[] {
    return drafts
      .map((d) => ({ label: d.label.trim(), url: d.url.trim() }))
      .filter((d) => d.label || d.url);
  }

  $effect(() => {
    pendingLinks = filledDrafts().filter((d) => d.label && d.url);
  });

  async function saveLinks() {
    const links = filledDrafts();
    if (!links.length) {
      toast('Add a label and URL first', 'error');
      return;
    }
    savingLinks = true;
    linkErr = {};
    try {
      const r = await api.post<{ items: EvidenceItem[] }>(`/api/v1/risks/${riskId}/evidence/links`, { links });
      items = [...r.items, ...items];
      drafts = [{ label: '', url: '' }];
      onchange?.(items);
      toast(r.items.length === 1 ? 'Link added' : `${r.items.length} links added`);
    } catch (e) {
      if (e instanceof ApiError) {
        linkErr = e.fieldErrors;
        toast(e.message, 'error');
      } else toast(String(e), 'error');
    } finally {
      savingLinks = false;
    }
  }

  async function uploadFiles(files: FileList | File[]) {
    const list = Array.from(files);
    if (!list.length) return;
    uploading = true;
    let ok = 0;
    try {
      for (const file of list) {
        const form = new FormData();
        form.append('file', file);
        form.append('label', file.name.replace(/\.[^.]+$/, ''));
        const item = await api.upload<EvidenceItem>(`/api/v1/risks/${riskId}/evidence/files`, form);
        items = [item, ...items];
        ok += 1;
      }
      onchange?.(items);
      toast(ok === 1 ? 'File uploaded' : `${ok} files uploaded`);
    } catch (e) {
      toast(e instanceof ApiError ? e.message : String(e), 'error');
    } finally {
      uploading = false;
      if (fileInput) fileInput.value = '';
    }
  }

  async function remove(e: EvidenceItem) {
    if (!await askConfirm({
      title: 'Remove evidence',
      message: `Remove “${e.label}”?`,
      detail: e.kind === 'file' ? 'The uploaded file will be deleted.' : 'The link will be removed from this risk.',
      tone: 'danger',
      confirmLabel: 'Remove',
    })) return;
    try {
      await api.del(`/api/v1/risks/${riskId}/evidence/${e.id}`);
      items = items.filter((x) => x.id !== e.id);
      onchange?.(items);
      toast('Evidence removed');
    } catch (err) {
      toast(err instanceof ApiError ? err.message : String(err), 'error');
    }
  }

  function onDrop(ev: DragEvent) {
    ev.preventDefault();
    dragOver = false;
    if (!canUpload || !ev.dataTransfer?.files?.length) return;
    uploadFiles(ev.dataTransfer.files);
  }

  function fmtSize(n: number | null) {
    if (n == null) return '';
    if (n < 1024) return `${n} B`;
    if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
    return `${(n / (1024 * 1024)).toFixed(1)} MB`;
  }
</script>

<div class="ev" class:compact>
  <div class="ev-head">
    <div class="title">
      <Icon name="layers" size={14} />
      <strong>Evidence</strong>
      {#if required}<span class="req">*</span>{/if}
      <span class="muted count">{items.length}</span>
    </div>
    {#if !compact}
      <button class="btn ghost sm" disabled={loading} onclick={load}><Icon name="refresh" size={12} />Refresh</button>
    {/if}
  </div>

  {#if loading && !items.length}
    <div class="muted small">Loading evidence…</div>
  {:else if items.length}
    <ul class="list">
      {#each items as e (e.id)}
        <li class="row" class:link={e.kind === 'link'} class:file={e.kind === 'file'}>
          <div class="icon" aria-hidden="true">
            <Icon name={e.kind === 'link' ? 'link' : 'file'} size={14} />
          </div>
          <div class="meta">
            {#if e.kind === 'link' && e.url}
              <a class="label" href={e.url} target="_blank" rel="noreferrer">{e.label}
                <Icon name="external" size={11} /></a>
              <div class="sub mono">{e.url}</div>
            {:else}
              <a class="label" href={api.href(e.download_path || '#')} target="_blank" rel="noreferrer">{e.label}</a>
              <div class="sub">{e.file_name}{#if e.size_bytes != null} · {fmtSize(e.size_bytes)}{/if}</div>
            {/if}
            <div class="who muted">{personName(e.created_by) || e.created_by} · {ago(e.created_at)}</div>
          </div>
          <div class="acts">
            {#if e.kind === 'file' && e.download_path}
              <a class="btn ghost sm" href={api.href(e.download_path)} title="Download"><Icon name="download" size={13} /></a>
            {/if}
            {#if canRemove(e)}
              <button class="btn ghost sm danger" onclick={() => remove(e)} aria-label="Remove"><Icon name="trash" size={12} /></button>
            {/if}
          </div>
        </li>
      {/each}
    </ul>
  {:else}
    <div class="empty muted small">{required ? 'Add at least one link or upload a file.' : 'No evidence attached yet.'}</div>
  {/if}

  {#if canUpload || (canAttach && deferSave)}
    <div class="composer">
      <div class="section-label"><Icon name="link" size={12} />Labeled links</div>
      <div class="drafts">
        {#each drafts as d, i}
          <div class="draft">
            <input type="text" placeholder="Label" bind:value={d.label}
              class:invalid={!!linkErr[`links[${i}].label`]} aria-label="Link label" />
            <input type="url" placeholder="https://…" bind:value={d.url}
              class:invalid={!!linkErr[`links[${i}].url`]} aria-label="Link URL" />
            <button type="button" class="btn ghost sm" onclick={() => removeDraftRow(i)} aria-label="Remove row"
              disabled={drafts.length === 1 && !d.label && !d.url}><Icon name="x" size={12} /></button>
          </div>
        {/each}
      </div>
      <div class="composer-actions">
        <button type="button" class="btn ghost sm" onclick={addDraftRow}><Icon name="plus" size={12} />Add another</button>
        {#if deferSave}
          <span class="muted small">Links are saved when you confirm the status change</span>
        {:else if canUpload}
          <button type="button" class="btn sm primary" disabled={savingLinks || !filledDrafts().length} onclick={saveLinks}>
            {savingLinks ? 'Saving…' : 'Save links'}
          </button>
        {/if}
      </div>

      {#if canUpload}
        <div class="section-label" style="margin-top:12px"><Icon name="upload" size={12} />Upload files</div>
        <div
          class="drop"
          class:over={dragOver}
          class:busy={uploading}
          role="button"
          tabindex="0"
          ondragover={(e) => { e.preventDefault(); dragOver = true; }}
          ondragleave={() => (dragOver = false)}
          ondrop={onDrop}
          onclick={() => fileInput?.click()}
          onkeydown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); fileInput?.click(); } }}
        >
          <Icon name="upload" size={18} />
          <div>
            <strong>{uploading ? 'Uploading…' : 'Drop files here or click to browse'}</strong>
            <div class="muted small">PDF, images, Office, CSV, ZIP · max 15 MB each</div>
          </div>
          <input bind:this={fileInput} type="file" multiple hidden
            accept=".pdf,.png,.jpg,.jpeg,.gif,.webp,.txt,.csv,.xlsx,.xls,.docx,.doc,.zip,.json,.log"
            onchange={(e) => {
              const f = (e.currentTarget as HTMLInputElement).files;
              if (f) uploadFiles(f);
            }} />
        </div>
      {/if}
    </div>
  {/if}
</div>

<style>
  .ev { display: flex; flex-direction: column; gap: 10px; }
  .ev-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
  .title { display: flex; align-items: center; gap: 6px; font-size: var(--text-md); }
  .count { font-variant-numeric: tabular-nums; }
  .req { color: var(--error); }

  .list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
  .row {
    display: grid; grid-template-columns: 28px minmax(0, 1fr) auto; gap: 8px; align-items: start;
    padding: 8px 10px; border: 1px solid var(--border-1); border-radius: var(--radius-md);
    background: linear-gradient(180deg, color-mix(in srgb, var(--bg-1) 92%, var(--accent-soft)), var(--bg-1));
  }
  .row .icon {
    width: 28px; height: 28px; border-radius: 8px; display: grid; place-items: center;
    background: var(--bg-2); color: var(--accent); border: 1px solid var(--border-1);
  }
  .row.file .icon { color: var(--warning); }
  .meta { min-width: 0; }
  .label {
    display: inline-flex; align-items: center; gap: 4px; font-weight: 600; color: var(--text-1);
    text-decoration: none; overflow-wrap: anywhere;
  }
  .label:hover { color: var(--accent); }
  .sub { font-size: var(--text-xs); color: var(--text-3); margin-top: 2px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .who { font-size: var(--text-xs); margin-top: 3px; }
  .acts { display: flex; gap: 2px; }

  .empty { padding: 6px 0; }
  .composer { padding-top: 4px; border-top: 1px solid var(--border-1); }
  .section-label {
    display: flex; align-items: center; gap: 6px; font-size: var(--text-xs); font-weight: 700;
    text-transform: uppercase; letter-spacing: 0.04em; color: var(--text-3); margin-bottom: 6px;
  }
  .drafts { display: flex; flex-direction: column; gap: 6px; }
  .draft { display: grid; grid-template-columns: minmax(0, 0.4fr) minmax(0, 1fr) auto; gap: 6px; align-items: center; }
  .draft input { width: 100%; min-width: 0; }
  .composer-actions { display: flex; justify-content: space-between; gap: 8px; margin-top: 8px; flex-wrap: wrap; }

  .drop {
    margin-top: 6px; display: flex; align-items: center; gap: 12px; padding: 14px 16px;
    border: 1.5px dashed var(--border-2); border-radius: var(--radius-md); background: var(--bg-2);
    cursor: pointer; color: var(--text-2); transition: border-color .15s, background .15s;
  }
  .drop:hover, .drop.over {
    border-color: var(--accent); background: var(--accent-soft); color: var(--text-1);
  }
  .drop.busy { opacity: 0.7; pointer-events: none; }
  .drop strong { display: block; font-size: var(--text-sm); }

  .compact .row { padding: 7px 8px; }
  .compact .drop { padding: 10px 12px; }
  @media (max-width: 640px) {
    .draft { grid-template-columns: 1fr auto; }
    .draft input[type="url"] { grid-column: 1 / -1; }
  }
</style>

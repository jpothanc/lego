<script lang="ts">
  import { goto } from '$app/navigation';
  import { api, ApiError } from '$lib/api';
  import Badge from '$lib/components/Badge.svelte';
  import Icon from '$lib/components/Icon.svelte';
  import Modal from '$lib/components/Modal.svelte';
  import SearchBox from '$lib/components/SearchBox.svelte';
  import Select from '$lib/components/Select.svelte';
  import { askConfirm } from '$lib/confirm.svelte';
  import { fmtDate, relDays } from '$lib/format';
  import { can, personName, reloadMeta } from '$lib/session.svelte';
  import { toast } from '$lib/toast.svelte';
  import type { Initiative } from '$lib/types';

  let items = $state<Initiative[] | null>(null);
  let error = $state<string | null>(null);
  let tick = $state(0);
  let q = $state('');
  const canManage = $derived(can('risk.update') || can('admin.meta'));

  $effect(() => {
    void tick;
    api.get<{ items: Initiative[] }>('/api/v1/initiatives/board')
      .then((r) => { items = r.items; error = null; })
      .catch((e) => (error = e instanceof ApiError ? e.message : String(e)));
  });

  const filtered = $derived.by(() => {
    if (!items) return null;
    const needle = q.trim().toLowerCase();
    if (!needle) return items;
    return items.filter((i) =>
      [i.name, i.code, i.note || '', i.priority_label, i.target_date || '']
        .join(' ').toLowerCase().includes(needle));
  });

  const PRIORITY = [
    { value: '1', label: 'Critical' }, { value: '2', label: 'High' },
    { value: '3', label: 'Normal' }, { value: '4', label: 'Low' },
  ];

  let editOpen = $state(false);
  let editing = $state<Initiative | null>(null);
  let f = $state<{ name: string; note: string; priority: string; target_date: string; color: string; active: boolean }>({
    name: '', note: '', priority: '2', target_date: '', color: '#e60000', active: true,
  });
  let errs = $state<Record<string, string>>({});
  let busy = $state(false);

  function startNew() {
    editing = null;
    f = { name: '', note: '', priority: '2', target_date: '', color: '#e60000', active: true };
    errs = {}; editOpen = true;
  }
  function startEdit(ini: Initiative) {
    editing = ini;
    f = {
      name: ini.name, note: ini.note || '', priority: String(ini.priority),
      target_date: ini.target_date || '', color: ini.color || '#e60000', active: ini.active,
    };
    errs = {}; editOpen = true;
  }
  async function save() {
    busy = true; errs = {};
    const body: Record<string, unknown> = {
      name: f.name.trim(), note: f.note.trim() || null, priority: Number(f.priority),
      target_date: f.target_date || null, color: f.color, active: f.active,
    };
    try {
      if (editing) {
        await api.patch(`/api/v1/initiatives/${editing.id}`, { ...body, version: editing.version });
        toast('Initiative updated');
      } else {
        await api.post('/api/v1/initiatives', body);
        toast('Initiative created');
      }
      editOpen = false; await reloadMeta(); tick++;
    } catch (e) {
      if (e instanceof ApiError) { errs = e.fieldErrors; if (!Object.keys(errs).length) toast(e.message, 'error'); }
    } finally { busy = false; }
  }
  async function remove(ini: Initiative) {
    if (!await askConfirm({
      title: `Delete ${ini.name}`,
      message: 'Remove this focused initiative?',
      detail: 'Risks stay; they are just unlinked from this focus.',
      tone: 'danger', confirmLabel: 'Delete',
    })) return;
    try {
      await api.del(`/api/v1/initiatives/${ini.id}`);
      toast('Initiative deleted'); await reloadMeta(); tick++;
    } catch (e) { toast(e instanceof ApiError ? e.message : String(e), 'error'); }
  }

  function targetLabel(d: string | null) {
    if (!d) return null;
    const dt = new Date(d + 'T00:00:00');
    return dt.toLocaleDateString(undefined, { month: 'short', year: 'numeric' });
  }

  const PREVIEW = 5;
</script>

<div class="page">
  <div class="page-head">
    <div>
      <h1>Focused initiatives</h1>
      <div class="sub">Priority workstreams — scroll sideways as you add more; open a card for full progress.</div>
    </div>
    <div class="row gap">
      <SearchBox bind:value={q} placeholder="Search initiatives…" ariaLabel="Search initiatives" size="sm" />
      <button class="btn sm" disabled={!items} onclick={() => tick++}><Icon name="refresh" size={13} />Refresh</button>
      {#if canManage}
        <button class="btn primary sm" onclick={startNew}><Icon name="plus" size={14} />New initiative</button>
      {/if}
    </div>
  </div>

  {#if error}
    <div class="card empty"><strong>Couldn’t load initiatives</strong>{error}</div>
  {:else if !filtered}
    <div class="board">{#each Array(4) as _}<div class="card col skeleton-col">{#each Array(3) as __}<div class="skeleton" style="height:42px;margin:8px"></div>{/each}</div>{/each}</div>
  {:else if !items?.length}
    <div class="card empty">
      <Icon name="flag" size={28} />
      <strong>No focused initiatives yet</strong>
      <p class="muted">Create one for a deadline or theme — e.g. “PCI remediations — due Jan 2027” — then attach risks from the risk form.</p>
      {#if canManage}<button class="btn primary sm" onclick={startNew}><Icon name="plus" size={14} />New initiative</button>{/if}
    </div>
  {:else if !filtered.length}
    <div class="card empty">
      <strong>No matches for “{q.trim()}”</strong>
      <p class="muted">Try another name, note, or priority.</p>
      <button class="btn sm" onclick={() => (q = '')}>Clear search</button>
    </div>
  {:else}
    <div class="board">
      {#each filtered as ini (ini.id)}
        <article class="card col" style="--accent:{ini.color}">
          <header class="col-head">
            <a class="title-row" href={`/initiatives/${ini.id}`}>
              <i class="dot" style="background:{ini.color}"></i>
              <strong>{ini.name}</strong>
              <span class="pri p{ini.priority}">{ini.priority_label}</span>
            </a>
            {#if ini.note}<p class="note">{ini.note}</p>{/if}
            <div class="meta">
              {#if ini.target_date}
                <span class="target" class:late={ini.target_date < new Date().toISOString().slice(0, 10)}>
                  <Icon name="clock" size={12} />Target {targetLabel(ini.target_date)}
                </span>
              {/if}
              <span class="counts">{ini.open_count} open{#if ini.overdue_count} · <b class="od">{ini.overdue_count} overdue</b>{/if}
                {#if ini.total_count} · {Math.round(100 * (ini.total_count - ini.open_count) / ini.total_count)}% done{/if}</span>
              {#if canManage}
                <span class="spacer"></span>
                <button class="btn ghost sm" title="Edit" onclick={(e) => { e.preventDefault(); startEdit(ini); }}><Icon name="edit" size={13} /></button>
                <button class="btn ghost sm" title="Delete" onclick={(e) => { e.preventDefault(); remove(ini); }}><Icon name="trash" size={13} /></button>
              {/if}
            </div>
            <a class="view-prog" href={`/initiatives/${ini.id}`}>Progress & apps →</a>
          </header>
          <ul class="items">
            {#each (ini.risks ?? []).slice(0, PREVIEW) as r (r.id)}
              <li>
                <button type="button" class="item" class:od={r.is_overdue} onclick={() => goto(`/risks/${r.id}`)}>
                  <div class="item-top">
                    <span class="mono key">{r.risk_key}</span>
                    <Badge kind="severity" code={r.severity_code} />
                  </div>
                  <div class="item-title">{r.title}</div>
                  <div class="item-meta muted">
                    <Badge kind="status" code={r.status_code} />
                    {#if r.due_date}
                      <span class:od={r.is_overdue}>{fmtDate(r.due_date)}{#if r.days_to_due != null} · {relDays(r.days_to_due)}{/if}</span>
                    {:else}<span>No due date</span>{/if}
                    {#if r.remediation_owner}<span>{personName(r.remediation_owner)}</span>{/if}
                  </div>
                </button>
              </li>
            {:else}
              <li class="empty-items muted">No open risks on this focus yet. Attach them from a risk’s edit form.</li>
            {/each}
            {#if (ini.risks?.length ?? 0) > PREVIEW}
              <li>
                <a class="more" href={`/initiatives/${ini.id}`}>+{(ini.risks?.length ?? 0) - PREVIEW} more on progress →</a>
              </li>
            {/if}
          </ul>
          {#if (ini.risks?.length ?? 0) > 0}
            <div class="foot">
              <a href={`/initiatives/${ini.id}`}>Progress</a>
              <a href={`/risks?initiative=${ini.id}`}>Explorer</a>
            </div>
          {/if}
        </article>
      {/each}
    </div>
  {/if}
</div>

{#if editOpen}
  <Modal title={editing ? 'Edit initiative' : 'New focused initiative'} onclose={() => (editOpen = false)} width={480}>
    <div class="form">
      <label class="field">Name <span class="req">*</span>
        <input bind:value={f.name} class:invalid={!!errs.name} placeholder="e.g. PCI remediations" />
        {#if errs.name}<span class="field-error">{errs.name}</span>{/if}
      </label>
      <label class="field">Note
        <textarea bind:value={f.note} rows="2" placeholder="e.g. Due Jan 2027 — board wants status weekly"></textarea>
        {#if errs.note}<span class="field-error">{errs.note}</span>{/if}
      </label>
      <div class="two">
        <label class="field">Priority
          <Select size="sm" value={f.priority} onchange={(v) => (f.priority = v ?? '2')} options={PRIORITY} />
        </label>
        <label class="field">Target date
          <input type="date" bind:value={f.target_date} />
        </label>
      </div>
      <div class="two">
        <label class="field">Colour
          <input type="color" bind:value={f.color} />
        </label>
        {#if editing}
          <label class="row small" style="align-self:end;margin-bottom:6px">
            <input type="checkbox" bind:checked={f.active} /> Active
          </label>
        {/if}
      </div>
    </div>
    {#snippet footer()}
      <button class="btn" onclick={() => (editOpen = false)}>Cancel</button>
      <button class="btn primary" disabled={busy || !f.name.trim()} onclick={save}>{busy ? 'Saving…' : editing ? 'Save' : 'Create'}</button>
    {/snippet}
  </Modal>
{/if}

<style>
  .page-head { display: flex; justify-content: space-between; gap: 12px; align-items: flex-start; flex-wrap: wrap; margin-bottom: 14px; }
  .sub { font-size: var(--text-sm); color: var(--text-3); margin-top: 2px; }
  .row.gap { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
  .row.gap :global(.sb) { flex: 1 1 220px; min-width: 180px; max-width: 320px; }
  .board {
    display: flex; gap: 12px; align-items: stretch;
    overflow-x: auto; padding-bottom: 8px;
    scroll-snap-type: x proximity;
  }
  .col {
    flex: 0 0 min(300px, 82vw); max-width: 320px; min-height: 280px;
    padding: 0; overflow: hidden; border-top: 3px solid var(--accent, var(--accent-strong));
    scroll-snap-align: start; display: flex; flex-direction: column;
  }
  .skeleton-col { min-height: 220px; }
  .col-head { padding: 12px 14px 10px; border-bottom: 1px solid var(--border-1); }
  .title-row {
    display: flex; align-items: center; gap: 8px; color: inherit; text-decoration: none;
  }
  .title-row:hover strong { color: var(--accent); }
  .title-row strong { flex: 1; min-width: 0; font-size: var(--text-base); }
  .view-prog {
    display: inline-block; margin-top: 8px; font-size: var(--text-sm); font-weight: 600;
    color: var(--accent-muted); text-decoration: none;
  }
  .view-prog:hover { color: var(--accent); }
  .dot { width: 8px; height: 8px; border-radius: 50%; flex: none; }
  .pri {
    flex: none; font-size: 10px; font-weight: 700; letter-spacing: 0.04em; text-transform: uppercase;
    padding: 2px 6px; border-radius: 999px; background: var(--bg-3); color: var(--text-3);
  }
  .pri.p1 { background: var(--error-soft); color: var(--error); }
  .pri.p2 { background: var(--due-soft); color: var(--due); }
  .pri.p3 { background: var(--bg-3); color: var(--text-2); }
  .pri.p4 { background: var(--bg-2); color: var(--text-4); }
  .note { margin: 6px 0 0; font-size: var(--text-sm); color: var(--text-3); line-height: 1.35; white-space: pre-wrap; }
  .meta { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-top: 8px; font-size: var(--text-xs); color: var(--text-4); }
  .target { display: inline-flex; align-items: center; gap: 4px; font-weight: 600; color: var(--text-2); }
  .target.late { color: var(--error); }
  .counts .od { color: var(--error); font-weight: 700; }
  .items { list-style: none; margin: 0; padding: 6px; flex: 1; min-height: 0; max-height: min(48vh, 420px); overflow: auto; }
  .empty-items { padding: 16px 10px; text-align: center; font-size: var(--text-sm); }
  .item {
    display: block; width: 100%; text-align: left; border: 1px solid transparent; border-radius: var(--radius-sm);
    background: var(--bg-2); padding: 8px 10px; margin-bottom: 4px; cursor: pointer; font: inherit; color: inherit;
  }
  .item:hover { border-color: var(--border-2); background: var(--bg-1); }
  .item.od { border-color: color-mix(in srgb, var(--error) 35%, transparent); }
  .item-top { display: flex; justify-content: space-between; gap: 8px; align-items: center; }
  .key { font-size: var(--text-xs); color: var(--text-4); }
  .item-title { font-size: var(--text-md); font-weight: 600; margin: 3px 0 4px; overflow: hidden; text-overflow: ellipsis; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; }
  .item-meta { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; font-size: var(--text-xs); }
  .item-meta .od { color: var(--error); font-weight: 600; }
  .more {
    display: block; padding: 8px 10px; font-size: var(--text-sm); font-weight: 600;
    color: var(--accent-muted); text-decoration: none;
  }
  .more:hover { color: var(--accent); }
  .foot {
    display: flex; gap: 12px; padding: 8px 14px 12px; border-top: 1px solid var(--border-1);
    font-size: var(--text-sm); font-weight: 600;
  }
  .foot a { color: var(--accent-muted); text-decoration: none; }
  .foot a:hover { color: var(--accent); }
  .form { display: flex; flex-direction: column; gap: 10px; }
  .two { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
  .form input[type='color'] { height: 32px; padding: 2px; width: 100%; }
  @media (max-width: 700px) { .two { grid-template-columns: 1fr; } }
</style>

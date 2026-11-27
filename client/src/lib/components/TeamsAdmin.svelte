<script lang="ts">
  // Streams (e.g. Agency Trading): own their applications and risks. People in a
  // stream see its risks; admins create streams and appoint stream leads.
  import { api, ApiError } from '$lib/api';
  import DataGrid from './DataGrid.svelte';
  import Icon from './Icon.svelte';
  import Modal from './Modal.svelte';
  import Select from './Select.svelte';
  import type { GridColumn } from '$lib/grid';
  import { askConfirm } from '$lib/confirm.svelte';
  import { loadMyTeams, personName, reloadMeta, searchPeople, userOptions } from '$lib/session.svelte';
  import { toast } from '$lib/toast.svelte';
  import type { Team } from '$lib/types';
  import StreamMembers from './StreamMembers.svelte';
  import { names, withRole } from '$lib/streams';

  let teams = $state<Team[] | null>(null);
  let error = $state<string | null>(null);
  let selectedId = $state<number | null>(null);
  const sel = $derived(teams?.find((t) => t.id === selectedId) ?? null);

  async function load() {
    try {
      teams = (await api.get<{ items: Team[] }>('/api/v1/admin/teams')).items;
      if (selectedId === null && teams.length) selectedId = teams[0].id;
      error = null;
    } catch (e) { error = e instanceof ApiError ? e.message : String(e); }
  }
  $effect(() => { load(); });
  async function after(msg: string) { toast(msg, 'ok', 2200); await Promise.all([load(), reloadMeta(), loadMyTeams()]); }

  const cols: GridColumn<Team>[] = [
    { key: 'name', label: 'Stream', width: 200 },
    { key: 'stream_lead', label: 'Stream lead', width: 150, sortable: false, text: (t) => names(withRole(t.members, 'stream_lead')) },
    { key: 'lead', label: 'Risk lead', width: 150, sortable: false, text: (t) => names(withRole(t.members, 'risk_lead')) },
    { key: 'members', label: 'People', width: 80, align: 'right', value: (t) => t.members.length, text: (t) => String(t.members.length) },
    { key: 'risk_count', label: 'Risks', width: 80, align: 'right' },
    { key: 'email', label: 'Mailbox', width: 200 },
    { key: 'active', label: 'Status', width: 100, text: (t) => (t.active ? 'Active' : 'Inactive') }
  ];

  // ── create / edit ────────────────────────────────────────────────────
  let form = $state<null | { id?: number; name: string; description: string; email: string; color: string; members: string[] }>(null);
  let errs = $state<Record<string, string>>({});
  let busy = $state(false);
  function startNew() { errs = {}; form = { name: '', description: '', email: '', color: '#e60000', members: [] }; }
  function startEdit(t: Team) { errs = {}; form = { id: t.id, name: t.name, description: t.description ?? '', email: t.email ?? '', color: t.color ?? '#9ca3af', members: [] }; }
  let addPick = $state<string | null>(null);
  async function save() {
    if (!form) return;
    busy = true; errs = {};
    try {
      const body = { name: form.name, description: form.description || null, email: form.email || null, color: form.color };
      if (form.id) { await api.patch(`/api/v1/admin/teams/${form.id}`, body); await after('Stream updated'); }
      else {
        const t = await api.post<Team>('/api/v1/admin/teams', { ...body, members: form.members });
        selectedId = t.id; await after(`Stream “${t.name}” created`);
      }
      form = null;
    } catch (e) {
      if (e instanceof ApiError) { errs = e.fieldErrors; if (!Object.keys(errs).length) toast(e.message, 'error', 5000); }
    } finally { busy = false; }
  }

  async function setActive(t: Team, active: boolean) {
    try { await api.patch(`/api/v1/admin/teams/${t.id}`, { active }); await after(active ? 'Stream reactivated' : 'Stream deactivated'); }
    catch (e) { toast((e as Error).message, 'error'); }
  }
  async function remove(t: Team) {
    if (!await askConfirm({
      title: `Delete stream “${t.name}”`,
      message: 'Permanently delete this stream?',
      detail: 'This cannot be undone. Only possible once no risks are in it — move them or deactivate the stream instead.',
      tone: 'danger',
      confirmLabel: 'Delete stream',
      requireText: t.name,
    })) return;
    try { await api.del(`/api/v1/admin/teams/${t.id}`); selectedId = null; await after('Stream deleted'); }
    catch (e) { toast((e as Error).message, 'error', 6000); }
  }
</script>

{#if error}
  <div class="card empty"><strong>Couldn't load streams</strong>{error}</div>
{:else}
  <div class="tl">
    <div class="card">
      <div class="card-head"><h3>Streams</h3><button class="btn primary sm" onclick={startNew}><Icon name="plus" size={13} />New stream</button></div>
      <div class="gw">
        {#if teams}
          <DataGrid rows={teams} columns={cols} rowKey={(t) => t.id} exportName="lego-streams" storageKey="admin-teams" height="420px"
            onrowopen={(t) => (selectedId = t.id)} rowClass={(t) => (t.id === selectedId ? 'picked' : t.active ? '' : 'inactive')}>
            {#snippet empty()}<strong>No streams yet</strong>Create one (e.g. Agency Trading), appoint its leads, then assign applications to it.{/snippet}
            {#snippet cell(t: Team, c: GridColumn<Team>)}
              {#if c.key === 'name'}<button class="link" onclick={() => (selectedId = t.id)}><i style="background:{t.color ?? '#9ca3af'}"></i>{t.name}</button>
              {:else if c.key === 'active'}{#if t.active}<span class="chip ok">Active</span>{:else}<span class="chip">Inactive</span>{/if}
              {:else if c.key === 'lead'}{names(withRole(t.members, 'risk_lead')) || '—'}
              {:else if c.key === 'stream_lead'}{names(withRole(t.members, 'stream_lead')) || '—'}
              {:else if c.key === 'members'}{t.members.length}
              {:else}{(t as any)[c.key] ?? ''}{/if}
            {/snippet}
          </DataGrid>
        {/if}
      </div>
    </div>

    <div class="card side">
      {#if sel}
        <div class="card-head">
          <h3><i style="background:{sel.color ?? '#9ca3af'}"></i>{sel.name}</h3>
          <span class="row">
            <button class="btn ghost sm" onclick={() => startEdit(sel)}><Icon name="edit" size={13} />Edit</button>
            {#if sel.active}<button class="btn ghost sm" onclick={() => setActive(sel, false)}>Deactivate</button>
            {:else}<button class="btn ghost sm" onclick={() => setActive(sel, true)}>Reactivate</button>
              <button class="btn ghost sm danger" onclick={() => remove(sel)} aria-label="Delete stream"><Icon name="trash" size={13} /></button>{/if}
          </span>
        </div>
        <div class="card-body">
          {#if sel.description}<p class="muted small">{sel.description}</p>{/if}
          <p class="small"><b>{sel.risk_count}</b> risk{sel.risk_count === 1 ? '' : 's'} · <a href={`/streams/${sel.id}`}>stream page →</a> · <a href={`/applications?stream=${sel.id}`}>applications →</a></p>
          <StreamMembers streamId={sel.id} streamName={sel.name} members={sel.members} canManage canSetRiskLead canSetStreamLead
            onchange={load} />
        </div>
      {:else}
        <div class="empty"><strong>Select a stream</strong>to manage its people.</div>
      {/if}
    </div>
  </div>
{/if}

{#if form}
  <Modal title={form.id ? 'Edit stream' : 'New stream'} onclose={() => (form = null)} width={480}>
    <div class="form">
      <label class="field">Name <span class="req">*</span><input bind:value={form.name} placeholder="e.g. Agency Trading" class:invalid={!!errs.name} />
        {#if errs.name}<span class="field-error">{errs.name}</span>{/if}</label>
      <label class="field">Description<input bind:value={form.description} placeholder="Business area this stream covers" /></label>
      <label class="field">Shared mailbox<input bind:value={form.email} type="email" placeholder="stream@company.com" class:invalid={!!errs.email} />
        {#if errs.email}<span class="field-error">{errs.email}</span>{/if}</label>
      <label class="field">Colour<input type="color" bind:value={form.color} /></label>
      {#if !form.id}
        <div class="field">Initial members
          <div class="mt"><Select bind:value={addPick} options={userOptions().filter((o) => !form!.members.includes(o.value))}
            remoteSearch={searchPeople} placeholder="Add a person…"
            onchange={(v) => { if (v) { form!.members = [...form!.members, v]; addPick = null; } }} /></div>
          <div class="chips">{#each form.members as m}<span class="chip">{personName(m)} <button class="x" onclick={() => (form!.members = form!.members.filter((x) => x !== m))} aria-label="Remove">×</button></span>{/each}</div>
        </div>
      {/if}
    </div>
    {#snippet footer()}
      <button class="btn" onclick={() => (form = null)}>Cancel</button>
      <button class="btn primary" disabled={busy || !form!.name.trim()} onclick={save}>{form!.id ? 'Save' : 'Create stream'}</button>
    {/snippet}
  </Modal>
{/if}

<style>
  .tl { display: grid; grid-template-columns: minmax(0, 1.4fr) minmax(320px, 1fr); gap: 12px; align-items: start; }
  .gw { padding-top: 8px; overflow: hidden; }
  .card-head h3 { display: flex; align-items: center; gap: 8px; }
  i { display: inline-block; width: 9px; height: 9px; border-radius: 50%; flex: none; }
  .link { display: inline-flex; align-items: center; gap: 7px; border: 0; background: none; color: var(--text-1); font: inherit; font-weight: 600; cursor: pointer; padding: 0; }
  .link:hover { color: var(--accent); }
  :global(tr.picked td) { background: var(--row-selected) !important; }
  :global(tr.inactive td) { opacity: 0.55; }
  .form { display: flex; flex-direction: column; gap: 12px; }
  .mt { margin-top: 4px; }
  .chips { display: flex; flex-wrap: wrap; gap: 5px; margin-top: 6px; }
  .x { border: 0; background: none; color: inherit; cursor: pointer; padding: 0 0 0 3px; }
  .empty { padding: 36px 16px; text-align: center; color: var(--text-3); }
  .empty strong { display: block; color: var(--text-2); }
  @media (max-width: 1000px) { .tl { grid-template-columns: 1fr; } }
</style>

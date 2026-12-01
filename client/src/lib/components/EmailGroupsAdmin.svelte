<script lang="ts">
  // Distribution lists for reminders and scheduled reports.
  import { api, ApiError } from '$lib/api';
  import DataGrid from './DataGrid.svelte';
  import Icon from './Icon.svelte';
  import Modal from './Modal.svelte';
  import Select from './Select.svelte';
  import type { GridColumn } from '$lib/grid';
  import { loadPeople, personName, searchPeople, userOptions } from '$lib/session.svelte';
  import { askConfirm } from '$lib/confirm.svelte';
  import { toast } from '$lib/toast.svelte';

  interface Group {
    id: number; group_key: string; name: string; description: string | null;
    active: boolean; version: number; member_count: number;
  }
  interface Member {
    id: number; kind: string; user_id: string | null; email: string | null; display_name: string | null;
  }

  let groups = $state<Group[] | null>(null);
  let error = $state<string | null>(null);
  let detail = $state<(Group & { members: Member[] }) | null>(null);
  let busy = $state(false);
  let errs = $state<Record<string, string>>({});

  async function load() {
    try {
      const r = await api.get<{ items: Group[] }>('/api/v1/admin/email-groups');
      groups = r.items; error = null;
      loadPeople();
    } catch (e) {
      error = e instanceof ApiError ? e.message : String(e);
    }
  }
  $effect(() => { load(); });

  async function openGroup(g: Group) {
    try {
      detail = await api.get<Group & { members: Member[] }>(`/api/v1/admin/email-groups/${g.id}`);
    } catch (e) {
      toast(e instanceof ApiError ? e.message : String(e), 'error');
    }
  }

  let form = $state<null | { id?: number; version?: number; group_key: string; name: string; description: string; active: boolean }>(null);
  function startNew() {
    errs = {};
    form = { group_key: '', name: '', description: '', active: true };
  }
  function startEdit(g: Group) {
    errs = {};
    form = { id: g.id, version: g.version, group_key: g.group_key, name: g.name, description: g.description ?? '', active: g.active };
  }
  async function saveGroup() {
    if (!form) return;
    busy = true; errs = {};
    try {
      if (form.id) {
        const g = await api.patch<Group>(`/api/v1/admin/email-groups/${form.id}`, {
          version: form.version, name: form.name, description: form.description || null, active: form.active,
        });
        toast('Group saved');
        form = null;
        await load();
        if (detail?.id === g.id) await openGroup(g);
      } else {
        const g = await api.post<Group>('/api/v1/admin/email-groups', {
          group_key: form.group_key, name: form.name, description: form.description || null, active: form.active,
        });
        toast(`Group “${g.name}” created`);
        form = null;
        await load();
        await openGroup(g);
      }
    } catch (e) {
      if (e instanceof ApiError) {
        errs = e.fieldErrors;
        if (!Object.keys(errs).length) toast(e.message, 'error');
      } else toast(String(e), 'error');
    } finally { busy = false; }
  }
  async function removeGroup(g: Group) {
    if (!await askConfirm({
      title: `Delete “${g.name}”`,
      message: 'Delete this email group and all its members?',
      detail: 'Schedules and notification rules that use it will need updating.',
      tone: 'danger',
      confirmLabel: 'Delete group',
    })) return;
    try {
      await api.del(`/api/v1/admin/email-groups/${g.id}`);
      toast('Group deleted');
      if (detail?.id === g.id) detail = null;
      await load();
    } catch (e) { toast((e as Error).message, 'error'); }
  }

  let addUser = $state<string | null>(null);
  let addEmails = $state('');
  let showAddUser = $state(false);

  async function addEmailsBulk() {
    if (!detail || !addEmails.trim()) return;
    busy = true; errs = {};
    try {
      const r = await api.post<{ added: number; skipped: number; total: number }>(
        `/api/v1/admin/email-groups/${detail.id}/members/bulk`, { emails: addEmails });
      toast(r.skipped
        ? `Added ${r.added} · skipped ${r.skipped} duplicate${r.skipped === 1 ? '' : 's'}`
        : `Added ${r.added} email${r.added === 1 ? '' : 's'}`);
      addEmails = '';
      await openGroup(detail);
      await load();
    } catch (e) {
      if (e instanceof ApiError) {
        errs = e.fieldErrors;
        if (!Object.keys(errs).length) toast(e.message, 'error');
      } else toast(String(e), 'error');
    } finally { busy = false; }
  }

  async function addUserMember() {
    if (!detail || !addUser) return;
    busy = true; errs = {};
    try {
      await api.post(`/api/v1/admin/email-groups/${detail.id}/members`, { kind: 'user', user_id: addUser });
      toast('User added');
      addUser = null;
      await openGroup(detail);
      await load();
    } catch (e) {
      if (e instanceof ApiError) {
        errs = e.fieldErrors;
        if (!Object.keys(errs).length) toast(e.message, 'error');
      } else toast(String(e), 'error');
    } finally { busy = false; }
  }
  async function removeMember(m: Member) {
    if (!detail) return;
    try {
      await api.del(`/api/v1/admin/email-groups/${detail.id}/members/${m.id}`);
      toast('Member removed');
      await openGroup(detail);
      await load();
    } catch (e) { toast((e as Error).message, 'error'); }
  }

  const cols: GridColumn<Group>[] = [
    { key: 'name', label: 'Group', width: 220 },
    { key: 'group_key', label: 'Key', width: 150 },
    { key: 'member_count', label: 'Members', width: 90 },
    { key: 'active', label: 'Active', width: 80, text: (g) => (g.active ? 'Yes' : 'No') },
    { key: 'description', label: 'Description', width: 280, text: (g) => g.description ?? '' },
    { key: 'actions', label: '', width: 160, sortable: false, filterable: false, text: () => '' },
  ];
  const peopleOpts = $derived(userOptions());
</script>

{#if error}
  <div class="card empty"><strong>Couldn't load email groups</strong>{error}</div>
{:else if !groups}
  <div class="card" style="padding:14px">{#each Array(4) as _}<div class="skeleton" style="height:28px;margin-bottom:8px"></div>{/each}</div>
{:else}
  <div class="layout">
    <div class="card">
      <div class="card-head">
        <div>
          <h3>Email groups</h3>
          <p class="hint">Addresses that get reports and SWCI emails together</p>
        </div>
        <button class="btn sm primary" onclick={startNew}><Icon name="plus" size={13} />New group</button>
      </div>
      <DataGrid rows={groups} columns={cols} rowKey={(g) => g.id} onrowopen={openGroup}
        exportName="lego-email-groups" storageKey="admin-email-groups" height="calc(100vh - 320px)"
        rowClass={(g) => (g.active ? '' : 'inactive')}>
        {#snippet cell(g: Group, c: GridColumn<Group>)}
          {#if c.key === 'actions'}
            <button class="btn ghost sm" onclick={(e) => { e.stopPropagation(); openGroup(g); }}>Open</button>
            <button class="btn ghost sm" onclick={(e) => { e.stopPropagation(); startEdit(g); }}>Edit</button>
            <button class="btn ghost sm" onclick={(e) => { e.stopPropagation(); removeGroup(g); }}>Delete</button>
          {:else}{(c.text ? c.text(g) : (g as any)[c.key]) ?? ''}{/if}
        {/snippet}
        {#snippet empty()}<strong>No groups yet</strong>Click <b>New group</b>, then add email addresses in the panel that opens.{/snippet}
      </DataGrid>
    </div>

    <div class="card side">
      {#if !detail}
        <div class="placeholder">
          <Icon name="inbox" size={26} /><strong>{groups.length ? 'Choose a group' : 'No group chosen'}</strong>
          <p>{groups.length ? 'Its addresses appear here.' : 'Create a group, then paste its addresses here, one per line.'}</p>
        </div>
      {:else}
        <div class="card-head">
          <div>
            <h3>{detail.name}</h3>
            <div class="sub mono">{detail.group_key} · {detail.members.length} address{detail.members.length === 1 ? '' : 'es'}</div>
          </div>
          <button class="btn ghost sm" onclick={() => (detail = null)} aria-label="Close"><Icon name="x" size={14} /></button>
        </div>

        <div class="add-block">
          <label class="section-label" for="eg-emails">Add email addresses</label>
          <textarea id="eg-emails" class="paste" rows="7" bind:value={addEmails}
            placeholder={"one@example.com\ntwo@example.com\nthree@example.com"}
            aria-label="Emails, one per line"></textarea>
          <div class="add-foot">
            <span class="muted">One email per line. Paste from Excel if you like.</span>
            <button class="btn sm primary" disabled={busy || !addEmails.trim()} onclick={addEmailsBulk}>Add emails</button>
          </div>
          {#if errs.emails}<div class="err">{errs.emails}</div>{/if}

          {#if showAddUser}
            <div class="user-row">
              <div class="grow"><Select size="sm" searchable clearable value={addUser} onchange={(v) => (addUser = v)}
                options={peopleOpts} remoteSearch={searchPeople} placeholder="Pick a person…" /></div>
              <button class="btn sm" disabled={busy || !addUser} onclick={addUserMember}>Add user</button>
            </div>
            {#if errs.user_id}<div class="err">{errs.user_id}</div>{/if}
          {:else}
            <button type="button" class="linkish" onclick={() => (showAddUser = true)}>Or add a registered Lego user…</button>
          {/if}
        </div>

        <div class="list-head">People in this group</div>
        <ul class="members">
          {#each detail.members as m}
            <li>
              <span class="who">
                {#if m.kind === 'user'}
                  <b>{m.display_name || personName(m.user_id)}</b>
                  <small class="mono">{m.user_id}</small>
                {:else}
                  <b>{m.email}</b>
                {/if}
              </span>
              <button class="btn ghost sm" onclick={() => removeMember(m)}>Remove</button>
            </li>
          {:else}
            <li class="empty-m">No addresses yet — paste them above</li>
          {/each}
        </ul>
      {/if}
    </div>
  </div>
{/if}

{#if form}
  <Modal title={form.id ? `Edit · ${form.name}` : 'New email group'} onclose={() => (form = null)} width={480}>
    <div class="form">
      {#if !form.id}
        <label class:invalid={!!errs.group_key}>Key
          <input bind:value={form.group_key} placeholder="risk_leads" />
          {#if errs.group_key}<span class="err">{errs.group_key}</span>{/if}
        </label>
      {/if}
      <label class:invalid={!!errs.name}>Name
        <input bind:value={form.name} />
        {#if errs.name}<span class="err">{errs.name}</span>{/if}
      </label>
      <label>Description
        <textarea rows="2" bind:value={form.description}></textarea>
      </label>
      <label class="chk"><input type="checkbox" bind:checked={form.active} /> Active</label>
    </div>
    {#snippet footer()}
      <button class="btn" onclick={() => (form = null)}>Cancel</button>
      <button class="btn primary" disabled={busy} onclick={saveGroup}>Save</button>
    {/snippet}
  </Modal>
{/if}

<style>
  .layout { display: grid; grid-template-columns: 1.4fr minmax(280px, 0.9fr); gap: 12px; align-items: start; }
  .hint { margin: 4px 0 0; font-size: var(--text-sm); color: var(--text-4); font-weight: 400; max-width: 520px; }
  .sub { font-size: var(--text-sm); color: var(--text-4); }
  .mono { font-family: var(--font-mono); font-size: var(--text-xs); }
  .side { position: sticky; top: calc(var(--header-h) + 12px); min-height: 420px; }
  .placeholder { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 4px; min-height: 380px; padding: 28px 20px; text-align: center; color: var(--text-4); } .placeholder strong { color: var(--text-1); font-size: 16px; margin-top: 10px; } .placeholder p { margin: 0; max-width: 30ch; line-height: 1.5; }
  .add-block { padding: 10px 12px 14px; border-bottom: 1px solid var(--border-1); display: flex; flex-direction: column; gap: 8px; }
  .section-label { font-size: var(--text-sm); font-weight: 620; color: var(--text-2); }
  .grow { flex: 1; min-width: 0; }
  .paste {
    width: 100%; min-height: 130px; resize: vertical; font: inherit; font-family: var(--font-mono);
    font-size: var(--text-sm); padding: 8px; border: 1px solid var(--border-2); border-radius: var(--radius-sm);
    background: var(--bg-1); color: var(--text-1);
  }
  .paste:focus { outline: none; border-color: var(--accent); }
  .add-foot { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
  .user-row { display: flex; gap: 6px; align-items: center; }
  .linkish { align-self: flex-start; border: 0; background: none; padding: 0; color: var(--accent); font: inherit; font-size: var(--text-sm); cursor: pointer; text-decoration: underline; }
  .muted { font-size: var(--text-xs); color: var(--text-4); }
  .list-head { padding: 10px 12px 4px; font-size: var(--text-sm); font-weight: 600; color: var(--text-3); text-transform: uppercase; letter-spacing: 0.04em; }
  .members { list-style: none; margin: 0; padding: 0; max-height: calc(100vh - 520px); overflow: auto; }
  .members li { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 8px 12px; border-bottom: 1px solid var(--border-1); }
  .who { display: flex; flex-direction: column; gap: 1px; min-width: 0; }
  .who b { font-size: var(--text-md); }
  .who small { color: var(--text-4); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .empty-m { color: var(--text-4); justify-content: center !important; }
  .form { display: flex; flex-direction: column; gap: 10px; }
  .form label { display: flex; flex-direction: column; gap: 4px; font-size: var(--text-sm); color: var(--text-3); font-weight: 600; }
  .chk { flex-direction: row !important; align-items: center; gap: 8px !important; font-weight: 500 !important; color: var(--text-2) !important; }
  .err { color: var(--error); font-size: var(--text-xs); font-weight: 500; padding: 0 12px 8px; }
  label.invalid input { border-color: var(--error); }
  @media (max-width: 1000px) { .layout { grid-template-columns: 1fr; } .side { position: static; } }
</style>

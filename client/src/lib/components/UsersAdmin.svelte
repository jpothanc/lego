<script lang="ts">
  // Users & access: who can sign in to Lego, their access level (Admin or User,
  // and exactly what the User role may do) and their roles in each stream
  // (stream lead / risk lead / member). Admins always have everything.
  import { api, ApiError } from '$lib/api';
  import DataGrid from './DataGrid.svelte';
  import Icon from './Icon.svelte';
  import Modal from './Modal.svelte';
  import { ago } from '$lib/format';
  import type { GridColumn } from '$lib/grid';
  import Select from './Select.svelte';
  import { loadMyTeams, loadPeople, people, reloadMeta, searchPeople, session, teamOptions } from '$lib/session.svelte';
  import { ROLE_LABEL } from '$lib/streams';
  import { askConfirm } from '$lib/confirm.svelte';
  import { toast } from '$lib/toast.svelte';
  import { giveAccess, picked } from '$lib/access.svelte';
  import type { AppUser } from '$lib/types';

  interface Perm { key: string; group: string; label: string; description: string; admin_only: boolean }
  interface Role { key: string; label: string; locked: boolean; users: number; description: string; permissions: string[]; defaults?: string[] }

  let users = $state<AppUser[] | null>(null);
  interface StreamRole { key: string; label: string; description: string }
  let roles = $state<{ catalog: Perm[]; roles: Role[]; stream_roles?: StreamRole[] } | null>(null);
  let error = $state<string | null>(null);

  async function load() {
    try {
      const [u, r] = await Promise.all([
        api.get<{ items: AppUser[] }>('/api/v1/admin/users'),
        api.get<{ catalog: Perm[]; roles: Role[] }>('/api/v1/admin/roles')
      ]);
      users = u.items; roles = r; error = null;
    } catch (e) { error = e instanceof ApiError ? e.message : String(e); }
  }
  $effect(() => { load(); });

  let selected = $state<(string | number)[]>([]);
  const choice = $derived((users ?? []).filter((u) => selected.includes(u.id) && u.active));
  // Opens on streams, unless they are all SWCI leads.
  const give = (l: AppUser[]) => giveAccess({ kind: l.every((u) => u.role === 'swci_lead') ? 'swci' : 'stream', people: l.filter((u) => u.active).map((u) => ({ user_id: u.user_id, display_name: u.display_name, email: u.email, level: u.role })), ondone: load });
  const me = $derived(session.me?.user_id?.toLowerCase());
  const counts = $derived({
    total: users?.length ?? 0,
    admins: users?.filter((u) => u.active && u.role === 'admin').length ?? 0,
    users: users?.filter((u) => u.active && u.role === 'user').length ?? 0,
    swci: users?.filter((u) => u.active && u.role === 'swci_lead').length ?? 0,
    riskMembers: users?.filter((u) => u.active && u.role === 'risk_member').length ?? 0,
    inactive: users?.filter((u) => !u.active).length ?? 0
  });

  const cols: GridColumn<AppUser>[] = [
    { key: 'display_name', label: 'Name', width: 200 },
    { key: 'role', label: 'Access', width: 100, text: (u) => LEVEL[u.role] },
    { key: 'streams', label: 'Streams', width: 280, sortable: false,
      text: (u) => (u.streams ?? []).map((s) => `${s.name} (${ROLE_LABEL[s.role] ?? s.role})`).join(', ') },
    { key: 'user_id', label: 'Login', width: 150 },
    { key: 'email', label: 'Email', width: 220 },
    { key: 'active', label: 'Status', width: 110, text: (u) => (u.active ? 'Active' : 'Deactivated') },
    { key: 'last_seen_at', label: 'Last seen', width: 130, text: (u) => (u.last_seen_at ? ago(u.last_seen_at) : 'never') },
    { key: 'created_by', label: 'Added by', width: 120 },
    { key: 'actions', label: '', width: 280, sortable: false, filterable: false, text: () => '' }
  ];

  const LEVEL: Record<string, string> = {
    admin: 'Admin', user: 'User', swci_lead: 'SWCI lead', risk_member: 'Risk team',
  };

  // ── add / edit ───────────────────────────────────────────────────────
  let form = $state<null | { id?: number; version?: number; user_id: string; display_name: string; email: string; role: AppUser['role'] }>(null);
  let errs = $state<Record<string, string>>({});
  let busy = $state(false);
  let keepAdding = $state(false);
  function startAdd() { errs = {}; newStream = null; newStreamRole = 'member'; form = { user_id: '', display_name: '', email: '', role: 'user' }; }
  function startEdit(u: AppUser) { errs = {}; newStream = null; newStreamRole = 'member'; form = { id: u.id, version: u.version, user_id: u.user_id, display_name: u.display_name, email: u.email ?? '', role: u.role }; }

  // ── stream roles (applied immediately; same rules as on the stream page) ──
  const inRole = (key: string) => users?.filter((u) => u.active && u.streams?.some((s) => s.role === key)).length ?? 0;
  const STREAM_ROLE_OPTS = (['stream_lead', 'risk_lead', 'member'] as const).map((r) => ({ value: r, label: ROLE_LABEL[r] }));
  let newStream = $state<string | null>(null);
  let newStreamRole = $state<string>('member');
  const editing = $derived(form?.id ? users?.find((u) => u.id === form!.id) ?? null : null);
  async function streamCall(fn: () => Promise<unknown>, msg: string) {
    try { await fn(); toast(msg, 'ok', 2200); await Promise.all([load(), reloadMeta(), loadMyTeams()]); }
    catch (e) { toast((e as Error).message, 'error', 5000); }
  }
  function setStreamRole(uid: string, sid: number, role: string | null, name: string) {
    if (!role) return;
    streamCall(() => api.post(`/api/v1/streams/${sid}/members`, { user_id: uid, role }), `${ROLE_LABEL[role]} in ${name}`);
  }
  function leaveStream(uid: string, sid: number, name: string) {
    streamCall(() => api.del(`/api/v1/streams/${sid}/members/${encodeURIComponent(uid)}`), `Removed from ${name}`);
  }
  function joinStream(uid: string) {
    if (!newStream) return;
    const sid = Number(newStream);
    const name = teamOptions().find((o) => o.value === newStream)?.label ?? 'stream';
    streamCall(() => api.post(`/api/v1/streams/${sid}/members`, { user_id: uid, role: form?.role === 'risk_member' ? 'member' : newStreamRole }), `Added to ${name} as ${ROLE_LABEL[form?.role === 'risk_member' ? 'member' : newStreamRole].toLowerCase()}`)
      .then(() => { newStream = null; newStreamRole = 'member'; });
  }
  async function save() {
    if (!form) return;
    busy = true; errs = {};
    try {
      if (form.id) {
        await api.patch(`/api/v1/admin/users/${form.id}`, { display_name: form.display_name, email: form.email || null, role: form.role, version: form.version });
        toast('User updated');
        form = null;
      } else {
        const u = await api.post<AppUser>('/api/v1/admin/users', { user_id: form.user_id, display_name: form.display_name, email: form.email || null, role: form.role });
        let inStream = '';
        if (newStream && form.role !== 'swci_lead') {
          try {
            await api.post(`/api/v1/streams/${newStream}/members`, { user_id: u.user_id, role: form.role === 'risk_member' ? 'member' : newStreamRole });
            inStream = ` · ${(form.role === 'risk_member' ? 'Member' : ROLE_LABEL[newStreamRole]).toLowerCase()} in ${teamOptions().find((o) => o.value === newStream)?.label}`;
            reloadMeta(); loadMyTeams();
          } catch (e) { toast(`User added, but not to the stream: ${(e as Error).message}`, 'error', 6000); }
        }
        toast(`${u.display_name} can now sign in as ${u.role === 'admin' ? 'an Admin' : 'a ' + LEVEL[u.role]}${inStream}`);
        if (keepAdding) form = { user_id: '', display_name: '', email: '', role: form.role };
        else form = null;
      }
      await load(); loadPeople();
    } catch (e) {
      if (e instanceof ApiError) { errs = e.fieldErrors; if (!Object.keys(errs).length) toast(e.message, 'error', 6000); }
    } finally { busy = false; }
  }
  async function setActive(u: AppUser, active: boolean) {
    if (!active && !await askConfirm({
      title: `Deactivate ${u.display_name}`,
      message: 'Turn off their access to Lego?',
      detail: 'They will no longer be able to sign in. Their history is kept, and you can reactivate them later.',
      tone: 'warn',
      confirmLabel: 'Deactivate',
    })) return;
    try { await api.patch(`/api/v1/admin/users/${u.id}`, { active, version: u.version }); toast(active ? 'User reactivated' : 'User deactivated'); await load(); loadPeople(); }
    catch (e) { toast((e as Error).message, 'error', 6000); }
  }
  async function setRole(u: AppUser, role: 'admin' | 'user') {
    if (role === 'admin' && !await askConfirm({
      title: `Make ${u.display_name} an Admin`,
      message: 'Grant full administrator access?',
      detail: 'Admins can change configuration, users and permissions.',
      tone: 'warn',
      confirmLabel: 'Make admin',
    })) return;
    try { await api.patch(`/api/v1/admin/users/${u.id}`, { role, version: u.version }); toast(`${u.display_name} is now ${role === 'admin' ? 'an Admin' : 'a User'}`); await load(); }
    catch (e) { toast((e as Error).message, 'error', 6000); }
  }
  async function remove(u: AppUser) {
    if (!await askConfirm({
      title: `Remove ${u.display_name}`,
      message: `Permanently remove ${u.user_id} from Lego?`,
      detail: 'This cannot be undone. Deactivating is usually better if you might need them again.',
      tone: 'danger',
      confirmLabel: 'Remove user',
      requireText: u.user_id,
    })) return;
    try { await api.del(`/api/v1/admin/users/${u.id}`); toast('User removed'); await load(); loadPeople(); }
    catch (e) { toast((e as Error).message, 'error', 6000); }
  }
  function nameFromLogin() {
    if (form && !form.id && form.user_id && !form.display_name)
      form.display_name = form.user_id.split(/[.@_\\-]/).filter(Boolean).slice(0, 2).map((x) => x[0].toUpperCase() + x.slice(1)).join(' ');
  }

  // ── User role permissions ────────────────────────────────────────────
  const userRole = $derived(roles?.roles.find((r) => r.key === 'user'));
  const groups = $derived([...new Set((roles?.catalog ?? []).map((p) => p.group))]);
  let savingPerm = $state<string | null>(null);
  async function togglePerm(key: string) {
    if (!userRole) return;
    const has = userRole.permissions.includes(key);
    const next = has ? userRole.permissions.filter((x) => x !== key) : [...userRole.permissions, key];
    savingPerm = key;
    try {
      roles = await api.put('/api/v1/admin/roles/user', { permissions: next });
      toast(`Users ${has ? 'can no longer' : 'can now'}: ${roles!.catalog.find((p) => p.key === key)?.label.toLowerCase()}`, 'ok', 2500);
    } catch (e) { toast((e as Error).message, 'error'); }
    finally { savingPerm = null; }
  }
  async function resetDefaults() {
    if (!userRole?.defaults || !await askConfirm({
      title: 'Reset User permissions',
      message: 'Reset the User role to the default permissions?',
      detail: 'Custom permission choices for the User role will be replaced.',
      tone: 'warn',
      confirmLabel: 'Reset to defaults',
    })) return;
    try { roles = await api.put('/api/v1/admin/roles/user', { permissions: userRole.defaults }); toast('User role reset to defaults'); }
    catch (e) { toast((e as Error).message, 'error'); }
  }
</script>

{#if error}
  <div class="card empty"><strong>Couldn't load users</strong>{error}</div>
{:else}
  <div class="stats">
    <div class="stat card"><span>People with access</span><b>{counts.admins + counts.users + counts.swci + counts.riskMembers}</b></div>
    <div class="stat card"><span>Admins</span><b>{counts.admins}</b></div>
    <div class="stat card"><span>Users</span><b>{counts.users}</b></div>
    <div class="stat card"><span>Risk team</span><b>{counts.riskMembers}</b></div>
    <div class="stat card"><span>SWCI leads</span><b>{counts.swci}</b></div>
    <div class="stat card"><span>Deactivated</span><b>{counts.inactive}</b></div>
  </div>

  {#if session.meta?.directory}
    <div class="dir-note card" class:warn={!session.meta.directory.configured && session.meta.directory.provider === 'ldap'}>
      <div>
        <strong>Org directory</strong>
        <span class="muted"> · {session.meta.directory.label}</span>
      </div>
      <p>{session.meta.directory.message}</p>
      {#if !session.meta.directory.configured && session.meta.directory.provider === 'ldap'}
        <p class="muted small">Set <code>directory.ldap</code> in <code>server/config/app.yaml</code> or <code>LEGO_LDAP_*</code> env vars when IT provides the connection details.</p>
      {/if}
    </div>
  {/if}

  <div class="card">
    <div class="card-head">
      <h3>Users</h3>
      <button class="btn primary sm" onclick={startAdd}><Icon name="plus" size={13} />Add user</button>
    </div>
    <div class="gridwrap">
      {#if !users}<div style="padding:14px">{#each Array(5) as _}<div class="skeleton" style="height:26px;margin-bottom:6px"></div>{/each}</div>
      {:else}
        <DataGrid rows={users} columns={cols} rowKey={(u) => u.id} onrowopen={startEdit} exportName="lego-users" storageKey="admin-users"
          selectable bind:selected rowMenu={(u) => [...(u.active ? [{ label: 'Give access…', hint: selected.includes(u.id) && choice.length > 1 ? `${choice.length} people` : '', act: () => give(picked(u, users ?? [], selected, (x) => x.id)) }] : []), { label: 'Edit', hint: 'Enter', act: () => startEdit(u), sep: true }]}
          height="360px" rowClass={(u) => (u.active ? '' : 'inactive')}>
          {#snippet toolbar()}{#if choice.length}<button class="btn sm" onclick={() => give(choice)}><Icon name="user" size={13} />Give access to {choice.length}</button>{/if}{/snippet}
          {#snippet cell(u: AppUser, c: GridColumn<AppUser>)}
            {#if c.key === 'display_name'}
              <span class="who"><span class="av" class:adm={u.role === 'admin'}>{u.display_name.slice(0, 1).toUpperCase()}</span>
                <b>{u.display_name}</b>{#if u.user_id.toLowerCase() === me}<span class="chip">you</span>{/if}</span>
            {:else if c.key === 'user_id'}<span class="mono muted">{u.user_id}</span>
            {:else if c.key === 'role'}<span class="role" class:adm={u.role === 'admin'}>{LEVEL[u.role]}</span>
            {:else if c.key === 'streams'}
              <span class="strs">
                {#each u.streams ?? [] as st (st.id)}
                  <a class="str r-{st.role}" href="/streams/{st.id}" style="--c:{st.color ?? '#9ca3af'}" title="{ROLE_LABEL[st.role]} in {st.name}">
                    {st.name}{#if st.role !== 'member'}<em>{st.role === 'stream_lead' ? 'Stream lead' : 'Risk lead'}</em>{/if}</a>
                {:else}<span class="muted small">{u.role === 'admin' ? 'all streams' : u.role === 'swci_lead' ? 'own SWCIs only' : 'no stream'}</span>{/each}
              </span>
            {:else if c.key === 'active'}{#if u.active}<span class="chip ok">Active</span>{:else}<span class="chip">Deactivated</span>{/if}
            {:else if c.key === 'last_seen_at'}<span class="muted">{u.last_seen_at ? ago(u.last_seen_at) : 'never'}</span>
            {:else if c.key === 'actions'}
              <span class="acts">
                <button class="btn ghost sm" onclick={() => startEdit(u)}>Edit</button>
                {#if u.user_id.toLowerCase() !== me}
                  {#if u.active}
                    {#if u.role !== 'swci_lead' && u.role !== 'risk_member'}<button class="btn ghost sm" onclick={() => setRole(u, u.role === 'admin' ? 'user' : 'admin')}>{u.role === 'admin' ? 'Make User' : 'Make Admin'}</button>{/if}
                    <button class="btn ghost sm danger" onclick={() => setActive(u, false)}>Deactivate</button>
                  {:else}
                    <button class="btn ghost sm" onclick={() => setActive(u, true)}>Reactivate</button>
                    <button class="btn ghost sm danger" onclick={() => remove(u)} aria-label="Remove {u.display_name}"><Icon name="trash" size={13} /></button>
                  {/if}
                {/if}
              </span>
            {:else}{(u as any)[c.key] ?? ''}{/if}
          {/snippet}
        </DataGrid>
      {/if}
    </div>
  </div>

  {#if roles}
    <div class="card perms">
      <div class="card-head">
        <h3>Access levels and stream roles</h3>
        <button class="btn ghost sm" onclick={resetDefaults}>Reset User role to defaults</button>
      </div>
      <div class="card-body">
        <div class="rolecards three">
          {#each roles.roles as r (r.key)}
            <div class="rc" class:adm={r.key === 'admin'}>
              <div class="rch"><span class="role" class:adm={r.key === 'admin'}>{r.label}</span><span class="muted small">{r.users} active</span></div>
              <p class="small muted">{r.description}</p>
            </div>
          {/each}
        </div>
        {#if roles.stream_roles?.length}
          <div class="sr-head"><b>Roles inside a stream</b>
            <span class="muted small">On top of Admin/User. Set them here (edit a person), on the stream page, or in Administration → Streams.</span></div>
          <div class="rolecards three">
            {#each roles.stream_roles as r (r.key)}
              <div class="rc">
                <div class="rch"><span class="srole r-{r.key}">{r.label}</span>
                  <span class="muted small">{inRole(r.key)} {inRole(r.key) === 1 ? 'person' : 'people'}</span></div>
                <p class="small muted">{r.description}</p>
              </div>
            {/each}
          </div>
        {/if}
        <div class="sr-head"><b>What the User access level can do</b><span class="muted small">Inside the streams they belong to and on risks they're named on.</span></div>
        <table class="matrix">
          <thead><tr><th>Permission</th><th class="c">Admin</th><th class="c">User</th></tr></thead>
          <tbody>
            {#each groups as g}
              <tr class="grp"><td colspan="3">{g}</td></tr>
              {#each roles.catalog.filter((p) => p.group === g) as p (p.key)}
                {@const on = !!userRole?.permissions.includes(p.key)}
                <tr>
                  <td><b>{p.label}</b><div class="muted small">{p.description}</div></td>
                  <td class="c"><span class="lock" title="Admins always have every permission"><Icon name="check" size={14} /></span></td>
                  <td class="c">
                    {#if p.admin_only}
                      <span class="muted small" title="Only Admins can ever do this">Admin only</span>
                    {:else}
                      <label class="switch" title={on ? 'Users can do this' : 'Users cannot do this'}>
                        <input type="checkbox" checked={on} disabled={savingPerm === p.key} onchange={() => togglePerm(p.key)} />
                        <span class="track"></span>
                      </label>
                    {/if}
                  </td>
                </tr>
              {/each}
            {/each}
          </tbody>
        </table>
        <p class="muted small note">Changes apply within seconds to everyone with the User role. Every change is recorded in the audit trail.</p>
      </div>
    </div>
  {/if}
{/if}

{#if form}
  <Modal title={form.id ? `Edit ${form.display_name}` : 'Add user'} onclose={() => (form = null)} width={620}>
    {#if !form.id}<p class="muted small">Give someone access to Lego. Use the login they sign in with (the same id your SSO sends).</p>{/if}
    <div class="form">
      {#if !form.id}
        <div class="field">Find in directory
          <div class="mt"><Select options={[]} remoteSearch={searchPeople} clearable placeholder="Search name or login…"
            onchange={(v) => {
              if (!v || !form) return;
              const hit = people.items.find((u) => u.user_id.toLowerCase() === v.toLowerCase());
              form.user_id = v;
              if (hit) {
                form.display_name = hit.display_name || form.display_name;
                if (hit.email) form.email = hit.email;
              }
            }} /></div>
          <span class="hint">Optional — fills login, name and email from AD when connected.</span>
        </div>
      {/if}
      <label class="field">Login <span class="req">*</span>
        <input bind:value={form.user_id} disabled={!!form.id} class="mono" placeholder="e.g. j.doe" onblur={nameFromLogin} class:invalid={!!errs.user_id} />
        {#if errs.user_id}<span class="field-error">{errs.user_id}</span>{/if}</label>
      <label class="field">Name <span class="req">*</span>
        <input bind:value={form.display_name} placeholder="Jane Doe" class:invalid={!!errs.display_name} />
        {#if errs.display_name}<span class="field-error">{errs.display_name}</span>{/if}</label>
      <label class="field">Email<input bind:value={form.email} type="email" placeholder="jane.doe@company.com" class:invalid={!!errs.email} />
        {#if errs.email}<span class="field-error">{errs.email}</span>{/if}</label>
      <div class="field">Access level
        <div class="seg">
          <button type="button" class:on={form.role === 'user'} onclick={() => (form!.role = 'user')}>
            <b>User</b><span>Works in their streams and on risks they're named on</span></button>
          <button type="button" class:on={form.role === 'admin'} onclick={() => (form!.role = 'admin')}>
            <b>Admin</b><span>Every stream, plus users, permissions and configuration</span></button>
          <button type="button" class:on={form.role === 'risk_member'} onclick={() => (form!.role = 'risk_member')}>
            <b>Risk team</b><span>In their streams: prioritise SWCI work, verify externally, complete assigned initiatives</span></button>
          <button type="button" class:on={form.role === 'swci_lead'} onclick={() => (form!.role = 'swci_lead')}>
            <b>SWCI lead</b><span>Only My work: what the risk team assigned to their SWCIs</span></button>
        </div>
        {#if errs.role}<span class="field-error">{errs.role}</span>{/if}
      </div>
      {#if form.role !== 'swci_lead' || editing?.streams?.length}<div class="field">Streams
        {#if editing}
          <span class="hint">Changes apply straight away.{#if form.role === 'admin'} Admins see every stream anyway; a stream role still makes them a lead or approver there.{/if}</span>
          <div class="ust">
            {#each editing.streams ?? [] as st (st.id)}
              <div class="ur">
                <i style="background:{st.color ?? '#9ca3af'}"></i><a href="/streams/{st.id}">{st.name}</a>
                <span class="spacer"></span>
                <div class="rs"><Select size="sm" value={st.role} options={STREAM_ROLE_OPTS} label="Role in {st.name}"
                  onchange={(v) => setStreamRole(editing.user_id, st.id, v, st.name)} /></div>
                <button class="btn ghost sm danger" onclick={() => leaveStream(editing.user_id, st.id, st.name)} aria-label="Remove from {st.name}"><Icon name="x" size={13} /></button>
              </div>
            {:else}<div class="muted small ur">Not in any stream — {form.role === 'admin' ? 'sees everything as an Admin' : form.role === 'risk_member' ? 'sees only what is shared, until you add them to one' : 'only sees risks they are named on'}.</div>{/each}
          </div>
        {/if}
        {#if form.role !== 'swci_lead'}
        <div class="ur add">
          <div class="grow"><Select size="sm" bind:value={newStream} clearable placeholder={editing ? 'Add to a stream…' : 'Put in a stream (optional)…'}
            options={teamOptions().filter((o) => !editing?.streams?.some((s) => String(s.id) === o.value))} label="Stream" /></div>
          <div class="rs" class:hide={form.role === 'risk_member'}><Select size="sm" bind:value={newStreamRole} options={STREAM_ROLE_OPTS} label="Role in stream" /></div>
          {#if editing}<button class="btn sm" disabled={!newStream} onclick={() => joinStream(editing.user_id)}>Add</button>{/if}
        </div>
        {/if}
      </div>{/if}
    </div>
    {#snippet footer()}
      {#if !form!.id}<label class="row small" style="margin-right:auto"><input type="checkbox" bind:checked={keepAdding} />Add another after this</label>{/if}
      <button class="btn" onclick={() => (form = null)}>Cancel</button>
      <button class="btn primary" disabled={busy} onclick={save}>{busy ? 'Saving…' : form!.id ? 'Save' : 'Add user'}</button>
    {/snippet}
  </Modal>
{/if}

<style>
  .hide { display: none; }
  .strs { display: inline-flex; gap: 4px; flex-wrap: nowrap; overflow: hidden; }
  .str { display: inline-flex; align-items: center; gap: 5px; height: 20px; padding: 0 7px; border-radius: 999px; font-size: var(--text-sm); text-decoration: none; white-space: nowrap;
    color: color-mix(in srgb, var(--c) 75%, var(--text-1)); background: color-mix(in srgb, var(--c) 12%, transparent); }
  .str em { font-style: normal; font-size: 10px; font-weight: 700; text-transform: uppercase; letter-spacing: .03em; opacity: .85; }
  .str.r-stream_lead { background: var(--c); color: #fff; }
  .sr-head { display: flex; flex-direction: column; gap: 2px; margin: 14px 0 8px; }
  .rolecards.three { grid-template-columns: repeat(3, minmax(0, 1fr)); }
  .srole { font-weight: 700; font-size: var(--text-md); }
  .srole.r-stream_lead { color: var(--accent); }
  .ust { display: flex; flex-direction: column; margin-top: 6px; border: 1px solid var(--border-1); border-radius: var(--radius-sm); }
  .ur { display: flex; align-items: center; gap: 8px; padding: 6px 8px; border-bottom: 1px solid var(--border-1); font-weight: 400; }
  .ur:last-child { border-bottom: 0; }
  .ur.add { border: 0; padding: 6px 0 0; }
  .ur i { width: 9px; height: 9px; border-radius: 50%; flex: none; }
  .ur .rs { width: 130px; flex: none; }
  .ur .grow { flex: 1; min-width: 0; }
  .dir-note { padding: 14px 18px; margin-bottom: 14px; }
  .dir-note p { margin: 4px 0 0; font-size: var(--text-md); color: var(--text-2); }
  .dir-note.warn strong { color: var(--warning); }
  .dir-note code { font-size: var(--text-sm); }
  .stats { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 10px; margin-bottom: 12px; }
  .stat { padding: 12px 14px; display: flex; flex-direction: column; gap: 2px; }
  .stat span { font-size: var(--text-sm); color: var(--text-3); text-transform: uppercase; letter-spacing: 0.04em; font-weight: 600; }
  .stat b { font-size: 22px; font-weight: 650; }
  .gridwrap { padding-top: 8px; overflow: hidden; }
  .who { display: inline-flex; align-items: center; gap: 8px; }
  .av { width: 24px; height: 24px; border-radius: 50%; display: grid; place-items: center; font-size: 11px; font-weight: 700; background: var(--bg-3); color: var(--text-2); flex: none; }
  .av.adm { background: var(--accent-strong); color: #fff; }
  .role { display: inline-flex; align-items: center; height: 20px; padding: 0 9px; border-radius: 999px; font-size: var(--text-sm); font-weight: 600; background: var(--bg-3); color: var(--text-2); }
  .role.adm { background: var(--accent-soft); color: var(--accent-muted); }
  .acts { display: inline-flex; gap: 2px; }
  :global(tr.inactive td) { opacity: 0.55; }
  .perms { margin-top: 12px; }
  .rolecards { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-bottom: 14px; }
  .rc { padding: 16px; border-radius: 16px; background: var(--wash-2); }
  .rch { display: flex; justify-content: space-between; align-items: center; margin-bottom: 4px; }
  .rc p { margin: 0; }
  .matrix { width: 100%; border-collapse: separate; border-spacing: 0; font-size: var(--text-md); }
  .matrix th { text-align: left; padding: 8px 10px; border-bottom: 1px solid var(--border-2); color: var(--text-3); font-size: var(--text-sm); text-transform: uppercase; letter-spacing: 0.03em; }
  .matrix td { padding: 9px 10px; border-bottom: 1px solid var(--border-1); vertical-align: middle; }
  .matrix .c { width: 110px; text-align: center; }
  .matrix .grp td { padding: 12px 10px 6px; font-size: var(--text-xs); font-weight: 700; text-transform: uppercase; letter-spacing: 0.06em; color: var(--text-4); border-bottom: 0; }
  .lock { color: var(--success); display: inline-flex; }
  .note { margin: 10px 0 0; }
  .switch { position: relative; display: inline-flex; cursor: pointer; }
  .switch input { position: absolute; opacity: 0; width: 0; height: 0; }
  .track { width: 34px; height: 19px; border-radius: 999px; background: var(--border-3); position: relative; transition: background 0.15s; }
  .track::after { content: ''; position: absolute; left: 2px; top: 2px; width: 15px; height: 15px; border-radius: 50%; background: #fff; transition: transform 0.15s; box-shadow: var(--shadow-sm); }
  .switch input:checked + .track { background: var(--accent-strong); }
  .switch input:checked + .track::after { transform: translateX(15px); }
  .switch input:disabled + .track { opacity: 0.5; }
  .switch input:focus-visible + .track { box-shadow: 0 0 0 3px var(--accent-glow); }
  .form { display: flex; flex-direction: column; gap: 12px; margin-top: 6px; }
  .seg { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-top: 6px; padding: 0 !important; background: none !important; box-shadow: none !important; }
  .seg button { display: flex; flex-direction: column; gap: 3px; align-items: flex-start; padding: 13px 15px !important; border: 0; border-radius: 16px !important; background: var(--wash-2); color: var(--text-1); font: inherit; text-align: left; cursor: pointer; } .seg button:hover { background: var(--wash); }
  .seg button span { font-size: var(--text-sm); color: var(--text-3); font-weight: 400; line-height: 1.4; }
  .seg button.on { background: var(--wash-2); box-shadow: inset 0 0 0 2px var(--mark) !important; }
  .empty { padding: 36px 16px; text-align: center; color: var(--text-3); }
  @media (max-width: 800px) { .stats { grid-template-columns: 1fr 1fr; } .rolecards, .seg { grid-template-columns: 1fr; } }
</style>

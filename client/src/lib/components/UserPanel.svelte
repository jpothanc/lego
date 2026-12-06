<script lang="ts" module>
  import type { AppUser } from '$lib/types';
  /** What the panel opens on: a new person, someone to edit, or a new person cloned from someone. */
  export type UserPanelStart = { mode: 'add' } | { mode: 'edit'; user: AppUser } | { mode: 'clone'; user: AppUser };
</script>

<script lang="ts">
  // Add, edit or clone a person, in a panel beside the list. Who they are, how they sign in, their access
  // levels, and where they work (streams and crews). Editing applies stream and crew changes straight away;
  // adding (or cloning) collects them and applies them once the person exists.
  import { untrack } from 'svelte';
  import { api, ApiError } from '$lib/api';
  import { ago } from '$lib/format';
  import { pushEscape } from '$lib/escape';
  import { portal } from '$lib/portal';
  import { can, loadMyTeams, loadPeople, people, reloadMeta, searchPeople, session, teamOptions } from '$lib/session.svelte';
  import { ROLE_LABEL } from '$lib/streams';
  import { toast } from '$lib/toast.svelte';
  import { CREW_ROLE, crews as crewList, loadCrews } from '$lib/crews.svelte';
  import Icon from './Icon.svelte';
  import Select from './Select.svelte';

  let { start, users, onclose, onchanged, onresetpassword }: {
    start: UserPanelStart; users: AppUser[]; onclose: () => void; onchanged: () => Promise<void> | void;
    onresetpassword: (u: AppUser) => void;
  } = $props();

  type Level = AppUser['role'];
  type Extra = 'admin' | 'risk_member';
  type Seat = { id: number; name: string; color: string | null; role: string; admin?: boolean; stream_id?: number };

  const LEVELS: { key: Level; label: string; icon: string; hint: string }[] = [
    { key: 'user', label: 'User', icon: 'user', hint: 'Works in their streams' },
    { key: 'admin', label: 'Admin', icon: 'shield', hint: 'Everything, every stream' },
    { key: 'risk_member', label: 'Risk team', icon: 'target', hint: 'Prioritises and works initiatives' },
    { key: 'crew', label: 'Crew', icon: 'team', hint: "Risk team in their crews' streams" },
    { key: 'swci_lead', label: 'SWCI lead', icon: 'flag', hint: 'Only the work on their SWCIs' },
  ];
  const LEVEL = Object.fromEntries(LEVELS.map((l) => [l.key, l.label])) as Record<string, string>;
  const EXTRA: { key: Extra; label: string; hint: string }[] = [
    { key: 'admin', label: 'Admin', hint: 'Users, permissions, configuration and every stream' },
    { key: 'risk_member', label: 'Risk team', hint: 'Can be assigned initiatives and work them' }];
  // Admins manage everyone; a stream admin only the people of their own streams, and never hands out Admin.
  const full = can('admin.users');
  const mine = new Set(session.me?.admin_of ?? []);
  const mayEdit = (sid: number) => full || mine.has(sid);
  const STREAM_ROLE_OPTS = ((full ? ['stream_admin', 'stream_lead', 'risk_lead', 'member'] : ['stream_lead', 'risk_lead', 'member']) as string[]).map((r) => ({ value: r, label: ROLE_LABEL[r] }));
  const seatRole = (s: Seat) => (s.admin ? 'stream_admin' : s.role);
  const CREW_ROLE_OPTS = [{ value: 'crew_lead', label: 'Crew lead' }, { value: 'member', label: 'Member' }];

  // ── state ────────────────────────────────────────────────────────────
  const first = untrack(() => start);
  let editId = $state<number | null>(first.mode === 'edit' ? first.user.id : null);
  let version = $state<number | undefined>(first.mode === 'edit' ? first.user.version : undefined);
  let f = $state({ user_id: '', login_name: '', display_name: '', email: '', role: 'user' as Level, extra_roles: [] as Extra[] });
  let plan = $state<{ streams: Seat[]; crews: Seat[] }>({ streams: [], crews: [] });
  let clonedFrom = $state<AppUser | null>(null);
  let errs = $state<Record<string, string>>({});
  let busy = $state(false);
  let keepAdding = $state(false);
  let added = $state(0);
  let newStream = $state<string | null>(null);
  let newStreamRole = $state<string>('member');
  let newCrew = $state<string | null>(null);
  let newCrewRole = $state<string>('member');
  let panelEl = $state<HTMLDivElement>();

  if (first.mode === 'edit') {
    const u = first.user;
    f = { user_id: u.user_id, login_name: u.login_name ?? '', display_name: u.display_name, email: u.email ?? '', role: u.role, extra_roles: [...(u.extra_roles ?? [])] };
  } else if (first.mode === 'clone') cloneFrom(first.user);
  loadCrews().catch(() => {});

  const editing = $derived(editId ? users.find((u) => u.id === editId) ?? null : null);
  const streamsNow = $derived<Seat[]>(editing ? (editing.streams ?? []) : plan.streams);
  const crewsNow = $derived<Seat[]>(editing ? (editing.crews ?? []) : plan.crews);
  const extrasNow = $derived(f.extra_roles.filter((r) => r !== f.role));
  // Risk team (main or extra) and Crew are members of a stream, never its leads.
  const leadsOk = $derived(f.role !== 'risk_member' && f.role !== 'crew' && !extrasNow.includes('risk_member'));
  const showStreams = $derived((f.role !== 'swci_lead' && f.role !== 'crew') || extrasNow.includes('risk_member') || streamsNow.length > 0);
  const showCrews = $derived(f.role === 'crew' || crewsNow.length > 0);
  const streamChoices = $derived(teamOptions().filter((o) => mayEdit(Number(o.value)) && !streamsNow.some((s) => String(s.id) === o.value)));
  const crewChoices = $derived(crewList.items.filter((c) => c.active && !crewsNow.some((x) => x.id === c.id))
    .map((c) => ({ value: String(c.id), label: c.name, hint: c.stream_name ?? undefined, color: c.color })));
  const cloneChoices = $derived(users.filter((u) => u.active && u.id !== editId).map((u) => ({ value: String(u.id), label: u.display_name, hint: access(u) })));
  const initial = $derived((f.display_name || f.user_id || '?').trim().slice(0, 1).toUpperCase());

  function access(u: AppUser): string {
    const lv = [LEVEL[u.role], ...(u.extra_roles ?? []).map((x) => LEVEL[x])].join(' + ');
    const where = (u.streams?.length ?? 0) + (u.crews?.length ?? 0);
    return where ? `${lv} · ${where === 1 ? (u.streams?.[0]?.name ?? u.crews?.[0]?.name) : where + ' streams and crews'}` : lv;
  }

  /** A new person with someone's access: levels, streams and crews with their roles. Not who they are. */
  function cloneFrom(u: AppUser) {
    editId = null; version = undefined; errs = {};
    f = { user_id: '', login_name: '', display_name: '', email: '', role: u.role, extra_roles: [...(u.extra_roles ?? [])] };
    plan = {
      streams: (u.streams ?? []).filter((s) => mayEdit(s.id))
        .map((s) => ({ id: s.id, name: s.name, color: s.color, role: s.admin ? (full ? 'stream_admin' : 'stream_lead') : s.role })),
      crews: (u.crews ?? []).map((c) => ({ id: c.id, name: c.name, color: c.color, role: c.role, stream_id: c.stream_id })),
    };
    clonedFrom = u;
    if (!full && u.role === 'admin') f.role = 'user';
    if (!full) f.extra_roles = f.extra_roles.filter((r) => r !== 'admin');
    focusFirst();
  }
  function clearClone() {
    clonedFrom = null; plan = { streams: [], crews: [] }; f.role = 'user'; f.extra_roles = [];
  }

  // ── open / close ─────────────────────────────────────────────────────
  function focusFirst() {
    setTimeout(() => panelEl?.querySelector<HTMLInputElement>('input.first:not([disabled])')?.focus(), 30);
  }
  $effect(() => {
    const release = pushEscape(() => onclose());
    const before = document.activeElement as HTMLElement | null;
    focusFirst();
    return () => { release(); if (before?.isConnected) before.focus({ preventScroll: true }); };
  });
  function keys(e: KeyboardEvent) {
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); save(); }
  }

  // ── who ──────────────────────────────────────────────────────────────
  function fromDirectory(v: string | null) {
    if (!v) return;
    const hit = people.items.find((u) => u.user_id.toLowerCase() === v.toLowerCase());
    f.user_id = v;
    if (hit) { f.display_name = hit.display_name || f.display_name; if (hit.email) f.email = hit.email; }
    fillFromId();
  }
  function fillFromId() {
    if (editId || !f.user_id) return;
    if (!f.display_name)
      f.display_name = f.user_id.split(/[.@_\\-]/).filter(Boolean).slice(0, 2).map((x) => x[0].toUpperCase() + x.slice(1)).join(' ');
    if (!f.login_name) {
      // Same as the server's suggestion: letters and digits of the user id, 7 at most (n.kowalski -> nkowals).
      const local = f.user_id.toLowerCase().split(/[@\\]/)[f.user_id.includes('\\') ? 1 : 0] ?? '';
      const s = local.replace(/[^a-z0-9]/g, '').slice(0, 7);
      if (s.length >= 3 && /^[a-z]/.test(s)) f.login_name = s;
    }
  }
  function toggleExtra(key: Extra) {
    f.extra_roles = f.extra_roles.includes(key) ? f.extra_roles.filter((r) => r !== key) : [...f.extra_roles, key];
  }

  // ── where they work ──────────────────────────────────────────────────
  async function now(fn: () => Promise<unknown>, msg: string) {
    try { await fn(); toast(msg, 'ok', 2200); await Promise.all([onchanged(), reloadMeta(), loadMyTeams()]); }
    catch (e) { toast((e as Error).message, 'error', 5000); }
  }
  const crewName = (id: number | string) => crewList.items.find((c) => String(c.id) === String(id))?.name ?? 'crew';
  function addStream() {
    if (!newStream) return;
    const o = teamOptions().find((x) => x.value === newStream);
    const role = leadsOk ? newStreamRole : 'member', name = o?.label ?? 'stream';
    if (editing) now(() => api.post(`/api/v1/streams/${newStream}/members`, { user_id: editing.user_id, role }), `Added to ${name} as ${ROLE_LABEL[role].toLowerCase()}`);
    else plan.streams = [...plan.streams, { id: Number(newStream), name, color: (o as { color?: string | null })?.color ?? null, role }];
    newStream = null; newStreamRole = 'member';
  }
  function streamRole(s: Seat, role: string | null) {
    if (!role || role === seatRole(s)) return;
    if (editing) now(() => api.post(`/api/v1/streams/${s.id}/members`, { user_id: editing.user_id, role }), `${ROLE_LABEL[role]} in ${s.name}`);
    else plan.streams = plan.streams.map((x) => (x.id === s.id ? { ...x, role } : x));
  }
  function dropStream(s: Seat) {
    if (editing) now(() => api.del(`/api/v1/streams/${s.id}/members/${encodeURIComponent(editing.user_id)}`), `Removed from ${s.name}`);
    else plan.streams = plan.streams.filter((x) => x.id !== s.id);
  }
  function addCrew() {
    if (!newCrew) return;
    const c = crewList.items.find((x) => String(x.id) === newCrew);
    if (editing) now(() => api.post(`/api/v1/crews/${newCrew}/members`, { user_id: editing.user_id, role: newCrewRole }), `${CREW_ROLE[newCrewRole]} in ${crewName(newCrew)}`);
    else if (c) plan.crews = [...plan.crews, { id: c.id, name: c.name, color: c.color, role: newCrewRole, stream_id: c.stream_id }];
    newCrew = null; newCrewRole = 'member';
  }
  function crewRole(c: Seat, role: string | null) {
    if (!role) return;
    if (editing) now(() => api.post(`/api/v1/crews/${c.id}/members`, { user_id: editing.user_id, role }), `${CREW_ROLE[role]} in ${c.name}`);
    else plan.crews = plan.crews.map((x) => (x.id === c.id ? { ...x, role } : x));
  }
  function dropCrew(c: Seat) {
    if (editing) now(() => api.del(`/api/v1/crews/${c.id}/members/${encodeURIComponent(editing.user_id)}`), `Removed from ${c.name}`);
    else plan.crews = plan.crews.filter((x) => x.id !== c.id);
  }

  // ── save ─────────────────────────────────────────────────────────────
  async function save() {
    if (busy) return;
    busy = true; errs = {};
    try {
      if (editId) {
        await api.patch(`/api/v1/admin/users/${editId}`, { display_name: f.display_name, login_name: f.login_name.trim().toLowerCase(), email: f.email || null, role: f.role, extra_roles: extrasNow, version });
        toast('Saved');
        await onchanged();
        onclose();
        return;
      }
      if (!full && !plan.streams.length) {
        errs = { streams: 'Put them in one of your streams, or they will not show up for you' };
        return;
      }
      const u = await api.post<AppUser>('/api/v1/admin/users', { user_id: f.user_id, login_name: f.login_name.trim().toLowerCase() || null, display_name: f.display_name, email: f.email || null, role: f.role, extra_roles: extrasNow });
      const missed: string[] = [];
      for (const s of f.role === 'swci_lead' ? [] : plan.streams) {
        try { await api.post(`/api/v1/streams/${s.id}/members`, { user_id: u.user_id, role: leadsOk ? s.role : 'member' }); }
        catch (e) { missed.push(`${s.name}: ${(e as Error).message}`); }
      }
      for (const c of plan.crews) {
        try { await api.post(`/api/v1/crews/${c.id}/members`, { user_id: u.user_id, role: c.role }); }
        catch (e) { missed.push(`${c.name}: ${(e as Error).message}`); }
      }
      const where = plan.streams.length + plan.crews.length - missed.length;
      toast(`${u.display_name} can sign in as ${[LEVEL[u.role], ...(u.extra_roles ?? []).map((x) => LEVEL[x])].join(' + ')}${where ? ` · in ${where} ${where === 1 ? 'place' : 'places'}` : ''}`);
      if (missed.length) toast(`Added, but not to: ${missed.join('; ')}`, 'error', 8000);
      if (plan.streams.length) { reloadMeta(); loadMyTeams(); }
      await onchanged(); loadPeople();
      added += 1;
      if (keepAdding) { f = { ...f, user_id: '', login_name: '', display_name: '', email: '' }; focusFirst(); }   // same access for the next one
      else onclose();
    } catch (e) {
      if (e instanceof ApiError) { errs = e.fieldErrors; if (!Object.keys(errs).length) toast(e.message, 'error', 6000); }
      else toast((e as Error).message, 'error', 6000);
    } finally { busy = false; }
  }
</script>

<div class="scrim" role="presentation" use:portal onclick={onclose}></div>
<div class="panel" role="dialog" aria-modal="true" aria-label={editId ? `Edit ${f.display_name}` : 'Add a person'} tabindex="-1" use:portal bind:this={panelEl} onkeydown={keys}>
  <header>
    <span class="av" class:adm={f.role === 'admin' || extrasNow.includes('admin')}>{initial}</span>
    <div class="ttl">
      <h2>{editId ? f.display_name || 'Edit person' : f.display_name || 'Add a person'}</h2>
      <span class="sub">{#if editId}<span class="mono">{f.user_id}</span> · {[LEVEL[f.role], ...extrasNow.map((x) => LEVEL[x])].join(' + ')}{:else if clonedFrom}Same access as {clonedFrom.display_name}{:else}New to Lego{/if}{#if added} · {added} added{/if}</span>
    </div>
    <button class="cls" onclick={onclose} aria-label="Close" title="Close (Esc)"><Icon name="x" size={15} /></button>
  </header>

  <div class="body">
    {#if !editId}
      <section class="start">
        <div class="startrow">
          <span class="lbl"><Icon name="copy" size={14} />Clone access from</span>
          <div class="grow"><Select size="sm" options={cloneChoices} value={clonedFrom ? String(clonedFrom.id) : null} searchable clearable placeholder="Pick someone with the same job…" label="Clone access from"
            onchange={(v) => { const u = users.find((x) => String(x.id) === v); if (u) cloneFrom(u); else clearClone(); }} /></div>
        </div>
        {#if clonedFrom}
          <p class="cloned"><Icon name="check" size={13} />Copied {[LEVEL[clonedFrom.role], ...(clonedFrom.extra_roles ?? []).map((x) => LEVEL[x])].join(' + ')}{#if plan.streams.length + plan.crews.length}, {plan.streams.length + plan.crews.length} {plan.streams.length + plan.crews.length === 1 ? 'stream or crew' : 'streams and crews'}{/if}. Their name, email and password are not copied; change anything below.</p>
        {/if}
      </section>
    {/if}

    <section>
      <h4>Who</h4>
      {#if !editId}
        <div class="field">Find in directory
          <div class="mt"><Select options={[]} remoteSearch={searchPeople} clearable placeholder="Search name or login…" onchange={fromDirectory} label="Find in directory" /></div>
        </div>
      {/if}
      <div class="two">
        <label class="field">User ID <span class="req">*</span>
          <input class="mono first" bind:value={f.user_id} disabled={!!editId} placeholder="e.g. j.doe" onblur={fillFromId} class:invalid={!!errs.user_id} />
          {#if errs.user_id}<span class="field-error">{errs.user_id}</span>{/if}</label>
        <label class="field">Name <span class="req">*</span>
          <input class:first={!!editId} bind:value={f.display_name} placeholder="Jane Doe" class:invalid={!!errs.display_name} />
          {#if errs.display_name}<span class="field-error">{errs.display_name}</span>{/if}</label>
      </div>
      <label class="field">Email<input bind:value={f.email} type="email" placeholder="jane.doe@company.com" class:invalid={!!errs.email} />
        {#if errs.email}<span class="field-error">{errs.email}</span>{/if}</label>
    </section>

    <section>
      <h4>Sign-in</h4>
      <div class="two">
        <label class="field">Login name
          <input bind:value={f.login_name} class="mono" placeholder="e.g. jdoe" maxlength="12" autocapitalize="off" spellcheck="false" class:invalid={!!errs.login_name} />
          {#if errs.login_name}<span class="field-error">{errs.login_name}</span>{/if}</label>
        <div class="field">Password
          <div class="pw">
            {#if editing}
              {#if editing.locked}<span class="chip warn">Locked</span>{:else if editing.password_set}<span>Set{editing.password_set_at ? ' ' + ago(editing.password_set_at) : ''}</span>{:else}<span class="muted">At next sign-in</span>{/if}
              {#if editing.password_set || editing.locked}<button type="button" class="btn ghost sm" onclick={() => onresetpassword(editing)}>Reset</button>{/if}
            {:else}<span class="muted">They choose it at first sign-in</span>{/if}
          </div>
        </div>
      </div>
      {#if !editId}<span class="hint">Their short Windows-style name. Left empty, Lego makes one from the user ID.</span>{/if}
    </section>

    <section>
      <h4>Access</h4>
      <div class="levels" role="radiogroup" aria-label="Access level">
        {#each LEVELS.filter((l) => full || l.key !== 'admin') as l (l.key)}
          <button type="button" role="radio" aria-checked={f.role === l.key} class:on={f.role === l.key} onclick={() => (f.role = l.key)}>
            <Icon name={l.icon} size={15} /><b>{l.label}</b><span>{l.hint}</span></button>
        {/each}
      </div>
      {#if errs.role}<span class="field-error">{errs.role}</span>{/if}
      <div class="also">
        <span class="lbl">Also</span>
        {#each EXTRA.filter((x) => x.key !== f.role && (full || x.key !== 'admin')) as x (x.key)}
          <label class="also-row" title={x.hint}><span class="switch"><input type="checkbox" checked={f.extra_roles.includes(x.key)} onchange={() => toggleExtra(x.key)} /><span class="track"></span></span>{x.label}</label>
        {/each}
        <span class="hint">they switch between levels from the top bar</span>
      </div>
      {#if errs.extra_roles}<span class="field-error">{errs.extra_roles}</span>{/if}
    </section>

    {#if showStreams || showCrews}
      <section>
        <h4>Where they work{#if editing}<small>changes apply straight away</small>{/if}</h4>
        {#if showStreams}
          <div class="seats">
            {#each streamsNow as s (s.id)}
              <div class="seat">
                <i style="background:{s.color ?? '#9ca3af'}"></i><span class="nm">{s.name}</span><span class="kind">Stream</span>
                {#if mayEdit(s.id)}
                  <div class="rs"><Select size="sm" value={seatRole(s)} options={leadsOk ? STREAM_ROLE_OPTS : STREAM_ROLE_OPTS.filter((o) => o.value === 'member')} label="Role in {s.name}" onchange={(v) => streamRole(s, v)} /></div>
                  <button class="btn ghost sm danger" onclick={() => dropStream(s)} aria-label="Remove from {s.name}"><Icon name="x" size={13} /></button>
                {:else}<span class="ro" title="Not one of your streams">{ROLE_LABEL[seatRole(s)]}</span>{/if}
              </div>
            {/each}
            {#if f.role !== 'swci_lead' && f.role !== 'crew'}
              <div class="seat add">
                <div class="grow"><Select size="sm" bind:value={newStream} clearable options={streamChoices} placeholder="Add to a stream…" label="Stream" onchange={(v) => { if (v && !leadsOk) addStream(); }} /></div>
                {#if leadsOk}<div class="rs"><Select size="sm" bind:value={newStreamRole} options={STREAM_ROLE_OPTS} label="Role in stream" /></div>
                <button class="btn sm" disabled={!newStream} onclick={addStream}><Icon name="plus" size={13} />Add</button>{/if}
              </div>
            {/if}
          </div>
          {#if errs.streams}<span class="field-error">{errs.streams}</span>{/if}
          {#if !streamsNow.length}<p class="muted small none">{f.role === 'admin' ? 'Admins see every stream anyway; a stream role makes them a lead or approver there.' : extrasNow.includes('risk_member') || f.role === 'risk_member' ? 'Risk team see only the streams they are in.' : 'Not in a stream: they only see risks they are named on.'}</p>{/if}
        {/if}
        {#if showCrews}
          <div class="seats">
            {#each crewsNow as c (c.id)}
              <div class="seat">
                <i style="background:{c.color ?? '#9ca3af'}"></i><span class="nm">{c.name}</span><span class="kind">Crew</span>
                <div class="rs"><Select size="sm" value={c.role} options={CREW_ROLE_OPTS} label="Role in {c.name}" onchange={(v) => crewRole(c, v)} /></div>
                <button class="btn ghost sm danger" onclick={() => dropCrew(c)} aria-label="Remove from {c.name}"><Icon name="x" size={13} /></button>
              </div>
            {/each}
            <div class="seat add">
              <div class="grow"><Select size="sm" bind:value={newCrew} clearable options={crewChoices} label="Crew"
                placeholder={crewList.items.length ? 'Add to a crew…' : 'No crews yet: add them on a stream page'} disabled={!crewList.items.length} /></div>
              <div class="rs"><Select size="sm" bind:value={newCrewRole} options={CREW_ROLE_OPTS} label="Role in crew" /></div>
              <button class="btn sm" disabled={!newCrew} onclick={addCrew}><Icon name="plus" size={13} />Add</button>
            </div>
          </div>
          {#if f.role === 'crew' && !crewsNow.length}<p class="muted small none">In no crew yet: Crew people work in no stream until they are in one.</p>{/if}
        {/if}
      </section>
    {/if}
  </div>

  <footer>
    {#if editId && editing}
      <button class="btn ghost" onclick={() => cloneFrom(editing)} title="A new person with the same access"><Icon name="copy" size={14} />Clone</button>
    {:else if !editId}
      <label class="keep"><input type="checkbox" bind:checked={keepAdding} />Add another</label>
    {/if}
    <span class="spacer"></span>
    <span class="kbd muted small"><kbd>Ctrl</kbd>+<kbd>Enter</kbd></span>
    <button class="btn" onclick={onclose}>Cancel</button>
    <button class="btn primary" disabled={busy} onclick={save}>{busy ? 'Saving…' : editId ? 'Save' : clonedFrom ? 'Add clone' : 'Add person'}</button>
  </footer>
</div>

<style>
  .scrim { position: fixed; inset: 0; z-index: 48; background: var(--overlay); animation: veil .18s ease-out; }
  .panel {
    position: fixed; z-index: 49; top: 10px; right: 10px; bottom: 10px; width: min(560px, calc(100vw - 20px));
    display: flex; flex-direction: column; background: var(--bg-1); border-radius: 14px; outline: none; overflow: hidden;
    box-shadow: 0 0 0 1px var(--glass-line, var(--border-1)), 0 30px 80px -20px rgba(8, 10, 18, .45);
    animation: slide .24s cubic-bezier(.2, .9, .25, 1);
  }
  @keyframes veil { from { opacity: 0; } }
  @keyframes slide { from { transform: translateX(40px); opacity: 0; } }
  header { display: flex; align-items: center; gap: 10px; padding: 12px 16px 10px; border-bottom: 1px solid var(--border-1); }
  .av { width: 32px; height: 32px; flex: none; border-radius: 50%; display: grid; place-items: center; font-size: 13px; font-weight: 700; background: var(--bg-3); color: var(--text-2); }
  .av.adm { background: var(--accent-strong); color: #fff; }
  .ttl { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
  h2 { margin: 0; font-size: 15px; font-weight: 680; letter-spacing: -.02em; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .sub { color: var(--text-3); font-size: var(--text-sm); }
  .cls { flex: none; width: 32px; height: 32px; display: grid; place-items: center; border: 0; border-radius: 50%; background: var(--wash); color: var(--text-3); cursor: pointer; }
  .cls:hover { background: var(--sel); color: var(--sel-fg); }
  .body { flex: 1; overflow: auto; padding: 4px 20px 18px; }
  section { display: flex; flex-direction: column; gap: 8px; padding: 10px 0; border-bottom: 1px solid var(--border-1); }
  section:last-child { border-bottom: 0; }
  h4 { margin: 0; display: flex; align-items: baseline; gap: 8px; font-size: var(--text-xs); font-weight: 700; text-transform: uppercase; letter-spacing: .06em; color: var(--text-3); }
  h4 small { text-transform: none; letter-spacing: 0; font-weight: 400; color: var(--text-4); }
  .two { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
  .mt { margin-top: 4px; }
  .hint { color: var(--text-4); font-weight: 400; font-size: var(--text-sm); }
  .start { gap: 8px; }
  .startrow { display: flex; align-items: center; gap: 10px; }
  .lbl { display: inline-flex; align-items: center; gap: 6px; flex: none; color: var(--text-2); font-size: var(--text-sm); font-weight: 600; }
  .grow { flex: 1; min-width: 0; }
  .cloned { display: flex; align-items: flex-start; gap: 6px; margin: 0; padding: 8px 10px; border-radius: 10px; background: var(--sel); color: var(--sel-fg); font-size: var(--text-sm); line-height: 1.45; }
  .cloned :global(svg) { flex: none; margin-top: 2px; }
  .pw { display: flex; align-items: center; gap: 8px; height: 30px; margin-top: 4px; font-weight: 400; font-size: var(--text-md); }
  .levels { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 6px; }
  .levels button { display: grid; grid-template-columns: auto 1fr; align-items: center; column-gap: 7px; row-gap: 1px; padding: 8px 10px; border: 1px solid var(--border-1); border-radius: 10px; background: var(--bg-1); color: var(--text-2); font: inherit; text-align: left; cursor: pointer; }
  .levels button b { color: var(--text-1); font-size: var(--text-md); font-weight: 600; }
  .levels button span { grid-column: 1 / -1; color: var(--text-3); font-size: var(--text-xs); line-height: 1.35; }
  .levels button:hover { border-color: var(--border-3); }
  .levels button.on { border-color: var(--sel-fg); background: var(--sel); color: var(--sel-fg); }
  .levels button.on b { color: var(--sel-fg); }
  .also { display: flex; align-items: center; flex-wrap: wrap; gap: 6px 14px; }
  .also-row { display: inline-flex; align-items: center; gap: 7px; font-weight: 500; font-size: var(--text-md); cursor: pointer; }
  .seats { display: flex; flex-direction: column; gap: 6px; }
  .seat { display: flex; align-items: center; gap: 8px; min-height: 36px; padding: 3px 4px 3px 10px; border: 1px solid var(--border-1); border-radius: 10px; }
  .seat.add { border-style: dashed; padding-left: 4px; }
  .seat i { width: 9px; height: 9px; border-radius: 50%; flex: none; }
  .seat .nm { flex: 1; min-width: 0; font-weight: 600; font-size: var(--text-md); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .seat .kind { color: var(--text-4); font-size: var(--text-xs); text-transform: uppercase; letter-spacing: .05em; }
  .seat .rs { width: 130px; flex: none; }
  .none { margin: 0; }
  .ro { padding: 0 8px; color: var(--text-3); font-size: var(--text-sm); }
  footer { display: flex; align-items: center; gap: 8px; padding: 12px 20px; border-top: 1px solid var(--border-1); }
  .spacer { flex: 1; }
  .keep { display: inline-flex; align-items: center; gap: 6px; font-size: var(--text-sm); color: var(--text-2); cursor: pointer; }
  kbd { font-family: var(--font-mono); font-size: var(--text-xs); border: 1px solid var(--border-2); border-radius: 3px; padding: 0 4px; }
  .switch { position: relative; display: inline-flex; cursor: pointer; }
  .switch input { position: absolute; opacity: 0; width: 0; height: 0; }
  .track { width: 34px; height: 19px; border-radius: 999px; background: var(--border-3); position: relative; transition: background .15s; }
  .track::after { content: ''; position: absolute; left: 2px; top: 2px; width: 15px; height: 15px; border-radius: 50%; background: #fff; transition: transform .15s; box-shadow: var(--shadow-sm); }
  .switch input:checked + .track { background: #1f9d6b; }
  .switch input:checked + .track::after { transform: translateX(15px); }
  .switch input:focus-visible + .track { box-shadow: 0 0 0 3px var(--accent-glow); }
  @media (max-width: 640px) {
    .panel { top: auto; left: 0; right: 0; bottom: 0; width: 100%; max-height: 94vh; border-radius: 20px 20px 0 0; }
    .two { grid-template-columns: 1fr; }
    .kbd { display: none; }
  }
</style>

<script lang="ts">
  // Streams (e.g. Agency Trading): own their applications and risks. People in a
  // stream see its risks; admins create streams and appoint stream leads.
  import { api, ApiError } from '$lib/api';
  import Icon from './Icon.svelte';
  import Modal from './Modal.svelte';
  import SearchBox from './SearchBox.svelte';
  import Select from './Select.svelte';
  import { askConfirm } from '$lib/confirm.svelte';
  import { loadMyTeams, personName, reloadMeta, risksOn, searchPeople, session, userOptions } from '$lib/session.svelte';
  import { toast } from '$lib/toast.svelte';
  import type { Team } from '$lib/types';
  import { giveAccess } from '$lib/access.svelte';
  import { pushEscape } from '$lib/escape';
  import { portal } from '$lib/portal';
  import StreamMembers from './StreamMembers.svelte';
  import StreamCrews from './StreamCrews.svelte';
  import { names, withRole } from '$lib/streams';
  import { setStream } from '$lib/viewas';

  let teams = $state<Team[] | null>(null);
  let error = $state<string | null>(null);
  let selectedId = $state<number | null>(null);
  const sel = $derived(teams?.find((t) => t.id === selectedId) ?? null);
  // SWCIs of the open stream, so its crews (and their leads) can be managed here, not only on the stream page.
  type Swci = { id: number; swci: string; name: string; crew_id?: number | null };
  let swcis = $state<Swci[]>([]);
  async function loadSwcis(id: number) {
    try {
      const w = await api.get<{ applications: Swci[] }>(`/api/v1/teams/${id}/workload`);
      if (selectedId === id) swcis = w.applications ?? [];
    } catch { if (selectedId === id) swcis = []; }
  }

  async function load() {
    try {
      teams = (await api.get<{ items: Team[] }>('/api/v1/admin/teams')).items;
      if (selectedId === null && teams.length) selectedId = teams[0].id;
      error = null;
    } catch (e) { error = e instanceof ApiError ? e.message : String(e); }
  }
  $effect(() => { load(); });
  $effect(() => { const id = selectedId; if (id) loadSwcis(id); else swcis = []; });
  async function after(msg: string) { toast(msg, 'ok', 2200); await Promise.all([load(), reloadMeta(), loadMyTeams()]); }

  let q = $state('');
  const give = (x: Team) => giveAccess({ kind: 'stream', places: [{ id: x.id, name: x.name, color: x.color }], ondone: load });
  let menu = $state<null | { x: number; y: number; t: Team }>(null);
  $effect(() => { if (menu) return pushEscape(() => (menu = null)); });
  function rightClick(e: MouseEvent, t: Team) { e.preventDefault(); selectedId = t.id; menu = { x: Math.min(e.clientX, innerWidth - 230), y: Math.min(e.clientY, innerHeight - 190), t }; }
  const items = (t: Team): [string, string, () => void][] => [...(t.active ? [['user', 'Give access…', () => give(t)], ...(session.me?.stream !== t.id ? [['eye', 'View this stream', () => setStream(String(t.id), '/')]] : [])] as [string, string, () => void][] : []),
    ['edit', 'Edit', () => startEdit(t)], t.active ? ['x', 'Deactivate', () => setActive(t, false)] : ['refresh', 'Reactivate', () => setActive(t, true)]];
  const hits = $derived.by(() => { const w = q.trim().toLowerCase(); return (teams ?? []).filter((x) => !w || `${x.name} ${x.description ?? ''} ${names(x.members)}`.toLowerCase().includes(w)); });
  const tiles = $derived(teams ? ([['team', 'Streams', teams.filter((x) => x.active).length], ['user', 'People', new Set(teams.flatMap((x) => x.members.map((m) => m.user_id.toLowerCase()))).size],
    ['grid', 'SWCIs', teams.reduce((n, x) => n + (x.swci_count ?? 0), 0)], ['flag', 'Initiatives', teams.reduce((n, x) => n + (x.initiative_count ?? 0), 0)]] as const) : []);
  const runs = (x: Team) => names([...withRole(x.members, 'stream_lead'), ...withRole(x.members, 'risk_lead')]);
  const plural = (n: number, w: string) => `${n} ${w}${n === 1 ? '' : 's'}`;
  const SWATCH = ['#0f766e', '#2563eb', '#e60000', '#c4501c', '#a86b00', '#1f8a5b', '#17739f', '#4f46e5', '#c2366b', '#64748b'];

  // ── create / edit ────────────────────────────────────────────────────
  let form = $state<null | { id?: number; name: string; description: string; email: string; color: string; members: string[] }>(null);
  let errs = $state<Record<string, string>>({});
  let busy = $state(false);
  function startNew() { errs = {}; form = { name: '', description: '', email: '', color: SWATCH.find((c) => !teams?.some((x) => x.color === c)) ?? '#2563eb', members: [] }; }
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
    if (!active && !await askConfirm({ title: `Deactivate ${t.name}`, message: 'Close this stream?', detail: 'It can no longer be chosen anywhere. Its SWCIs, initiatives and history stay, and you can reactivate it.', tone: 'warn', confirmLabel: 'Deactivate' })) return;
    try { await api.patch(`/api/v1/admin/teams/${t.id}`, { active }); await after(active ? 'Stream reactivated' : 'Stream deactivated'); }
    catch (e) { toast((e as Error).message, 'error'); }
  }
  async function remove(t: Team) {
    if (!await askConfirm({
      title: `Delete stream “${t.name}”`,
      message: 'Permanently delete this stream?',
      detail: 'This cannot be undone. Only possible once no SWCIs, initiatives or risks are in it.',
      tone: 'danger',
      confirmLabel: 'Delete stream',
      requireText: t.name,
    })) return;
    try { await api.del(`/api/v1/admin/teams/${t.id}`); selectedId = null; await after('Stream deleted'); }
    catch (e) { toast((e as Error).message, 'error', 6000); }
  }
</script>

{#if error}
  <div class="card empty"><strong>Couldn't load streams</strong>{error}<br /><br /><button class="btn" onclick={load}><Icon name="refresh" size={14} />Retry</button></div>
{:else if !teams}
  <div class="tl"><div class="skeleton" style="height:320px;border-radius:20px"></div><div class="skeleton" style="height:420px;border-radius:20px"></div></div>
{:else}
  <div class="tiles">{#each tiles as [icon, label, n]}<div class="tile"><span class="ic"><Icon name={icon} size={17} /></span><b>{n}</b><small>{label}</small></div>{/each}</div>
  <div class="tl">
    <div class="card list">
      <div class="lh">{#if teams.length > 6}<SearchBox size="sm" bind:value={q} placeholder="Find a stream…" ariaLabel="Find a stream" />{:else}<h3>Streams</h3>{/if}<span class="spacer"></span>
        <button class="btn primary sm" onclick={startNew}><Icon name="plus" size={13} />New stream</button></div>
      <div class="rows">
        {#each hits as x (x.id)}
          <button class="st" style="--c:{x.color ?? '#9ca3af'}" class:on={x.id === selectedId} class:off={!x.active} aria-pressed={x.id === selectedId} oncontextmenu={(e) => rightClick(e, x)} onclick={() => (selectedId = x.id)}>
            <span class="mk" style="--c:{x.color ?? '#9ca3af'}"><Icon name="team" size={16} /></span>
            <span class="tx"><b>{x.name}</b><small>{runs(x) || 'Nobody leads it yet'}</small></span>
            {#if !x.active}<span class="pill">Inactive</span>{:else}<span class="nn"><b>{x.members.length}</b> {x.members.length === 1 ? 'person' : 'people'}</span>{/if}
            <Icon name="chevronRight" size={15} />
          </button>
        {:else}<div class="nil">{teams.length ? 'No stream matches' : 'No streams yet. Create one, then add its people and SWCIs.'}</div>{/each}
      </div>
    </div>

    <div class="card side">
      {#if sel}
        <div class="sh"><span class="mk big" style="--c:{sel.color ?? '#9ca3af'}"><Icon name="team" size={19} /></span>
          <div class="hd"><h2>{sel.name}{#if !sel.active}<span class="pill">Inactive</span>{/if}</h2><p>{sel.description || 'No description yet'}</p>{#if sel.email}<p><a href="mailto:{sel.email}">{sel.email}</a></p>{/if}</div></div>
        <div class="stats">
          <a href="/admin?tab=swcis"><Icon name="apps" size={13} /><b>{sel.swci_count ?? 0}</b>{(sel.swci_count ?? 0) === 1 ? 'SWCI' : 'SWCIs'}</a>
          <a href="/initiatives"><Icon name="flag" size={13} /><b>{sel.initiative_count ?? 0}</b>{(sel.initiative_count ?? 0) === 1 ? 'initiative' : 'initiatives'}</a>
          <span><Icon name="user" size={13} /><b>{sel.members.length}</b>{sel.members.length === 1 ? 'person' : 'people'}</span>
          {#if risksOn()}<span><Icon name="shield" size={13} /><b>{sel.risk_count}</b>risks</span>{/if}</div>
        <div class="do">
          {#if sel.active}<button class="btn sm primary" onclick={() => give(sel)}><Icon name="user" size={13} />Give access</button>{/if}
          {#if sel.active && session.me?.stream !== sel.id}<button class="btn sm dark" onclick={() => setStream(String(sel.id), '/')} title="Show only this stream's data, everywhere"><Icon name="eye" size={13} />View this stream</button>{/if}
          <span class="spacer"></span>
          <button class="btn sm ghost" onclick={() => startEdit(sel)}><Icon name="edit" size={13} />Edit</button>
          {#if sel.active}<button class="btn sm ghost" onclick={() => setActive(sel, false)}>Deactivate</button>
          {:else}<button class="btn sm ghost" onclick={() => setActive(sel, true)}><Icon name="refresh" size={13} />Reactivate</button>
            <button class="btn sm danger" onclick={() => remove(sel)}><Icon name="trash" size={13} />Delete</button>{/if}
        </div>
        {#key sel.id}<div class="blk"><div class="bh"><Icon name="team" size={14} /><b>People</b></div>
          <StreamMembers streamId={sel.id} streamName={sel.name} members={sel.members} canManage canSetRiskLead canSetStreamLead canSetStreamAdmin onchange={load} /></div>
          {#if sel.active}<div class="crews"><StreamCrews streamId={sel.id} streamName={sel.name} apps={swcis} canManage onchange={() => { load(); loadSwcis(sel.id); }} /></div>{/if}{/key}
      {:else}<div class="nil">Choose a stream to see its people.</div>{/if}
    </div>
  </div>
{/if}

<svelte:window onmousedown={(e) => { if (menu && !(e.target as HTMLElement).closest?.('.cmenu')) menu = null; }} onscroll={() => (menu = null)} />
{#if menu}{@const m = menu}<div class="cmenu" role="menu" use:portal style="left:{m.x}px;top:{m.y}px">{#each items(m.t) as [icon, label, act]}<button role="menuitem" onclick={() => { menu = null; act(); }}><Icon name={icon} size={15} />{label}</button>{/each}</div>{/if}

{#if form}
  <Modal title={form.id ? 'Edit stream' : 'New stream'} onclose={() => (form = null)} width={520}>
    <div class="form">
      <div class="pv"><span class="mk big" style="--c:{form.color}"><Icon name="team" size={19} /></span><div><b>{form.name.trim() || 'New stream'}</b><small>{form.description.trim() || 'Its people see only its own SWCIs and initiatives'}</small></div></div>
      <label class="field">Name <span class="req">*</span><input class="nm" bind:value={form.name} placeholder="e.g. Agency Trading" class:invalid={!!errs.name} />
        {#if errs.name}<span class="field-error">{errs.name}</span>{/if}{#if errs.code}<span class="field-error">{errs.code}</span>{/if}</label>
      <label class="field">What it covers<input bind:value={form.description} placeholder="Business area this stream covers" /></label>
      <label class="field">Shared mailbox<input bind:value={form.email} type="email" placeholder="stream@company.com" class:invalid={!!errs.email} />
        {#if errs.email}<span class="field-error">{errs.email}</span>{/if}</label>
      <div class="field">Colour<div class="sw">{#each SWATCH as c}<button type="button" style="--c:{c}" class:on={form.color === c} aria-label="Colour {c}" aria-pressed={form.color === c} onclick={() => (form!.color = c)}>{#if form.color === c}<Icon name="check" size={14} />{/if}</button>{/each}</div>
        {#if errs.color}<span class="field-error">{errs.color}</span>{/if}</div>
      {#if !form.id}
        <div class="field">People <small class="opt">optional, you can add them later too</small>
          <div class="mt"><Select bind:value={addPick} options={userOptions().filter((o) => !form!.members.includes(o.value))}
            remoteSearch={searchPeople} placeholder="Add a person…" label="Add a person"
            onchange={(v) => { if (v) { form!.members = [...form!.members, v]; addPick = null; } }} /></div>
          {#if form.members.length}<div class="chips">{#each form.members as m}<span class="pchip">{personName(m)}<button type="button" onclick={() => (form!.members = form!.members.filter((x) => x !== m))} aria-label="Remove {personName(m)}"><Icon name="x" size={12} /></button></span>{/each}</div>{/if}
        </div>
      {/if}
    </div>
    {#snippet footer()}
      <button class="btn" onclick={() => (form = null)}>Cancel</button>
      <button class="btn primary" disabled={busy || !form!.name.trim()} onclick={save}>{busy ? 'Saving…' : form!.id ? 'Save' : 'Create stream'}</button>
    {/snippet}
  </Modal>
{/if}

<style>
  .cmenu { position: fixed; z-index: 90; width: 214px; padding: 6px; border-radius: 16px; background: var(--bg-elev); box-shadow: var(--shadow-lg); } .cmenu button { display: flex; align-items: center; gap: 11px; width: 100%; padding: 9px 11px; border: 0; border-radius: 11px; background: none; color: var(--text-1); font: inherit; text-align: left; cursor: pointer; } .cmenu button:hover, .cmenu button:focus-visible { background: var(--wash); }
  .tiles { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 10px; }
  .tile { display: inline-flex; align-items: center; gap: 8px; height: 34px; padding: 0 12px 0 6px; border-radius: 10px; background: var(--bg-elev); box-shadow: inset 0 0 0 1px var(--border-1); }
  .tile .ic { display: grid; place-items: center; width: 24px; height: 24px; border-radius: 7px; background: var(--wash); color: var(--text-3); }
  .tile .ic :global(svg) { width: 13px; height: 13px; }
  .tile b { font-size: var(--text-md); font-weight: 700; font-variant-numeric: tabular-nums; } .tile small { color: var(--text-3); font-size: var(--text-sm); }
  .tl { display: grid; grid-template-columns: minmax(240px, .8fr) minmax(0, 1.5fr); gap: 10px; align-items: start; }
  .list, .side { border-radius: 14px; overflow: hidden; }
  .lh { display: flex; align-items: center; gap: 8px; height: 44px; padding: 0 10px 0 14px; } .lh h3 { margin: 0; font-size: var(--text-md); }
  .rows { display: flex; flex-direction: column; gap: 2px; max-height: 640px; overflow: auto; padding: 0 6px 8px; }
  .st { position: relative; display: flex; align-items: center; gap: 10px; width: 100%; height: 44px; padding: 0 8px; border: 0; border-radius: 10px; background: none; color: var(--text-4); font: inherit; text-align: left; cursor: pointer; transition: background .12s; }
  .st:hover { background: var(--wash-2); } .st.on { background: var(--sel-row); } .st.on::before { content: ''; position: absolute; left: 0; top: 10px; bottom: 10px; width: 3px; border-radius: 3px; background: var(--c, var(--accent)); } .st.off { opacity: .6; }
  .tx { flex: 1; min-width: 0; display: flex; flex-direction: column; line-height: 1.25; } .tx b { color: var(--text-1); font-weight: 620; font-size: var(--text-md); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } .tx small { color: var(--text-4); font-size: var(--text-sm); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .nn { flex: none; color: var(--text-4); font-size: var(--text-sm); } .nn b { color: var(--text-2); font-variant-numeric: tabular-nums; }
  .mk { flex: none; display: grid; place-items: center; width: 28px; height: 28px; border-radius: 8px; color: color-mix(in srgb, var(--c) 82%, var(--text-1)); background: color-mix(in srgb, var(--c) 14%, transparent); } .mk :global(svg) { width: 14px; height: 14px; }
  .mk.big { width: 36px; height: 36px; border-radius: 10px; } .mk.big :global(svg) { width: 17px; height: 17px; }
  .pill { flex: none; padding: 0 7px; border-radius: 6px; background: var(--wash); color: var(--text-3); font-family: var(--font-sans, inherit); font-size: 10.5px; font-weight: 650; letter-spacing: .03em; text-transform: uppercase; line-height: 18px; } .nil { padding: 32px 16px; text-align: center; color: var(--text-4); }
  .side { padding: 16px; display: flex; flex-direction: column; gap: 12px; overflow: visible; }
  .sh { display: flex; align-items: center; gap: 12px; } .hd { min-width: 0; } .hd h2 { display: flex; align-items: center; gap: 8px; margin: 0; font-size: 17px; font-weight: 680; letter-spacing: -.01em; } .hd p { margin: 1px 0 0; color: var(--text-3); font-size: var(--text-sm); }
  .side .stats { display: flex; flex-wrap: wrap; gap: 6px; }
  .side .stats > * { display: inline-flex; align-items: center; gap: 5px; height: 26px; padding: 0 10px; border-radius: 999px; background: var(--wash-2); color: var(--text-3); font-size: var(--text-sm); text-decoration: none; transition: background .12s; }
  .stats a:hover { background: var(--wash); text-decoration: none; } .stats b { color: var(--text-1); font-weight: 680; font-variant-numeric: tabular-nums; } .stats :global(svg) { color: var(--text-4); }
  .do { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; padding-bottom: 12px; border-bottom: 1px solid var(--border-1); } .spacer { flex: 1; }
  .blk { display: flex; flex-direction: column; gap: 8px; }
  .bh { display: flex; align-items: center; gap: 6px; color: var(--text-2); font-size: var(--text-md); } .bh b { font-weight: 650; } .bh :global(svg) { color: var(--text-4); }
  .crews { margin: 2px -6px 0; }
  .crews :global(section.card) { box-shadow: none; background: none; border: 0; border-radius: 0; }
  .crews :global(section.card > .card-head) { padding: 4px 6px 6px; border: 0; min-height: 0; }
  .crews :global(section.card > .card-head h3) { font-size: var(--text-md); }
  .crews :global(.clist) { padding: 0; } .crews :global(.loose) { margin: 6px 0 0; } .crews :global(section.card > .add) { padding: 6px; border: 0; }
  :global(:root body) .btn.dark { background: var(--sel); border-color: transparent; color: var(--sel-fg); box-shadow: none; } :global(:root body) .btn.dark:hover { background: var(--sel-2); }
  .form { display: flex; flex-direction: column; gap: 16px; } .pv { display: flex; align-items: center; gap: 14px; padding: 14px; border-radius: 20px; background: var(--wash-2); } .pv div { min-width: 0; display: flex; flex-direction: column; } .pv b { font-size: 16px; overflow: hidden; text-overflow: ellipsis; } .pv small { color: var(--text-3); } .nm { font-size: 16px !important; font-weight: 600; } .mt { margin-top: 6px; } .opt { color: var(--text-4); font-weight: 400; }
  .sw { display: flex; flex-wrap: wrap; gap: 9px; margin-top: 8px; } .sw button { display: grid; place-items: center; width: 30px; height: 30px; padding: 0; border: 0; border-radius: 50%; background: var(--c); color: #fff; cursor: pointer; transition: transform .14s; } .sw button:hover { transform: scale(1.1); }
  .chips { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; } .pchip { display: inline-flex; align-items: center; gap: 6px; padding: 5px 6px 5px 12px; border-radius: 999px; background: var(--wash); font-weight: 550; } .pchip button { display: grid; place-items: center; width: 20px; height: 20px; padding: 0; border: 0; border-radius: 50%; background: none; color: var(--text-3); cursor: pointer; } .pchip button:hover { background: var(--error-soft); color: var(--error); }
  @media (max-width: 1000px) { .tl { grid-template-columns: minmax(0, 1fr); } .rows { max-height: 300px; } }
  @media (max-width: 560px) { .side { padding: 12px; } .nn { display: none; } }
</style>

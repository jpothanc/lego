<script lang="ts">
  import { onLive } from '$lib/live.svelte';
  import { crewFilterOptions, crewFits } from '$lib/crews.svelte';
  import { glide } from '$lib/glide';
  // Priorities: applications (risk leads prioritise), prioritised (a compact list to check
  // what was given to whom), progress (the same as a table), and central SWCI contacts.
  import { untrack } from 'svelte';
  import { goto } from '$app/navigation';
  import { page } from '$app/state';
  import { api } from '$lib/api';
  import DataGrid from '$lib/components/DataGrid.svelte';
  import FilterMenu from '$lib/components/FilterMenu.svelte';
  import PrioritiseAll from '$lib/components/PrioritiseAll.svelte';
  import MyInitiatives from '$lib/components/MyInitiatives.svelte';
  import Icon from '$lib/components/Icon.svelte';
  import AlertDialog from '$lib/components/AlertDialog.svelte';
  import ChaseDialog from '$lib/components/ChaseDialog.svelte';
  import Modal from '$lib/components/Modal.svelte';
  import { toast } from '$lib/toast.svelte';
  import { giveAccess, picked } from '$lib/access.svelte';
  import SwciContacts from '$lib/components/SwciContacts.svelte';
  import WorkList from '$lib/components/WorkList.svelte';
  import WorkItemDialog from '$lib/components/WorkItemDialog.svelte';
  import VerifyQueue from '$lib/components/VerifyQueue.svelte';
  import WorkFilters from '$lib/components/WorkFilters.svelte';
  import SignOffDialog from '$lib/components/SignOffDialog.svelte';
  import NotifyDialog from '$lib/components/NotifyDialog.svelte';
  import { refreshInbox } from '$lib/inbox.svelte';
  import type { MenuItem } from '$lib/menu.svelte';
  import { ago, fmtDate } from '$lib/format';
  import type { GridColumn } from '$lib/grid';
  import { can, personName, risksOn, session, teamOf } from '$lib/session.svelte';
  import { REPORTED, stage, WORK, workFits, type AppRow, type IniRow, type WorkItem } from '$lib/work';

  type O = { items: AppRow[]; can_manage_any: boolean; leads_any: boolean; initiatives?: IniRow[] };
  const OV = '/api/v1/work/overview', OPEN = '/api/v1/work/items?done=false', ALL = '/api/v1/work/items';
  let o = $state.raw<O | null>(api.last<O>(OV));
  let all = $state.raw<WorkItem[] | null>(null);
  let error = $state('');
  // The items are only fetched on the tabs that show them: the open ones first, then with those that are done.
  let seq = 0;
  async function loadItems() {
    const n = ++seq;
    const kept = api.last<{ items: WorkItem[] }>(ALL) ?? api.last<{ items: WorkItem[] }>(OPEN);
    if (kept && !all) all = kept.items;
    try {
      if (!all) { const r = await api.get<{ items: WorkItem[] }>(OPEN); if (n !== seq) return; all = r.items; }
      const r = await api.get<{ items: WorkItem[] }>(ALL); if (n === seq) all = r.items;
    } catch (e) { if (n === seq) error = (e as Error).message; }
  }
  async function load() {
    try { o = await api.get<O>(OV); error = ''; } catch (e) { error = (e as Error).message; }
    if (needItems) loadItems();
  }
  $effect(() => { if (session.me) load(); });
  // Something new arrived (live updates): reload at once.
  $effect(() => onLive(() => { load(); loadUnsent(); }));
  // Emails wait for "Notify SWCI leads": how many changes the SWCI leads haven't been emailed yet.
  let unsent = $state(0);
  let notifying = $state(false);
  async function loadUnsent() { try { unsent = (await api.get<{ total: number }>('/api/v1/work/notices')).total; } catch { unsent = 0; } }
  $effect(() => { if (session.me) loadUnsent(); });

  // Mine: the initiatives a risk lead assigned to the caller. All: everything of their streams (theirs first and marked), to help out or stand in.
  const SCOPE = 'lego.work.scope';
  const hasMine = $derived(!!o?.initiatives?.some((i) => i.mine));
  let scopePick = $state<string | null>((() => { try { return localStorage.getItem(SCOPE); } catch { return null; } })());
  const mineOnly = $derived(hasMine && scopePick !== 'team');
  function setScope(s: 'mine' | 'team') { scopePick = s; try { localStorage.setItem(SCOPE, s); } catch { /* storage blocked */ } }
  const inis = $derived((o?.initiatives ?? []).filter((i) => (mineOnly ? i.mine : true) && (!streams.length || i.stream_id === null || streams.includes(String(i.stream_id))))
    .toSorted((a, b) => Number(b.mine) - Number(a.mine)));          // yours first
  const owners = $derived(Object.fromEntries((o?.initiatives ?? []).map((i) => [i.id, i.owners])));
  const showInis = $derived(!!o && (hasMine || o.can_manage_any));

  const tabs = $derived(!o ? [] : [
    ...(showInis ? [['inis', mineOnly ? 'My initiatives' : 'Initiatives', 'target']] : []),
    ['apps', 'Applications', 'apps'], ...(o.can_manage_any ? [['todo', 'To prioritise', 'flag']] : []), ['list', 'Prioritised', 'list'], ['progress', 'Progress', 'columns'],
    ['verify', 'Verify', 'shield'],
    // SWCI contacts live under Administration when the risk register is off.
    ...(risksOn() ? [['contacts', 'SWCIs', 'team']] : []),
  ] as string[][]);
  // 'mine' was a tab of its own; old links still work.
  const asked = $derived(page.url.searchParams.get('tab') ?? '');
  const tab = $derived((['progress', 'apps', 'contacts', 'list', 'todo', 'verify'].includes(asked) || (asked === 'inis' && showInis) ? asked
    : hasMine ? 'inis' : asked === 'mine' || (o && !o.can_manage_any) ? 'list' : 'apps'));
  // From an initiative: prioritise it, or see its items on one status.
  const iniAsked = $derived(Number(page.url.searchParams.get('ini')) || null);
  const kindAsked = $derived(page.url.searchParams.get('show') ?? 'open');
  const iniName = $derived((o?.initiatives ?? []).find((i) => i.id === iniAsked)?.name);
  const needItems = $derived(!!o && (tab === 'list' || tab === 'progress'));
  $effect(() => { if (needItems && !untrack(() => all)) loadItems(); });
  const setTab = (t: string, more = '') => goto('/work?tab=' + t + more, { replaceState: !more, noScroll: true, keepFocus: true });

  // Ownership filters shared by Applications and Progress.
  let crews = $state<string[]>([]);
  let streams = $state<string[]>([]);
  const crewOpts = $derived(crewFilterOptions((o?.items ?? []).map((a) => a.crew)));
  const streamOpts = $derived([...new Set((o?.items ?? []).map((a) => a.stream_id).filter((x) => x !== null))].map((x) => ({ value: String(x), label: teamOf(x)?.name ?? '?' })));
  const fits = (crew: string | null, stream: number | null) => crewFits(crews, crew) && (!streams.length || streams.includes(String(stream)));
  const apps = $derived((o?.items ?? []).filter((a) => fits(a.crew, a.stream_id)));
  const items = $derived((all ?? []).filter((w) => fits(w.application.crew, w.stream_id) && (!mineOnly || w.mine)));
  // Progress: SWCI and initiative, in the table's toolbar. The status chips count what they leave.
  let swciSel = $state<string[]>([]);
  let iniSel = $state<string[]>([]);
  const pItems = $derived(items.filter((w) => workFits(w, swciSel, iniSel)));

  // Progress: one click narrows the list to a status (kept in the link: ?tab=progress&show=sign).
  const SHOW = [{ value: 'open', label: 'Not finished', c: '#4f6bed' }, { value: 'recent', label: 'Prioritised · 7 days', c: '#2c6bd6' }, { value: 'sign', label: 'Awaiting sign-off', c: '#a87400' }, { value: 'verify', label: 'Verify externally', c: '#0d9488' },
    { value: 'blocked', label: 'Blocked', c: '#f0653e' }, { value: 'late', label: 'Overdue', c: '#d92d3a' }, { value: 'done', label: 'Done · 90 days', c: '#1f8a5b' }];
  const show = $derived.by(() => { const v = page.url.searchParams.get('show'); return tab === 'progress' && v && SHOW.some((x) => x.value === v) ? v : null; });
  const setShow = (v: string | null) => goto('/work?tab=progress' + (v ? '&show=' + v : ''), { replaceState: true, noScroll: true, keepFocus: true });
  const test: Record<string, (w: WorkItem) => boolean> = {
    every: (w) => w.state === 'open', open: (w) => w.state === 'open' && !REPORTED.includes(w.status) && w.status !== 'verify', sign: (w) => w.state === 'open' && REPORTED.includes(w.status),
    verify: (w) => w.state === 'open' && w.status === 'verify',
    recent: (w) => w.state === 'open' && Date.now() - Date.parse(w.assigned_at) < 7 * 864e5,
    blocked: (w) => w.state === 'open' && w.status === 'blocked', late: (w) => w.overdue, done: (w) => w.state === 'done',
  };
  // "By me": only what I prioritised myself (to find, and pull back, what I just gave out).
  let byMe = $state(false);
  const meId = $derived(session.me?.user_id.toLowerCase() ?? '');
  const bItems = $derived(byMe ? pItems.filter((w) => w.assigned_by.toLowerCase() === meId) : pItems);
  const n = (k: string) => bItems.filter(test[k]).length;
  // From the overview, so the tabs don't need the items.
  const prioritised = $derived(mineOnly ? inis.reduce((x, i) => x + i.to_accept + i.in_progress + i.blocked + i.to_sign, 0) : apps.reduce((x, a) => x + a.open, 0));
  const toSign = $derived(mineOnly ? inis.reduce((x, i) => x + i.to_sign, 0) : apps.reduce((x, a) => x + a.signoff, 0));
  const todo = $derived(mineOnly ? inis.reduce((x, i) => x + i.todo, 0) : apps.reduce((x, a) => x + (a.can_manage ? a.todo : 0), 0));
  // Signed off, waiting for the Risk team's external check (the Verify tab).
  const toVerify = $derived(apps.reduce((x, a) => x + (a.verify ?? 0), 0));
  const iLead = $derived(new Set((o?.items ?? []).filter((a) => a.i_lead).map((a) => a.id)));
  const progress = $derived.by(() => {
    const xs = bItems.filter((w) => !show || test[show](w));
    return show === 'recent' ? xs.toSorted((a, b) => b.assigned_at.localeCompare(a.assigned_at)) : xs;      // newest first
  });

  // Sign off many at once: tick the reported items, then Sign off or Send back (one reason for all).
  let picks = $state<(string | number)[]>([]);
  const signable = $derived(progress.filter((w) => picks.includes(w.id) && w.can_sign));
  const anySignable = $derived(progress.some((w) => w.can_sign));
  // Chase: the SWCI leads of ticked work not reported yet get an in-app notice and an email; kept in history and on the scorecard.
  const chaseable = $derived(progress.filter((w) => picks.includes(w.id) && w.can_chase));
  const anyChaseable = $derived(progress.some((w) => w.can_chase));
  // Pull back: prioritised by mistake, so back to To prioritise (to prioritise again, rightly). One reason for all.
  const pullable = $derived(progress.filter((w) => picks.includes(w.id) && w.state === 'open' && w.can_manage));
  const anyPullable = $derived(progress.some((w) => w.state === 'open' && w.can_manage));
  let pulling = $state<null | { why: string; busy: boolean; rows: WorkItem[] }>(null);
  async function pullBack() {
    if (!pulling) return;
    pulling.busy = true;
    try {
      const r = await api.post<{ done: number[]; failed: { id: number; error: string }[] }>('/api/v1/work/withdraw',
        { items: pulling.rows.map((w) => ({ id: w.id, version: w.version })), comment: pulling.why.trim() || undefined });
      if (r.done.length) toast(`${r.done.length} pulled back to To prioritise`, 'ok', 4500, { href: '/work?tab=todo', text: 'Prioritise again' });
      if (r.failed.length) toast(`${r.failed.length} not pulled back: ${r.failed.slice(0, 3).map((f) => f.error).join('; ')}`, 'error', 9000);
      pulling = null; picks = [];
      await load(); loadUnsent();
    } catch (e) { toast((e as Error).message, 'error', 6000); if (pulling) pulling.busy = false; }
  }
  let chasing = $state(false);
  // Right-click on Progress: the row, or every ticked row when it is one of them.
  function progressMenu(w: WorkItem): MenuItem[] {
    const many = picks.includes(w.id) && picks.length > 1;
    const rows = many ? progress.filter((x) => picks.includes(x.id)) : [w];
    const chase = rows.filter((x) => x.can_chase), sign = rows.filter((x) => x.can_sign);
    const only = (xs: WorkItem[]) => { picks = xs.map((x) => x.id); };
    const pickable = progress.filter((x) => x.can_chase || x.can_sign);
    return [
      { head: true, label: many ? `${rows.length} selected` : `${w.application.swci} · ${w.label}` },
      ...(!many ? [{ label: 'Open', icon: 'external', hint: 'Enter', act: () => (openId = w.id) }] : []),
      ...(rows.some((x) => x.state === 'open' && x.can_manage) ? [{ label: rows.length > 1 ? `Pull back ${rows.filter((x) => x.state === 'open' && x.can_manage).length}…` : 'Pull back…', icon: 'arrowLeft', danger: true,
        act: () => { const xs = rows.filter((x) => x.state === 'open' && x.can_manage); picks = xs.map((x) => x.id); pulling = { why: '', busy: false, rows: xs }; } }] : []),
      ...(!many && w.state === 'open' && w.can_manage ? [{ label: 'Change lead or date…', icon: 'edit', act: () => (openId = w.id) }] : []),
      { label: chase.length > 1 ? `Chase ${chase.length}…` : 'Chase the SWCI lead…', icon: 'bell', disabled: !chase.length, act: () => { only(chase); chasing = true; } },
      ...(sign.length ? [{ label: sign.length > 1 ? `Sign off ${sign.length}…` : 'Sign off…', icon: 'check', act: () => { only(sign); signAsk = true; } },
        { label: 'Send back…', icon: 'arrowLeft', danger: true, act: () => { only(sign); signAsk = false; } }] : []),
      { label: picks.includes(w.id) ? 'Unselect' : 'Select', icon: picks.includes(w.id) ? 'x' : 'check', sep: true, disabled: !(w.can_chase || w.can_sign),
        act: () => (picks = picks.includes(w.id) ? picks.filter((x) => x !== w.id) : [...picks, w.id]) },
      ...(pickable.length > 1 ? [{ label: `Select all ${pickable.length} I can act on`, icon: 'list', act: () => (picks = pickable.map((x) => x.id)) }] : []),
      ...(picks.length ? [{ label: 'Clear selection', icon: 'x', act: () => (picks = []) }] : []),
    ];
  }
  let signAsk = $state<boolean | null>(null);
  let signing = $state(false);
  $effect(() => { void show; picks = []; });
  async function signMany(comment: string) {
    if (signAsk === null) return;
    const accept = signAsk;
    signing = true;
    try {
      const r = await api.post<{ done: number[]; failed: { id: number; error: string }[] }>('/api/v1/work/sign-off',
        { items: signable.map((w) => ({ id: w.id, version: w.version })), accept, comment: comment || undefined });
      if (r.done.length) toast(accept ? `${r.done.length} signed off` : `${r.done.length} sent back to SWCI leads`, 'ok', 4000);
      if (r.failed.length) {
        const name = (id: number) => { const w = items.find((x) => x.id === id); return w ? `${w.application.swci} ${w.label}` : `#${id}`; };
        toast(`${r.failed.length} not changed: ${r.failed.slice(0, 3).map((f) => `${name(f.id)} (${f.error})`).join('; ')}`, 'error', 9000);
      }
      signAsk = null; picks = [];
      await load(); refreshInbox();
    } catch (e) { toast((e as Error).message, 'error', 6000); }
    finally { signing = false; }
  }

  let openId = $state<number | null>(null);

  // Alert the leads of several SWCIs at once: in Lego, and by email if chosen.
  let sel = $state<(string | number)[]>([]);
  let alerting = $state<AppRow[] | null>(null);
  const chosen = $derived(new Set(sel));
  const canAlert = (a: AppRow) => a.can_manage && a.open - a.signoff > 0;
  const alertable = $derived(apps.filter((a) => chosen.has(a.id) && canAlert(a)));

  const appMenu = (a: AppRow) => {
    const xs = picked(a, apps, sel, (x) => x.id).filter(canAlert);
    return [
      ...(a.can_manage ? [{ label: xs.length > 1 ? `Send alert to ${xs.length} SWCIs…` : 'Send alert…', icon: 'bell', disabled: !xs.length, hint: xs.length ? undefined : 'Nothing open', act: () => (alerting = xs) }] : []),
      ...(can('admin.users') || (a.can_manage && session.me?.leads_stream) ? [{ label: 'Give access…', act: () => giveAccess({ kind: 'swci', places: picked(a, apps, sel, (x) => x.id).map((x) => ({ id: x.id, name: x.swci, sub: x.name })), ondone: load }) }] : []),
      { label: 'Open', hint: 'Enter', act: () => goto('/work/' + a.id), sep: true }];
  };
  const appCols = $derived<GridColumn<AppRow>[]>([
    { key: 'swci', label: 'SWCI', width: 115 }, { key: 'name', label: 'Application', width: 200 },
    { key: 'leads', label: 'Lead / delegate', width: 220, value: (a) => a.leads.map((l) => l.display_name).join(', '), text: (a) => a.leads.map((l) => l.display_name).join(', ') },
    { key: 'todo', label: 'To prioritise', width: 120, align: 'right' }, { key: 'open', label: 'Prioritised', width: 115, align: 'right' }, { key: 'signoff', label: 'To sign off', width: 115, align: 'right' },
    { key: 'blocked', label: 'Blocked', width: 95, align: 'right' }, { key: 'overdue', label: 'Overdue', width: 95, align: 'right' },
    { key: 'next_due', label: 'Next due', width: 110 }, { key: 'done', label: 'Done', width: 80, align: 'right' },
    ...(risksOn() ? [{ key: 'risks', label: 'Open risks', width: 110, align: 'right' as const }] : []),
    { key: 'rows', label: 'Initiative rows', width: 130, align: 'right' },
    { key: 'crew', label: 'Crew', width: 120 }, { key: 'stream', label: 'Stream', width: 140, value: (a) => teamOf(a.stream_id)?.name ?? '', text: (a) => teamOf(a.stream_id)?.name ?? '' },
  ]);
  const itemCols: GridColumn<WorkItem>[] = [
    { key: 'swci', label: 'SWCI', width: 110, value: (w) => w.application.swci, text: (w) => w.application.swci },
    { key: 'rank', label: '#', width: 50, align: 'right' }, { key: 'label', label: 'Item', width: 120 }, { key: 'title', label: 'Title', width: 280 },
    { key: 'status', label: 'Status', width: 200, value: stage, text: stage }, { key: 'due_date', label: 'Due', width: 110 },
    { key: 'assigned_at', label: 'Prioritised', width: 150, value: (w) => w.assigned_at, text: (w) => `${ago(w.assigned_at)} · ${personName(w.assigned_by)}` },
    { key: 'assignee', label: 'SWCI lead', width: 140, value: (w) => (w.assignee ? personName(w.assignee) : 'All leads'), text: (w) => (w.assignee ? personName(w.assignee) : 'All leads') },
    { key: 'last_comment', label: 'Latest comment', width: 240 },
    { key: 'chased', label: 'Chased', width: 110, value: (w) => w.chased ?? 0, text: (w) => (w.chased ? `${w.chased}× · ${ago(w.chased_at ?? '')}` : '') },
    { key: 'status_by', label: 'Reported by', width: 130, value: (w) => personName(w.status_by), text: (w) => personName(w.status_by) },
    { key: 'crew', label: 'Crew', width: 110, value: (w) => w.application.crew ?? '', text: (w) => w.application.crew ?? '' },
    { key: 'stream', label: 'Stream', width: 130, value: (w) => teamOf(w.stream_id)?.name ?? '', text: (w) => teamOf(w.stream_id)?.name ?? '' },
  ];
</script>

<div class="page dense">
  <div class="page-head">
    <div><h1>Priorities</h1><div class="sub">Risk leads choose what each SWCI works on next and by when; SWCI leads report back; the Risk team checks the external system and closes them</div></div>
    {#if unsent && o?.can_manage_any}<button class="btn sm primary notify" onclick={() => (notifying = true)} title="They already see it in Lego. Email each SWCI lead only what changed since their last email"><Icon name="send" size={13} />Notify SWCI leads<b>{unsent}</b></button>{/if}
    {#if (tab === 'apps' || tab === 'progress' || tab === 'list' || tab === 'todo' || tab === 'inis' || tab === 'verify') && o}
      <div class="row">
        {#if hasMine && tab !== 'apps'}<div class="seg small" use:glide role="group" aria-label="Whose initiatives">
          <button class:on={mineOnly} aria-pressed={mineOnly} title="Only the initiatives assigned to you" onclick={() => setScope('mine')}>Mine</button>
          <button class:on={!mineOnly} aria-pressed={!mineOnly} title="Every initiative of your streams, yours first and marked: to help out or stand in for someone" onclick={() => setScope('team')}>All</button>
        </div>{/if}
        {#if streamOpts.length > 1}<FilterMenu label="Stream" selected={streams} onchange={(v) => (streams = v)} options={streamOpts} />{/if}
        {#if crewOpts.length > 1 || crews.length}<FilterMenu label="Crew" selected={crews} onchange={(v) => (crews = v)} options={crewOpts} />{/if}
        {#if crews.length || streams.length}<button class="btn ghost sm" onclick={() => { crews = []; streams = []; }}>Clear</button>{/if}
      </div>
    {/if}
  </div>

  {#if error}<div class="card empty"><strong>Couldn't load priorities</strong>{error}<br /><br /><button class="btn sm" onclick={load}>Retry</button></div>
  {:else if !o}<div class="skeleton" style="height:300px"></div>
  {:else}
    <div class="tabs" use:glide>{#each tabs as [k, l, icon]}<button class:on={tab === k} onclick={(e) => { if (k === 'progress' && (e.target as HTMLElement).closest('em')) setShow('sign'); else setTab(k); }}><Icon name={icon} size={15} />{l}{#if k === 'todo' && todo}<em>{todo}</em>{/if}{#if k === 'list' && prioritised}<em>{prioritised}</em>{/if}{#if k === 'progress' && toSign}<em title="Show the ones waiting for sign-off">{toSign} to sign off</em>{/if}{#if k === 'verify' && toVerify}<em>{toVerify}</em>{/if}</button>{/each}</div>

    {#if tab === 'inis'}
      <MyInitiatives rows={inis} team={!mineOnly} onprioritise={(id) => setTab('todo', '&ini=' + id)} onshow={(id, k) => setTab('list', `&ini=${id}&show=${k}`)} />
    {:else if tab === 'verify'}
      <VerifyQueue filter={(w) => fits(w.application.crew, w.stream_id)} onchanged={load} />
    {:else if tab === 'todo'}
      {#key `${mineOnly}:${iniAsked}`}<PrioritiseAll {apps} onchanged={load} mine={mineOnly} pick={iniAsked} {owners} />{/key}
    {:else if needItems && !all}<div class="skeleton" style="height:300px"></div>
    {:else if tab === 'list'}
      {#key `${iniAsked}:${kindAsked}`}<div class="card"><WorkList {items} byCrew={false} mine={(w) => iLead.has(w.application.id)} start={kindAsked} startInis={iniName ? [iniName] : []} none={mineOnly ? 'Nothing prioritised in your initiatives yet.' : undefined} height="max(260px, calc(100vh - 372px))" onopen={(id) => (openId = id)} onchanged={load} /></div>{/key}
    {:else if tab === 'apps'}
      <div class="card">
        <DataGrid rows={apps} columns={appCols} rowKey={(a) => a.id} selectable={o.can_manage_any} bind:selected={sel} onrowopen={(a) => goto('/work/' + a.id)} rowMenu={appMenu} storageKey="work-apps" exportName="lego-priorities-by-application" height="calc(100vh - 290px)">
          {#snippet toolbar()}{#if sel.length}<button class="btn sm primary" disabled={!alertable.length} title={alertable.length ? '' : 'None of these has open work'} onclick={() => (alerting = alertable)}><Icon name="bell" size={13} />Send alert to {alertable.length} SWCI{alertable.length === 1 ? '' : 's'}</button>{/if}{/snippet}
          {#snippet empty()}<strong>No applications</strong>You see applications in your streams and the SWCIs you lead.{/snippet}
          {#snippet cell(a: AppRow, c: GridColumn<AppRow>)}
            {#if c.key === 'swci'}<a class="mono" href="/work/{a.id}">{a.swci}</a>
            {:else if c.key === 'name'}<a class="nm" href="/work/{a.id}">{a.name}</a>
            {:else if c.key === 'leads'}{#if a.leads.length}<b class="ld">{a.leads.filter((l) => l.is_default).map((l) => l.display_name)[0] ?? ''}</b>{a.leads.some((l) => !l.is_default) ? ' / ' + a.leads.filter((l) => !l.is_default).map((l) => l.display_name).join(', ') : ''}{:else}<span class="chip warn">no lead</span>{/if}
            {:else if c.key === 'stream'}{teamOf(a.stream_id)?.name ?? ''}
            {:else if c.key === 'next_due'}{a.next_due ? fmtDate(a.next_due) : ''}
            {:else if ['signoff', 'blocked', 'overdue', 'done', 'open', 'todo', 'risks', 'rows'].includes(c.key)}
              {@const v = (a as any)[c.key]}<span class:muted={!v} class:late={v && c.key === 'overdue'} class:amber={v && (c.key === 'blocked' || c.key === 'signoff')} class:zero={!v}>{v || '·'}</span>
            {:else}{(a as any)[c.key] ?? ''}{/if}
          {/snippet}
        </DataGrid>
      </div>
    {:else if tab === 'progress'}
      <div class="fchips quick" role="group" aria-label="Show">
        <button class:on={!show} aria-pressed={!show} onclick={() => setShow(null)}>Everything<b>{bItems.length}</b></button>
        {#each SHOW as x (x.value)}{@const k = n(x.value)}<button style="--c:{x.c}" class:on={show === x.value} aria-pressed={show === x.value} disabled={!k && show !== x.value} onclick={() => setShow(show === x.value ? null : x.value)}>{x.label}<b>{k}</b></button>{/each}
        <label class="byme" title="Only what you prioritised yourself"><span class="tg"><input type="checkbox" role="switch" bind:checked={byMe} /><i></i></span>By me</label>
      </div>
      <div class="card">
        <DataGrid rows={progress} columns={itemCols} rowKey={(w) => w.id} selectable={anySignable || anyChaseable || anyPullable} bind:selected={picks} rowMenu={progressMenu} onrowopen={(w) => (openId = w.id)} storageKey="work-items" exportName="lego-priorities" height="calc(100vh - 390px)">
          {#snippet toolbar()}<WorkFilters items={items} bind:swcis={swciSel} bind:inis={iniSel} />{#if picks.length}
              {#if pullable.length}<button class="btn sm" onclick={() => (pulling = { why: '', busy: false, rows: pullable })} title="Prioritised by mistake: back to To prioritise"><Icon name="arrowLeft" size={13} />Pull back · {pullable.length}</button>{/if}
              {#if chaseable.length}<button class="btn sm primary" onclick={() => (chasing = true)} title="Email the SWCI leads and tell them in Lego; kept in history and on the scorecard"><Icon name="bell" size={13} />Chase · {chaseable.length}</button>{/if}
              {#if signable.length}<button class="btn sm" class:primary={!chaseable.length} disabled={signing} onclick={() => (signAsk = true)}><Icon name="check" size={13} />Sign off · {signable.length}</button>
                <button class="btn sm" disabled={signing} onclick={() => (signAsk = false)}><Icon name="arrowLeft" size={13} />Send back · {signable.length}</button>{/if}
              {@const stuck = progress.filter((w) => picks.includes(w.id) && !w.can_chase && !w.can_sign && !(w.state === 'open' && w.can_manage)).length}
              {#if stuck}<span class="muted small">{stuck} of these you can't change (done, or not yours)</span>{/if}
            {:else if anyChaseable && (show === 'open' || show === 'late')}<span class="muted small">Tick items to chase their SWCI leads</span>{/if}{#if show}<span class="muted small">{progress.length} {SHOW.find((x) => x.value === show)?.label.toLowerCase()}</span><button class="btn ghost sm" onclick={() => setShow(null)}>Show everything</button>{/if}{/snippet}
          {#snippet empty()}<strong>Nothing here</strong>{show || swciSel.length || iniSel.length ? 'No items match these filters.' : 'Nothing has been prioritised yet.'}{/snippet}
          {#snippet cell(w: WorkItem, c: GridColumn<WorkItem>)}
            {#if c.key === 'title'}<button class="link" onclick={() => (openId = w.id)} title={w.title}>{w.title}</button>
            {:else if c.key === 'swci'}<a class="mono" href="/work/{w.application.id}">{w.application.swci}</a>
            {:else if c.key === 'status'}<span class="st" style="--c:{WORK[w.status]?.color}"><i></i>{stage(w)}</span>
            {:else if c.key === 'due_date'}<span class:late={w.overdue}>{fmtDate(w.due_date)}</span>
            {:else}{c.text ? c.text(w) : (w as any)[c.key] ?? ''}{/if}
          {/snippet}
        </DataGrid>
      </div>
    {:else}<SwciContacts />{/if}
  {/if}
</div>

{#if alerting}<AlertDialog apps={alerting} about={`${alerting.reduce((n, a) => n + a.open - a.signoff, 0)} open items in ${alerting.length > 8 ? `${alerting.length} SWCIs` : alerting.map((a) => a.swci).join(', ')}: their leads`}
  onclose={() => (alerting = null)} ondone={() => { alerting = null; sel = []; }} />{/if}

{#if pulling}
  <Modal title="Pull back · {pulling.rows.length} {pulling.rows.length === 1 ? 'item' : 'items'}" onclose={() => (pulling = null)} width={520}>
    <p class="muted small" style="margin:0 0 10px">They go back to <b>To prioritise</b>, so you can prioritise them again (to the right SWCI or lead, with the right date). Their SWCI leads see them leave their list now; if they were already emailed about them, your next Notify says so.</p>
    <ul class="chl">{#each pulling.rows.slice(0, 6) as w}<li><span class="mono">{w.application.swci}</span><b>{w.label}</b><span class="muted">{personName(w.assignee) || 'All leads'} · {ago(w.assigned_at)}</span></li>{/each}{#if pulling.rows.length > 6}<li class="muted">and {pulling.rows.length - 6} more</li>{/if}</ul>
    <label class="field">Why <span class="hint">optional, kept on each item and in the lead's notice</span><textarea bind:value={pulling.why} rows="2" maxlength="1000" placeholder="e.g. Given to the wrong SWCI"></textarea></label>
    {#snippet footer()}<span class="spacer"></span><button class="btn" onclick={() => (pulling = null)}>Cancel</button><button class="btn primary" disabled={pulling?.busy} onclick={pullBack}><Icon name="arrowLeft" size={13} />{pulling?.busy ? 'Pulling back…' : `Pull back ${pulling?.rows.length ?? ''}`}</button>{/snippet}
  </Modal>
{/if}
{#if notifying}<NotifyDialog onclose={() => (notifying = false)} ondone={() => { notifying = false; loadUnsent(); load(); }} />{/if}
{#if chasing}<ChaseDialog rows={chaseable} onclose={() => (chasing = false)} ondone={() => { chasing = false; picks = []; load(); }} />{/if}
{#if signAsk !== null}<SignOffDialog accept={signAsk} busy={signing} items={signable.map((w) => ({ swci: w.application.swci, label: w.label, title: w.title, said: w.last_comment }))} onconfirm={signMany} onclose={() => (signAsk = null)} />{/if}
{#if openId !== null}<WorkItemDialog id={openId} onclose={() => (openId = null)} onchanged={load} />{/if}

<style>
  .zero { color: var(--border-3) !important; font-size: 16px; }
  .st { display: inline-flex; align-items: center; gap: 6px; font-size: var(--text-md); }
  .st i { width: 8px; height: 8px; border-radius: 50%; background: var(--c); flex: none; }
  .late { color: var(--error); font-weight: 600; } .amber { color: #b45309; font-weight: 600; }
  .quick { margin-bottom: 12px; }
  .ld { font-weight: 600; }
  .nm { color: var(--text-1); }
  .link { border: 0; background: none; padding: 0; font: inherit; color: var(--text-1); cursor: pointer; overflow: hidden; text-overflow: ellipsis; }
  .link:hover { color: var(--accent); }
  .chl { margin: 0 0 12px; padding: 8px 10px; list-style: none; border-radius: 10px; background: var(--wash-2); display: flex; flex-direction: column; gap: 4px; font-size: var(--text-sm); } .chl li { display: flex; gap: 8px; } .chl .mono { color: var(--accent); font-weight: 600; }
  .field textarea { width: 100%; margin-top: 4px; }
  .notify b { margin-left: 4px; padding: 0 6px; border-radius: 999px; background: rgba(255, 255, 255, .25); font-variant-numeric: tabular-nums; }
  .byme { display: inline-flex; align-items: center; gap: 7px; margin-left: 6px; color: var(--text-2); font-size: var(--text-sm); font-weight: 600; cursor: pointer; }
  .byme .tg { position: relative; flex: none; width: 30px; height: 17px; } .byme .tg input { position: absolute; inset: 0; width: 100% !important; height: 100% !important; margin: 0; opacity: 0; cursor: pointer; }
  .byme .tg i { position: absolute; inset: 0; border-radius: 999px; background: var(--border-3); pointer-events: none; transition: background .2s; }
  .byme .tg i::after { content: ''; position: absolute; top: 2px; left: 2px; width: 13px; height: 13px; border-radius: 50%; background: #fff; transition: transform .2s; }
  .byme .tg input:checked + i { background: #1f9d6b; } .byme .tg input:checked + i::after { transform: translateX(13px); }
</style>

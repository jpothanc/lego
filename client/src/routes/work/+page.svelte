<script lang="ts">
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
  import Kpi from '$lib/components/Kpi.svelte';
  import Icon from '$lib/components/Icon.svelte';
  import Select from '$lib/components/Select.svelte';
  import Modal from '$lib/components/Modal.svelte';
  import { toast } from '$lib/toast.svelte';
  import { giveAccess, picked } from '$lib/access.svelte';
  import SwciContacts from '$lib/components/SwciContacts.svelte';
  import WorkList from '$lib/components/WorkList.svelte';
  import WorkItemDialog from '$lib/components/WorkItemDialog.svelte';
  import { fmtDate } from '$lib/format';
  import type { GridColumn } from '$lib/grid';
  import { can, personName, risksOn, session, teamOf } from '$lib/session.svelte';
  import { REPORTED, stage, WORK, type AppRow, type IniRow, type WorkItem } from '$lib/work';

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

  // Mine: the initiatives a risk lead assigned to the caller. Team: everything of their streams, to help out or stand in.
  const SCOPE = 'lego.work.scope';
  const hasMine = $derived(!!o?.initiatives?.some((i) => i.mine));
  let scopePick = $state<string | null>((() => { try { return localStorage.getItem(SCOPE); } catch { return null; } })());
  const mineOnly = $derived(hasMine && scopePick !== 'team');
  function setScope(s: 'mine' | 'team') { scopePick = s; try { localStorage.setItem(SCOPE, s); } catch { /* storage blocked */ } }
  const inis = $derived((o?.initiatives ?? []).filter((i) => (mineOnly ? i.mine : true) && (!streams.length || i.stream_id === null || streams.includes(String(i.stream_id)))));
  const owners = $derived(Object.fromEntries((o?.initiatives ?? []).map((i) => [i.id, i.owners])));
  const showInis = $derived(!!o && (hasMine || o.can_manage_any));

  const tabs = $derived(!o ? [] : [
    ...(showInis ? [['inis', mineOnly ? 'My initiatives' : 'Initiatives', 'target']] : []),
    ['apps', 'Applications', 'apps'], ...(o.can_manage_any ? [['todo', 'To prioritise', 'flag']] : []), ['list', 'Prioritised', 'list'], ['progress', 'Progress', 'columns'],
    // SWCI contacts live under Administration when the risk register is off.
    ...(risksOn() ? [['contacts', 'SWCIs', 'team']] : []),
  ] as string[][]);
  // 'mine' was a tab of its own; old links still work.
  const asked = $derived(page.url.searchParams.get('tab') ?? '');
  const tab = $derived((['progress', 'apps', 'contacts', 'list', 'todo'].includes(asked) || (asked === 'inis' && showInis) ? asked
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
  const crewOpts = $derived([...new Set((o?.items ?? []).map((a) => a.crew).filter(Boolean) as string[])].sort().map((c) => ({ value: c, label: c })));
  const streamOpts = $derived([...new Set((o?.items ?? []).map((a) => a.stream_id).filter((x) => x !== null))].map((x) => ({ value: String(x), label: teamOf(x)?.name ?? '?' })));
  const fits = (crew: string | null, stream: number | null) => (!crews.length || crews.includes(crew ?? '')) && (!streams.length || streams.includes(String(stream)));
  const apps = $derived((o?.items ?? []).filter((a) => fits(a.crew, a.stream_id)));
  const items = $derived((all ?? []).filter((w) => fits(w.application.crew, w.stream_id) && (!mineOnly || w.mine)));

  let show = $state<string | null>(null);
  const SHOW = [{ value: 'open', label: 'Not finished' }, { value: 'sign', label: 'Awaiting sign-off' }, { value: 'blocked', label: 'Blocked' }, { value: 'late', label: 'Overdue' }, { value: 'done', label: 'Done, signed off' }];
  const test: Record<string, (w: WorkItem) => boolean> = {
    every: (w) => w.state === 'open', open: (w) => w.state === 'open' && !REPORTED.includes(w.status), sign: (w) => w.state === 'open' && REPORTED.includes(w.status),
    blocked: (w) => w.state === 'open' && w.status === 'blocked', late: (w) => w.overdue, done: (w) => w.state === 'done',
  };
  const n = (k: string) => items.filter(test[k]).length;
  // From the overview, so the tabs don't need the items.
  const prioritised = $derived(mineOnly ? inis.reduce((x, i) => x + i.to_accept + i.in_progress + i.blocked + i.to_sign, 0) : apps.reduce((x, a) => x + a.open, 0));
  const toSign = $derived(mineOnly ? inis.reduce((x, i) => x + i.to_sign, 0) : apps.reduce((x, a) => x + a.signoff, 0));
  const todo = $derived(mineOnly ? inis.reduce((x, i) => x + i.todo, 0) : apps.reduce((x, a) => x + (a.can_manage ? a.todo : 0), 0));
  const iLead = $derived(new Set((o?.items ?? []).filter((a) => a.i_lead).map((a) => a.id)));
  const progress = $derived(items.filter((w) => !show || test[show](w)));

  let openId = $state<number | null>(null);

  // Alert the leads of several SWCIs at once (in Lego, no email).
  let sel = $state<(string | number)[]>([]);
  let alert = $state<null | { msg: string; busy: boolean }>(null);
  const chosen = $derived(new Set(sel));
  const alertable = $derived(apps.filter((a) => chosen.has(a.id) && a.can_manage && a.open - a.signoff > 0));
  async function sendAlert() {
    if (!alert) return;
    alert.busy = true;
    try {
      const r = await api.post<{ notified: string[]; items: number }>('/api/v1/work/alert', { application_ids: alertable.map((a) => a.id), message: alert.msg || undefined });
      toast(r.notified.length ? r.notified.length > 4 ? `Alert sent to ${r.notified.length} leads` : `Alert sent to ${r.notified.map(personName).join(', ')}` : 'No one to alert: these SWCIs have no active lead', r.notified.length ? 'ok' : 'error', 4500);
      alert = null; sel = [];
    } catch (e) { toast((e as Error).message, 'error', 5000); alert!.busy = false; }
  }

  const appMenu = (a: AppRow) => [...(can('admin.users') || (a.can_manage && session.me?.leads_stream) ? [{ label: 'Give access…', act: () => giveAccess({ kind: 'swci', places: picked(a, apps, sel, (x) => x.id).map((x) => ({ id: x.id, name: x.swci, sub: x.name })), ondone: load }) }] : []),
    { label: 'Open', hint: 'Enter', act: () => goto('/work/' + a.id), sep: true }];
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
    { key: 'assignee', label: 'SWCI lead', width: 140, value: (w) => (w.assignee ? personName(w.assignee) : 'All leads'), text: (w) => (w.assignee ? personName(w.assignee) : 'All leads') },
    { key: 'last_comment', label: 'Latest comment', width: 240 },
    { key: 'status_by', label: 'Reported by', width: 130, value: (w) => personName(w.status_by), text: (w) => personName(w.status_by) },
    { key: 'crew', label: 'Crew', width: 110, value: (w) => w.application.crew ?? '', text: (w) => w.application.crew ?? '' },
    { key: 'stream', label: 'Stream', width: 130, value: (w) => teamOf(w.stream_id)?.name ?? '', text: (w) => teamOf(w.stream_id)?.name ?? '' },
  ];
</script>

<div class="page">
  <div class="page-head">
    <div><h1>Priorities</h1><div class="sub">Risk leads choose what each SWCI works on next and by when; SWCI leads report back; risk leads sign off</div></div>
    {#if (tab === 'apps' || tab === 'progress' || tab === 'list' || tab === 'todo' || tab === 'inis') && o}
      <div class="row">
        {#if hasMine && tab !== 'apps'}<div class="seg" role="group" aria-label="Whose initiatives">
          <button class:on={mineOnly} aria-pressed={mineOnly} title="Only the initiatives assigned to you" onclick={() => setScope('mine')}>Mine</button>
          <button class:on={!mineOnly} aria-pressed={!mineOnly} title="Every initiative of your streams: to help out or stand in for someone" onclick={() => setScope('team')}>Team</button>
        </div>{/if}
        {#if streamOpts.length > 1}<FilterMenu label="Stream" selected={streams} onchange={(v) => (streams = v)} options={streamOpts} />{/if}
        {#if crewOpts.length}<FilterMenu label="Crew" selected={crews} onchange={(v) => (crews = v)} options={crewOpts} />{/if}
        {#if crews.length || streams.length}<button class="btn ghost sm" onclick={() => { crews = []; streams = []; }}>Clear</button>{/if}
      </div>
    {/if}
  </div>

  {#if error}<div class="card empty"><strong>Couldn't load priorities</strong>{error}<br /><br /><button class="btn sm" onclick={load}>Retry</button></div>
  {:else if !o}<div class="skeleton" style="height:300px"></div>
  {:else}
    <div class="tabs" use:glide>{#each tabs as [k, l, icon]}<button class:on={tab === k} onclick={() => setTab(k)}><Icon name={icon} size={15} />{l}{#if k === 'todo' && todo}<em>{todo}</em>{/if}{#if k === 'list' && prioritised}<em>{prioritised}</em>{/if}{#if k === 'progress' && toSign}<em>{toSign} to sign off</em>{/if}</button>{/each}</div>

    {#if tab === 'inis'}
      <MyInitiatives rows={inis} team={!mineOnly} onprioritise={(id) => setTab('todo', '&ini=' + id)} onshow={(id, k) => setTab('list', `&ini=${id}&show=${k}`)} />
    {:else if tab === 'todo'}
      {#key `${mineOnly}:${iniAsked}`}<PrioritiseAll {apps} onchanged={load} mine={mineOnly} pick={iniAsked} {owners} />{/key}
    {:else if needItems && !all}<div class="skeleton" style="height:300px"></div>
    {:else if tab === 'list'}
      {#key `${iniAsked}:${kindAsked}`}<div class="card"><WorkList {items} mine={(w) => iLead.has(w.application.id)} start={kindAsked} startInis={iniName ? [iniName] : []} none={mineOnly ? 'Nothing prioritised in your initiatives yet.' : undefined} height="max(260px, calc(100vh - 372px))" onopen={(id) => (openId = id)} /></div>{/key}
    {:else if tab === 'apps'}
      <div class="card">
        <DataGrid rows={apps} columns={appCols} rowKey={(a) => a.id} selectable={o.can_manage_any} bind:selected={sel} onrowopen={(a) => goto('/work/' + a.id)} rowMenu={appMenu} storageKey="work-apps" exportName="lego-priorities-by-application" height="calc(100vh - 290px)">
          {#snippet toolbar()}{#if sel.length}<button class="btn sm primary" disabled={!alertable.length} title={alertable.length ? '' : 'None of these has open work'} onclick={() => (alert = { msg: '', busy: false })}>Send alert to {alertable.length} SWCI{alertable.length === 1 ? '' : 's'}</button>{/if}{/snippet}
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
      <div class="kpis">
        <Kpi label="Not finished" value={n('open')} /><Kpi label="Awaiting sign-off" value={n('sign')} tone="warn" /><Kpi label="Blocked" value={n('blocked')} tone="warn" />
        <Kpi label="Overdue" value={n('late')} tone="danger" /><Kpi label="Done · 90 days" value={n('done')} tone="ok" />
      </div>
      <div class="card">
        <DataGrid rows={progress} columns={itemCols} rowKey={(w) => w.id} onrowopen={(w) => (openId = w.id)} storageKey="work-items" exportName="lego-priorities" height="calc(100vh - 390px)">
          {#snippet toolbar()}<div class="show"><Select size="sm" bind:value={show} clearable placeholder="Show everything" label="Show" options={SHOW} /></div>{/snippet}
          {#snippet empty()}<strong>Nothing here</strong>{show ? 'No items match this filter.' : 'Nothing has been prioritised yet.'}{/snippet}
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

{#if alert}
  <Modal title="Alert the SWCI leads" onclose={() => (alert = null)} width={460}>
    <p class="small">{alertable.reduce((n, a) => n + a.open - a.signoff, 0)} open items in {alertable.length > 8 ? `${alertable.length} SWCIs` : alertable.map((a) => a.swci).join(', ')}. Each lead gets one notification in Lego with how many items they have and the next due date.</p>
    <label class="field">Message (optional)<textarea bind:value={alert.msg} rows="3" maxlength="1000" placeholder="e.g. Please update your status before Friday's review"></textarea></label>
    {#snippet footer()}<button class="btn" onclick={() => (alert = null)}>Cancel</button><button class="btn primary" disabled={alert!.busy} onclick={sendAlert}>{alert!.busy ? 'Sending…' : 'Send alert'}</button>{/snippet}
  </Modal>
{/if}

{#if openId !== null}<WorkItemDialog id={openId} onclose={() => (openId = null)} onchanged={load} />{/if}

<style>
  .zero { color: var(--border-3) !important; font-size: 16px; }
  .tabs { display: flex; gap: 2px; border-bottom: 1px solid var(--border-1); margin-bottom: 12px; }
  .tabs button { padding: 8px 12px; border: 0; border-bottom: 2px solid transparent; background: none; color: var(--text-3); font: inherit; font-size: var(--text-md); font-weight: 500; cursor: pointer; }
  .tabs button.on { color: var(--text-1); border-bottom-color: var(--accent); }
  .st { display: inline-flex; align-items: center; gap: 6px; font-size: var(--text-md); }
  .st i { width: 8px; height: 8px; border-radius: 50%; background: var(--c); flex: none; }
  .late { color: var(--error); font-weight: 600; } .amber { color: #b45309; font-weight: 600; }
  .kpis { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 10px; margin-bottom: 12px; }
  .show { width: 190px; }
  .ld { font-weight: 600; }
  .nm { color: var(--text-1); }
  .link { border: 0; background: none; padding: 0; font: inherit; color: var(--text-1); cursor: pointer; overflow: hidden; text-overflow: ellipsis; }
  .link:hover { color: var(--accent); }
</style>

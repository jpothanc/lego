<script lang="ts">
  // Team: what the people of the streams I run are working on. Work, not a ranking: who has what,
  // what waits in it, and what happened lately. One line per person; open one for the detail.
  import { goto } from '$app/navigation';
  import { page } from '$app/state';
  import { glide } from '$lib/glide';
  import { api, ApiError } from '$lib/api';
  import Icon from '$lib/components/Icon.svelte';
  import SearchBox from '$lib/components/SearchBox.svelte';
  import Select from '$lib/components/Select.svelte';
  import WorkItemDialog from '$lib/components/WorkItemDialog.svelte';
  import WorkRow from '$lib/components/WorkRow.svelte';
  import { ago, fmtDate, fmtDateTime } from '$lib/format';
  import { explorerLink } from '$lib/explorer';
  import { personName, session } from '$lib/session.svelte';
  import { toast } from '$lib/toast.svelte';
  import { copyOut } from '$lib/copy';
  import { openMenu, type MenuItem } from '$lib/menu.svelte';
  import { WORK, type WorkItem } from '$lib/work';

  interface Act { at: string; actor: string; name: string; action: string; status: string | null; comment: string | null; id: number; title: string; label: string; swci: string }
  interface Activity { n: number; per_day: number[]; last: string | null }
  interface Person { user_id: string; display_name: string; role: string; streams: { id: number; name: string }[]; initiatives: number[]; gave: number; unprioritised: number; not_started: number; in_progress: number; blocked: number; signoff: number; verify: number; overdue: number; activity: Activity }
  interface Lead { user_id: string; display_name: string; lead_of: Swci[]; covers: Swci[]; open: number; not_started: number; in_progress: number; blocked: number; overdue: number; waiting: number; done: number; next_due: string | null; activity: Activity }
  interface Swci { id: number; swci: string; name: string }
  interface Ini { id: number; name: string; color: string; target_date: string | null; owners: string[]; n: Record<string, number>; health: { health: string; label: string; reasons: string[]; days_left: number | null } }
  interface Team { days: number; people: Person[]; leads: Lead[]; initiatives: Ini[]; feed: Act[]; to_sign: number; to_verify: number }

  type View = 'team' | 'swci' | 'activity';
  const start = page.url.searchParams.get('view');
  let view = $state<View>(start === 'swci' || start === 'activity' ? start : 'team');
  let days = $state(7);
  let d = $state.raw<Team | null>(api.last<Team>('/api/v1/team?days=7'));
  let error = $state('');
  let seq = 0;
  async function load() {
    const n = ++seq;
    try { const r = await api.get<Team>('/api/v1/team?days=' + days); if (n === seq) { d = r; error = ''; } } catch (e) { if (n === seq) error = (e as Error).message; }
  }
  $effect(() => { void days; if (session.me) load(); });
  // Keep an open page current.
  $effect(() => { const t = setInterval(() => { if (document.visibilityState === 'visible' && openId === null && !assigning) load(); }, 60000); return () => clearInterval(t); });

  let q = $state('');
  let show = $state('all');
  let open = $state<string | null>(null);
  let openId = $state<number | null>(null);
  const STEP = 40;
  let cap = $state(STEP);
  $effect(() => { void q; void show; void view; cap = STEP; });
  function pick(v: View) { view = v; show = 'all'; open = null; goto(v === 'team' ? '/team' : '/team?view=' + v, { replaceState: true, noScroll: true, keepFocus: true }); }
  const ini = $derived(new Map((d?.initiatives ?? []).map((i) => [i.id, i])));
  const live = $derived((d?.initiatives ?? []).filter((i) => i.health.health !== 'done'));
  const alone = $derived(live.filter((i) => !i.owners.length));
  const hits = (text: string) => q.trim().toLowerCase().split(/\s+/).filter(Boolean).every((w) => text.toLowerCase().includes(w));

  // ── risk team ──
  const wants = (p: Person) => p.verify + p.unprioritised + p.blocked + p.overdue;
  const PEOPLE: { k: string; label: string; c?: string; is: (p: Person) => boolean }[] = [
    { k: 'all', label: 'Everyone', is: () => true },
    { k: 'overdue', label: 'Overdue work', c: '#d92d3a', is: (p) => p.overdue > 0 },
    { k: 'blocked', label: 'Blocked work', c: '#d9480f', is: (p) => p.blocked > 0 },
    { k: 'verify', label: 'To verify', c: '#0d9488', is: (p) => p.verify > 0 },
    { k: 'todo', label: 'To prioritise', c: '#2c6bd6', is: (p) => p.unprioritised > 0 },
    { k: 'free', label: 'No initiative', c: '#7a8499', is: (p) => p.role === 'risk_team' && !p.initiatives.length },
  ];
  const teamHit = $derived((d?.people ?? []).filter((p) => hits(`${p.display_name} ${p.user_id} ${p.initiatives.map((i) => ini.get(i)?.name ?? '').join(' ')}`)));
  const team = $derived(teamHit.filter(PEOPLE.find((x) => x.k === show)?.is ?? (() => true)));
  // ── SWCI leads ──
  const LEADS: { k: string; label: string; c?: string; is: (p: Lead) => boolean }[] = [
    { k: 'all', label: 'Everyone', is: () => true },
    { k: 'overdue', label: 'Overdue', c: '#d92d3a', is: (p) => p.overdue > 0 },
    { k: 'blocked', label: 'Blocked', c: '#d9480f', is: (p) => p.blocked > 0 },
    { k: 'new', label: 'Not started', c: '#8c8c8c', is: (p) => p.not_started > 0 },
    { k: 'waiting', label: 'With the risk team', c: '#a87400', is: (p) => p.waiting > 0 },
    { k: 'idle', label: 'Nothing open', c: '#7a8499', is: (p) => !p.open },
  ];
  const leadHit = $derived((d?.leads ?? []).filter((p) => hits(`${p.display_name} ${p.user_id} ${[...p.lead_of, ...p.covers].map((a) => a.swci + ' ' + a.name).join(' ')}`)));
  const leads = $derived(leadHit.filter(LEADS.find((x) => x.k === show)?.is ?? (() => true)));
  // ── activity ──
  const KIND: { k: string; label: string; c?: string; is: (a: Act) => boolean }[] = [
    { k: 'all', label: 'Everything', is: () => true },
    { k: 'gave', label: 'Prioritised', c: '#4f6bed', is: (a) => a.action === 'assigned' },
    { k: 'said', label: 'Reported', c: '#1f8a5b', is: (a) => a.action === 'status' || a.action === 'comment' },
    { k: 'blocked', label: 'Blocked', c: '#d9480f', is: (a) => a.action === 'status' && a.status === 'blocked' },
    { k: 'back', label: 'Sent back', c: '#c4501c', is: (a) => a.action === 'sent_back' || a.action === 'external_open' },
    { k: 'done', label: 'Finished', c: '#0d9488', is: (a) => a.action === 'completed' },
  ];
  const feedHit = $derived((d?.feed ?? []).filter((a) => hits(`${a.name} ${a.title} ${a.label} ${a.swci} ${a.comment ?? ''}`)));
  const feed = $derived(feedHit.filter(KIND.find((x) => x.k === show)?.is ?? (() => true)));
  const byDay = $derived.by(() => { const m = new Map<string, Act[]>(); for (const a of feed.slice(0, cap * 2)) { const k = new Date(a.at).toDateString(); m.set(k, [...(m.get(k) ?? []), a]); } return [...m]; });
  const dayName = (k: string) => (k === new Date().toDateString() ? 'Today' : k === new Date(Date.now() - 864e5).toDateString() ? 'Yesterday' : new Date(k).toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'short' }));
  const chips = $derived(view === 'team' ? PEOPLE.map((x) => ({ ...x, n: teamHit.filter(x.is).length })) : view === 'swci' ? LEADS.map((x) => ({ ...x, n: leadHit.filter(x.is).length })) : KIND.map((x) => ({ ...x, n: feedHit.filter(x.is).length })));
  const ROLE: Record<string, string> = { stream_lead: 'Stream lead', risk_lead: 'Risk lead', risk_team: 'Risk team', member: 'Member' };
  const ACT: Record<string, string> = { assigned: 'prioritised', status: 'set', comment: 'commented on', changed: 'changed', accepted: 'accepted', sent_back: 'sent back', withdrawn: 'removed', emailed: 'emailed about', alerted: 'sent an alert on', external_open: 'found still open', external_closed: 'confirmed closed', completed: 'completed' };
  const TONE: Record<string, string> = { assigned: '#4f6bed', accepted: '#1f8a5b', completed: '#1f8a5b', external_closed: '#1f8a5b', sent_back: '#c4501c', external_open: '#c4501c', withdrawn: '#c4501c', alerted: '#a86b00' };
  const tone = (a: Act) => (a.action === 'status' && a.status ? WORK[a.status]?.color : TONE[a.action]) ?? '#64748b';
  const HEALTH: Record<string, string> = { off: 'var(--error)', risk: 'var(--warning)', good: 'var(--success)', done: 'var(--text-4)', empty: 'var(--text-4)' };
  const initials = (n: string) => n.split(/\s+/).map((x) => x[0]).slice(0, 2).join('').toUpperCase();
  const finished = (i: Ini) => (i.n.total ? Math.round((100 * (i.n.done + i.n.signoff + i.n.verify)) / i.n.total) : 0);

  // What somebody did lately, and a lead's open items: fetched when their line is opened.
  let all = $state.raw<WorkItem[] | null>(null);
  let recent = $state.raw<Act[] | null>(null);
  async function loadOne(u: string) {
    all = recent = null;
    const who = encodeURIComponent(u);
    try {
      const [a, b] = await Promise.all([api.get<{ recent: Act[] }>(`/api/v1/team/people/${who}?days=${days}`), view === 'swci' ? api.get<{ items: WorkItem[] }>(`/api/v1/work/items?done=false&person=${who}`) : null]);
      if (open === u) { recent = a.recent; all = b?.items ?? []; }
    } catch (e) { if (open === u) { recent = []; all = []; toast((e as Error).message, 'error'); } }
  }
  function toggle(u: string) { open = open === u ? null : u; if (open) loadOne(open); }

  // ── an initiative nobody is on ──
  let assigning = $state<number | null>(null);
  const canTake = $derived((d?.people ?? []).filter((p) => p.role === 'risk_team'));
  // ── move an initiative from one person to another (risk leads, stream leads, admins: everyone who sees this page) ──
  const others = (p: Person, i: Ini) => canTake.filter((x) => x.user_id.toLowerCase() !== p.user_id.toLowerCase() && !i.owners.some((o) => o.toLowerCase() === x.user_id.toLowerCase())
    && (!p.streams.length || x.streams.some((s) => p.streams.some((t) => t.id === s.id)))).map((x) => ({ value: x.user_id, label: x.display_name }));
  // Shared with others: this person can also just come off it.
  const OFF = ' off';
  const moves = (p: Person, i: Ini) => [...others(p, i), ...(i.owners.length > 1 ? [{ value: OFF, label: `Take ${p.display_name.split(' ')[0]} off`, hint: 'The others keep it' }] : [])];
  async function reassign(i: Ini, from: Person, to: string) {
    assigning = i.id;
    try {
      const x = await api.get<{ version: number; owners: { user_id: string }[] }>('/api/v1/initiatives/' + i.id);
      const keep = x.owners.map((o) => o.user_id).filter((u) => u.toLowerCase() !== from.user_id.toLowerCase() && u.toLowerCase() !== to.toLowerCase());
      if (to === OFF && !keep.length) throw new Error(`${i.name} would have nobody: reassign it instead`);
      await api.patch('/api/v1/initiatives/' + i.id, { version: x.version, owners: to === OFF ? keep : [to, ...keep] });
      toast(to === OFF ? `${from.display_name} is off ${i.name}` : `${i.name} moved from ${from.display_name} to ${canTake.find((p) => p.user_id === to)?.display_name ?? to}`, 'ok', 3500);
    } catch (e) { toast(e instanceof ApiError ? Object.values(e.fieldErrors)[0] ?? e.message : (e as Error).message, 'error', 6000); }
    finally { assigning = null; load(); }
  }
  // ── right-click ──
  const busy = $derived(assigning !== null);
  const reassignItem = (p: Person, i: Ini): MenuItem => {
    const to = moves(p, i);
    return { label: `Reassign ${i.name}`, icon: 'refresh', disabled: busy || !to.length,
      items: to.map((m) => m.value === OFF ? { label: m.label, icon: 'x', danger: true, sep: true, act: () => reassign(i, p, OFF) }
        : { label: m.label, icon: 'user', hint: String(canTake.find((x) => x.user_id === m.value)?.initiatives.length ?? ''), act: () => reassign(i, p, m.value) }) };
  };
  const explorerItems = (i: Ini): MenuItem[] => [
    i.n.unprioritised && { label: `${i.n.unprioritised} to prioritise`, icon: 'flag', act: () => goto(explorerLink({ ini: i.id, stage: 'unprioritised' })) },
    i.n.blocked && { label: `${i.n.blocked} blocked`, icon: 'alert', act: () => goto(explorerLink({ ini: i.id, stage: 'blocked' })) },
    i.n.overdue && { label: `${i.n.overdue} overdue`, icon: 'clock', act: () => goto(explorerLink({ ini: i.id, stage: 'overdue' })) },
    i.n.verify && { label: `${i.n.verify} to verify`, icon: 'shield', act: () => goto(explorerLink({ ini: i.id, stage: 'verify' })) },
  ].filter(Boolean) as MenuItem[];
  function personMenu(e: MouseEvent, p: Person) {
    const mine = p.initiatives.map((i) => ini.get(i)!).filter(Boolean);
    openMenu(e, [
      { head: true, label: p.display_name },
      { label: open === p.user_id ? 'Hide details' : 'Show details', icon: open === p.user_id ? 'chevronDown' : 'chevronRight', act: () => toggle(p.user_id) },
      ...(p.role === 'risk_team' ? mine.map((i, n) => ({ ...reassignItem(p, i), sep: n === 0 })) : []),
      mine.length > 0 && { label: 'Open an initiative', icon: 'target', sep: true, items: mine.map((i) => ({ label: i.name, act: () => goto('/initiatives/' + i.id) })) },
      { label: 'Copy name', icon: 'copy', sep: true, act: () => copyOut(p.display_name) },
      { label: 'Copy user ID', icon: 'copy', act: () => copyOut(p.user_id) },
    ], p.display_name);
  }
  function iniMenu(e: MouseEvent, p: Person, i: Ini) {
    const go = explorerItems(i);
    openMenu(e, [
      { head: true, label: i.name },
      { label: 'Open initiative', icon: 'external', act: () => goto('/initiatives/' + i.id) },
      p.role === 'risk_team' && reassignItem(p, i),
      go.length > 0 && { label: 'Show in Explorer', icon: 'list', sep: true, items: go },
      { label: 'Copy name', icon: 'copy', sep: true, act: () => copyOut(i.name) },
    ], i.name);
  }
  function loneMenu(e: MouseEvent, i: Ini) {
    openMenu(e, [
      { head: true, label: i.name },
      { label: 'Open initiative', icon: 'external', act: () => goto('/initiatives/' + i.id) },
      { label: 'Assign to', icon: 'user', disabled: busy || !canTake.length, items: canTake.map((p) => ({ label: p.display_name, hint: String(p.initiatives.length), act: () => assign(i, p.user_id) })) },
    ], i.name);
  }
  function leadMenu(e: MouseEvent, p: Lead) {
    const sw = [...p.lead_of, ...p.covers];
    openMenu(e, [
      { head: true, label: p.display_name },
      { label: open === p.user_id ? 'Hide details' : 'Show details', icon: open === p.user_id ? 'chevronDown' : 'chevronRight', act: () => toggle(p.user_id) },
      sw.length > 0 && { label: 'Open a SWCI', icon: 'apps', sep: true, items: sw.slice(0, 40).map((a) => ({ label: `${a.swci} ${a.name}`, act: () => goto('/work/' + a.id) })) },
      { label: 'Copy name', icon: 'copy', sep: true, act: () => copyOut(p.display_name) },
      { label: 'Copy user ID', icon: 'copy', act: () => copyOut(p.user_id) },
    ], p.display_name);
  }
  function actMenu(e: MouseEvent, a: Act) {
    openMenu(e, [
      { head: true, label: `${a.swci} · ${a.label}` },
      { label: 'Open item', icon: 'external', hint: 'Enter', act: () => (openId = a.id) },
      { label: 'Copy', icon: 'copy', sep: true, act: () => copyOut(`${a.name} ${ACT[a.action] ?? a.action} ${a.swci} ${a.title}${a.action === 'status' && a.status ? ` to ${WORK[a.status]?.label}` : ''}${a.comment ? `: ${a.comment}` : ''} (${fmtDateTime(a.at)})`) },
    ]);
  }
  async function assign(i: Ini, u: string) {
    assigning = i.id;
    try {
      const x = await api.get<{ version: number }>('/api/v1/initiatives/' + i.id);
      await api.patch('/api/v1/initiatives/' + i.id, { version: x.version, owners: [u] });
      toast(`${i.name} is now with ${canTake.find((p) => p.user_id === u)?.display_name ?? u}`, 'ok', 3500);
    } catch (e) { toast(e instanceof ApiError ? Object.values(e.fieldErrors)[0] ?? e.message : (e as Error).message, 'error', 6000); }
    finally { assigning = null; load(); }
  }
</script>

{#snippet num(n: number, label: string, cls = '')}<span class="nu {cls}" class:z={!n} data-l={label}>{n || '·'}</span>{/snippet}
{#snippet bars(a: Activity)}{@const top = Math.max(1, ...a.per_day)}<span class="act" title={a.last ? `${a.n} update${a.n === 1 ? '' : 's'} in ${days} days, last ${ago(a.last)}` : 'No updates yet'}><span class="bars" aria-hidden="true">{#each a.per_day as n}<i class:nil={!n} style="height:{n ? Math.max(18, (100 * n) / top) : 8}%"></i>{/each}</span><small>{a.last ? ago(a.last) : 'quiet'}</small></span>{/snippet}
{#snippet line(a: Act, who: boolean)}<button class="ln" style="--c:{tone(a)}" onclick={() => (openId = a.id)} oncontextmenu={(e) => actMenu(e, a)} title={fmtDateTime(a.at)}><i></i><span>{#if who}<b>{a.name}</b>{' '}{/if}{ACT[a.action] ?? a.action}{' '}<em>{a.swci}</em> {a.title}{#if a.action === 'status' && a.status}&nbsp;to <b>{WORK[a.status]?.label}</b>{/if}{#if a.comment}<q>{a.comment}</q>{/if}</span><small>{ago(a.at)}</small></button>{/snippet}

<div class="page dense">
  <div class="page-head">
    <div><h1>Team</h1><div class="sub">Who is working on what in your stream, and what needs a hand</div></div>
    <span class="per" use:glide role="group" aria-label="Period">{#each [7, 14, 30] as n}<button class:on={days === n} aria-pressed={days === n} onclick={() => (days = n)}>{n} days</button>{/each}</span>
  </div>

  {#if error && !d}<div class="card empty"><strong>{error.startsWith('Only') ? 'Not for you' : "Couldn't load the team"}</strong>{error}<br /><br />{#if !error.startsWith('Only')}<button class="btn sm" onclick={load}>Retry</button>{/if}</div>
  {:else if !d}<div class="skeleton" style="height:60px;margin-bottom:12px"></div><div class="skeleton" style="height:340px"></div>
  {:else}
    {#if alone.length}<section class="card lone"><span class="w"><Icon name="alert" size={15} /><b>{alone.length === 1 ? '1 initiative has nobody' : `${alone.length} initiatives have nobody`}</b></span>
      {#each alone.slice(0, 4) as i (i.id)}<span class="one" role="group" oncontextmenu={(e) => loneMenu(e, i)}><a href="/initiatives/{i.id}"><u style="background:{i.color}"></u>{i.name}</a>{#if canTake.length}<span class="sel"><Select size="sm" value={null} placeholder={assigning === i.id ? 'Saving…' : 'Assign to…'} disabled={assigning !== null} label="Assign {i.name}" options={canTake.map((p) => ({ value: p.user_id, label: p.display_name, hint: p.initiatives.length === 1 ? '1 initiative' : `${p.initiatives.length} initiatives` }))} onchange={(u) => u && assign(i, u)} /></span>{/if}</span>{/each}
      {#if alone.length > 4}<a class="small" href="/initiatives">and {alone.length - 4} more</a>{/if}</section>{/if}

    <div class="bar">
      <div class="vt" use:glide role="group" aria-label="View">{#each [['team', 'Risk team', d.people.length, 'team'], ['swci', 'SWCI leads', d.leads.length, 'user'], ['activity', 'Activity', null, 'history']] as [k, label, n, icon]}<button class:on={view === k} aria-pressed={view === k} onclick={() => pick(k as View)}><Icon name={String(icon)} size={15} />{label}{#if n !== null}<em>{n}</em>{/if}</button>{/each}</div>
      <div class="find"><SearchBox size="sm" bind:value={q} placeholder={view === 'activity' ? 'Find in the activity…' : 'Find a person, initiative or SWCI…'} ariaLabel="Find" /></div>
    </div>
    <div class="fchips row1 cb">{#each chips as x (x.k)}{#if x.n || x.k === show || x.k === 'all'}<button style={x.c ? `--c:${x.c}` : undefined} class:on={show === x.k} aria-pressed={show === x.k} onclick={() => (show = show === x.k ? 'all' : x.k)}>{x.label}<em>{x.n}</em></button>{/if}{/each}
      {#if d.to_sign + d.to_verify && view !== 'activity'}<a class="wait" href="/inbox">{d.to_sign} to sign off{d.to_verify ? `, ${d.to_verify} to verify` : ''}<Icon name="chevronRight" size={13} /></a>{/if}</div>

    {#if view === 'team'}
      <section class="card tb">
        <div class="r t hd" aria-hidden="true"><span>Person</span><span>Working on</span><span>To prioritise</span><span>With SWCIs</span><span>Blocked</span><span>Overdue</span><span>To verify</span><span>Activity</span><span></span></div>
        {#each team.slice(0, cap) as p (p.user_id)}{@const mine = p.initiatives.map((i) => ini.get(i)!).filter(Boolean)}
          <button class="r t" class:on={open === p.user_id} aria-expanded={open === p.user_id} onclick={() => toggle(p.user_id)} oncontextmenu={(e) => personMenu(e, p)}>
            <span class="pr"><span class="av" class:ld={p.role.endsWith('lead')}>{initials(p.display_name)}</span><span><b>{p.display_name}</b><small>{ROLE[p.role]}{d.people.some((x) => x.streams[0]?.id !== p.streams[0]?.id) ? `, ${p.streams.map((x) => x.name).join(', ')}` : ''}</small></span></span>
            <span class="wk">{#each mine.slice(0, 2) as i}<span class="pill"><u style="background:{i.color}"></u><span>{i.name}</span></span>{/each}{#if mine.length > 2}<small>+{mine.length - 2}</small>{/if}{#if !mine.length}<small>{p.role === 'risk_team' ? 'No initiative yet' : p.gave ? `${p.gave} item${p.gave === 1 ? '' : 's'} prioritised` : '–'}</small>{/if}</span>
            {@render num(p.unprioritised, 'To prioritise')}{@render num(p.not_started + p.in_progress, 'With SWCIs')}{@render num(p.blocked, 'Blocked', 'blk')}{@render num(p.overdue, 'Overdue', 'bad')}{@render num(p.verify, 'To verify', 'ver')}
            {@render bars(p.activity)}<span class="cv"><Icon name={open === p.user_id ? 'chevronDown' : 'chevronRight'} size={14} /></span>
          </button>
          {#if open === p.user_id}<div class="more">
            <div><h4>Initiatives</h4>{#each mine as i (i.id)}<div class="in" role="group" oncontextmenu={(e) => iniMenu(e, p, i)}><a href="/initiatives/{i.id}"><u style="background:{i.color}"></u>{i.name}</a><span class="he" style="color:{HEALTH[i.health.health]}" title={i.health.reasons.join('\n')}>{i.health.label}</span><span class="pb" title="{finished(i)}% finished"><i style="width:{finished(i)}%"></i></span><small>{i.n.done + i.n.signoff + i.n.verify} of {i.n.total}{i.target_date ? `, by ${fmtDate(i.target_date)}` : ''}</small>
              <span class="go">{#if i.n.unprioritised}<a href={explorerLink({ ini: i.id, stage: 'unprioritised' })}>{i.n.unprioritised} to prioritise</a>{/if}{#if i.n.blocked}<a href={explorerLink({ ini: i.id, stage: 'blocked' })}>{i.n.blocked} blocked</a>{/if}{#if i.n.overdue}<a class="bad" href={explorerLink({ ini: i.id, stage: 'overdue' })}>{i.n.overdue} overdue</a>{/if}{#if i.n.verify}<a href={explorerLink({ ini: i.id, stage: 'verify' })}>{i.n.verify} to verify</a>{/if}{#if p.role === 'risk_team' && moves(p, i).length}<span class="ra">{#if i.owners.length > 1}<small title={i.owners.filter((o) => o.toLowerCase() !== p.user_id.toLowerCase()).map(personName).join(', ')}>with {i.owners.length - 1} other{i.owners.length > 2 ? 's' : ''}</small>{/if}<span class="sel"><Select size="sm" value={null} placeholder={assigning === i.id ? 'Saving…' : 'Reassign…'} disabled={assigning !== null} label="Reassign {i.name}" options={moves(p, i)} onchange={(v) => v && reassign(i, p, v)} /></span></span>{/if}</span></div>
              {:else}<p>{p.role === 'risk_team' ? 'Not on any initiative. Assign one from Initiatives.' : 'Leads and members run the stream; initiatives are assigned to the risk team.'}</p>{/each}
              {#if p.gave}<p>{p.gave} open item{p.gave === 1 ? '' : 's'} prioritised by {p.display_name.split(' ')[0]}</p>{/if}</div>
            <div><h4>Lately</h4>{#each recent ?? [] as a}{@render line(a, false)}{:else}{#if recent}<p>No updates in the last {days} days{p.activity.last ? `. Last one ${ago(p.activity.last)}` : ''}.</p>{:else}<div class="skeleton" style="height:40px"></div>{/if}{/each}</div>
          </div>{/if}
        {:else}<div class="none">{d.people.length ? 'Nobody matches.' : 'There is nobody in your streams yet. Add people under Administration.'}{#if q || show !== 'all'}<button class="btn sm" onclick={() => { q = ''; show = 'all'; }}>Clear</button>{/if}</div>{/each}
        {#if team.length > cap}<button class="btn ghost sm mr" onclick={() => (cap += STEP)}>Show more of {team.length - cap}</button>{/if}
      </section>
    {:else if view === 'swci'}
      <section class="card tb">
        <div class="r s hd" aria-hidden="true"><span>Person</span><span>SWCIs</span><span>Open</span><span>Not started</span><span>Blocked</span><span>Overdue</span><span>Risk team</span><span>Done</span><span>Next due</span><span>Activity</span><span></span></div>
        {#each leads.slice(0, cap) as p (p.user_id)}
          <button class="r s" class:on={open === p.user_id} aria-expanded={open === p.user_id} onclick={() => toggle(p.user_id)} oncontextmenu={(e) => leadMenu(e, p)}>
            <span class="pr"><span class="av">{initials(p.display_name)}</span><span><b>{p.display_name}</b><small>{p.lead_of.length ? `Lead of ${p.lead_of.length}` : ''}{p.covers.length ? `${p.lead_of.length ? ', c' : 'C'}overs ${p.covers.length}` : ''}</small></span></span>
            <span class="wk sw" title={[...p.lead_of, ...p.covers].map((a) => `${a.swci} ${a.name}`).slice(0, 30).join('\n')}>{(p.lead_of.length ? p.lead_of : p.covers).slice(0, 2).map((a) => a.swci).join(', ')}{#if (p.lead_of.length ? p.lead_of : p.covers).length > 2}<small>+{(p.lead_of.length ? p.lead_of : p.covers).length - 2}</small>{/if}</span>
            {@render num(p.open, 'Open')}{@render num(p.not_started, 'Not started')}{@render num(p.blocked, 'Blocked', 'blk')}{@render num(p.overdue, 'Overdue', 'bad')}{@render num(p.waiting, 'Risk team', 'ver')}{@render num(p.done, 'Done')}
            <span class="nd" class:late={p.overdue > 0}>{p.next_due ? fmtDate(p.next_due) : '–'}</span>{@render bars(p.activity)}<span class="cv"><Icon name={open === p.user_id ? 'chevronDown' : 'chevronRight'} size={14} /></span>
          </button>
          {#if open === p.user_id}{@const xs = all ?? []}<div class="more">
            <div class="wide"><h4>Open items<small>{all ? xs.length : ''}</small></h4>{#if !all}<div class="skeleton" style="height:60px"></div>{:else}<div class="rows">{#each xs.slice(0, 100) as w (w.id)}<WorkRow {w} swci onopen={() => (openId = w.id)} />{:else}<p>Nothing open.</p>{/each}</div>{/if}</div>
            <div class="wide"><h4>Lately</h4>{#each (recent ?? []).slice(0, 5) as a}{@render line(a, false)}{:else}{#if recent}<p>No updates in the last {days} days{p.activity.last ? `. Last one ${ago(p.activity.last)}` : ''}.</p>{:else}<div class="skeleton" style="height:40px"></div>{/if}{/each}</div>
          </div>{/if}
        {:else}<div class="none">{d.leads.length ? 'Nobody matches.' : 'No SWCI in your streams has a lead yet.'}{#if q || show !== 'all'}<button class="btn sm" onclick={() => { q = ''; show = 'all'; }}>Clear</button>{/if}</div>{/each}
        {#if leads.length > cap}<button class="btn ghost sm mr" onclick={() => (cap += STEP)}>Show more of {leads.length - cap}</button>{/if}
      </section>
    {:else}
      <section class="card tb fd">{#each byDay as [k, xs] (k)}<h4>{dayName(k)}</h4>{#each xs as a}{@render line(a, true)}{/each}{:else}<div class="none">Nothing {q || show !== 'all' ? 'matches.' : `happened in the last ${days} days.`}{#if q || show !== 'all'}<button class="btn sm" onclick={() => { q = ''; show = 'all'; }}>Clear</button>{/if}</div>{/each}
        {#if feed.length > cap * 2}<button class="btn ghost sm mr" onclick={() => (cap += STEP)}>Show more</button>{/if}</section>
    {/if}
  {/if}
</div>

{#if openId !== null}<WorkItemDialog id={openId} onclose={() => (openId = null)} onchanged={() => { load(); if (open) loadOne(open); }} />{/if}

<style>
  .bar { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px 16px; margin-bottom: 10px; } .find { display: flex; width: 280px; max-width: 100%; } .find > :global(*) { flex: 1; min-width: 0; } .cb { margin-bottom: 12px; } .wait { display: inline-flex; align-items: center; gap: 4px; margin-left: auto; color: var(--text-2); font-size: 12.5px; font-weight: 600; text-decoration: none; white-space: nowrap; } .wait:hover { color: var(--text-1); }
  .lone { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 18px; margin-bottom: 12px; padding: 8px 16px; } .lone .w { display: inline-flex; align-items: center; gap: 8px; } .lone .w :global(svg) { color: var(--warning); } .one { display: inline-flex; align-items: center; gap: 8px; } .one a, .in > a { display: inline-flex; align-items: center; gap: 8px; color: var(--text-1); font-weight: 550; text-decoration: none; } .one a:hover, .in > a:hover { text-decoration: underline; } .sel { width: 132px; } u { flex: none; width: 9px; height: 9px; border-radius: 3px; text-decoration: none; }
  .tb { padding: 6px 8px; } .r { display: grid; align-items: center; gap: 8px; width: 100%; min-height: 46px; padding: 0 10px; border: 0; border-radius: 12px; background: none; color: var(--text-1); font: inherit; text-align: left; cursor: pointer; } .t { grid-template-columns: minmax(0, 1.1fr) minmax(0, 1.5fr) repeat(5, 72px) 128px 16px; } .s { grid-template-columns: minmax(0, 1.2fr) minmax(0, 1fr) repeat(6, 64px) 92px 128px 16px; } button.r:hover { background: var(--wash-2); } .r.on { background: var(--wash-2); } .hd { min-height: 28px; color: var(--text-4); font-size: var(--text-sm); cursor: default; } .hd span:nth-child(n + 3) { text-align: center; } .hd.s span:nth-child(9) { text-align: right; }
  .pr { display: flex; align-items: center; gap: 10px; min-width: 0; } .pr > span:last-child { min-width: 0; line-height: 1.3; } .pr b, .pr small { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } .pr b { font-weight: 600; } .r small { color: var(--text-4); font-size: var(--text-sm); } .av { flex: none; display: grid; place-items: center; width: 30px; height: 30px; border-radius: 50%; background: var(--wash); color: var(--text-3); font-size: 11px; font-weight: 700; line-height: 1; } .av.ld { background: var(--sel); color: var(--sel-fg); }
  .wk { display: flex; align-items: center; gap: 6px; min-width: 0; overflow: hidden; } .wk.sw { font-family: var(--font-mono); font-size: var(--text-id); font-weight: 600; color: var(--accent); white-space: nowrap; } .pill { display: inline-flex; align-items: center; gap: 7px; min-width: 0; height: 24px; padding: 0 10px; border-radius: 999px; background: var(--wash); font-size: 12.5px; } .pill span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } .nu { text-align: center; font-weight: 640; font-variant-numeric: tabular-nums; } .nu.z { color: var(--text-4); font-weight: 400; } .nu.bad:not(.z) { color: var(--error); } .nu.blk:not(.z) { color: #d9480f; } .nu.ver:not(.z) { color: #0d9488; } .nd { text-align: right; color: var(--text-2); white-space: nowrap; } .late { color: var(--error); } .cv { display: grid; color: var(--text-4); }
  .act { display: flex; align-items: center; justify-content: flex-end; gap: 8px; } .act small { white-space: nowrap; } .bars { display: inline-flex; align-items: flex-end; gap: 2px; width: 52px; height: 18px; } .bars i { flex: 1; min-width: 1px; border-radius: 1.5px; background: var(--mark); opacity: .8; } .bars i.nil { background: var(--border-2); opacity: 1; }
  .more { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 14px 28px; padding: 8px 16px 18px 50px; } .wide { grid-column: 1 / -1; } h4 { display: flex; gap: 7px; margin: 4px 0 6px; font-size: 12.5px; font-weight: 650; color: var(--text-3); } h4 small { font-weight: 500; color: var(--text-4); } .more p { margin: 4px 0; color: var(--text-4); } .rows { max-height: 320px; overflow-y: auto; margin: 0 -10px; } .in { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 3px 12px; padding: 6px 0; } .in > a { min-width: 0; } .he { font-size: var(--text-md); font-weight: 620; } .pb { align-self: center; height: 5px; border-radius: 999px; background: var(--wash); overflow: hidden; } .pb i { display: block; height: 100%; border-radius: 999px; background: #1f9d6b; } .in small { color: var(--text-4); font-size: var(--text-sm); } .go { grid-column: 1 / -1; display: flex; flex-wrap: wrap; gap: 2px 14px; font-size: var(--text-md); } .go a { color: var(--text-3); } .go a.bad { color: var(--error); } .ra { display: inline-flex; align-items: center; gap: 8px; margin-left: auto; } .ra small { color: var(--text-4); font-size: var(--text-sm); } .ra .sel { width: 170px; }
  .ln { display: flex; align-items: baseline; gap: 10px; width: 100%; padding: 4px 8px; margin: 0 -8px; border: 0; border-radius: 9px; background: none; color: var(--text-2); font: inherit; font-size: var(--text-md); line-height: 1.45; text-align: left; cursor: pointer; box-sizing: content-box; } .ln:hover { background: var(--wash); } .ln i { flex: none; width: 7px; height: 7px; border-radius: 50%; background: var(--c); transform: translateY(-1px); } .ln > span { flex: 1; min-width: 0; overflow-wrap: anywhere; } .ln b { color: var(--text-1); font-weight: 600; } .ln em { font-style: normal; font-family: var(--font-mono); font-size: var(--text-id); font-weight: 600; color: var(--accent); } .ln q { display: block; color: var(--text-4); } .ln small { flex: none; color: var(--text-4); font-size: var(--text-sm); } .more .ln { width: calc(100% - 0px); box-sizing: border-box; margin: 0; } .fd { padding: 8px 16px 12px; } .fd .ln { box-sizing: border-box; margin: 0; } .fd h4 { margin: 10px 8px 4px; }
  .none { display: flex; align-items: center; justify-content: center; gap: 14px; padding: 34px 16px; color: var(--text-3); } .mr { display: flex; margin: 4px auto; }
  @media (max-width: 1120px) { .t { grid-template-columns: minmax(0, 1.1fr) minmax(0, 1fr) repeat(5, 54px) 16px; } .s { grid-template-columns: minmax(0, 1.2fr) repeat(6, 54px) 88px 16px; } .t .act, .hd.t span:nth-child(8), .s .act, .hd.s span:nth-child(10), .s .wk, .hd.s span:nth-child(2) { display: none; } .more { padding-left: 16px; } }
  @media (max-width: 760px) { .hd, .r .nu.z, .r .wk, .r .nd { display: none !important; } .r { display: flex; flex-wrap: wrap; gap: 4px 6px; padding: 8px 10px; } .pr { flex: 1 1 calc(100% - 30px); } .cv { order: 1; } .nu { order: 2; padding: 1px 9px; border-radius: 999px; background: var(--wash); font-size: 12px; } .nu::before { content: attr(data-l) ' '; font-weight: 500; } .more { grid-template-columns: minmax(0, 1fr); } .find { width: 100%; } .wait { margin: 0; } }
</style>

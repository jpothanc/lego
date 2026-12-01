<script lang="ts">
  import { glide } from '$lib/glide';
  // My work for SWCI leads: what the risk team prioritised, in three views (to do by week, waiting for
  // the risk team, done lately). The filters hold for all three. This is
  // the whole app for the "SWCI lead" access level.
  import { page } from '$app/state';
  import { api } from '$lib/api';
  import FilterMenu from './FilterMenu.svelte';
  import Icon from './Icon.svelte';
  import MyScores from './MyScores.svelte';
  import ScoreDialog from './ScoreDialog.svelte';
  import ScoreMark from './ScoreMark.svelte';
  import SearchBox from './SearchBox.svelte';
  import WorkItemDialog from './WorkItemDialog.svelte';
  import WorkLine from './WorkLine.svelte';
  import { fmtDate } from '$lib/format';
  import { GRADE, type MyScores as Scores } from '$lib/score';
  import { refreshInbox } from '$lib/inbox.svelte';
  import { people, personName, session } from '$lib/session.svelte';
  import { toast } from '$lib/toast.svelte';
  import { isoIn, REPORTED, type WorkItem } from '$lib/work';

  interface Mine { items: WorkItem[]; names: Record<string, string>; swcis: { id: number; swci: string; name: string; role: 'lead' | 'delegate'; people: { display_name: string; is_default: boolean }[] }[] }
  let d = $state.raw<Mine | null>(api.last<Mine>('/api/v1/work/mine'));
  let error = $state('');
  // A link in an email opens its item.
  let openId = $state<number | null>(Number(page.url.searchParams.get('item')) || null);
  async function load() {
    try {
      const r = await api.get<Mine>('/api/v1/work/mine');
      const have = new Set(people.items.map((p) => p.user_id.toLowerCase()));
      people.items = [...people.items, ...Object.entries(r.names).filter(([u]) => !have.has(u)).map(([user_id, display_name]) => ({ user_id, display_name }))];
      d = r; error = '';
    } catch (e) { error = (e as Error).message; }
  }
  $effect(() => {
    load();
    // Keep an open page current without a manual refresh.
    const t = setInterval(() => { if (document.visibilityState === 'visible' && openId === null) load(); }, 60000);
    return () => clearInterval(t);
  });

  const me = $derived(session.me?.user_id.toLowerCase() ?? '');
  const forMe = (w: WorkItem) => !w.assignee || w.assignee.toLowerCase() === me;
  const today = isoIn(0);
  // Weeks end on Sunday.
  const endOfWeek = (n: number) => isoIn(((7 - new Date().getDay()) % 7) + 7 * n);

  type View = 'todo' | 'waiting' | 'done' | 'swcis';
  type Who = 'all' | 'me' | 'cover';
  let view = $state<View>('todo');
  let q = $state('');
  let swci = $state<string[]>([]);
  let from = $state<string[]>([]);
  let who = $state<Who>('all');
  let when = $state('all');
  let blocked = $state(false);
  let days = $state(7);
  const PERIODS = [7, 14, 30, 90];
  const bucket = (w: WorkItem) => (w.due_date < today ? 'late' : w.due_date <= endOfWeek(0) ? 'w0' : w.due_date <= endOfWeek(1) ? 'w1' : w.due_date <= endOfWeek(2) ? 'w2' : 'later');
  const WHEN = [['late', 'Overdue'], ['w0', 'This week'], ['w1', 'Next week'], ['w2', 'In 2 weeks'], ['later', 'Later']] as const;
  const DOT: Record<string, string> = { late: '#d92d3a', w0: '#e07b1a', w1: '#2c6bd6', w2: '#1f8a9e', later: '#7a8499' };
  // Reported, or being verified: the risk team's turn.
  const theirs = (w: WorkItem) => REPORTED.includes(w.status) || w.status === 'verify';
  const viewOf = (w: WorkItem): View => (w.state === 'done' ? 'done' : theirs(w) ? 'waiting' : 'todo');
  const since = (n: number) => Date.now() - n * 864e5;
  const inDays = (w: WorkItem, n: number) => w.state !== 'done' || Date.parse(w.signed_at ?? '') >= since(n);

  const items = $derived(d?.items ?? []);
  const swcis = $derived([...new Map([...(d?.swcis ?? []).map((s) => [String(s.id), `${s.swci} ${s.name}`] as const), ...items.map((w) => [String(w.application.id), `${w.application.swci} ${w.application.name}`] as const)])].map(([value, label]) => ({ value, label })).sort((x, y) => x.label.localeCompare(y.label)));
  const inis = $derived([...new Set(items.map((w) => w.label))].sort().map((x) => ({ value: x, label: x })));
  // What the filters leave, before choosing a view or a week.
  const hit = $derived.by(() => {
    const words = q.trim().toLowerCase().split(/\s+/).filter(Boolean);
    return items.filter((w) => (!swci.length || swci.includes(String(w.application.id))) && (!from.length || from.includes(w.label)) && (who === 'all' || forMe(w) === (who === 'me'))
      && words.every((x) => `${w.title} ${w.label} ${w.application.swci} ${w.application.name} ${w.note ?? ''}`.toLowerCase().includes(x)));
  });
  const all = $derived({ todo: hit.filter((w) => viewOf(w) === 'todo'), waiting: hit.filter((w) => viewOf(w) === 'waiting'), done: hit.filter((w) => viewOf(w) === 'done') });
  const done = $derived(all.done.filter((w) => inDays(w, days)).sort((x, y) => (y.signed_at ?? '').localeCompare(x.signed_at ?? '')));
  const todo = $derived(all.todo.filter((w) => (when === 'all' || bucket(w) === when) && (!blocked || w.status === 'blocked')));
  const mine = $derived(todo.filter(forMe));
  const cover = $derived(todo.filter((w) => !forMe(w)));
  const groups = $derived(WHEN.map(([k, label]) => ({ key: k, label, late: k === 'late', items: mine.filter((w) => bucket(w) === k) })).filter((g) => g.items.length));
  const waits = $derived([{ label: 'Waiting for sign-off', items: all.waiting.filter((w) => w.status !== 'verify') }, { label: 'Being verified', items: all.waiting.filter((w) => w.status === 'verify') }].filter((g) => g.items.length));
  const doneDays = $derived.by(() => {
    const m = new Map<string, WorkItem[]>();
    for (const w of done.slice(0, cap)) { const k = new Date(w.signed_at!).toDateString(); m.set(k, [...(m.get(k) ?? []), w]); }
    return [...m];
  });
  const dayName = (k: string) => (k === new Date().toDateString() ? 'Today' : k === new Date(Date.now() - 864e5).toDateString() ? 'Yesterday' : new Date(k).toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' }));
  const tiles = $derived([
    { label: 'Overdue', n: all.todo.filter((w) => forMe(w) && bucket(w) === 'late').length, icon: 'alert', c: '#d92d3a', go: () => show('todo', 'late'), on: view === 'todo' && when === 'late' && !blocked },
    { label: 'To do', n: all.todo.filter(forMe).length, icon: 'list', c: '#4f6bed', go: () => show('todo'), on: view === 'todo' && when === 'all' && !blocked },
    { label: 'Blocked', n: all.todo.filter((w) => forMe(w) && w.status === 'blocked').length, icon: 'x', c: '#d9480f', go: () => show('todo', 'all', true), on: view === 'todo' && blocked },
    { label: 'With the risk team', n: all.waiting.length, icon: 'clock', c: '#a87400', go: () => show('waiting'), on: view === 'waiting' },
    { label: `Done, ${days} days`, n: done.length, icon: 'check', c: '#1f8a5b', go: () => show('done'), on: view === 'done' },
  ]);
  function show(v: View, w = 'all', b = false) { view = v; when = w; blocked = b; cap = PAGE; }
  const PAGE = 50;
  let cap = $state(PAGE);
  $effect(() => { void q; void swci; void from; void who; void days; void when; void grade; cap = PAGE; });
  const filtered = $derived(!!q.trim() || swci.length > 0 || from.length > 0 || who !== 'all');
  function clear() { q = ''; swci = []; from = []; who = 'all'; when = 'all'; blocked = false; grade = ''; }
  // Scores are extra to the work itself: if they can't be loaded the page simply goes without.
  let scores = $state<Scores | null>(null);
  let scoreId = $state<number | null>(null);
  let grade = $state('');
  let order = $state<'urgent' | 'score'>('urgent');
  $effect(() => { api.get<Scores>('/api/v1/scores/mine').then((r) => (scores = r)).catch(() => {}); });
  const scoreOf = $derived(new Map((scores?.items ?? []).map((x) => [x.application.id, x])));
  const gradeOf = (id: number) => scoreOf.get(id)?.grade ?? 'none';
  const gradeChips = $derived([...Object.keys(GRADE), 'none'].map((g) => ({ g, n: (d?.swcis ?? []).filter((s) => gradeOf(s.id) === g).length })).filter((x) => x.n));
  function showScores(g: string) { q = ''; grade = g; order = 'score'; show('swcis'); }
  // My SWCIs: one line each, whoever of us the work is assigned to. Most urgent first.
  const rows = $derived.by(() => {
    const words = q.trim().toLowerCase().split(/\s+/).filter(Boolean);
    return (d?.swcis ?? []).filter((s) => (!grade || gradeOf(s.id) === grade) && words.every((x) => `${s.swci} ${s.name} ${s.people.map((p) => p.display_name).join(' ')}`.toLowerCase().includes(x))).map((s) => {
      const w = items.filter((x) => x.application.id === s.id), todo = w.filter((x) => viewOf(x) === 'todo');
      return { ...s, todo: todo.length, late: todo.filter((x) => bucket(x) === 'late').length, blocked: todo.filter((x) => x.status === 'blocked').length,
        waiting: w.filter((x) => viewOf(x) === 'waiting').length, done: w.filter((x) => viewOf(x) === 'done').length, next: todo.map((x) => x.due_date).sort()[0] ?? null };
    }).sort((x, y) => (order === 'score' ? (scoreOf.get(x.id)?.score ?? 1000) - (scoreOf.get(y.id)?.score ?? 1000) : 0) || y.late - x.late || y.todo - x.todo || x.swci.localeCompare(y.swci));
  });
  function goTo(id: number, v: View, w = 'all', b = false) { q = ''; from = []; who = 'all'; swci = [String(id)]; show(v, w, b); if (v === 'done') days = 90; }
  const hasCover = $derived(items.some((w) => !forMe(w)));
  // Accept a new assignment in one click; send-back needs a reason in the dialog.
  let accepting = $state<number | null>(null);
  async function accept(w: WorkItem) {
    accepting = w.id;
    try { await api.post(`/api/v1/work/items/${w.id}/ack`, { version: w.version, accept: true }); toast('Accepted', 'ok', 1800); }
    catch (e) { toast((e as Error).message, 'error', 5000); }
    finally { accepting = null; load(); refreshInbox(); }
  }
</script>

{#snippet list(items: WorkItem[])}
  {#each items as w (w.id)}
    <WorkLine {w} sub={`${w.application.name} · ${w.label}${!forMe(w) ? ' · for ' + personName(w.assignee) : ''}`} quote={w.note ? `${personName(w.assigned_by)}: ${w.note}` : ''} onopen={() => (openId = w.id)}>
      {#snippet actions()}{#if w.state === 'open' && w.status === 'assigned' && w.can_ack !== false}<button class="btn sm primary" disabled={accepting !== null} onclick={() => accept(w)}>Accept</button><button class="btn sm" onclick={() => (openId = w.id)}>Send back</button>{:else}<button class="btn sm" onclick={() => (openId = w.id)}>{w.state === 'done' ? 'View' : 'Update'}</button>{/if}{/snippet}
    </WorkLine>
  {/each}
{/snippet}

{#snippet num(n: number, label: string, go: () => void, cls = '')}{#if n}<button class="nu {cls}" data-l={label} title="{label}: {n}" aria-label="{label}: {n}" onclick={go}>{n}</button>{:else}<span class="nu z">·</span>{/if}{/snippet}
{#snippet more(n: number)}{#if n > cap}<button class="btn ghost sm mr" onclick={() => (cap += PAGE)}>Show {Math.min(PAGE, n - cap)} more of {n - cap}</button>{/if}{/snippet}
{#snippet none(f: boolean, what: string, then: string)}<section class="card"><div class="none"><span class="nic"><Icon name={f ? 'search' : 'check'} size={20} /></span><div><b>{f ? 'Nothing matches these filters.' : what}</b>{#if !f && then}<br />{then}{/if}</div>{#if f}<button class="btn sm" onclick={clear}>Clear filters</button>{/if}</div></section>{/snippet}

<div class="page">
  <div class="page-head">
    <div><h1>My work</h1><div class="sub">What the risk team has prioritised for your SWCIs. Open an item to update its status.</div></div>
  </div>
  {#if error}<div class="card empty"><strong>Couldn't load your work</strong>{error}<br /><br /><button class="btn sm" onclick={load}><Icon name="refresh" size={13} />Retry</button></div>
  {:else if !d}<div class="skeleton" style="height:300px"></div>
  {:else if !d.swcis.length}<div class="card empty"><strong>You aren't the lead or delegate of any SWCI yet</strong>An admin or risk lead can add you under Administration → SWCIs.</div>
  {:else}
    <div class="nums">
      {#each tiles as x (x.icon)}<button class="card" class:nil={!x.n} class:on={x.on} aria-pressed={x.on} style="--c:{x.c}" onclick={x.go}><span class="ic"><Icon name={x.icon} size={16} /></span><span><b>{x.n}</b><span>{x.label}</span></span></button>{/each}
    </div>
    {#if scores?.items.length}<MyScores d={scores} onopen={(id) => (scoreId = id)} ongrade={showScores} />{/if}

    <div class="bar">
      <div class="vt" use:glide role="group" aria-label="View">{#each [['todo', 'To do', todo.length, 'list'], ['waiting', 'With the risk team', all.waiting.length, 'clock'], ['done', 'Done', done.length, 'check'], ['swcis', 'My SWCIs', d.swcis.length, 'grid']] as [k, label, n, icon]}<button class:on={view === k} aria-pressed={view === k} onclick={() => show(k as View)}><Icon name={String(icon)} size={15} />{label}<em>{n}</em></button>{/each}</div>
      <div class="flt">
        <div class="find"><SearchBox size="sm" bind:value={q} placeholder={view === 'swcis' ? 'Find a SWCI or person…' : 'Find an item…'} ariaLabel="Find" /></div>
        {#if swcis.length > 1 && view !== 'swcis'}<FilterMenu label="SWCI" options={swcis} bind:selected={swci} />{/if}
        {#if inis.length > 1 && view !== 'swcis'}<FilterMenu label="Initiative" options={inis} bind:selected={from} />{/if}
        {#if filtered && view !== 'swcis'}<button class="btn ghost sm" onclick={clear}><Icon name="x" size={13} />Clear</button>{/if}
      </div>
    </div>
    {#if view !== 'swcis'}<div class="fchips row1 cb">
      {#if view === 'todo'}<button class:on={when === 'all' && !blocked} aria-pressed={when === 'all' && !blocked} onclick={() => show('todo')}>Any date</button>{#each WHEN as [k, label]}{@const n = all.todo.filter((w) => bucket(w) === k).length}<button style="--c:{n || when === k ? DOT[k] : 'var(--border-3)'}" class:on={when === k} aria-pressed={when === k} disabled={!n && when !== k} onclick={() => show('todo', when === k ? 'all' : k)}>{label}<em>{n}</em></button>{/each}
      {:else if view === 'done'}{#each PERIODS as p}<button class:on={days === p} aria-pressed={days === p} onclick={() => (days = p)}>Last {p} days<em>{all.done.filter((w) => inDays(w, p)).length}</em></button>{/each}{/if}
      {#if hasCover}<span class="small" use:glide role="group" aria-label="Assigned to">{#each [['all', 'Everyone'], ['me', 'Me'], ['cover', 'Colleagues']] as [k, label]}<button class:on={who === k} aria-pressed={who === k} onclick={() => (who = k as Who)}>{label}</button>{/each}</span>{/if}
    </div>{/if}

    {#if view === 'todo'}
      {#each groups as g (g.key)}
        <section class="card"><div class="card-head"><h3 class:late={g.late}>{g.label}</h3><span class="muted small">{g.items.length}</span></div>{@render list(g.items.slice(0, cap))}{@render more(g.items.length)}</section>
      {/each}
      {#if cover.length}<section class="card"><div class="card-head"><h3>Assigned to your colleagues</h3><span class="muted small">{cover.length} · you can step in</span></div>{@render list(cover.slice(0, cap))}{@render more(cover.length)}</section>{/if}
      {#if !groups.length && !cover.length}{@render none(filtered || when !== 'all' || blocked, 'Nothing to do right now.', 'You’ll see new items here as soon as the risk team prioritises them.')}{/if}
    {:else if view === 'waiting'}
      {#each waits as g (g.label)}<section class="card"><div class="card-head"><h3>{g.label}</h3><span class="muted small">{g.items.length}</span></div>{@render list(g.items.slice(0, cap))}{@render more(g.items.length)}</section>
      {:else}{@render none(filtered, 'Nothing is waiting for the risk team.', 'Items you report as completed come here until they are signed off and verified.')}{/each}
    {:else if view === 'swcis'}
      {#if d.swcis.length > 1}<div class="fchips row1 cb">{#if scores?.items.length}<button class:on={!grade} aria-pressed={!grade} onclick={() => (grade = '')}>All</button>{#each gradeChips as x (x.g)}<button style="--c:{GRADE[x.g] ?? 'var(--text-4)'}" class:on={grade === x.g} aria-pressed={grade === x.g} onclick={() => (grade = grade === x.g ? '' : x.g)}>{x.g === 'none' ? 'Not enough due yet' : `Grade ${x.g}`}<em>{x.n}</em></button>{/each}
        <span class="small" use:glide role="group" aria-label="Order">{#each [['urgent', 'Most urgent'], ['score', 'Lowest score']] as [k, label]}<button class:on={order === k} aria-pressed={order === k} onclick={() => (order = k as 'urgent' | 'score')}>{label}</button>{/each}</span>{/if}</div>{/if}
      {#if rows.length}<section class="card sc">
        <div class="sr sh" aria-hidden="true"><span>SWCI</span><span>You are</span><span>Lead and delegates</span><span>To do</span><span>Overdue</span><span>Blocked</span><span>Risk team</span><span>Done 90 d</span><span>Next due</span><span>Score</span></div>
        {#each rows.slice(0, cap) as s (s.id)}{@const others = s.people.filter((p) => !p.is_default)}
          <div class="sr"><button class="nm" onclick={() => goTo(s.id, 'todo')} title="Show its work"><b>{s.swci}</b><span>{s.name}</span></button><span class="rl" class:ld={s.role === 'lead'}>{s.role === 'lead' ? 'Lead' : 'Delegate'}</span>
            <span class="pp" title={s.people.map((p) => p.display_name).join(', ')}><b>{s.people.find((p) => p.is_default)?.display_name ?? 'No lead'}</b>{#if others.length}, {others.map((p) => p.display_name).join(', ')}{/if}</span>
            {@render num(s.todo, 'To do', () => goTo(s.id, 'todo'))}{@render num(s.late, 'Overdue', () => goTo(s.id, 'todo', 'late'), 'bad')}{@render num(s.blocked, 'Blocked', () => goTo(s.id, 'todo', 'all', true), 'blk')}{@render num(s.waiting, 'Risk team', () => goTo(s.id, 'waiting'))}{@render num(s.done, 'Done', () => goTo(s.id, 'done'))}
            <span class="nx" class:late={!!s.next && s.next < today}>{s.next ? fmtDate(s.next) : '–'}</span>
            {#if scoreOf.get(s.id)}{@const x = scoreOf.get(s.id)!}<button class="sco" onclick={() => (scoreId = s.id)} title="{x.score === null ? `Not enough due yet: ${x.items} of ${scores!.period.min_items}` : `${x.items - x.late} of ${x.items} on time`}{x.previous !== null ? `, last quarter ${x.previous}` : ''}. Open to see why, or to comment"><ScoreMark score={x.score} grade={x.grade} change={x.score !== null && x.previous !== null ? x.score - x.previous : null} /></button>{:else}<span></span>{/if}</div>
        {/each}{@render more(rows.length)}</section>
      {:else}{@render none(true, '', '')}{/if}
    {:else}
      {#if done.length}<section class="card dn">
        <div class="dr dh" aria-hidden="true"><span></span><span>Item</span><span>SWCI</span><span>Initiative</span><span>Signed off by</span><span>Finished</span></div>
        {#each doneDays as [k, xs] (k)}{#each xs as w, i (w.id)}
          <button class="dr" class:first={i === 0} onclick={() => (openId = w.id)} title={w.note ? `${personName(w.assigned_by)}: ${w.note}` : undefined}>
            <span class="ok"><Icon name="check" size={12} /></span><b>{w.title}</b><span class="sw" title={w.application.name}>{w.application.swci}</span>
            <span class="in">{w.label}{!forMe(w) ? ` · for ${personName(w.assignee)}` : ''}</span><span class="by">{personName(w.signed_by)}</span>
            <time datetime={w.signed_at} title={new Date(w.signed_at!).toLocaleString('en-GB')}>{i === 0 ? dayName(k) : ''}</time></button>
        {/each}{/each}
      </section>
      {:else}{@render none(filtered, `Nothing finished in the last ${days} days.`, all.done.some((w) => !inDays(w, days)) ? 'There is older work: choose a longer period above.' : '')}{/if}
      {@render more(done.length)}
    {/if}
  {/if}
</div>

{#if scoreId !== null}<ScoreDialog id={scoreId} onclose={() => (scoreId = null)} />{/if}
{#if openId !== null}<WorkItemDialog id={openId} onclose={() => (openId = null)} onchanged={() => { load(); refreshInbox(); }} />{/if}

<style>
  .nums { display: grid; grid-template-columns: repeat(auto-fit, minmax(168px, 1fr)); gap: 10px; margin-bottom: 12px; } .nums .card { display: flex; align-items: center; gap: 12px; padding: 10px 14px; border: 0; color: var(--text-1); font: inherit; text-align: left; cursor: pointer; transition: transform .14s, background .14s; } .nums .card:hover { transform: translateY(-1px); } .nums .ic { flex: none; display: grid; place-items: center; width: 34px; height: 34px; border-radius: 11px; color: color-mix(in srgb, var(--c) 82%, var(--text-1)); background: color-mix(in srgb, var(--c) 14%, transparent); } .nums b { display: block; font-family: var(--font-display); font-size: 21px; font-weight: 640; letter-spacing: -.03em; line-height: 1.1; font-variant-numeric: tabular-nums; } .nums .card > span:last-child { line-height: 1.25; } .nums .card > span:last-child > span { color: var(--text-3); font-size: var(--text-md); } .nums .nil .ic { background: var(--wash); color: var(--text-4); } .nums .nil b { color: var(--text-4); } .nums .on, .nums .on:hover { background: var(--sel); } .nums .on b, .nums .on > span:last-child > span { color: var(--sel-fg); } .nums .on > span:last-child > span { opacity: .88; } .nums .on .ic { color: var(--sel-fg); background: color-mix(in srgb, var(--sel-fg) 18%, transparent); }
  .bar { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px 16px; margin: 2px 0 10px; } em { font-style: normal; font-size: 11.5px; opacity: .65; font-variant-numeric: tabular-nums; } .flt { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; } .find { display: flex; width: 230px; } .find > :global(*) { flex: 1; }
    .dn { padding: 6px 8px; } .dr { display: grid; grid-template-columns: 20px minmax(0, 1.6fr) 96px minmax(0, 1.2fr) minmax(0, 130px) 92px; align-items: center; gap: 12px; width: 100%; height: 34px; padding: 0 10px; border: 0; border-radius: 10px; background: none; color: var(--text-1); font: inherit; text-align: left; cursor: pointer; } .dr > * { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } button.dr:hover { background: var(--wash-2); } .dh { height: 28px; color: var(--text-4); font-size: var(--text-sm); cursor: default; } .dr b { font-weight: 570; } .ok { display: grid; place-items: center; width: 20px; height: 20px; border-radius: 50%; color: #1f8a5b; background: color-mix(in srgb, #1f9d6b 14%, transparent); } .sw { font-family: var(--font-mono); font-weight: 600; color: var(--accent); } .in, .by { color: var(--text-3); } .dr time { color: var(--text-2); font-weight: 600; text-align: right; } .dh span:last-child { text-align: right; }
  .sc { padding: 6px 8px; } .sr { display: grid; grid-template-columns: minmax(0, 1.5fr) 84px minmax(0, 1.3fr) repeat(5, 68px) 100px 122px; align-items: center; gap: 8px; min-height: 40px; padding: 0 10px; border-radius: 12px; } .sr:not(.sh):hover { background: var(--wash-2); } .sh { min-height: 30px; color: var(--text-4); font-size: var(--text-sm); } .sh span:nth-child(n + 4) { text-align: center; } .sh span:last-child { text-align: right; } .nm { display: flex; align-items: baseline; gap: 10px; min-width: 0; padding: 8px 0; border: 0; background: none; color: var(--text-1); font: inherit; text-align: left; cursor: pointer; } .nm b { flex: none; font-family: var(--font-mono); color: var(--accent); font-weight: 600; } .nm span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } .nm:hover span { text-decoration: underline; } .rl { justify-self: start; padding: 2px 10px; border-radius: 999px; background: var(--wash); color: var(--text-3); font-size: 11.5px; font-weight: 620; } .rl.ld { background: var(--sel); color: var(--sel-fg); } .pp { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--text-3); } .pp b { font-weight: 600; color: var(--text-1); } .nu { justify-self: center; min-width: 34px; padding: 4px 9px; border: 0; border-radius: 9px; background: none; color: var(--text-1); font: inherit; font-weight: 650; text-align: center; font-variant-numeric: tabular-nums; cursor: pointer; } button.nu:hover { background: var(--sel); color: var(--sel-fg); } .nu.z { color: var(--text-4); cursor: default; } .nu.bad { color: var(--error); } .nu.blk { color: #d9480f; } .nx { text-align: right; color: var(--text-2); white-space: nowrap; } .nx.late { color: var(--error); font-weight: 600; }
  .sco { justify-self: end; padding: 3px 8px; border: 0; border-radius: 10px; background: none; color: inherit; font: inherit; cursor: pointer; } .sco:hover { background: var(--wash); }
  .cb { margin-bottom: 12px; }
  section { margin-bottom: 14px; padding-bottom: 8px; } section .card-head { padding-bottom: 8px !important; } h3.late { color: var(--error); } .none { display: flex; align-items: center; gap: 16px; padding: 26px 20px 18px; color: var(--text-3); } .none b { color: var(--text-1); } .none .btn { margin-left: auto; } .nic { flex: none; display: grid; place-items: center; width: 34px; height: 34px; border-radius: 11px; background: var(--wash); } .mr { display: flex; margin: 4px auto 8px; }
  @media (max-width: 1100px) { .sr { grid-template-columns: minmax(0, 1.5fr) 84px repeat(5, 54px) 92px 116px; } .pp, .sh span:nth-child(3) { display: none; } }
  @media (max-width: 760px) { .sr.sh, .sr .nx, .sr .nu.z { display: none; } .sr { display: flex; flex-wrap: wrap; gap: 2px 6px; padding: 8px 10px; } .nm { flex: 1 1 calc(100% - 100px); padding: 2px 0; } .sr .nu { padding: 3px 10px; background: var(--wash); } .nu::before { content: attr(data-l) ' '; font-weight: 500; } }
  @media (max-width: 860px) { .dr { grid-template-columns: 20px minmax(0, 1fr) 92px 82px; gap: 10px; } .in, .by, .dh span:nth-child(4), .dh span:nth-child(5) { display: none; } }
  @media (max-width: 560px) { .dr { grid-template-columns: 20px minmax(0, 1fr) auto; height: 46px; gap: 0 10px; grid-template-areas: "o t d" "o s d"; } .dr .ok { grid-area: o; } .dr b { grid-area: t; align-self: end; } .dr .sw { grid-area: s; align-self: start; font-size: var(--text-sm); } .dr time { grid-area: d; } .dh { display: none; } .nums { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; } .nums .card { gap: 10px; padding: 12px; } .find { width: 100%; } .flt { width: 100%; } }
</style>

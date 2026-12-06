<script lang="ts" module>
  // Screen names for routes (the server records the route; ?tab= shows which tab).
  export const SCREENS: Record<string, string> = {
    '/': 'Control Tower', '/explorer': 'Explorer', '/work': 'Priorities', '/work/[id]': 'SWCI work', '/initiatives': 'Initiatives',
    '/initiatives/[id]': 'Initiative', '/initiatives/templates': 'Initiative templates', '/team': 'Team', '/scorecard': 'Scorecard',
    '/my': 'My work', '/inbox': 'Inbox', '/reports': 'Reports', '/admin': 'Administration', '/crews': 'Crews', '/streams': 'Streams',
    '/streams/[id]': 'Stream', '/teams': 'Teams', '/applications': 'Applications', '/applications/[id]': 'Application', '/help': 'Help',
    '/risks': 'Risks', '/risks/[id]': 'Risk', '/risks/import': 'Risk import', '/r/[key]': 'Risk link',
  };
  // Screens everyone can reach: listed even when nobody opened them, so unused ones stand out.
  export const MAIN = ['/', '/explorer', '/work', '/initiatives', '/team', '/scorecard', '/my', '/inbox', '/reports', '/admin', '/help'];
  export function screenName(s: string | null | undefined): string {
    if (!s) return 'Unknown';
    const [route, q] = s.split('?');
    const base = SCREENS[route] ?? route.replace(/^\//, '').replace(/\[(\w+)\]/g, '…').replace(/\//g, ' › ') ?? s;
    const tab = q?.startsWith('tab=') ? q.slice(4).replace(/[-_]/g, ' ') : '';
    return tab ? `${base} › ${tab}` : base;
  }
</script>

<script lang="ts">
  // Administration > Usage: who is on Lego now, who uses it and how much, where they go and which features they use.
  import Chart, { type ChartTheme } from './Chart.svelte';
  import DataGrid from './DataGrid.svelte';
  import Icon from './Icon.svelte';
  import UsagePerson from './UsagePerson.svelte';
  import { api, ApiError } from '$lib/api';
  import { avatarColor, initials } from '$lib/avatar';
  import { glide } from '$lib/glide';
  import { ago, fmtDate, fmtDateTime } from '$lib/format';
  import type { GridColumn } from '$lib/grid';
  import type { MenuItem } from '$lib/menu.svelte';

  interface Person { user_id: string; display_name: string; role: string | null; active: boolean; online: boolean; screen: string | null;
    last_seen: string | null; last_signin: string | null; first_seen: string | null; minutes: number; days_active: number; views: number;
    features: number; changes: number; daily: number[] }
  interface Online { user_id: string; display_name: string; role: string | null; screen: string | null; last_at: string; since: string | null }
  interface Screen { screen: string; views: number; minutes: number; people: number; last: string | null }
  interface Feature { name: string; kind: string; uses: number; people: number; last: string | null }
  interface Report { days: number; day_keys: string[]; as_of: string;
    summary: { online: number; today: number; active: number; people: number; minutes: number; per_person: number; views: number; features: number; changes: number };
    online: Online[]; users: Person[]; by_day: { day: string; people: number; minutes: number; views: number }[]; heat: number[][];
    screens: Screen[]; features: Feature[] }

  const PERIODS: [number, string][] = [[1, 'Today'], [7, '7 days'], [30, '30 days'], [90, '90 days']];
  let days = $state(30);
  let d = $state<Report | null>(null);
  let error = $state('');
  let view = $state<'people' | 'screens' | 'features'>('people');
  let who = $state<Person | null>(null);
  const tz = new Date().getTimezoneOffset();

  let seq = 0;
  async function load() {
    const n = ++seq;
    try {
      const r = await api.get<Report>(`/api/v1/admin/usage?days=${days}&tz=${tz}`);
      if (n === seq) { d = r; error = ''; }
    } catch (e) { if (n === seq) error = e instanceof ApiError ? e.message : String(e); }
  }
  $effect(() => { void days; load(); });
  // Who is online changes by the minute: refresh while the screen is open and visible.
  $effect(() => {
    const t = setInterval(() => { if (document.visibilityState === 'visible') load(); }, 60_000);
    return () => clearInterval(t);
  });

  const hrs = (m: number) => (m >= 60 ? `${(m / 60).toFixed(m >= 600 ? 0 : 1)} h` : `${m} min`);
  const ROLE: Record<string, string> = { admin: 'Admin', user: 'User', risk_member: 'Risk team', crew: 'Crew', swci_lead: 'SWCI lead' };
  const role = (r: string | null) => (r ? ROLE[r] ?? r.replace(/_/g, ' ') : '');
  const status = (p: Person) => (p.online ? 'Online' : !p.last_seen ? 'Never' : (Date.now() - Date.parse(p.last_seen)) < 86400e3 * 7 ? 'This week' : 'Away');
  const STATUS_C: Record<string, string> = { Online: '#1f9d6b', 'This week': '#2c6bd6', Away: '#a0a7b4', Never: '#c4501c' };

  // ── charts ───────────────────────────────────────────────────────
  const BLUE = '#2c6bd6';
  const dayOpt = $derived((t: ChartTheme) => {
    const b = d?.by_day ?? [];
    return {
      grid: { left: 2, right: 2, top: 10, bottom: 0, containLabel: true },
      tooltip: { trigger: 'axis', axisPointer: { type: 'line', lineStyle: { color: t.grid } }, formatter: (p: any[]) => { const x = b[p[0].dataIndex]; return `<b>${fmtDate(x.day)}</b><br/>${x.people} ${x.people === 1 ? 'person' : 'people'} · ${hrs(x.minutes)} · ${x.views} screens`; } },
      xAxis: { type: 'category', boundaryGap: false, data: b.map((x) => fmtDate(x.day).replace(/,? \d{4}$/, '')), axisTick: { show: false }, axisLine: { show: false }, axisLabel: { color: t.muted, fontSize: 10, hideOverlap: true } },
      yAxis: { type: 'value', minInterval: 1, splitNumber: 3, splitLine: { lineStyle: { color: t.grid, type: [3, 4] } }, axisLabel: { color: t.muted, fontSize: 10 } },
      series: [{ name: 'People', type: 'line', smooth: 0.35, symbol: 'circle', symbolSize: 7, showSymbol: false, lineStyle: { width: 2, color: BLUE },
        itemStyle: { color: BLUE, borderColor: t.bg, borderWidth: 2 }, areaStyle: { color: BLUE, opacity: 0.1 }, emphasis: { focus: 'none' }, data: b.map((x) => x.people) }],
    };
  });
  const WD = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
  const heatMax = $derived(Math.max(1, ...(d?.heat ?? []).flat()));
  const heatOpt = $derived((t: ChartTheme) => ({
    grid: { left: 34, right: 4, top: 2, bottom: 18 },
    tooltip: { formatter: (p: any) => `<b>${WD[p.value[1]]} ${String(p.value[0]).padStart(2, '0')}:00</b><br/>${hrs(p.value[2])} of use` },
    xAxis: { type: 'category', data: Array.from({ length: 24 }, (_, h) => String(h).padStart(2, '0')), axisTick: { show: false }, axisLine: { show: false },
      axisLabel: { color: t.muted, fontSize: 9, interval: 5 }, splitArea: { show: false } },
    yAxis: { type: 'category', data: WD, inverse: true, axisTick: { show: false }, axisLine: { show: false }, axisLabel: { color: t.muted, fontSize: 10 } },
    visualMap: { show: false, min: 0, max: heatMax, inRange: { color: [t.grid, '#a9c4f0', BLUE] } },
    series: [{ type: 'heatmap', data: (d?.heat ?? []).flatMap((row, wd) => row.map((v, h) => [h, wd, v])),
      itemStyle: { borderColor: t.bg, borderWidth: 2.5, borderRadius: 4 }, emphasis: { itemStyle: { borderColor: t.text, borderWidth: 1.5 } } }],
  }));
  // The busiest times, said in words above the heatmap.
  const peaks = $derived.by(() => {
    const h = d?.heat ?? [];
    if (!h.some((r) => r.some(Boolean))) return null;
    let best = [0, 0, -1];
    h.forEach((row, wd) => row.forEach((v, hr) => { if (v > best[2]) best = [wd, hr, v]; }));
    const byDay = h.map((r) => r.reduce((a, b) => a + b, 0)), byHour = Array.from({ length: 24 }, (_, hr) => h.reduce((a, r) => a + r[hr], 0));
    const tot = byDay.reduce((a, b) => a + b, 0), work = h.slice(0, 5).reduce((a, r) => a + r.slice(8, 18).reduce((x, y) => x + y, 0), 0);
    const pad = (n: number) => String(n).padStart(2, '0');
    return { slot: `${WD[best[0]]} ${pad(best[1])}:00`, day: WD[byDay.indexOf(Math.max(...byDay))], hour: `${pad(byHour.indexOf(Math.max(...byHour)))}:00`, office: Math.round(100 * work / Math.max(1, tot)) };
  });

  // ── grids ────────────────────────────────────────────────────────
  // A small area line of active minutes per day (0..100 wide, 0..20 high).
  function sparkPath(xs: number[], close = false): string {
    if (!xs.length) return '';
    const m = Math.max(1, ...xs), n = Math.max(1, xs.length - 1);
    const pts = xs.map((v, i) => [(i / n) * 100, 19 - (v / m) * 17]);
    const line = pts.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(1)},${y.toFixed(1)}`).join(' ');
    return close ? `${line} L100,20 L0,20 Z` : line;
  }
  const peopleCols: GridColumn<Person>[] = [
    { key: 'display_name', label: 'Person', width: 210 },
    { key: 'status', label: 'Status', width: 116, value: (p) => ['Online', 'This week', 'Away', 'Never'].indexOf(status(p)), text: status },
    { key: 'role', label: 'Role', width: 100, text: (p) => role(p.role) },
    { key: 'last_seen', label: 'Last seen', width: 118, value: (p) => p.last_seen ?? '', text: (p) => (p.online ? 'now' : p.last_seen ? ago(p.last_seen) : 'never') },
    { key: 'last_signin', label: 'Last sign-in', width: 150, value: (p) => p.last_signin ?? '', text: (p) => (p.last_signin ? fmtDateTime(p.last_signin) : '') },
    { key: 'minutes', label: 'Time', width: 84, align: 'right', text: (p) => (p.minutes ? hrs(p.minutes) : '') },
    { key: 'trend', label: 'Each day', width: 130, sortable: false, filterable: false, text: (p) => p.daily.join(' ') },
    { key: 'days_active', label: 'Days active', width: 96, align: 'right' },
    { key: 'views', label: 'Screens', width: 80, align: 'right' },
    { key: 'features', label: 'Features', width: 84, align: 'right' },
    { key: 'changes', label: 'Changes', width: 84, align: 'right' },
    { key: 'screen', label: 'On now', width: 170, value: (p) => (p.online ? screenName(p.screen) : ''), text: (p) => (p.online ? screenName(p.screen) : '') },
    { key: 'first_seen', label: 'First seen', width: 118, value: (p) => p.first_seen ?? '', text: (p) => (p.first_seen ? fmtDate(p.first_seen) : '') },
  ];
  const screens = $derived.by(() => {
    const got = new Map((d?.screens ?? []).map((s) => [s.screen, s]));
    // A main screen counts as used when it, or any of its tabs (/work?tab=…), was opened.
    const keys = [...got.keys()];
    for (const s of MAIN) if (!keys.some((k) => k === s || k.startsWith(s + '?'))) got.set(s, { screen: s, views: 0, minutes: 0, people: 0, last: null });
    return [...got.values()];
  });
  const maxScreen = $derived(Math.max(1, ...screens.map((s) => s.minutes)));
  const screenCols: GridColumn<Screen>[] = [
    { key: 'name', label: 'Screen', width: 240, value: (s) => screenName(s.screen) },
    { key: 'minutes', label: 'Time', width: 200, text: (s) => hrs(s.minutes) },
    { key: 'views', label: 'Opened', width: 90, align: 'right' },
    { key: 'people', label: 'People', width: 90, align: 'right' },
    { key: 'share', label: 'Of active people', width: 130, align: 'right', value: (s) => s.people / Math.max(1, d?.summary.active ?? 1), text: (s) => `${Math.round(100 * s.people / Math.max(1, d?.summary.active ?? 1))}%` },
    { key: 'last', label: 'Last used', width: 130, value: (s) => s.last ?? '', text: (s) => (s.last ? ago(s.last) : 'not in this period') },
    { key: 'screen', label: 'Route', width: 220 },
  ];
  const featCols: GridColumn<Feature>[] = [
    { key: 'name', label: 'Feature', width: 360, text: (f) => f.name.split(' · ').slice(1).join(' · ') || f.name },
    { key: 'kind', label: 'Kind', width: 100 },
    { key: 'uses', label: 'Uses', width: 90, align: 'right' },
    { key: 'people', label: 'People', width: 90, align: 'right' },
    { key: 'share', label: 'Of active people', width: 130, align: 'right', value: (f) => f.people / Math.max(1, d?.summary.active ?? 1), text: (f) => `${Math.round(100 * f.people / Math.max(1, d?.summary.active ?? 1))}%` },
    { key: 'last', label: 'Last used', width: 130, value: (f) => f.last ?? '', text: (f) => (f.last ? ago(f.last) : '') },
  ];
  const KIND_C: Record<string, string> = { Dialog: '#2c6bd6', Menu: '#7c4dcc', Grid: '#0f766e', Change: '#a86b00' };
  const personMenu = (p: Person): MenuItem[] => [{ label: 'Open their usage', icon: 'eye', act: () => (who = p) }];
  const periodName = $derived(PERIODS.find(([n]) => n === days)?.[1].toLowerCase() ?? '');
</script>

<div class="us">
  <div class="head">
    <div>
      <h2>Usage</h2>
      <p class="muted">Who is on Lego, how much they use it, where they go and which features they use. Time counts active minutes: the tab was open and in use.</p>
    </div>
    <div class="seg" use:glide role="group" aria-label="Period">
      {#each PERIODS as [n, l]}<button type="button" class:on={days === n} aria-pressed={days === n} onclick={() => (days = n)}>{l}</button>{/each}
    </div>
    <button class="btn ghost sm" onclick={load} title="Refresh" aria-label="Refresh"><Icon name="refresh" size={14} /></button>
  </div>

  {#if error}<div class="card empty"><strong>Couldn't load usage</strong>{error}<button class="btn sm" onclick={load}>Retry</button></div>
  {:else if !d}<div class="kpis">{#each Array(5) as _}<div class="skeleton"></div>{/each}</div><div class="skeleton" style="height:360px;margin-top:10px"></div>
  {:else}
    <div class="stats">
      <div class="stat card" class:live={d.summary.online > 0} title="Active in the last 5 minutes"><span>Online now</span><b>{d.summary.online}</b></div>
      <div class="stat card" title="Of {d.summary.people} people"><span>Active today</span><b>{d.summary.today}</b></div>
      <div class="stat card" title="{Math.round(100 * d.summary.active / Math.max(1, d.summary.people))}% of everyone"><span>Active · {periodName}</span><b>{d.summary.active}</b></div>
      <div class="stat card" title="{hrs(d.summary.per_person)} per active person"><span>Time · {periodName}</span><b>{hrs(d.summary.minutes)}</b></div>
      <div class="stat card"><span>Screens opened</span><b>{d.summary.views}</b></div>
      <div class="stat card"><span>Features used</span><b>{d.summary.features}</b></div>
      <div class="stat card"><span>Changes</span><b>{d.summary.changes}</b></div>
    </div>

    <div class="row2">
      <section class="card on">
        <h3><i class="dot"></i>Online now <small>{d.online.length}</small></h3>
        {#if d.online.length}
          <ul>{#each d.online as o (o.user_id)}{@const p = d.users.find((u) => u.user_id === o.user_id)}
            <li><button onclick={() => p && (who = p)}><span class="av on" style="--c:{avatarColor(o.user_id)}">{initials(o.display_name)}</span>
              <span class="nm"><b>{o.display_name}</b><small>{role(o.role)}{o.since ? ` · since ${new Date(o.since).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}` : ''}</small></span>
              <span class="where">{screenName(o.screen)}</span></button></li>{/each}</ul>
        {:else}<p class="muted none">Nobody right now. People show here while Lego is open and in use.</p>{/if}
      </section>
      <section class="card">
        <h3>Active people each day</h3>
        {#if d.by_day.some((x) => x.people)}<Chart option={dayOpt} height={180} />{:else}<p class="muted none">No use recorded in this period yet.</p>{/if}
      </section>
      <section class="card">
        <h3>When people use Lego <small>your time</small></h3>
        {#if peaks}<div class="peaks"><span title="The busiest hour of the week"><i>Peak</i>{peaks.slot}</span><span><i>Busiest day</i>{peaks.day}</span><span title="Mon–Fri, 08:00–18:00"><i>Office hours</i>{peaks.office}%</span></div>{/if}
        {#if d.heat.some((r) => r.some(Boolean))}<Chart option={heatOpt} height={180} />{:else}<p class="muted none">No active time recorded in this period yet.</p>{/if}
      </section>
    </div>

    <div class="tabs">
      <div class="seg" use:glide role="tablist" aria-label="Show">
        <button type="button" role="tab" class:on={view === 'people'} aria-selected={view === 'people'} onclick={() => (view = 'people')}><Icon name="user" size={13} />People <b>{d.users.length}</b></button>
        <button type="button" role="tab" class:on={view === 'screens'} aria-selected={view === 'screens'} onclick={() => (view = 'screens')}><Icon name="grid" size={13} />Screens <b>{screens.length}</b></button>
        <button type="button" role="tab" class:on={view === 'features'} aria-selected={view === 'features'} onclick={() => (view = 'features')}><Icon name="layers" size={13} />Features <b>{d.features.length}</b></button>
      </div>
      <span class="muted small">{view === 'people' ? 'Click a name for their usage: visits, screens and features.' : view === 'screens' ? 'Main screens nobody opened are listed too.' : 'Dialogs, right-click actions, grid copies and exports, and changes from the audit log.'}</span>
    </div>

    {#if view === 'people'}
      <DataGrid rows={d.users} columns={peopleCols} rowKey={(p) => p.user_id} storageKey="usage-people" exportName="lego-usage-people" title="Usage · people" height="min(62vh, 620px)"
        onrowopen={(p) => (who = p)} rowMenu={personMenu}>
        {#snippet cell(p: Person, c: GridColumn<Person>)}
          {#if c.key === 'display_name'}<button class="pn" title="Open {p.display_name}'s usage: visits, screens, features" onclick={(e) => { e.stopPropagation(); who = p; }}><span class="av sm" class:on={p.online} style="--c:{avatarColor(p.user_id)}">{initials(p.display_name)}</span><b>{p.display_name}</b><small class="muted">{p.user_id}</small><span class="go"><Icon name="chevronRight" size={12} /></span></button>
          {:else if c.key === 'status'}<span class="st" style="--c:{STATUS_C[status(p)]}"><i></i>{status(p)}</span>
          {:else if c.key === 'trend'}{#if p.minutes}<svg class="spark" viewBox="0 0 100 20" preserveAspectRatio="none" style="--c:{avatarColor(p.user_id)}" aria-label="Active minutes each day"><path class="a" d={sparkPath(p.daily, true)} /><path class="l" d={sparkPath(p.daily)} /></svg>{:else}<span class="muted">–</span>{/if}
          {:else if c.key === 'minutes'}{#if p.minutes}<b>{hrs(p.minutes)}</b>{:else}<span class="muted">–</span>{/if}
          {:else if c.key === 'screen'}{#if p.online}<span class="now">{screenName(p.screen)}</span>{/if}
          {:else}{c.text ? c.text(p) : (p as any)[c.key] ?? ''}{/if}
        {/snippet}
      </DataGrid>
    {:else if view === 'screens'}
      <DataGrid rows={screens} columns={screenCols} rowKey={(s) => s.screen} storageKey="usage-screens" exportName="lego-usage-screens" title="Usage · screens" height="min(62vh, 620px)">
        {#snippet cell(s: Screen, c: GridColumn<Screen>)}
          {#if c.key === 'name'}<b class:unused={!s.views && !s.minutes}>{screenName(s.screen)}</b>{#if !s.views && !s.minutes}<span class="tag">Not used</span>{/if}
          {:else if c.key === 'minutes'}<span class="bar"><i style="width:{Math.round(100 * s.minutes / maxScreen)}%"></i><b>{s.minutes ? hrs(s.minutes) : '–'}</b></span>
          {:else if c.key === 'screen'}<span class="mono muted">{s.screen}</span>
          {:else}{c.text ? c.text(s) : (s as any)[c.key] ?? ''}{/if}
        {/snippet}
      </DataGrid>
    {:else}
      <DataGrid rows={d.features} columns={featCols} rowKey={(f) => f.name} storageKey="usage-features" exportName="lego-usage-features" title="Usage · features" height="min(62vh, 620px)">
        {#snippet cell(f: Feature, c: GridColumn<Feature>)}
          {#if c.key === 'kind'}<span class="st" style="--c:{KIND_C[f.kind] ?? '#64748b'}"><i></i>{f.kind}</span>
          {:else}{c.text ? c.text(f) : (f as any)[c.key] ?? ''}{/if}
        {/snippet}
        {#snippet empty()}<div class="empty"><strong>No features used in this period</strong>They show as people open dialogs, use right-click actions or copy and export grids.</div>{/snippet}
      </DataGrid>
    {/if}
  {/if}
</div>

{#if who}<UsagePerson person={who} {days} onclose={() => (who = null)} />{/if}

<style>
  .us { display: flex; flex-direction: column; gap: 12px; }
  .head { display: flex; align-items: flex-start; gap: 12px; flex-wrap: wrap; }
  .head > div:first-child { flex: 1; min-width: 260px; } .head h2 { margin: 0; font-size: 18px; } .head p { margin: 2px 0 0; font-size: var(--text-md); }
  .stat.live b { color: #1a7f57; }
  .row2 { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.25fr) minmax(0, 1.25fr); gap: 8px; }
  .card { padding: 12px 14px; } .card h3 { display: flex; align-items: baseline; gap: 7px; margin: 0 0 8px; font-size: var(--text-md); } .card h3 small { color: var(--text-4); font-weight: 500; }
  .none { margin: 18px 0; font-size: var(--text-md); text-align: center; }
  .dot { width: 8px; height: 8px; border-radius: 50%; background: #1f9d6b; align-self: center; }
  .on ul { margin: 0; padding: 0; list-style: none; display: flex; flex-direction: column; gap: 3px; max-height: 190px; overflow: auto; }
  .on li button { display: flex; align-items: center; gap: 9px; width: 100%; padding: 5px 6px; border: 0; border-radius: 9px; background: none; color: var(--text-1); font: inherit; text-align: left; cursor: pointer; }
  .on li button:hover { background: var(--sel); }
  .av { --c: #64748b; position: relative; display: grid; place-items: center; flex: none; width: 30px; height: 30px; border-radius: 50%; background: color-mix(in srgb, var(--c) 17%, var(--bg-elev)); color: color-mix(in srgb, var(--c) 82%, var(--text-1)); font-size: 11px; font-weight: 700; letter-spacing: .02em; box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--c) 22%, transparent); }
  .av.sm { width: 24px; height: 24px; font-size: 9.5px; }
  .av.on::after { content: ''; position: absolute; right: -1px; bottom: -1px; width: 9px; height: 9px; border-radius: 50%; background: #1f9d6b; box-shadow: 0 0 0 2px var(--bg-elev); }
  .av.sm.on::after { width: 7px; height: 7px; }
  .peaks { display: flex; flex-wrap: wrap; gap: 5px; margin: -2px 0 6px; } .peaks span { display: inline-flex; align-items: baseline; gap: 5px; height: 22px; padding: 0 8px; border-radius: 7px; background: var(--wash-2); font-size: var(--text-sm); font-weight: 650; font-variant-numeric: tabular-nums; line-height: 22px; } .peaks i { font-style: normal; font-weight: 500; color: var(--text-4); }
  .nm { flex: 1; min-width: 0; display: flex; flex-direction: column; } .nm b { font-size: var(--text-md); } .nm small { color: var(--text-4); font-size: var(--text-sm); }
  .where { flex: none; max-width: 45%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; padding: 2px 9px; border-radius: 999px; background: var(--wash); color: var(--text-2); font-size: var(--text-sm); }
  .tabs { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
  .tabs .seg button { display: inline-flex; align-items: center; gap: 6px; }
  .pn { display: inline-flex; align-items: center; gap: 7px; min-width: 0; max-width: 100%; padding: 2px 6px 2px 2px; margin-left: -2px; border: 0; border-radius: 8px; background: none; color: inherit; font: inherit; text-align: left; cursor: pointer; }
  .pn small { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } .pn b { white-space: nowrap; } .pn .go { display: grid; color: var(--text-4); opacity: 0; transition: opacity .12s; }
  .pn:hover { background: var(--sel); color: var(--sel-fg); } .pn:hover small, .pn:hover .go { color: var(--sel-fg); opacity: 1; } .pn:hover b { text-decoration: underline; text-underline-offset: 2px; }
  .st { display: inline-flex; align-items: center; gap: 6px; } .st i { width: 8px; height: 8px; border-radius: 50%; background: var(--c); }
  .spark { display: block; width: 100%; height: 20px; overflow: visible; } .spark .a { fill: var(--c); opacity: .14; } .spark .l { fill: none; stroke: var(--c); stroke-width: 1.6; vector-effect: non-scaling-stroke; stroke-linejoin: round; stroke-linecap: round; }
  .now { padding: 1px 8px; border-radius: 999px; background: color-mix(in srgb, #1f9d6b 13%, transparent); color: #1a7f57; font-size: var(--text-sm); }
  .bar { position: relative; display: flex; align-items: center; width: 100%; height: 20px; } .bar i { position: absolute; left: 0; top: 4px; bottom: 4px; border-radius: 4px; background: color-mix(in srgb, #2c6bd6 22%, transparent); }
  .bar b { position: relative; padding-left: 6px; font-weight: 600; }
  .unused { color: var(--text-3); font-weight: 500; } .tag { margin-left: 8px; padding: 1px 7px; border-radius: 999px; background: var(--warning-soft); color: var(--warning); font-size: 11px; font-weight: 650; }
  .empty { display: flex; flex-direction: column; align-items: center; gap: 6px; padding: 30px 16px; color: var(--text-3); text-align: center; } .empty strong { color: var(--text-1); }
  @media (max-width: 1100px) { .row2 { grid-template-columns: minmax(0, 1fr); } }
</style>

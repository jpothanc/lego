<script lang="ts">
  // One person's use of Lego: each visit (a browser tab's stay) with the screens in order, their screens and features, their changes.
  import Chart, { type ChartTheme } from './Chart.svelte';
  import Modal from './Modal.svelte';
  import { screenName } from './UsageAdmin.svelte';
  import { api, ApiError } from '$lib/api';
  import { avatarColor, initials } from '$lib/avatar';
  import { glide } from '$lib/glide';
  import { ago, fmtDate, fmtDateTime } from '$lib/format';

  interface Detail { user_id: string; display_name: string; role: string | null; last_seen: string | null; signins: string[]; minutes: number; days_active: number;
    day_keys: string[]; daily: number[]; heat: number[][]; visits: { start: string; end: string; minutes: number; screens: string[]; features: number }[];
    screens: { screen: string; views: number; minutes: number }[]; features: { name: string; uses: number }[]; changes: { at: string; what: string }[] }

  let { person, days, onclose }: { person: { user_id: string; display_name: string }; days: number; onclose: () => void } = $props();
  let d = $state<Detail | null>(null);
  let error = $state('');
  let tab = $state<'visits' | 'screens' | 'features' | 'changes'>('visits');
  $effect(() => {
    api.get<Detail>(`/api/v1/admin/usage/people/${encodeURIComponent(person.user_id)}?days=${days}&tz=${new Date().getTimezoneOffset()}`)
      .then((r) => { d = r; error = ''; }).catch((e) => (error = e instanceof ApiError ? e.message : String(e)));
  });
  // Their own colour, the one their avatar has everywhere, carries through their charts.
  const C = $derived(avatarColor(person.user_id));
  const alpha = (hex: string, a: number) => { const n = parseInt(hex.slice(1), 16); return `rgba(${n >> 16},${(n >> 8) & 255},${n & 255},${a})`; };
  const ROLE: Record<string, string> = { admin: 'Admin', user: 'User', risk_member: 'Risk team', crew: 'Crew', swci_lead: 'SWCI lead' };
  const hrs = (m: number) => (m >= 60 ? `${(m / 60).toFixed(1)} h` : `${m} min`);
  const span = (a: string, b: string) => Math.max(1, Math.round((Date.parse(b) - Date.parse(a)) / 60000));
  const time = (s: string) => new Date(s).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  const opt = $derived((t: ChartTheme) => ({
    grid: { left: 2, right: 2, top: 8, bottom: 0, containLabel: true },
    tooltip: { trigger: 'axis', axisPointer: { type: 'line', lineStyle: { color: t.grid } }, formatter: (p: any[]) => `<b>${fmtDate(d!.day_keys[p[0].dataIndex])}</b><br/>${hrs(p[0].value ?? 0)} active` },
    xAxis: { type: 'category', boundaryGap: false, data: (d?.day_keys ?? []).map((x) => fmtDate(x).replace(/,? \d{4}$/, '')), axisTick: { show: false }, axisLine: { show: false }, axisLabel: { color: t.muted, fontSize: 10, hideOverlap: true } },
    yAxis: { type: 'value', minInterval: 1, splitNumber: 3, splitLine: { lineStyle: { color: t.grid, type: [3, 4] } }, axisLabel: { color: t.muted, fontSize: 10 } },
    series: [{ name: 'Minutes', type: 'line', smooth: 0.35, showSymbol: false, symbolSize: 7, lineStyle: { width: 2, color: C }, itemStyle: { color: C, borderColor: t.bg, borderWidth: 2 },
      areaStyle: { color: C, opacity: 0.12 }, data: d?.daily ?? [] }],
  }));
  const WD = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
  const heatOpt = $derived((t: ChartTheme) => ({
    grid: { left: 30, right: 4, top: 2, bottom: 16 },
    tooltip: { formatter: (p: any) => `<b>${WD[p.value[1]]} ${String(p.value[0]).padStart(2, '0')}:00</b><br/>${hrs(p.value[2])} active` },
    xAxis: { type: 'category', data: Array.from({ length: 24 }, (_, h) => String(h).padStart(2, '0')), axisTick: { show: false }, axisLine: { show: false }, axisLabel: { color: t.muted, fontSize: 9, interval: 5 } },
    yAxis: { type: 'category', data: WD, inverse: true, axisTick: { show: false }, axisLine: { show: false }, axisLabel: { color: t.muted, fontSize: 9 } },
    visualMap: { show: false, min: 0, max: Math.max(1, ...(d?.heat ?? []).flat()), inRange: { color: [t.grid, alpha(C, 0.45), C] } },
    series: [{ type: 'heatmap', data: (d?.heat ?? []).flatMap((row, wd) => row.map((v, h) => [h, wd, v])), itemStyle: { borderColor: t.bg, borderWidth: 2.5, borderRadius: 4 }, emphasis: { itemStyle: { borderColor: t.text, borderWidth: 1.5 } } }],
  }));
  const peak = $derived.by(() => {
    const h = d?.heat ?? [];
    let best = [0, 0, 0];
    h.forEach((row, wd) => row.forEach((v, hr) => { if (v > best[2]) best = [wd, hr, v]; }));
    if (!best[2]) return null;
    const byDay = h.map((r) => r.reduce((a, b) => a + b, 0));
    return { slot: `${WD[best[0]]} ${String(best[1]).padStart(2, '0')}:00`, day: WD[byDay.indexOf(Math.max(...byDay))] };
  });
  const maxS = $derived(Math.max(1, ...(d?.screens ?? []).map((s) => s.minutes + s.views)));
  const maxF = $derived(Math.max(1, ...(d?.features ?? []).map((f) => f.uses)));
</script>

<Modal title="{person.display_name} · usage" feature="Usage · person" {onclose} width={940}>
  {#if error}<div class="empty"><strong>Couldn't load</strong>{error}</div>
  {:else if !d}<div class="skeleton" style="height:420px"></div>
  {:else}
    <div class="who" style="--c:{C}">
      <span class="av">{initials(d.display_name)}</span>
      <div><b>{d.display_name}</b><small>{d.user_id}{d.role ? ` · ${ROLE[d.role] ?? d.role}` : ''}{d.last_seen ? ` · seen ${ago(d.last_seen)}` : ' · never seen'}</small></div>
      {#if peak}<span class="pk" title="Their busiest hour of the week"><i>Usually here</i>{peak.slot}</span><span class="pk"><i>Busiest day</i>{peak.day}</span>{/if}
    </div>
    <div class="dense"><div class="stats">
      <div class="stat card"><span>Active</span><b>{hrs(d.minutes)}</b></div>
      <div class="stat card" title="Of {d.day_keys.length} days"><span>Days active</span><b>{d.days_active}</b></div>
      <div class="stat card"><span>Visits</span><b>{d.visits.length}</b></div>
      <div class="stat card"><span>Screens</span><b>{d.screens.length}</b></div>
      <div class="stat card"><span>Features used</span><b>{d.features.reduce((n, f) => n + f.uses, 0)}</b></div>
      <div class="stat card" title={d.last_seen ? fmtDateTime(d.last_seen) : ''}><span>Last seen</span><b>{d.last_seen ? ago(d.last_seen) : 'never'}</b></div>
      <div class="stat card"><span>Last sign-in</span><b>{d.signins[0] ? fmtDateTime(d.signins[0]) : '—'}</b></div>
    </div></div>
    {#if d.daily.some(Boolean)}<div class="charts">
      <section><h4>Active time each day</h4><Chart option={opt} height={130} /></section>
      <section><h4>When they use Lego <small>your time</small></h4><Chart option={heatOpt} height={130} /></section>
    </div>{/if}
    <div class="seg" use:glide role="tablist" aria-label="Show">
      <button type="button" role="tab" class:on={tab === 'visits'} aria-selected={tab === 'visits'} onclick={() => (tab = 'visits')}>Visits <b>{d.visits.length}</b></button>
      <button type="button" role="tab" class:on={tab === 'screens'} aria-selected={tab === 'screens'} onclick={() => (tab = 'screens')}>Screens <b>{d.screens.length}</b></button>
      <button type="button" role="tab" class:on={tab === 'features'} aria-selected={tab === 'features'} onclick={() => (tab = 'features')}>Features <b>{d.features.length}</b></button>
      <button type="button" role="tab" class:on={tab === 'changes'} aria-selected={tab === 'changes'} onclick={() => (tab = 'changes')}>Changes <b>{d.changes.length}</b></button>
    </div>
    <div class="list" style="--pc:{C}">
      {#if tab === 'visits'}
        {#each d.visits as v}
          <div class="vi"><div class="when"><b>{fmtDate(v.start)}</b><small>{time(v.start)}–{time(v.end)} · {span(v.start, v.end)} min open · {hrs(v.minutes)} active{v.features ? ` · ${v.features} features` : ''}</small></div>
            <div class="path">{#each v.screens as s, i}{#if i}<span class="ar">›</span>{/if}<span class="sc">{screenName(s)}</span>{/each}{#if !v.screens.length}<span class="muted">no screens recorded</span>{/if}</div></div>
        {:else}<p class="muted none">No visits in this period.</p>{/each}
      {:else if tab === 'screens'}
        {#each d.screens as s}<div class="br"><span class="lb">{screenName(s.screen)}</span><span class="bar"><i style="width:{Math.round(100 * (s.minutes + s.views) / maxS)}%"></i></span><span class="nb">{hrs(s.minutes)} · opened {s.views}×</span></div>
        {:else}<p class="muted none">No screens in this period.</p>{/each}
      {:else if tab === 'features'}
        {#each d.features as f}<div class="br"><span class="lb">{f.name}</span><span class="bar"><i style="width:{Math.round(100 * f.uses / maxF)}%"></i></span><span class="nb">{f.uses}×</span></div>
        {:else}<p class="muted none">No features used in this period.</p>{/each}
      {:else}
        {#each d.changes as c}<div class="br"><span class="lb">{c.what}</span><span class="nb">{fmtDateTime(c.at)}</span></div>
        {:else}<p class="muted none">No changes in this period.</p>{/each}
      {/if}
    </div>
  {/if}
  {#snippet footer()}<span class="spacer"></span><button class="btn" onclick={onclose}>Close</button>{/snippet}
</Modal>

<style>
  .who { display: flex; align-items: center; gap: 11px; margin: -4px 0 12px; flex-wrap: wrap; }
  .who > div { flex: 1; min-width: 180px; display: flex; flex-direction: column; } .who b { font-size: 15px; } .who small { color: var(--text-4); font-size: var(--text-sm); }
  .who .av { display: grid; place-items: center; width: 42px; height: 42px; border-radius: 50%; background: color-mix(in srgb, var(--c) 17%, var(--bg-elev)); color: color-mix(in srgb, var(--c) 82%, var(--text-1));
    box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--c) 24%, transparent); font-size: 14px; font-weight: 700; letter-spacing: .02em; }
  .pk { display: inline-flex; align-items: baseline; gap: 5px; height: 24px; padding: 0 9px; border-radius: 8px; background: color-mix(in srgb, var(--c) 10%, var(--wash-2)); font-size: var(--text-sm); font-weight: 650; line-height: 24px; }
  .pk i { font-style: normal; font-weight: 500; color: var(--text-4); }
  .charts { display: grid; grid-template-columns: minmax(0, 1.2fr) minmax(0, 1fr); gap: 10px; margin: 2px 0 10px; }
  .charts h4 { display: flex; gap: 6px; align-items: baseline; margin: 0 0 4px; font-size: var(--text-sm); color: var(--text-3); font-weight: 600; } .charts h4 small { color: var(--text-4); font-weight: 500; }
  @media (max-width: 760px) { .charts { grid-template-columns: minmax(0, 1fr); } }
  .list { display: flex; flex-direction: column; gap: 4px; max-height: 46vh; overflow: auto; margin-top: 10px; font-size: var(--text-md); }
  .vi { display: flex; flex-direction: column; gap: 5px; padding: 9px 12px; border-radius: 10px; background: var(--wash-2); }
  .when { display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap; } .when small { color: var(--text-3); font-size: var(--text-sm); }
  .path { display: flex; flex-wrap: wrap; align-items: center; gap: 4px; } .sc { padding: 1px 8px; border-radius: 999px; background: var(--bg-elev); font-size: var(--text-sm); } .ar { color: var(--text-4); }
  .br { display: grid; grid-template-columns: minmax(0, 1.4fr) minmax(0, 1fr) auto; align-items: center; gap: 12px; padding: 6px 10px; border-radius: 9px; background: var(--wash-2); }
  .lb { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } .nb { color: var(--text-3); font-size: var(--text-sm); font-variant-numeric: tabular-nums; white-space: nowrap; }
  .bar { height: 8px; border-radius: 6px; background: var(--bg-3); overflow: hidden; } .bar i { display: block; height: 100%; border-radius: 6px; background: var(--pc, #2c6bd6); }
  .none { text-align: center; margin: 24px 0; }
  .empty { display: flex; flex-direction: column; align-items: center; gap: 6px; padding: 40px 16px; color: var(--text-3); } .empty strong { color: var(--text-1); }
  .spacer { flex: 1; }
</style>

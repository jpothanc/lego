<script lang="ts">
  // Up to five SWCIs side by side: the trend, then the five parts.
  import { api } from '$lib/api';
  import Chart, { type ChartTheme } from './Chart.svelte';
  import Modal from './Modal.svelte';
  import ScoreMark from './ScoreMark.svelte';
  import { gradeColor, type ScoreDetail } from '$lib/score';

  let { ids, period, onopen, onclose }: { ids: number[]; period: string; onopen: (id: number) => void; onclose: () => void } = $props();
  let ds = $state<ScoreDetail[] | null>(null);
  let error = $state('');
  async function load() {
    try { ds = await Promise.all(ids.map((i) => api.get<ScoreDetail>(`/api/v1/scores/${i}?period=${period}`))); error = ''; } catch (e) { error = (e as Error).message; }
  }
  $effect(() => { load(); });
  const COLORS = ['#4f6bed', '#f2b632', '#2ea56f', '#e5484d', '#14b8a6'];
  const DASH = ['solid', 'dashed', 'dotted', 'solid', 'dashed'];
  const SYM = ['circle', 'rect', 'triangle', 'diamond', 'emptyCircle'];
  const opt = $derived((t: ChartTheme) => ({
    grid: { left: 4, right: 14, top: 34, bottom: 4, containLabel: true }, tooltip: { trigger: 'axis' },
    legend: { top: 0, left: 0, textStyle: { color: t.text, fontSize: 11 }, itemWidth: 22 },
    xAxis: { type: 'category', data: ds?.[0]?.trend.map((x) => x.label) ?? [], axisTick: { show: false }, axisLine: { lineStyle: { color: t.grid } }, axisLabel: { color: t.muted, fontSize: 10, hideOverlap: true } },
    yAxis: { type: 'value', min: 0, max: 100, interval: 25, axisLabel: { color: t.muted, fontSize: 10 }, splitLine: { lineStyle: { color: t.grid, type: 'dashed' } } },
    series: (ds ?? []).map((d, i) => ({ name: d.application.swci, type: 'line', symbol: SYM[i], symbolSize: 8, lineStyle: { width: 2, color: COLORS[i], type: DASH[i] }, itemStyle: { color: COLORS[i] }, data: d.trend.map((x) => x.score) })),
  }));
</script>

<Modal title="Compare {ids.length} SWCIs" {onclose} width={900}>
  {#if error}<div class="empty"><strong>Couldn't load the scores</strong>{error}<br /><br /><button class="btn sm" onclick={load}>Retry</button></div>
  {:else if !ds}<div class="skeleton" style="height:360px"></div>
  {:else}
    <Chart option={opt} height={230} />
    <div class="sc"><table><thead><tr><th class="l">{ds[0].period.label}{ds[0].period.running ? ' so far' : ''}</th>{#each ds as d}<th><button onclick={() => onopen(d.application.id)} title="Open the score">{d.application.swci}</button><small title={d.application.name}>{d.application.name}</small></th>{/each}</tr></thead>
      <tbody><tr><td class="l"><b>Score</b></td>{#each ds as d}<td><ScoreMark score={d.score} grade={d.grade} /></td>{/each}</tr>
        {#each ds[0].period.parts as p}<tr><td class="l">{p.label} <small>{p.weight}%</small></td>{#each ds as d}{@const v = d.parts[p.key]}<td><span style="color:{v === null || v === undefined ? 'var(--text-4)' : v < 60 ? gradeColor('D') : 'var(--text-1)'}">{v ?? '–'}</span></td>{/each}</tr>{/each}
        <tr><td class="l">Items on time</td>{#each ds as d}<td>{d.items ? `${d.items - d.late} of ${d.items}` : '–'}</td>{/each}</tr>
        <tr><td class="l">Lead now</td>{#each ds as d}<td class="p">{d.lead?.display_name ?? '–'}</td>{/each}</tr></tbody></table></div>
  {/if}
</Modal>

<style>
  .sc { overflow-x: auto; margin-top: 18px; } table { width: 100%; border-collapse: collapse; font-variant-numeric: tabular-nums; } th, td { height: 44px; padding: 0 10px; text-align: center; white-space: nowrap; } .l { text-align: left; }
  td { border-top: 1px solid var(--line-soft); } th button { border: 0; background: none; padding: 0; font-family: var(--font-mono); font-size: var(--text-id); font-weight: 650; color: var(--accent); cursor: pointer; } th small { display: block; max-width: 130px; margin: 0 auto; overflow: hidden; text-overflow: ellipsis; font-weight: 400; color: var(--text-4); } td small { color: var(--text-4); }
</style>

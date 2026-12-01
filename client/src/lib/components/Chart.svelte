<script module lang="ts">
  export interface ChartTheme { text: string; muted: string; grid: string; bg: string; accent: string; neutral: string; font: string; edge: string }
</script>

<script lang="ts">
  // ECharts wrapper: theme-aware (reads CSS tokens), resizes with its box,
  // and forwards clicks so tiles can drill down into the Explorer.
  import echarts, { type ECharts, type EChartsOption } from '$lib/echarts';
  import { onMount } from 'svelte';
  import { theme } from '$lib/session.svelte';

  let {
    option,
    height = 240,
    onpick
  }: { option: (t: ChartTheme) => Record<string, any>; height?: number; onpick?: (p: any) => void } = $props();

  let el: HTMLDivElement;
  let chart: ECharts | null = null;

  function tokens(): ChartTheme {
    const cs = getComputedStyle(document.documentElement);
    const v = (n: string) => cs.getPropertyValue(n).trim();
    return { text: v('--text-2'), muted: v('--text-4'), grid: v('--border-1'), bg: v('--bg-elev'),
             accent: v('--accent-strong'), neutral: v('--chart-neutral'), font: v('--font-sans'), edge: v('--chart-edge') };
  }

  function render() {
    if (!chart) return;
    const t = tokens();
    const base: EChartsOption = {
      textStyle: { fontFamily: t.font, color: t.text, fontSize: 11 },
      tooltip: { backgroundColor: t.bg, borderColor: t.grid, borderWidth: 1, padding: [10, 14], textStyle: { color: t.text, fontSize: 12 }, confine: true,
        extraCssText: 'border-radius:14px;box-shadow:0 18px 44px -12px rgba(10,12,22,.35)' },
      animationDuration: 650, animationEasing: 'cubicOut'
    };
    const o = option(t);
    // Shallow merge, except tooltip so per-chart triggers keep the themed box.
    const merged = { ...base, ...o, tooltip: { ...(base.tooltip as object), ...(o.tooltip ?? {}) } };
    chart.setOption(merged as EChartsOption, true);
  }

  onMount(() => {
    chart = echarts.init(el, undefined, { renderer: 'canvas' });
    chart.on('click', (p) => onpick?.(p));
    const ro = new ResizeObserver(() => chart?.resize());
    ro.observe(el);
    render();
    return () => { ro.disconnect(); chart?.dispose(); chart = null; };
  });

  $effect(() => {
    // re-render on option change or theme flip
    void theme.effective;
    // Built once here so that the data it reads is tracked; drawn after the theme has been applied.
    if (el) option(tokens());
    queueMicrotask(render);
  });
</script>

<div bind:this={el} class="chart" class:pickable={!!onpick} style="height:{height}px"></div>

<style>
  .chart { width: 100%; }
  .pickable :global(canvas) { cursor: pointer; }
</style>

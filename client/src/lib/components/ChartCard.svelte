<script lang="ts">
  // Dashboard chart card: a title, optional extras on the right, and the chart.
  import type { Snippet } from 'svelte';
  import Chart, { type ChartTheme } from './Chart.svelte';

  let { title, option, height = 240, onpick, loading = false, extra, cls = '' }:
    { title: string; option: (t: ChartTheme) => Record<string, any>; height?: number; onpick?: (p: any) => void;
      loading?: boolean; extra?: Snippet; cls?: string } = $props();
</script>

<div class="card {cls}">
  <div class="card-head">
    <h3>{title}</h3>
    {#if extra}<span class="row">{@render extra()}</span>{/if}
  </div>
  <div class="card-body">
    {#if loading}<div class="skeleton" style="height:{height}px"></div>
    {:else}<Chart {option} {height} {onpick} />{/if}
  </div>
</div>

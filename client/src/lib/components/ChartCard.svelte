<script lang="ts">
  // Dashboard chart card with a full-screen toggle. In full screen the chart
  // fills the window (ECharts resizes itself); Escape exits.
  import type { Snippet } from 'svelte';
  import Chart, { type ChartTheme } from './Chart.svelte';
  import Fullscreen from './Fullscreen.svelte';
  import Icon from './Icon.svelte';

  let { title, option, height = 240, onpick, loading = false, extra, cls = '' }:
    { title: string; option: (t: ChartTheme) => Record<string, any>; height?: number; onpick?: (p: any) => void;
      loading?: boolean; extra?: Snippet; cls?: string } = $props();

  let winH = $state(typeof window !== 'undefined' ? window.innerHeight : 800);
</script>

<svelte:window bind:innerHeight={winH} />

<div class="card {cls}">
  <Fullscreen {title}>
    {#snippet children(full, toggle)}
      {#if !full}
        <div class="card-head">
          <h3>{title}</h3>
          <span class="row">
            {#if extra}{@render extra()}{/if}
            <button class="btn ghost sm max" onclick={toggle} title="Full screen" aria-label="Show {title} full screen"><Icon name="maximize" size={14} /></button>
          </span>
        </div>
      {/if}
      <div class:card-body={!full}>
        {#if loading}<div class="skeleton" style="height:{height}px"></div>
        {:else}<Chart {option} height={full ? Math.max(320, winH - 110) : height} {onpick} />{/if}
      </div>
    {/snippet}
  </Fullscreen>
</div>

<style>
  .max { opacity: 0.55; }
  .card:hover .max, .max:focus-visible { opacity: 1; }
</style>

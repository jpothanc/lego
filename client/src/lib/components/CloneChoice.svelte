<script module lang="ts">
  export interface CloneData { rows: boolean; due: 'none' | 'keep' | 'year' }
  export const cloneBody = (v: CloneData) => (v.rows ? { with_data: true, due_dates: v.due } : {});
</script>

<script lang="ts">
  // What a clone takes along: only the columns, or the rows too (all not started again).
  import { api } from '$lib/api';
  import Icon from './Icon.svelte';
  import type { Items } from '$lib/schema';

  let { id, value = $bindable() }: { id: number; value: CloneData } = $props();
  let rows = $state<number | null>(null);
  $effect(() => { const i = id; api.get<Items>(`/api/v1/initiatives/${i}/items`).then((r) => { if (i === id) rows = r.total; }).catch(() => {}); });
  const DUE = [['none', 'Leave empty'], ['keep', 'Keep'], ['year', 'A year later']] as const;
</script>

<div class="two" role="radiogroup" aria-label="What to clone">
  <button type="button" role="radio" aria-checked={!value.rows} class:on={!value.rows} onclick={() => (value = { ...value, rows: false })}><span><Icon name="columns" size={17} /></span><b>Columns only</b><small>Same settings and columns, empty</small></button>
  <button type="button" role="radio" aria-checked={value.rows} class:on={value.rows} disabled={rows === 0} onclick={() => (value = { ...value, rows: true })}><span><Icon name="grid" size={17} /></span><b>With data</b><small>{rows === null ? 'And its rows' : rows ? `And its ${rows.toLocaleString()} row${rows === 1 ? '' : 's'}` : 'It has no rows'}</small></button>
</div>
{#if value.rows}<div class="due"><span>Due dates</span><div class="seg" role="group" aria-label="Due dates">{#each DUE as [k, label]}<button type="button" class:on={value.due === k} aria-pressed={value.due === k} onclick={() => (value = { ...value, due: k })}>{label}</button>{/each}</div></div>
  <p>Every row starts as not prioritised. Prioritised work, external checks and linked risks stay on the original. Date columns keep their values.</p>{/if}

<style>
  .two { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; } .two button { display: flex; flex-direction: column; align-items: flex-start; gap: 2px; padding: 14px; border: 0; border-radius: 16px; background: var(--wash-2); color: var(--text-1); font: inherit; text-align: left; cursor: pointer; transition: background .15s, box-shadow .15s; } .two button:hover:not(:disabled) { background: var(--wash); } .two button.on { box-shadow: inset 0 0 0 2px var(--mark); } .two button:disabled { opacity: .5; cursor: default; } .two span { color: var(--text-3); margin-bottom: 5px; } .on span { color: var(--accent); } .two small { color: var(--text-3); font-size: var(--text-sm); }
  .due { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; font-weight: 600; } .seg { display: inline-flex; padding: 3px; border-radius: 12px; background: var(--wash); } .seg button { padding: 5px 11px; border: 0; border-radius: 9px; background: none; color: var(--text-3); font: inherit; font-size: var(--text-md); font-weight: 600; cursor: pointer; } .seg .on { background: var(--bg-elev); color: var(--text-1); box-shadow: var(--shadow-sm); } p { margin: 0; color: var(--text-4); font-size: var(--text-sm); }
</style>

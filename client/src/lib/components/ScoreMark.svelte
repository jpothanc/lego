<script lang="ts">
  // A score and its grade; a dash when there is too little history to judge.
  import { gradeColor } from '$lib/score';
  let { score, grade, change = null, size = 'md' }: { score: number | null; grade: string | null; change?: number | null; size?: 'md' | 'lg' } = $props();
</script>

<span class="m {size}" style="--c:{gradeColor(grade)}">
  {#if score === null}<span class="no" title="Fewer than 3 items were due: not enough to judge">–</span>
  {:else}<b>{score}</b><em>{grade}</em>{#if change}<small class:up={change > 0} title="{change > 0 ? 'Up' : 'Down'} {Math.abs(change)} on the period before">{change > 0 ? '▲' : '▼'} {Math.abs(change)}</small>{/if}{/if}
</span>

<style>
  .m { display: inline-flex; align-items: center; gap: 8px; font-variant-numeric: tabular-nums; white-space: nowrap; }
  b { min-width: 28px; text-align: right; font-family: var(--font-display); font-size: 17px; font-weight: 680; color: var(--text-1); letter-spacing: -.01em; }
  em { display: grid; place-items: center; width: 25px; height: 25px; border-radius: 8px; font-style: normal; font-size: 13px; font-weight: 750; color: var(--c); background: color-mix(in srgb, var(--c) 14%, transparent); }
  small { font-size: var(--text-sm); font-weight: 650; color: var(--error); } small.up { color: var(--success); }
  .no { min-width: 28px; text-align: right; color: var(--text-4); }
  .lg b { font-size: 44px; letter-spacing: -.03em; line-height: 1; } .lg em { width: 40px; height: 40px; border-radius: 12px; font-size: 20px; } .lg { gap: 12px; }
</style>

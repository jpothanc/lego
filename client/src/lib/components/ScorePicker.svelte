<script lang="ts">
  // One click on a 5×5 grid sets likelihood and impact together.
  // Rows: likelihood 5 (top) → 1; columns: impact 1 → 5. Click the chosen cell again to clear.
  import { band, SCALE, scaleLabel, scaleWord } from '$lib/scoring';

  let {
    likelihood = $bindable(),
    impact = $bindable(),
    label = 'Score',
    hint = '',
    compare = null,
    size = 'md',
    error = '',
  }: {
    likelihood: number | null | undefined; impact: number | null | undefined; label?: string; hint?: string;
    compare?: { likelihood: number | null; impact: number | null } | null; size?: 'sm' | 'md'; error?: string;
  } = $props();

  const score = $derived(likelihood && impact ? likelihood * impact : null);
  const b = $derived(band(score));
  let hover = $state<{ l: number; i: number } | null>(null);

  function pick(l: number, i: number) {
    if (likelihood === l && impact === i) { likelihood = null; impact = null; return; }
    likelihood = l; impact = i;
  }
  function key(e: KeyboardEvent) {
    const l = likelihood ?? 3, i = impact ?? 3;
    const moves: Record<string, [number, number]> = { ArrowUp: [1, 0], ArrowDown: [-1, 0], ArrowLeft: [0, -1], ArrowRight: [0, 1] };
    const m = moves[e.key];
    if (m) {
      e.preventDefault();
      likelihood = Math.min(5, Math.max(1, l + m[0])); impact = Math.min(5, Math.max(1, i + m[1]));
    } else if (e.key === 'Delete' || e.key === 'Backspace') { likelihood = null; impact = null; }
  }
  const shown = $derived(hover ? { l: hover.l, i: hover.i } : likelihood && impact ? { l: likelihood, i: impact } : null);
</script>

<div class="sp {size}" class:invalid={!!error}>
  <div class="top">
    <span class="lbl">{label}</span>
    {#if shown}
      {@const s = shown.l * shown.i}
      <span class="val" style="--c:{band(s)?.color}">
        <b>{s}</b> {band(s)?.label}
        <span class="muted">· {scaleWord('likelihood', shown.l)} × {scaleWord('impact', shown.i)}</span>
      </span>
    {:else}
      <span class="muted small">Not scored</span>
    {/if}
  </div>
  <div class="body">
    <div class="ylab">Likelihood</div>
    <div class="grid" role="grid" tabindex="0" aria-label="{label}: likelihood by impact" onkeydown={key}
      onmouseleave={() => (hover = null)}>
      {#each [...SCALE].reverse() as l}
        <span class="ax y" title={scaleLabel('likelihood', l)}>{l}</span>
        {#each SCALE as i}
          {@const s = l * i}
          <button type="button" role="gridcell" tabindex="-1" class="cell"
            class:on={likelihood === l && impact === i}
            class:was={compare?.likelihood === l && compare?.impact === i}
            style="--c:{band(s)?.color}"
            aria-label="Likelihood {l}, impact {i}, score {s}"
            aria-selected={likelihood === l && impact === i}
            onmouseenter={() => (hover = { l, i })}
            onclick={() => pick(l, i)}>{s}</button>
        {/each}
      {/each}
      <span></span>
      {#each SCALE as i}<span class="ax x" title={scaleLabel('impact', i)}>{i}</span>{/each}
    </div>
  </div>
  <div class="xlab">Impact{#if hint}&nbsp;<span class="muted">· {hint}</span>{/if}</div>
  {#if error}<span class="field-error">{error}</span>{/if}
</div>

<style>
  .sp { display: flex; flex-direction: column; gap: 6px; min-width: 0; }
  .top { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; min-height: 20px; }
  .lbl { font-size: var(--text-md); font-weight: 500; color: var(--text-2); }
  .val { font-size: var(--text-md); color: var(--c); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .val b { font-variant-numeric: tabular-nums; }
  .val .muted { color: var(--text-3); }
  .body { display: flex; align-items: center; gap: 4px; }
  .ylab { writing-mode: vertical-rl; transform: rotate(180deg); font-size: 10px; color: var(--text-4); letter-spacing: .04em; text-transform: uppercase; }
  .grid { display: grid; grid-template-columns: 14px repeat(5, 1fr); gap: 3px; flex: 1; outline: none; border-radius: var(--radius-sm); }
  .grid:focus-visible { box-shadow: 0 0 0 2px var(--focus-ring, var(--accent)); }
  .ax { font-size: 10px; color: var(--text-4); display: flex; align-items: center; justify-content: center; font-variant-numeric: tabular-nums; }
  .cell { height: 26px; border: 1px solid transparent; border-radius: 4px; cursor: pointer; padding: 0;
    background: color-mix(in srgb, var(--c) 14%, var(--bg-1)); color: color-mix(in srgb, var(--c) 80%, var(--text-1));
    font: inherit; font-size: 11px; font-variant-numeric: tabular-nums; transition: background .08s, transform .08s; }
  .md .cell { height: 30px; }
  .cell:hover { background: color-mix(in srgb, var(--c) 30%, var(--bg-1)); }
  .cell.was { border-style: dashed; border-color: color-mix(in srgb, var(--c) 70%, transparent); }
  .cell.on { background: var(--c); color: #fff; font-weight: 600; border-color: var(--c); }
  .xlab { text-align: center; font-size: 10px; color: var(--text-4); letter-spacing: .04em; text-transform: uppercase; padding-left: 30px; }
  .xlab .muted { text-transform: none; letter-spacing: 0; }
  .invalid .grid { box-shadow: 0 0 0 1px var(--error); }
</style>

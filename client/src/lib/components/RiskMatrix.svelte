<script lang="ts">
  // 5×5 heat map of open risks by likelihood × impact. Cells link to the Explorer.
  import { band, SCALE, scaleLabel, scaleWord } from '$lib/scoring';
  import type { MatrixCell } from '$lib/types';

  let { cells, kind = 'inherent', baseQuery = '' }: {
    cells: MatrixCell[]; kind?: 'inherent' | 'residual'; baseQuery?: string;
  } = $props();

  const counts = $derived.by(() => {
    const m = new Map<string, number>();
    for (const c of cells) m.set(`${c.likelihood}-${c.impact}`, c.count);
    return m;
  });
  const max = $derived(Math.max(1, ...cells.map((c) => c.count)));
  const total = $derived(cells.reduce((a, c) => a + c.count, 0));
  const lKey = $derived(kind === 'inherent' ? 'likelihood' : 'residual_likelihood');
  const iKey = $derived(kind === 'inherent' ? 'impact' : 'residual_impact');
  function href(l: number, i: number) {
    const q = new URLSearchParams(baseQuery);
    q.set(lKey, String(l)); q.set(iKey, String(i)); q.set('open', 'true');
    return '/risks?' + q.toString();
  }
</script>

{#if total === 0}
  <div class="empty-m">
    <b>No scored open risks yet</b>
    <span>Set likelihood × impact on a risk (Edit, or the Score columns in Explorer) and it lands here.</span>
  </div>
{:else}
  <div class="rm">
    <div class="ylab">Likelihood</div>
    <div class="grid">
      {#each [...SCALE].reverse() as l}
        <span class="ax y" title={scaleLabel('likelihood', l)}>{scaleLabel('likelihood', l)}</span>
        {#each SCALE as i}
          {@const n = counts.get(`${l}-${i}`) ?? 0}
          {@const b = band(l * i)}
          {#if n}
            <a class="cell" href={href(l, i)} style="--c:{b?.color}; --a:{Math.round(22 + 70 * (n / max))}%"
              title="{n} open · likelihood {l} × impact {i} = {l * i} ({b?.label})">{n}</a>
          {:else}
            <span class="cell zero" style="--c:{b?.color}" title="Score {l * i} ({b?.label}) · none"></span>
          {/if}
        {/each}
      {/each}
      <span></span>
      {#each SCALE as i}<span class="ax x" title={scaleLabel('impact', i)}>{scaleWord('impact', i)}</span>{/each}
    </div>
  </div>
  <div class="xlab">Impact</div>
{/if}

<style>
  .rm { display: flex; align-items: stretch; gap: 6px; height: calc(100% - 18px); min-height: 220px; }
  .ylab { writing-mode: vertical-rl; transform: rotate(180deg); font-size: 10px; color: var(--text-4); text-transform: uppercase; letter-spacing: .05em; text-align: center; }
  .grid { flex: 1; display: grid; grid-template-columns: minmax(70px, auto) repeat(5, 1fr); grid-template-rows: repeat(5, 1fr) auto; gap: 4px; }
  .ax { font-size: var(--text-xs, 11px); color: var(--text-3); display: flex; align-items: center; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
  .ax.y { justify-content: flex-end; padding-right: 4px; }
  .ax.x { justify-content: center; padding-top: 2px; white-space: normal; text-align: center; line-height: 1.15; }
  .cell { display: flex; align-items: center; justify-content: center; border-radius: 6px; min-height: 30px;
    background: color-mix(in srgb, var(--c) var(--a), var(--bg-1)); color: #fff; font-weight: 650; font-variant-numeric: tabular-nums;
    text-decoration: none; text-shadow: 0 1px 1px rgb(0 0 0 / .25); transition: transform .08s, box-shadow .08s; }
  a.cell:hover { transform: scale(1.04); box-shadow: var(--shadow-md); text-decoration: none; }
  .cell.zero { background: color-mix(in srgb, var(--c) 7%, var(--bg-1)); }
  .xlab { text-align: center; font-size: 10px; color: var(--text-4); text-transform: uppercase; letter-spacing: .05em; padding-left: 90px; height: 18px; }
  .empty-m { height: 100%; min-height: 200px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 6px; text-align: center; color: var(--text-3); font-size: var(--text-md); padding: 0 24px; }
  .empty-m b { color: var(--text-1); }
</style>

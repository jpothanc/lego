<script lang="ts">
  // Control Tower: who improved, who is slipping, who is lowest. The rest is on the Scorecard.
  import ScoreMark from './ScoreMark.svelte';
  import type { Scorecard, ScoreLine } from '$lib/score';

  let { card, ids, onopen }: { card: Scorecard; ids: Set<number>; onopen: (id: number) => void } = $props();
  const MAX = 4;
  const all = $derived(card.items.filter((x) => ids.has(x.application.id) && x.score !== null));
  const cols = $derived([
    { title: 'Most improved', none: 'None is up on the period before', items: all.filter((x) => (x.change ?? 0) > 0).sort((a, b) => b.change! - a.change!) },
    { title: 'Falling', none: 'None is down on the period before', items: all.filter((x) => (x.change ?? 0) < 0).sort((a, b) => a.change! - b.change!) },
    { title: 'Lowest', none: 'None is below an A', items: all.filter((x) => x.grade !== 'A').sort((a, b) => a.score! - b.score!) },
  ]);
  const avg = $derived(all.length ? Math.round(all.reduce((n, x) => n + x.score!, 0) / all.length) : 0);
</script>

{#snippet line(x: ScoreLine)}<button onclick={() => onopen(x.application.id)} title={x.why.join('\n')}><span class="n"><b>{x.application.swci}</b><small>{x.application.name}</small></span><ScoreMark score={x.score} grade={x.grade} change={x.change} /></button>{/snippet}

<section class="card">
  <div class="card-head"><h3>Diligence, {card.period.label}{card.period.running ? ' so far' : ''}</h3><span class="muted small">{#if all.length}{all.length} of {ids.size} SWCIs judged · average {avg}{/if}</span><span class="spacer"></span><a class="small" href="/scorecard?period={card.period.key}">Scorecard →</a></div>
  {#if all.length}<div class="g">{#each cols as c}<div><h4>{c.title}</h4>{#each c.items.slice(0, MAX) as x (x.application.id)}{@render line(x)}{:else}<p class="muted small">{c.none}</p>{/each}</div>{/each}</div>
  {:else}<p class="muted none">No SWCI has enough items due in this period to be judged yet. It takes {card.period.min_items}.</p>{/if}
</section>

<style>
  section { margin-bottom: 14px; } .card-head { justify-content: flex-start; gap: 12px; flex-wrap: wrap; }
  .g { display: grid; grid-template-columns: repeat(auto-fit, minmax(250px, 1fr)); gap: 6px 24px; padding: 4px 18px 16px; } h4 { margin: 0 0 4px; font-size: var(--text-sm); font-weight: 600; color: var(--text-3); } p { margin: 6px 0; } .none { padding: 0 18px 18px; }
  button { display: flex; align-items: center; justify-content: space-between; gap: 10px; width: calc(100% + 16px); margin: 0 -8px; padding: 6px 8px; border: 0; border-radius: 10px; background: none; font: inherit; text-align: left; cursor: pointer; } button:hover { background: var(--row-hover); }
  .n { min-width: 0; line-height: 1.35; } .n b { display: block; font-family: var(--font-mono); font-size: var(--text-id); font-weight: 650; color: var(--accent); } .n small { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--text-4); font-size: var(--text-sm); }
</style>

<script lang="ts">
  // A SWCI lead's own scores in one line, however many SWCIs they have: how many have each grade, and the ones
  // that need a look. The rest is under My SWCIs. Never anybody else's, and no ranking.
  import { BADGE, GRADE, gradeColor, type Badge, type MyScores } from '$lib/score';
  import Icon from './Icon.svelte';
  import ScoreMark from './ScoreMark.svelte';

  let { d, onopen, ongrade }: { d: MyScores; onopen: (id: number) => void; ongrade: (grade: string) => void } = $props();
  const scored = $derived(d.items.filter((x) => x.score !== null));
  const counts = $derived(Object.keys(GRADE).map((g) => ({ g, n: scored.filter((x) => x.grade === g).length })).filter((x) => x.n));
  const none = $derived(d.items.length - scored.length);
  const low = $derived([...scored].filter((x) => x.grade !== 'A').sort((a, b) => a.score! - b.score!).slice(0, 4));
  // Badges your SWCIs earned so far: one chip per kind, the SWCIs in its tooltip.
  const won = $derived.by(() => {
    const m = new Map<string, { b: Badge; swcis: string[] }>();
    for (const x of d.items) for (const b of x.badges ?? []) { const e = m.get(b.key) ?? { b, swcis: [] }; e.swcis.push(x.application.swci); m.set(b.key, e); }
    return [...m.values()];
  });
</script>

<div class="ms card">
  <span class="t"><Icon name="award" size={17} /><b>Your score</b><small>{d.period.label} so far</small></span>
  <span class="gs">{#each counts as c (c.g)}<button style="--c:{gradeColor(c.g)}" title="{c.n} with grade {c.g}: show {c.n === 1 ? 'it' : 'them'}" onclick={() => ongrade(c.g)}><em>{c.g}</em>{c.n}</button>{/each}
    {#if none}<button class="no" title="Fewer than {d.period.min_items} items were due this quarter, too few to judge" onclick={() => ongrade('none')}>{none} not enough due yet</button>{/if}</span>
  {#if won.length}<span class="won">{#each won as w (w.b.key)}<span style="--c:{BADGE[w.b.key].color}" title="{w.b.label}: {w.b.hint}. {w.swcis.join(', ')}"><Icon name={BADGE[w.b.key].icon} size={12} />{w.swcis.length > 1 ? `${w.swcis.length} × ` : ''}{w.b.label}</span>{/each}</span>{/if}
  <span class="low">{#each low as x (x.application.id)}<button title="{x.application.swci} {x.application.name}: {x.items - x.late} of {x.items} on time. Open to see why, or to comment" onclick={() => onopen(x.application.id)}><b>{x.application.swci}</b><ScoreMark score={x.score} grade={x.grade} change={x.previous !== null ? x.score! - x.previous : null} /></button>{/each}</span>
  <button class="all" onclick={() => ongrade('')}>All {d.items.length}<Icon name="chevronRight" size={14} /></button>
</div>

<style>
  .ms { display: flex; align-items: center; gap: 18px; margin-bottom: 12px; padding: 4px 8px 4px 16px; } button { border: 0; background: none; color: inherit; font: inherit; cursor: pointer; } .t { flex: none; display: flex; align-items: center; gap: 9px; } .t b { font-weight: 650; } .t small { color: var(--text-3); font-size: var(--text-md); }
  .gs { flex: none; display: flex; gap: 6px; } .gs button { display: inline-flex; align-items: center; gap: 8px; padding: 3px 12px 3px 4px; border-radius: 10px; background: var(--wash-2); font-weight: 650; } .gs button:hover { background: var(--wash); } .gs em { display: grid; place-items: center; width: 24px; height: 24px; border-radius: 8px; font-style: normal; font-size: 12.5px; font-weight: 750; color: var(--c); background: color-mix(in srgb, var(--c) 14%, transparent); } .gs .no { padding-left: 12px; color: var(--text-3); font-weight: 550; }
  .low { flex: 1; min-width: 0; height: 36px; overflow: hidden; display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 4px; } .low button { display: inline-flex; align-items: center; gap: 10px; height: 36px; padding: 0 10px; border-radius: 11px; } .low button:hover { background: var(--wash-2); } .low b { font-family: var(--font-mono); font-size: var(--text-id); font-weight: 650; color: var(--accent); } .all { flex: none; display: inline-flex; align-items: center; gap: 5px; padding: 8px 10px; border-radius: 11px; color: var(--text-2); font-weight: 620; } .all:hover { background: var(--wash-2); }
  .won { flex: none; display: flex; gap: 4px; } .won span { display: inline-flex; align-items: center; gap: 5px; height: 24px; padding: 0 9px 0 7px; border-radius: 999px; background: color-mix(in srgb, var(--c) 12%, transparent); color: color-mix(in srgb, var(--c) 78%, var(--text-1)); font-size: 11.5px; font-weight: 600; white-space: nowrap; }
  @media (max-width: 1100px) { .won { display: none; } }
  @media (max-width: 760px) { .ms { flex-wrap: wrap; gap: 8px 12px; padding: 12px 14px; } .gs { order: 3; flex: 1 1 100%; flex-wrap: wrap; } .low { display: none; } .all { margin-left: auto; } }
</style>

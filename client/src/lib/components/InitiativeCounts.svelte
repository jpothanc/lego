<script lang="ts">
  // Control Tower: initiatives. A row opens to say why, and what holds it up.
  import HeldUpDialog from './HeldUpDialog.svelte';
  import StatusTable, { ICONS, type StatusKind, type StatusLine } from './StatusTable.svelte';
  import { GROUPS, HELD, heldUp, type HeldKind, type Tower, type TowerSwci } from '$lib/explorer';

  let { d, swcis, link, filtered = false, nameHref = (id: number) => '/initiatives/' + id }: { d: Tower; swcis: TowerSwci[]; link: (q: Record<string, string | number>) => string; filtered?: boolean;
    nameHref?: (id: number) => string } = $props();
  const KINDS: Record<string, StatusKind> = {
    off: { label: 'Off track', short: 'off track', color: 'var(--error)', icon: ICONS.alert, attention: true }, risk: { label: 'At risk', short: 'at risk', color: 'var(--warning)', icon: ICONS.warn, attention: true },
    good: { label: 'Looking good', short: 'looking good', color: 'var(--success)', icon: ICONS.check }, done: { label: 'Complete', short: 'complete', color: 'var(--text-3)', icon: ICONS.check }, empty: { label: 'No rows', short: 'no rows', color: 'var(--text-4)', icon: ICONS.dash },
  };
  const days = (n: number | null | undefined) => (n === null || n === undefined ? '' : n < 0 ? `${-n} days late` : n === 0 ? 'Due today' : `${n} days left`);
  const initials = (n: string) => n.replace(/[^\p{L}\p{N} ]/gu, ' ').split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join('').toUpperCase();
  const items = $derived.by(() => {
    const by = new Map(d.initiatives.map((i) => [i.id, { i, n: Object.fromEntries(GROUPS.map((c) => [c.k, 0])) as Record<string, number>, total: 0, overdue: 0 }]));
    for (const a of swcis) for (const [id, c] of Object.entries(a.cells)) {
      const l = by.get(Number(id));
      if (!l) continue;
      for (const g of GROUPS) for (const s of g.stages) l.n[g.k] += c[s] ?? 0;
      l.total += c.total ?? 0; l.overdue += c.overdue ?? 0;
    }
    return [...by.values()].map(({ i, n, total, overdue }): StatusLine => {
      const h = i.health, done = h?.health === 'done', left = h?.days_left ?? null;
      return { id: i.id, name: i.name, href: nameHref(i.id), sub: `${total.toLocaleString()} item${total === 1 ? '' : 's'}`, text: i.name.toLowerCase(), color: i.color, mark: initials(i.name),
        kind: h?.health ?? '', why: h?.reasons.join('\n') ?? '', n, total, overdue, pct: total ? Math.round((100 * n.done) / total) : 0,
        expected: h && !done && !filtered ? h.expected_pct : null, end: i.target_date, endNote: !i.target_date ? 'No date' : done ? '' : days(left),
        endTone: done || left === null ? '' : left < 0 ? 'late' : left <= 14 ? 'soon' : '', weight: [-(h?.rank ?? 9), overdue, n.block] };
    });
  });
  const ini = (id: number) => d.initiatives.find((i) => i.id === id)!;
  let dlg = $state<null | { ini: Tower['initiatives'][number]; kind: HeldKind | '' }>(null);
</script>

<StatusTable title="Initiatives" first="Initiative" badge="Health" endLabel="Target" find="Find an initiative…" {items} kinds={KINDS} link={(id, stage) => link(stage ? { ini: id, stage } : { ini: id })}>
  {#snippet more(l: StatusLine)}{@const h = ini(l.id).health}{@const held = heldUp(d, l.id)}
    {#if h}<div class="wy">
      <div><b>Why</b><ul>{#each h.reasons as r}<li>{r}</li>{/each}</ul></div>
      <div><b>Plan</b><p>{h.finished_pct}% finished{h.expected_pct !== null ? `, ${h.expected_pct}% expected by now` : ''}<br />{days(h.days_left) || 'No target date'}</p></div>
      {#if held.length}<div><b>Holding it up</b><p><button class="lk" onclick={() => (dlg = { ini: ini(l.id), kind: '' })}>{held.length} of {d.swcis.filter((a) => a.cells[l.id]).length} SWCIs</button>{#each HELD as k}{@const n = held.filter((r) => r[k.key]).length}{#if n}<br /><button class="lk" onclick={() => (dlg = { ini: ini(l.id), kind: k.key })}>{n} with {k.label.toLowerCase()} items</button>{/if}{/each}</p></div>{/if}
      {#if filtered}<div class="muted small">The verdict covers the whole initiative, not only the filtered SWCIs.</div>{/if}
    </div>{/if}
  {/snippet}
</StatusTable>

{#if dlg}<HeldUpDialog {d} ini={dlg.ini} kind={dlg.kind} onclose={() => (dlg = null)} link={(q) => link(Object.fromEntries(Object.entries(q).filter(([, v]) => v !== undefined)) as Record<string, string | number>)} />{/if}

<style>
  .wy { display: flex; flex-wrap: wrap; gap: 14px 44px; padding: 6px 18px 18px 90px; } .wy b { font-size: var(--text-sm); color: var(--text-3); } .wy ul, .wy p { margin: 4px 0 0; padding: 0; list-style: none; line-height: 1.6; }
  .lk { border: 0; background: none; padding: 0; font: inherit; color: var(--accent); cursor: pointer; } .lk:hover { text-decoration: underline; }
  @media (max-width: 640px) { .wy { padding-left: 18px; } }
</style>

<script lang="ts">
  // Control Tower: SWCIs, with the lead under each name. A row opens to show its initiatives.
  import StatusTable, { ICONS, type StatusKind, type StatusLine } from './StatusTable.svelte';
  import { GROUPS, type Tower, type TowerSwci } from '$lib/explorer';
  import { gradeColor, type Scorecard } from '$lib/score';
  import { teamOf } from '$lib/session.svelte';

  let { d, swcis, link, scores = null, onscore, nameHref = (id: number) => '/work/' + id, readOnly = false }: { d: Tower; swcis: TowerSwci[]; link: (q: Record<string, string | number>) => string;
    scores?: Scorecard | null; onscore?: (id: number) => void; nameHref?: (id: number) => string; readOnly?: boolean } = $props();
  const score = $derived(new Map((scores?.items ?? []).map((x) => [x.application.id, x])));
  const gradeOf = (id: number) => { const x = score.get(id); return x?.grade ? { text: x.grade, color: gradeColor(x.grade), hint: `Diligence ${x.score} in ${scores!.period.label}${scores!.period.running ? ' so far' : ''}`, open: () => onscore?.(id) } : undefined; };
  // The first that applies: what somebody has to act on next.
  const KINDS: Record<string, StatusKind> = {
    overdue: { label: 'Overdue', short: 'overdue', color: 'var(--error)', icon: ICONS.alert, attention: true }, blocked: { label: 'Blocked', short: 'blocked', color: 'var(--blocked)', icon: ICONS.stop, attention: true },
    wait: { label: 'To sign off', short: 'to sign off', color: 'var(--waiting)', icon: ICONS.pen, attention: true }, prog: { label: 'In progress', short: 'in progress', color: 'var(--info)', icon: ICONS.play },
    todo: { label: 'Not started', short: 'not started', color: 'var(--text-3)', icon: ICONS.dash }, done: { label: 'All done', short: 'all done', color: 'var(--success)', icon: ICONS.check }, none: { label: 'No items', short: 'no items', color: 'var(--text-4)', icon: ICONS.dash },
  };
  const left = (date: string) => Math.round((Date.parse(date) - Date.parse(d.as_of)) / 864e5);
  const items = $derived(swcis.map((a): StatusLine => {
    const n = Object.fromEntries(GROUPS.map((g) => [g.k, 0])) as Record<string, number>;
    let total = 0, overdue = 0;
    for (const c of Object.values(a.cells)) { for (const g of GROUPS) for (const s of g.stages) n[g.k] += c[s] ?? 0; total += c.total ?? 0; overdue += c.overdue ?? 0; }
    const kind = !total ? 'none' : n.done === total ? 'done' : overdue ? 'overdue' : n.block ? 'blocked' : n.wait ? 'wait' : n.prog ? 'prog' : 'todo';
    const lead = a.leads.find((l) => l.is_default)?.display_name ?? 'No lead', dl = a.next_due ? left(a.next_due) : null;
    return { id: a.id, name: a.swci, href: nameHref(a.id), sub: `${a.name} · ${lead}`, text: `${a.swci} ${a.name} ${a.leads.map((l) => l.display_name).join(' ')} ${teamOf(a.stream_id)?.name ?? ''}`.toLowerCase(),
      color: '', mark: '', kind, why: [overdue && `${overdue} overdue`, n.block && `${n.block} blocked`, n.wait && `${n.wait} waiting for the risk team`].filter(Boolean).join('\n') || KINDS[kind].label,
      n, total, overdue, pct: total ? Math.round((100 * n.done) / total) : 0, expected: null, end: a.next_due, endNote: dl === null ? (total && n.done < total ? 'Nothing planned' : '') : dl < 0 ? `${-dl} days late` : dl === 0 ? 'Due today' : `${dl} days left`,
      endTone: dl === null ? '' : dl < 0 ? 'late' : dl <= 7 ? 'soon' : '', weight: [overdue, n.block, n.wait, total - n.done], grade: gradeOf(a.id) };
  }));
  const inis = (id: number) => {
    const a = swcis.find((x) => x.id === id);
    return a ? d.initiatives.filter((i) => a.cells[i.id]).map((i) => ({ i, c: a.cells[i.id] })).sort((x, y) => y.c.overdue - x.c.overdue || y.c.blocked - x.c.blocked || (y.c.total - y.c.done) - (x.c.total - x.c.done)) : [];
  };
  const MAX = 12;
</script>

<StatusTable idLink title="SWCIs" first="SWCI" badge="Status" endLabel="Next due" find="Find a SWCI, name or lead…" {items} kinds={KINDS} link={(id, stage) => link(stage ? { swci: id, stage } : { swci: id })}>
  {#snippet more(l: StatusLine)}{@const xs = inis(l.id)}
    <div class="wy"><b>{xs.length ? `${xs.length} initiative${xs.length === 1 ? '' : 's'}` : 'No initiative has items for this SWCI'}</b>
      <div class="g">{#each xs.slice(0, MAX) as { i, c } (i.id)}<a href={link({ ini: i.id, swci: l.id })}><i style="background:{i.color}"></i><span>{i.name}</span><em>{c.done}/{c.total}</em>{#if c.overdue}<small style="color:var(--error)">{c.overdue} overdue</small>{/if}{#if c.blocked}<small style="color:var(--blocked)">{c.blocked} blocked</small>{/if}</a>{/each}</div>
      {#if xs.length > MAX}<a class="small" href={link({ swci: l.id })}>and {xs.length - MAX} more{readOnly ? '' : ' in Explorer'} →</a>{/if}
      {#if !readOnly}<a class="small" href={l.href}>Open {l.name}: prioritise, alert, email →</a>{/if}</div>
  {/snippet}
</StatusTable>

<style>
  .wy { display: flex; flex-direction: column; align-items: flex-start; gap: 9px; padding: 6px 18px 18px 46px; } .wy b { font-size: var(--text-sm); color: var(--text-3); }
  .g { display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 4px 22px; width: 100%; } .g a { display: flex; align-items: center; gap: 8px; min-width: 0; padding: 3px 0; color: var(--text-1); text-decoration: none; } .g a:hover { color: var(--accent); } .g span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .g i { width: 8px; height: 8px; border-radius: 50%; flex: none; } em { font-style: normal; color: var(--text-4); } small { font-weight: 600; white-space: nowrap; }
  @media (max-width: 640px) { .wy { padding-left: 18px; } }
</style>

<script module lang="ts">
  export interface StatusLine {
    id: number; name: string; href: string; sub: string; text: string; color: string; mark: string;
    kind: string; why: string; n: Record<string, number>; total: number; overdue: number; pct: number; expected: number | null;
    end: string | null; endNote: string; endTone: '' | 'soon' | 'late'; weight: number[];
    /** Optional diligence grade, shown beside the name. */
    grade?: { text: string; color: string; hint: string; open: () => void };
  }
  export interface StatusKind { label: string; short: string; color: string; icon: string; attention?: boolean }
  export const ICONS = {
    alert: 'M12 8v5M12 16.5v.01M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z', warn: 'M12 7v6M12 16.5v.01M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20z',
    check: 'M20 6 9 17l-5-5', dash: 'M5 12h14', stop: 'M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20zM5 5l14 14', pen: 'M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z', play: 'M7 4v16l13-8z',
  };
</script>

<script lang="ts">
  import { natural } from '$lib/grid';
  // The table Control Tower uses for initiatives and for SWCIs: one line each, worst
  // first, with a badge, progress, and counts that add up to the total. Made for
  // hundreds: opens on what needs attention; filter, find, sort, one fixed-size page.
  import type { Snippet } from 'svelte';
  import SearchBox from './SearchBox.svelte';
  import { GROUPS } from '$lib/explorer';
  import { fmtDate } from '$lib/format';

  let { title, first, badge, endLabel, items, kinds, link, find: findHint, more, idLink = false }:
    { title: string; first: string; badge: string; endLabel: string; items: StatusLine[]; kinds: Record<string, StatusKind>;
      link: (id: number, stage?: string) => string; find: string; more?: Snippet<[StatusLine]>; idLink?: boolean } = $props();
  // Numbers in their status colour, readable on white and on dark.
  const INK: Record<string, string> = { todo: 'var(--text-2)', prog: 'var(--info)', block: 'var(--blocked)', wait: 'var(--waiting)', done: 'var(--success)' };
  const fill = (k: string) => (k === 'todo' ? 'var(--bg-3)' : GROUPS.find((g) => g.k === k)!.color);
  const SHOWN = [...GROUPS].reverse();
  const COLS = GROUPS.length + 5;
  const PAGE = 8;      // the section never grows past one page
  const ROW = 40;

  let find = $state('');
  // Opens on what needs attention. null = not chosen yet, so it follows the data.
  let picked = $state<string | null>(null);
  let sort = $state<{ k: string; desc: boolean }>({ k: '', desc: true });
  let open = $state<number | null>(null);
  let at = $state(0);
  const att = (l: StatusLine) => !!kinds[l.kind]?.attention;
  const need = $derived(items.filter(att).length);
  const only = $derived(picked ?? (need && items.length > PAGE ? 'att' : ''));
  const order = $derived(Object.keys(kinds));
  const val = (l: StatusLine, k: string): number | string => (k === 'name' ? l.name.toLowerCase() : k === 'h' ? -order.indexOf(l.kind) : k === 'total' ? l.total : k === 'overdue' ? l.overdue : k === 'pct' ? l.pct : k === 'end' ? l.end ?? '9999' : l.n[k]);
  const hits = $derived.by(() => {
    const w = find.trim().toLowerCase().split(/\s+/).filter(Boolean);
    return items.filter((l) => w.every((x) => l.text.includes(x)) && (!only || (only === 'att' ? att(l) : l.kind === only)));
  });
  const rows = $derived.by(() => {
    const worst = (a: StatusLine, b: StatusLine) => { for (let i = 0; i < a.weight.length; i++) if (a.weight[i] !== b.weight[i]) return b.weight[i] - a.weight[i]; return (a.end ?? '9999').localeCompare(b.end ?? '9999') || natural(a.name, b.name); };
    if (!sort.k) return [...hits].sort(worst);
    return [...hits].sort((a, b) => { const x = val(a, sort.k), y = val(b, sort.k); const c = typeof x === 'string' ? natural(x, y as string) : x - (y as number); return c * (sort.desc ? -1 : 1) || worst(a, b); });
  });
  const tot = (k: string) => rows.reduce((n, l) => n + (val(l, k) as number), 0);
  function by(k: string) { sort = sort.k === k ? { k, desc: !sort.desc } : { k, desc: !['name', 'end'].includes(k) }; }
  $effect(() => { void find; void only; void sort; at = 0; open = null; });
  // Finding looks everywhere, not just in what is filtered.
  function typed() { if (find.trim()) picked = ''; }
  const pages = $derived(Math.max(1, Math.ceil(rows.length / PAGE)));
  const pg = $derived(Math.min(at, pages - 1));
  function turn(n: number) { at = Math.max(0, Math.min(pages - 1, pg + n)); open = null; }
  const groups = $derived(order.map((k) => ({ k, n: items.filter((l) => l.kind === k).length })).filter((g) => g.n));
  const toggle = (id: number) => (open = open === id ? null : id);
  const mix = (l: StatusLine) => GROUPS.filter((c) => l.n[c.k]).map((c) => `${l.n[c.k]} ${c.label.toLowerCase()}`).join(', ');
</script>

{#snippet head(k: string, label: string, hint = '', color = '')}
  <th class:l={['name', 'h', 'pct'].includes(k)} class:end={k === 'end'} aria-sort={sort.k === k ? (sort.desc ? 'descending' : 'ascending') : 'none'}><button onclick={() => by(k)} title={hint}>{#if color}<i style="background:{color}"></i>{/if}{label}{#if sort.k === k}<span class="ar">{sort.desc ? '▼' : '▲'}</span>{/if}</button></th>
{/snippet}
{#snippet num(v: number, href: string, color: string, label: string)}
  {#if v}<a class="v" {href} style="--c:{color}" title="Open the {v} {label.toLowerCase()}">{v.toLocaleString()}</a>{:else}<span class="z" aria-label="0">·</span>{/if}
{/snippet}

<section class="card">
  <div class="card-head"><h3>{title}</h3>
    <div class="fchips"><button class:on={!only} aria-pressed={!only} onclick={() => (picked = '')}>All<b>{items.length}</b></button>
      {#if need}<button style="--c:var(--error)" class:on={only === 'att'} aria-pressed={only === 'att'} onclick={() => (picked = 'att')}>Need attention<b>{need}</b></button>{/if}
      {#each groups as g (g.k)}<button style="--c:{kinds[g.k].color}" class:on={only === g.k} aria-pressed={only === g.k} onclick={() => (picked = only === g.k ? '' : g.k)}><span class="cap">{kinds[g.k].short}</span><b>{g.n}</b></button>{/each}</div>
    <span class="spacer"></span><div class="fd"><SearchBox bind:value={find} placeholder={findHint} ariaLabel={findHint} oninput={typed} /></div></div>
  <div class="sc">
    <table>
      <thead><tr>{@render head('name', first)}{@render head('h', badge)}{@render head('pct', 'Progress', 'Completed')}{#each GROUPS as c}{@render head(c.k, c.label, c.hint, c.color)}{/each}{@render head('overdue', 'Overdue', 'Past the date and not reported finished; also counted in its own column', 'var(--error)')}{@render head('end', endLabel)}</tr></thead>
      <tbody>
        {#each rows.slice(pg * PAGE, (pg + 1) * PAGE) as l (l.id)}
          <tr class="r" class:open={open === l.id}>
            <td class="l"><div class="who">
              {#if more}<button class="x" aria-expanded={open === l.id} aria-label="Why, for {l.name}" onclick={() => toggle(l.id)}><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6"><path d="m9 6 6 6-6 6" /></svg></button>{:else}<span class="nox"></span>{/if}
              {#if l.mark}<span class="tag" style="--c:{l.color}" aria-hidden="true">{l.mark}</span>{/if}
              <span class="nw"><a class="nm" class:id={idLink} href={l.href} title={l.name}>{l.name}</a><span class="sub" title={l.sub}>{l.sub}</span></span>{#if l.grade}<button class="gr" style="--c:{l.grade.color}" title={l.grade.hint} onclick={l.grade.open}>{l.grade.text}</button>{/if}</div></td>
            <td class="l">{#if kinds[l.kind]}<button class="hb" style="--c:{kinds[l.kind].color}" title={l.why} onclick={() => (more ? toggle(l.id) : (picked = only === l.kind ? '' : l.kind))}><svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d={kinds[l.kind].icon} /></svg>{kinds[l.kind].label}</button>{/if}</td>
            <td class="l pc"><div class="p"><div class="bar" title={mix(l) + (l.expected !== null ? ` · ${l.expected}% expected by now (the line)` : '')}><div class="sg">{#each SHOWN as c (c.k)}{#if l.n[c.k]}<i style="flex:{l.n[c.k]};background:{fill(c.k)}"></i>{/if}{/each}</div>{#if l.expected !== null}<em style="left:{l.expected}%"></em>{/if}</div><b>{l.total ? l.pct : '–'}{#if l.total}<small>%</small>{/if}</b></div></td>
            {#each GROUPS as c (c.k)}<td>{@render num(l.n[c.k], link(l.id, c.stages.join(',')), INK[c.k], c.label)}</td>{/each}
            <td>{@render num(l.overdue, link(l.id, 'overdue'), 'var(--error)', 'overdue')}</td>
            <td class="tg end">{#if l.end}<span>{fmtDate(l.end)}</span>{/if}<small class={l.endTone}>{l.endNote}</small></td></tr>
          {#if more && open === l.id}<tr class="why"><td colspan={COLS}>{@render more(l)}</td></tr>{/if}
        {:else}<tr><td class="l none muted" colspan={COLS}>{find || only ? 'Nothing matches.' : 'Nothing here yet.'}</td></tr>{/each}
        {#if pages > 1 && pg === pages - 1 && rows.length % PAGE}<tr class="filler" aria-hidden="true"><td colspan={COLS} style="height:{(PAGE - (rows.length % PAGE)) * ROW}px"></td></tr>{/if}
      </tbody>
      {#if rows.length > 1}<tfoot><tr><td class="l">{find || only ? `These ${rows.length}` : `All ${rows.length}`} <span class="muted">· {tot('total').toLocaleString()} items</span></td><td></td>
        <td class="l pc"><div class="p"><div class="bar"><div class="sg">{#each SHOWN as c (c.k)}{#if tot(c.k)}<i style="flex:{tot(c.k)};background:{fill(c.k)}"></i>{/if}{/each}</div></div><b>{tot('total') ? Math.round((100 * tot('done')) / tot('total')) : 0}<small>%</small></b></div></td>
        {#each GROUPS as c (c.k)}<td><span class="tn">{tot(c.k).toLocaleString()}</span></td>{/each}<td><span class="tn">{tot('overdue').toLocaleString()}</span></td><td></td></tr></tfoot>{/if}
    </table>
  </div>
  {#if rows.length > PAGE}<div class="more"><span class="muted small">{pg * PAGE + 1}–{Math.min((pg + 1) * PAGE, rows.length)} of {rows.length}{sort.k ? '' : ', worst first'}</span>
    <span class="row"><button class="btn sm" disabled={!pg} onclick={() => turn(-1)}>Previous</button><span class="muted small">Page {pg + 1} of {pages}</span><button class="btn sm" disabled={pg >= pages - 1} onclick={() => turn(1)}>Next</button></span></div>{/if}
</section>

<style>
  .cap::first-letter { text-transform: uppercase; } .cap { display: inline-block; }
  section { margin-bottom: 10px; }
  .card-head { padding-bottom: 8px !important; flex-wrap: wrap; justify-content: flex-start; gap: 12px; } .fd { width: 230px; max-width: 100%; display: flex; }
    .sc { overflow-x: auto; }
  table { width: 100%; border-collapse: collapse; font-size: var(--text-md); font-variant-numeric: tabular-nums; }
  th, td { padding: 0 6px; text-align: right; white-space: nowrap; } .r > td { height: 40px; } .end { padding-right: 18px; }
  th { height: 30px; background: var(--bg-2); border-top: 1px solid var(--line-soft); border-bottom: 1px solid var(--line-soft); }
  .l { text-align: left; } th.l:first-child { padding-left: 18px; } td.l:first-child { padding-left: 10px; width: 24%; min-width: 220px; max-width: 0; white-space: normal; }
  th button { display: inline-flex; align-items: center; gap: 5px; font-size: var(--text-sm) !important; border: 0; background: none; padding: 0; font: inherit; font-weight: 600; color: var(--text-3); cursor: pointer; } th button:hover { color: var(--text-1); } th i { width: 6px; height: 6px; border-radius: 50%; flex: none; } .ar { font-size: 9px; }
  .r + .r > td { border-top: 1px solid var(--line-soft); } .r > td { transition: background .12s; } .r:hover > td, .r.open > td { background: var(--row-hover); }
  tfoot td { height: 36px; font-weight: 650; border-top: 1px solid var(--border-2); background: var(--bg-2); } tfoot td.l:first-child { padding-left: 18px; } .tn { display: inline-block; min-width: 38px; text-align: center; font-family: var(--font-display); font-size: 13.5px; }
  .nox { width: 4px; flex: none; }
  .who { min-width: 0; display: flex; align-items: center; gap: 10px; }
  .x { flex: none; width: 24px; height: 24px; display: grid; place-items: center; padding: 0; border: 0; border-radius: 7px; background: none; color: var(--text-4); cursor: pointer; } .x:hover { background: var(--wash); color: var(--text-1); } .x svg { transition: transform .18s; } .open .x svg { transform: rotate(90deg); }
  .tag { flex: none; width: 26px; height: 26px; display: grid; place-items: center; border-radius: 8px; font-size: 10.5px; font-weight: 700; letter-spacing: .02em; color: color-mix(in srgb, var(--c) 72%, var(--text-1)); background: color-mix(in srgb, var(--c) 16%, transparent); transition: background .16s, color .16s; } .r:hover .tag { background: var(--c); color: #fff; }
  .nw { display: flex; flex-direction: column; min-width: 0; line-height: 1.25; } .nm, .sub { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } .nm { color: var(--text-1); font-size: 13px; font-weight: 650; letter-spacing: -.01em; } .nm.id { color: var(--accent); font-family: var(--font-mono); font-size: var(--text-id); } .nm:hover { color: var(--accent); text-decoration: none; } .sub { font-size: var(--text-sm); color: var(--text-4); }
  .hb { white-space: nowrap; display: inline-flex; align-items: center; gap: 5px; padding: 3px 9px 3px 7px; border: 0; border-radius: 999px; font: inherit; font-weight: 650; color: var(--c); background: color-mix(in srgb, var(--c) 11%, transparent); cursor: pointer; transition: box-shadow .15s; } .hb:hover { box-shadow: inset 0 0 0 1.5px var(--c); }
  .v { display: inline-grid; place-items: center; min-width: 34px; height: 24px; padding: 0 6px; border-radius: 7px; font-family: var(--font-display); font-size: 13.5px; font-weight: 680; letter-spacing: -.01em; color: var(--c); text-decoration: none; transition: background .13s; } .v:hover { background: color-mix(in srgb, var(--c) 14%, transparent); text-decoration: none; }
  .z { display: inline-grid; place-items: center; min-width: 34px; color: var(--border-3); font-size: 15px; }
  .pc { width: 19%; min-width: 160px; } .p { display: flex; align-items: center; gap: 10px; } .p b { min-width: 40px; text-align: right; font-family: var(--font-display); font-size: 13.5px; font-weight: 680; } .p small { font-size: 11px; font-weight: 600; color: var(--text-4); margin-left: 1px; }
  .bar { position: relative; flex: 1; min-width: 70px; } .sg { display: flex; gap: 2px; height: 8px; border-radius: 6px; overflow: hidden; background: var(--bg-3); } .sg i { min-width: 3px; transition: flex .5s cubic-bezier(.2, .8, .2, 1); } em { position: absolute; top: -4px; width: 2px; height: 16px; margin-left: -1px; border-radius: 1px; background: var(--text-1); box-shadow: 0 0 0 2px var(--bg-1); }
  .tg span { display: block; color: var(--text-2); font-weight: 500; line-height: 1.35; } .tg small { color: var(--text-4); font-size: var(--text-sm); } .tg .soon { color: var(--warning); font-weight: 600; } .tg .late { color: var(--error); font-weight: 650; }
  .why > td { padding: 0; text-align: left; white-space: normal; background: var(--row-hover); }
  .filler td { padding: 0; }
  .gr { flex: none; margin-left: auto; width: 22px; height: 22px; padding: 0; border: 0; border-radius: 8px; font: inherit; font-size: 13px; font-weight: 750; color: var(--c); background: color-mix(in srgb, var(--c) 14%, transparent); cursor: pointer; } .gr:hover { box-shadow: inset 0 0 0 1.5px var(--c); }
  .none { padding: 16px 18px !important; }
  .more { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px; padding: 6px 14px; border-top: 1px solid var(--border-1); }
  @media (max-width: 640px) { .fd { width: 100%; } }
</style>

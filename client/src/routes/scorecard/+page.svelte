<script lang="ts">
  import { glide } from '$lib/glide';
  // Scorecard: every SWCI ranked by how diligently its work was done in a period.
  // Made for hundreds: filter, find, sort, one fixed-size page. A row opens the reasons.
  import { goto } from '$app/navigation';
  import { page } from '$app/state';
  import { api } from '$lib/api';
  import FilterMenu from '$lib/components/FilterMenu.svelte';
  import Icon from '$lib/components/Icon.svelte';
  import ScoreCompare from '$lib/components/ScoreCompare.svelte';
  import ScoreDialog from '$lib/components/ScoreDialog.svelte';
  import ScoreMark from '$lib/components/ScoreMark.svelte';
  import SearchBox from '$lib/components/SearchBox.svelte';
  import Select from '$lib/components/Select.svelte';
  import { natural, download, toCSV } from '$lib/grid';
  import { GRADE, KINDS, keyFor, kindOf, periods, type Scorecard, type ScoreLine } from '$lib/score';
  import { session, teamOf } from '$lib/session.svelte';
  import { toast } from '$lib/toast.svelte';

  const PAGE = 12, MAX_COMPARE = 5;
  const qp = (k: string) => page.url.searchParams.get(k) ?? '';
  const list = (k: string) => qp(k).split(',').filter(Boolean);
  function set(o: Record<string, string>) {
    const p = new URLSearchParams(page.url.searchParams);
    for (const [k, v] of Object.entries(o)) if (v) p.set(k, v); else p.delete(k);
    goto('/scorecard' + (p.size ? '?' + p : ''), { replaceState: true, keepFocus: true, noScroll: true });
  }
  const key = $derived(/^\d{4}(-[QH]\d)?$/.test(qp('period')) ? qp('period') : keyFor(new Date(), 'quarter'));
  const ini = $derived(qp('initiative'));
  const streams = $derived(list('stream'));
  const leads = $derived(list('lead'));
  const opened = $derived(Number(qp('swci')) || null);

  let d = $state.raw<Scorecard | null>(null);
  let error = $state('');
  let turn = 0;
  async function load(k: string, i: string) {
    const t = ++turn, path = `/api/v1/scores?period=${k}${i ? '&initiative=' + i : ''}`;
    d = api.last<Scorecard>(path) ?? d;
    try { const r = await api.get<Scorecard>(path); if (t === turn) { d = r; error = ''; } }
    catch (e) { if (t === turn) { error = (e as Error).message; d = null; } }
  }
  $effect(() => { if (session.me) load(key, ini); });
  // Every initiative seen so far, so a chosen one can always be taken off again.
  let inis = $state<{ id: number; name: string }[]>([]);
  $effect(() => { if (d && !ini) inis = d.initiatives; });
  const iniOpts = $derived([{ value: '', label: 'All initiatives' }, ...(inis.length ? inis : (d?.initiatives ?? [])).map((i) => ({ value: String(i.id), label: i.name }))]);

  let find = $state('');
  let grade = $state('');
  let sort = $state({ k: 'score', desc: true });
  let at = $state(0);
  let picked = $state<number[]>([]);
  let comparing = $state(false);
  const streamOpts = $derived([...new Set((d?.items ?? []).map((x) => x.application.stream_id).filter((x) => x !== null))].map((x) => ({ value: String(x), label: teamOf(x)?.name ?? '?' })));
  const leadOpts = $derived([...new Map((d?.items ?? []).flatMap((x) => (x.lead ? [[x.lead.user_id, x.lead.display_name] as [string, string]] : [])))].map(([value, label]) => ({ value, label })));
  const base = $derived((d?.items ?? []).filter((x) => (!streams.length || streams.includes(String(x.application.stream_id))) && (!leads.length || leads.includes(x.lead?.user_id ?? ''))));
  const GRADES = ['A', 'B', 'C', 'D', '-'];
  const count = (g: string) => base.filter((x) => (x.grade ?? '-') === g).length;
  const val = (x: ScoreLine, k: string): number | string | null => (k === 'swci' ? x.application.swci : k === 'score' ? x.score : k === 'change' ? x.change : k === 'items' ? x.items || null : k === 'late' ? (x.items ? x.late : null) : (x.parts[k] ?? null));
  const rows = $derived.by(() => {
    const w = find.trim().toLowerCase().split(/\s+/).filter(Boolean);
    return base.filter((x) => (!grade || (x.grade ?? '-') === grade) && w.every((t) => `${x.application.swci} ${x.application.name} ${x.lead?.display_name ?? ''} ${teamOf(x.application.stream_id)?.name ?? ''}`.toLowerCase().includes(t)))
      .sort((a, b) => { const x = val(a, sort.k), y = val(b, sort.k); if (x === null || y === null) return x === y ? 0 : x === null ? 1 : -1;      // unjudged always last
        return (typeof x === 'string' ? natural(x, y as string) : x - (y as number)) * (sort.desc ? -1 : 1) || natural(a.application.swci, b.application.swci); });
  });
  $effect(() => { void find; void grade; void sort; void streams; void leads; at = 0; });
  const pages = $derived(Math.max(1, Math.ceil(rows.length / PAGE)));
  const pg = $derived(Math.min(at, pages - 1));
  const scored = $derived(base.filter((x) => x.score !== null));
  const avg = $derived(scored.length ? Math.round(scored.reduce((n, x) => n + x.score!, 0) / scored.length) : null);
  function by(k: string) { sort = sort.k === k ? { k, desc: !sort.desc } : { k, desc: k !== 'swci' }; }
  function pick(id: number) {
    if (picked.includes(id)) picked = picked.filter((x) => x !== id);
    else if (picked.length < MAX_COMPARE) picked = [...picked, id];
    else toast(`Compare up to ${MAX_COMPARE} at a time`, 'info', 2500);
  }
  function csv() {
    const P = d!.period.parts;
    const body = rows.map((x) => [x.rank ?? '', x.application.swci, x.application.name, x.lead?.display_name ?? '', teamOf(x.application.stream_id)?.name ?? '', x.score ?? 'not enough history', x.grade ?? '', x.previous ?? '', x.change ?? '', ...P.map((p) => x.parts[p.key] ?? ''), x.items, x.late, x.carried, x.why.join('; ')]
      .map((v) => { const s = String(v); return typeof v === 'string' && /^[=+\-@\t\r]/.test(s) ? "'" + s : s; }));
    download(`scorecard-${key}.csv`, toCSV([['Rank', 'SWCI', 'Name', 'Lead', 'Stream', 'Score', 'Grade', 'Previous score', 'Change', ...P.map((p) => p.label), 'Items due', 'Late', 'Overdue from before', 'What cost most'], ...body]));
  }
</script>

{#snippet head(k: string, label: string, hint = '')}
  <th class:l={k === 'swci'} aria-sort={sort.k === k ? (sort.desc ? 'descending' : 'ascending') : 'none'}><button onclick={() => by(k)} title={hint}>{label}{#if sort.k === k}<span>{sort.desc ? '▼' : '▲'}</span>{/if}</button></th>
{/snippet}

<div class="page">
  <div class="page-head">
    <div><h1>Scorecard</h1><div class="sub">{#if d}{d.period.label}{d.period.running ? ' so far' : d.period.frozen ? ', final' : ''} · {scored.length} of {base.length} SWCIs judged{avg !== null ? ` · average ${avg}` : ''}{:else}How diligently each SWCI's work was done{/if}</div></div>
    <div class="row wrap">
      <div class="seg" use:glide role="group" aria-label="Kind of period">{#each KINDS as k}<button class:on={kindOf(key) === k.value} aria-pressed={kindOf(key) === k.value} onclick={() => set({ period: keyFor(new Date(), k.value) })}>{k.label}</button>{/each}</div>
      <div class="sel"><Select size="sm" searchable={false} value={key} options={periods(kindOf(key))} label="Period" onchange={(v) => v && set({ period: v })} /></div>
    </div>
  </div>

  {#if error}<div class="card empty"><strong>Couldn't load the scorecard</strong>{error}<br /><br /><button class="btn sm" onclick={() => load(key, ini)}>Retry</button></div>
  {:else if !d}<div class="skeleton" style="height:500px"></div>
  {:else}
    <section class="card">
      <div class="card-head">
        <div class="fchips"><button class:on={!grade} aria-pressed={!grade} onclick={() => (grade = '')}>All<b>{base.length}</b></button>
          {#each GRADES as g}{@const n = count(g)}{#if n}<button style="--c:{GRADE[g] ?? 'var(--text-3)'}" class:on={grade === g} aria-pressed={grade === g} onclick={() => (grade = grade === g ? '' : g)}>{g === '-' ? 'Not judged' : `Grade ${g}`}<b>{n}</b></button>{/if}{/each}</div>
        <span class="spacer"></span>
        <div class="row wrap">
          {#if iniOpts.length > 1}<div class="inis"><Select size="sm" value={ini} options={iniOpts} label="Initiative" onchange={(v) => set({ initiative: v ?? '' })} /></div>{/if}
          {#if streamOpts.length > 1}<FilterMenu label="Stream" selected={streams} options={streamOpts} onchange={(v) => set({ stream: v.join(',') })} />{/if}
          {#if leadOpts.length > 1}<FilterMenu label="Lead" selected={leads} options={leadOpts} onchange={(v) => set({ lead: v.join(',') })} />{/if}
          <div class="fd"><SearchBox size="sm" bind:value={find} placeholder="Find a SWCI, name or lead…" ariaLabel="Find a SWCI" oninput={() => (grade = '')} /></div>
          <button class="btn sm" onclick={csv} disabled={!rows.length}><Icon name="download" size={14} />CSV</button>
        </div>
      </div>
      <div class="sc"><table>
        <thead><tr><th class="ck"><span class="sr-only">Compare</span></th><th class="rk">Rank</th>{@render head('swci', 'SWCI')}{@render head('score', 'Score')}{@render head('change', 'Change', 'Against the period before')}{#each d.period.parts as p}{@render head(p.key, p.label, `Counts ${p.weight}% of the score`)}{/each}{@render head('items', 'Due', 'Items due in the period')}{@render head('late', 'Late', 'Not reported finished by the agreed date')}</tr></thead>
        <tbody>
          {#each rows.slice(pg * PAGE, (pg + 1) * PAGE) as x (x.application.id)}
            <tr class:sel={picked.includes(x.application.id)} onclick={() => set({ swci: String(x.application.id) })}>
              <td class="ck" onclick={(e) => e.stopPropagation()}><input type="checkbox" checked={picked.includes(x.application.id)} onchange={(e) => { pick(x.application.id); e.currentTarget.checked = picked.includes(x.application.id); }} aria-label="Compare {x.application.swci}" /></td>
              <td class="rk">{x.rank ?? ''}</td>
              <td class="l"><button class="id" title="Open the score">{x.application.swci}</button><small title={x.application.name}>{x.application.name} · {x.lead?.display_name ?? 'No lead'}</small></td>
              <td title={x.why.join('\n')}><ScoreMark score={x.score} grade={x.grade} /></td>
              <td>{#if x.change}<b class="ch" class:up={x.change > 0}>{x.change > 0 ? '▲' : '▼'} {Math.abs(x.change)}</b>{:else}<span class="muted">{x.change === 0 ? '=' : ''}</span>{/if}</td>
              {#each d.period.parts as p}{@const v = x.parts[p.key]}<td><span class:bad={typeof v === 'number' && v < 60} class:muted={v === null || v === undefined}>{v ?? '–'}</span></td>{/each}
              <td>{x.items || '–'}</td><td><span class:bad={x.late > 0} class:muted={!x.late}>{x.items ? x.late : '–'}</span></td></tr>
          {:else}<tr><td class="l none muted" colspan="14">{find || grade || streams.length || leads.length ? 'Nothing matches.' : 'No SWCIs yet.'}</td></tr>{/each}
        </tbody></table></div>
      {#if rows.length > PAGE}<div class="more"><span class="muted small">{pg * PAGE + 1}–{Math.min((pg + 1) * PAGE, rows.length)} of {rows.length}</span><span class="row"><button class="btn sm" disabled={!pg} onclick={() => (at = pg - 1)}>Previous</button><span class="muted small">Page {pg + 1} of {pages}</span><button class="btn sm" disabled={pg >= pages - 1} onclick={() => (at = pg + 1)}>Next</button></span></div>{/if}
      {#if picked.length}<div class="more"><span class="small">{picked.length} selected{picked.length < 2 ? ': choose at least two to compare' : ''}</span><span class="row"><button class="btn ghost sm" onclick={() => (picked = [])}>Clear</button><button class="btn primary sm" disabled={picked.length < 2} onclick={() => (comparing = true)}>Compare</button></span></div>{/if}
    </section>
  {/if}
</div>

{#if comparing}<ScoreCompare ids={picked} period={key} onclose={() => (comparing = false)} onopen={(id) => { comparing = false; set({ swci: String(id) }); }} />{/if}
{#if opened}{#key opened}<ScoreDialog id={opened} period={key} onclose={() => set({ swci: '' })} />{/key}{/if}

<style>
  .wrap { flex-wrap: wrap; } .sel { width: 150px; } .inis { width: 180px; } .fd { width: 210px; display: flex; }
  .seg { display: inline-flex; padding: 3px; border-radius: 11px; background: var(--wash); } .seg button { padding: 5px 12px; border: 0; border-radius: 8px; background: none; color: var(--text-3); font: inherit; font-size: var(--text-md); font-weight: 600; cursor: pointer; } .seg .on { background: var(--bg-elev); color: var(--text-1); box-shadow: var(--shadow-sm); }
  .card-head { flex-wrap: wrap; justify-content: flex-start; gap: 12px; padding-bottom: 14px !important; }
    .sc { overflow-x: auto; } table { width: 100%; border-collapse: collapse; font-size: var(--text-md); font-variant-numeric: tabular-nums; }
  th, td { padding: 0 8px; text-align: center; white-space: nowrap; } th { height: 40px; background: var(--bg-2); border-block: 1px solid var(--line-soft); font-size: var(--text-sm); font-weight: 600; color: var(--text-3); } th button { border: 0; background: none; padding: 0; font: inherit; color: inherit; cursor: pointer; } th button:hover { color: var(--text-1); } th span { margin-left: 4px; font-size: 9px; }
  td { height: 56px; border-top: 1px solid var(--line-soft); } tbody tr { cursor: pointer; } tbody tr:hover td, tr.sel td { background: var(--row-hover); } .l { text-align: left; } td.l { min-width: 190px; max-width: 300px; }
  .ck { width: 40px; padding-left: 18px; } .rk { width: 52px; color: var(--text-4); } td:last-child, th:last-child { padding-right: 18px; }
  .id { display: block; padding: 0; border: 0; background: none; font-family: var(--font-mono); font-size: 13.5px; font-weight: 650; color: var(--accent); cursor: pointer; } td small { display: block; overflow: hidden; text-overflow: ellipsis; color: var(--text-4); font-size: var(--text-sm); }
  .ch { font-size: var(--text-md); color: var(--error); } .ch.up { color: var(--success); } .bad { color: var(--error); font-weight: 650; }
  .none { padding: 24px 18px; cursor: default; } .more { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px; padding: 10px 18px; border-top: 1px solid var(--border-1); }
  .sr-only { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
  @media (max-width: 640px) { .fd, .inis { width: 100%; } }
</style>

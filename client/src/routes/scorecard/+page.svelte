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
  import Badges from '$lib/components/Badges.svelte';
  import SearchBox from '$lib/components/SearchBox.svelte';
  import Select from '$lib/components/Select.svelte';
  import { natural, download, toCSV } from '$lib/grid';
  import { GRADE, KINDS, keyFor, kindOf, periods, type Scorecard, type ScoreLine } from '$lib/score';
  import { crewFilterOptions, crewFits } from '$lib/crews.svelte';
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
  const crewsSel = $derived(list('crew'));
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
  // Browse: the SWCIs on the left, the chosen one's score beside them (remembered per browser).
  const VIEWS = ['table', 'browse', 'crews'] as const;
  const saved = typeof localStorage !== 'undefined' ? localStorage.getItem('scorecard-view') : null;
  let view = $state<(typeof VIEWS)[number]>(VIEWS.find((v) => v === saved) ?? 'table');
  $effect(() => { localStorage.setItem('scorecard-view', view); });
  const streamOpts = $derived([...new Set((d?.items ?? []).map((x) => x.application.stream_id).filter((x) => x !== null))].map((x) => ({ value: String(x), label: teamOf(x)?.name ?? '?' })));
  const leadOpts = $derived([...new Map((d?.items ?? []).flatMap((x) => (x.lead ? [[x.lead.user_id, x.lead.display_name] as [string, string]] : [])))].map(([value, label]) => ({ value, label })));
  const crewOpts = $derived(crewFilterOptions((d?.items ?? []).map((x) => x.application.crew)));
  const base = $derived((d?.items ?? []).filter((x) => (!streams.length || streams.includes(String(x.application.stream_id))) && (!leads.length || leads.includes(x.lead?.user_id ?? '')) && crewFits(crewsSel, x.application.crew)));
  const GRADES = ['A', 'B', 'C', 'D', '-'];
  const count = (g: string) => base.filter((x) => (x.grade ?? '-') === g).length;
  const val = (x: ScoreLine, k: string): number | string | null => (k === 'swci' ? x.application.swci : k === 'score' ? x.score : k === 'change' ? x.change : k === 'items' ? x.items || null : k === 'late' ? (x.items ? x.late : null) : k === 'chased' ? x.chased ?? 0 : (x.parts[k] ?? null));
  const rows = $derived.by(() => {
    const w = find.trim().toLowerCase().split(/\s+/).filter(Boolean);
    return base.filter((x) => (!grade || (x.grade ?? '-') === grade) && w.every((t) => `${x.application.swci} ${x.application.name} ${x.lead?.display_name ?? ''} ${teamOf(x.application.stream_id)?.name ?? ''} ${x.application.crew ?? ''}`.toLowerCase().includes(t)))
      .sort((a, b) => { const x = val(a, sort.k), y = val(b, sort.k); if (x === null || y === null) return x === y ? 0 : x === null ? 1 : -1;      // unjudged always last
        return (typeof x === 'string' ? natural(x, y as string) : x - (y as number)) * (sort.desc ? -1 : 1) || natural(a.application.swci, b.application.swci); });
  });
  $effect(() => { void find; void grade; void sort; void streams; void leads; void crewsSel; at = 0; });
  const pages = $derived(Math.max(1, Math.ceil(rows.length / PAGE)));
  const pg = $derived(Math.min(at, pages - 1));
  const cur = $derived(opened && rows.some((x) => x.application.id === opened) ? opened : rows[0]?.application.id ?? null);
  let listEl = $state<HTMLElement | null>(null);
  function nav(e: KeyboardEvent) {
    if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp' && e.key !== 'Home' && e.key !== 'End') return;
    e.preventDefault();
    const i = rows.findIndex((x) => x.application.id === cur);
    const j = e.key === 'Home' ? 0 : e.key === 'End' ? rows.length - 1 : Math.max(0, Math.min(rows.length - 1, i + (e.key === 'ArrowDown' ? 1 : -1)));
    const next = rows[j]?.application.id;
    if (!next) return;
    set({ swci: String(next) });
    requestAnimationFrame(() => listEl?.querySelector<HTMLElement>(`[data-id="${next}"]`)?.scrollIntoView({ block: 'nearest' }));
  }
  const scored = $derived(base.filter((x) => x.score !== null));
  // Recognition: who stands out this period, within what the filters show.
  const won = (k: string) => base.filter((x) => x.badges?.some((b) => b.key === k));
  const tops = $derived(won('top')), ups = $derived(won('improved')), clean = $derived(won('clean').length), streaks = $derived(won('streak').length);
  const crewRows = $derived((d?.crews ?? []).filter((c) => !streams.length || streams.includes(String(c.stream_id))));
  const avg = $derived(scored.length ? Math.round(scored.reduce((n, x) => n + x.score!, 0) / scored.length) : null);
  function by(k: string) { sort = sort.k === k ? { k, desc: !sort.desc } : { k, desc: k !== 'swci' }; }
  function pick(id: number) {
    if (picked.includes(id)) picked = picked.filter((x) => x !== id);
    else if (picked.length < MAX_COMPARE) picked = [...picked, id];
    else toast(`Compare up to ${MAX_COMPARE} at a time`, 'info', 2500);
  }
  function csv() {
    const P = d!.period.parts;
    const body = rows.map((x) => [x.rank ?? '', x.application.swci, x.application.name, x.lead?.display_name ?? '', teamOf(x.application.stream_id)?.name ?? '', x.application.crew ?? '', x.score ?? 'not enough history', x.grade ?? '', x.previous ?? '', x.change ?? '', ...P.map((p) => x.parts[p.key] ?? ''), x.items, x.late, x.chased ?? 0, x.carried, (x.badges ?? []).map((b) => b.label).join('; '), x.why.join('; ')]
      .map((v) => { const s = String(v); return typeof v === 'string' && /^[=+\-@\t\r]/.test(s) ? "'" + s : s; }));
    download(`scorecard-${key}.csv`, toCSV([['Rank', 'SWCI', 'Name', 'Lead', 'Stream', 'Crew', 'Score', 'Grade', 'Previous score', 'Change', ...P.map((p) => p.label), 'Items due', 'Late', 'Chased', 'Overdue from before', 'Badges', 'What cost most'], ...body]));
  }
</script>

{#snippet head(k: string, label: string, hint = '')}
  <th class:l={k === 'swci'} aria-sort={sort.k === k ? (sort.desc ? 'descending' : 'ascending') : 'none'}><button onclick={() => by(k)} title={hint}>{label}{#if sort.k === k}<span>{sort.desc ? '▼' : '▲'}</span>{/if}</button></th>
{/snippet}

<div class="page dense">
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
          {#if crewOpts.length > 1 || crewsSel.length}<FilterMenu label="Crew" selected={crewsSel} options={crewOpts} onchange={(v) => set({ crew: v.join(',') })} />{/if}
          {#if leadOpts.length > 1}<FilterMenu label="Lead" selected={leads} options={leadOpts} onchange={(v) => set({ lead: v.join(',') })} />{/if}
          <div class="fd"><SearchBox size="sm" bind:value={find} placeholder="Find a SWCI, name, lead or crew…" ariaLabel="Find a SWCI" oninput={() => (grade = '')} /></div>
          <button class="btn sm" onclick={csv} disabled={!rows.length}><Icon name="download" size={14} />CSV</button>
          <div class="seg vw small" use:glide role="group" aria-label="View">
            <button class:on={view === 'table'} aria-pressed={view === 'table'} onclick={() => (view = 'table')} title="Table"><Icon name="list" size={13} />Table</button>
            <button class:on={view === 'browse'} aria-pressed={view === 'browse'} onclick={() => (view = 'browse')} title="SWCIs on the left, the score beside them"><Icon name="layers" size={13} />Browse</button>
            <button class:on={view === 'crews'} aria-pressed={view === 'crews'} onclick={() => (view = 'crews')} title="Crews ranked by the average score of their SWCIs"><Icon name="award" size={13} />Crews</button>
          </div>
        </div>
      </div>
      {#if tops.length || ups.length || clean || streaks}
        <div class="hl">
          {#if tops.length}<span><Icon name="award" size={13} />Top of the stream <b>{tops.slice(0, 4).map((x) => x.application.swci).join(', ')}{tops.length > 4 ? ` +${tops.length - 4}` : ''}</b></span>{/if}
          {#if ups.length}<span><Icon name="trendUp" size={13} />Most improved <b>{ups.slice(0, 4).map((x) => `${x.application.swci} ▲${x.change}`).join(', ')}</b></span>{/if}
          {#if streaks}<span><Icon name="flag" size={13} /><b>{streaks}</b> on a streak</span>{/if}
          {#if clean}<span><Icon name="shield" size={13} /><b>{clean}</b> clean sheet{clean === 1 ? '' : 's'}</span>{/if}
        </div>
      {/if}
      {#if view === 'crews'}
        <div class="sc"><table>
          <thead><tr><th class="rk">Rank</th><th class="l">Crew</th><th>Average</th><th title="Against the period before">Change</th><th title="SWCIs with a score, of all in the crew">Judged</th><th>Late</th><th title="Times the risk team chased the crew's items">Chased</th><th title="Badges its SWCIs earned">Badges</th></tr></thead>
          <tbody>
            {#each crewRows as c (c.crew_id)}
              <tr onclick={() => { set({ crew: c.crew ?? '' }); view = 'table'; }} title="Show this crew's SWCIs">
                <td class="rk">{#if c.rank === 1}<span class="gold"><Icon name="award" size={14} /></span>{:else}{c.rank ?? ''}{/if}</td>
                <td class="l"><span class="sw"><b class="cn">{c.crew}</b><small>{teamOf(c.stream_id)?.name ?? ''}</small></span></td>
                <td><ScoreMark score={c.score} grade={c.grade} /></td>
                <td>{#if c.change}<b class="ch" class:up={c.change > 0}>{c.change > 0 ? '▲' : '▼'} {Math.abs(c.change)}</b>{:else}<span class="muted">{c.change === 0 ? '=' : ''}</span>{/if}</td>
                <td>{c.scored} of {c.swcis}</td>
                <td><span class:bad={c.late > 0} class:muted={!c.late}>{c.late || '–'}</span></td>
                <td><span class:warn={!!c.chased} class:muted={!c.chased}>{c.chased || '–'}</span></td>
                <td>{#if c.badges}<b class="bc">{c.badges}</b>{:else}<span class="muted">–</span>{/if}</td>
              </tr>
            {:else}<tr><td class="l none muted" colspan="8">No crews here yet. Crews are set up under Streams.</td></tr>{/each}
          </tbody></table></div>
      {:else if view === 'browse'}
        <div class="br">
          <div class="bl" role="listbox" aria-label="SWCIs" tabindex="0" bind:this={listEl} onkeydown={nav}>
            <div class="blh"><span>{rows.length} SWCI{rows.length === 1 ? '' : 's'}</span><span class="muted">↑ ↓ to move</span></div>
            {#each rows as x (x.application.id)}
              <button role="option" aria-selected={cur === x.application.id} class:on={cur === x.application.id} data-id={x.application.id} tabindex="-1" onclick={() => set({ swci: String(x.application.id) })}>
                <span class="brk">{x.rank ?? ''}</span>
                <span class="bt"><b>{x.application.swci} <Badges items={x.badges} compact /></b><small>{x.application.name}{x.lead ? ' · ' + x.lead.display_name : ''}</small></span>
                <ScoreMark score={x.score} grade={x.grade} />
              </button>
            {:else}<p class="muted none">{find || grade || streams.length || leads.length || crewsSel.length ? 'Nothing matches.' : 'No SWCIs yet.'}</p>{/each}
          </div>
          <div class="bd">
            {#if cur}<ScoreDialog inline id={cur} period={key} onclose={() => set({ swci: '' })} />
            {:else}<div class="empty"><strong>Pick a SWCI</strong>Its score, what it's made of and what cost points show here.</div>{/if}
          </div>
        </div>
      {:else}
      <div class="sc"><table>
        <thead><tr><th class="ck"><span class="sr-only">Compare</span></th><th class="rk">Rank</th>{@render head('swci', 'SWCI')}{@render head('score', 'Score')}{@render head('change', 'Change', 'Against the period before')}{#each d.period.parts as p}{@render head(p.key, p.label, `Counts ${p.weight}% of the score`)}{/each}{@render head('items', 'Due', 'Items due in the period')}{@render head('late', 'Late', 'Not reported finished by the agreed date')}{@render head('chased', 'Chased', 'Times the risk team had to chase these items (shown, not part of the score)')}</tr></thead>
        <tbody>
          {#each rows.slice(pg * PAGE, (pg + 1) * PAGE) as x (x.application.id)}
            <tr class:sel={picked.includes(x.application.id)} onclick={() => set({ swci: String(x.application.id) })}>
              <td class="ck" onclick={(e) => e.stopPropagation()}><input type="checkbox" checked={picked.includes(x.application.id)} onchange={(e) => { pick(x.application.id); e.currentTarget.checked = picked.includes(x.application.id); }} aria-label="Compare {x.application.swci}" /></td>
              <td class="rk">{x.rank ?? ''}</td>
              <td class="l"><span class="sw"><button class="id" title="Open the score">{x.application.swci}</button><Badges items={x.badges} compact /><small title="{x.application.name} · {x.lead?.display_name ?? 'No lead'}{x.application.crew ? ' · ' + x.application.crew : ''}">{x.application.name} · {x.lead?.display_name ?? 'No lead'}{#if x.application.crew} · {x.application.crew}{/if}</small></span></td>
              <td title={x.why.join('\n')}><ScoreMark score={x.score} grade={x.grade} /></td>
              <td>{#if x.change}<b class="ch" class:up={x.change > 0}>{x.change > 0 ? '▲' : '▼'} {Math.abs(x.change)}</b>{:else}<span class="muted">{x.change === 0 ? '=' : ''}</span>{/if}</td>
              {#each d.period.parts as p}{@const v = x.parts[p.key]}<td><span class:bad={typeof v === 'number' && v < 60} class:muted={v === null || v === undefined}>{v ?? '–'}</span></td>{/each}
              <td>{x.items || '–'}</td><td><span class:bad={x.late > 0} class:muted={!x.late}>{x.items ? x.late : '–'}</span></td><td><span class:warn={!!x.chased} class:muted={!x.chased}>{x.chased || '–'}</span></td></tr>
          {:else}<tr><td class="l none muted" colspan="15">{find || grade || streams.length || leads.length || crewsSel.length ? 'Nothing matches.' : 'No SWCIs yet.'}</td></tr>{/each}
        </tbody></table></div>
      {/if}
      {#if view === 'table' && rows.length > PAGE}<div class="more"><span class="muted small">{pg * PAGE + 1}–{Math.min((pg + 1) * PAGE, rows.length)} of {rows.length}</span><span class="row"><button class="btn sm" disabled={!pg} onclick={() => (at = pg - 1)}>Previous</button><span class="muted small">Page {pg + 1} of {pages}</span><button class="btn sm" disabled={pg >= pages - 1} onclick={() => (at = pg + 1)}>Next</button></span></div>{/if}
      {#if picked.length}<div class="more"><span class="small">{picked.length} selected{picked.length < 2 ? ': choose at least two to compare' : ''}</span><span class="row"><button class="btn ghost sm" onclick={() => (picked = [])}>Clear</button><button class="btn primary sm" disabled={picked.length < 2} onclick={() => (comparing = true)}>Compare</button></span></div>{/if}
    </section>
  {/if}
</div>

{#if comparing}<ScoreCompare ids={picked} period={key} onclose={() => (comparing = false)} onopen={(id) => { comparing = false; set({ swci: String(id) }); }} />{/if}
{#if opened && view === 'table'}{#key opened}<ScoreDialog id={opened} period={key} onclose={() => set({ swci: '' })} />{/key}{/if}

<style>
  .wrap { flex-wrap: wrap; } .sel { width: 150px; } .inis { width: 180px; } .fd { width: 210px; display: flex; }
  .card-head { flex-wrap: wrap; justify-content: flex-start; gap: 12px; padding-bottom: 14px !important; }
    .sc { overflow-x: auto; } table { width: 100%; border-collapse: collapse; font-size: var(--text-md); font-variant-numeric: tabular-nums; }
  th, td { padding: 0 8px; text-align: center; white-space: nowrap; } th { height: 40px; background: var(--bg-2); border-block: 1px solid var(--line-soft); font-size: var(--text-sm); font-weight: 600; color: var(--text-3); } th button { border: 0; background: none; padding: 0; font: inherit; color: inherit; cursor: pointer; } th button:hover { color: var(--text-1); } th span { margin-left: 4px; font-size: 9px; }
  td { height: 56px; border-top: 1px solid var(--line-soft); } tbody tr { cursor: pointer; } tbody tr:hover td, tr.sel td { background: var(--row-hover); } .l { text-align: left; } td.l { min-width: 190px; max-width: 300px; }
  .ck { width: 40px; padding-left: 18px; } .rk { width: 52px; color: var(--text-4); } td:last-child, th:last-child { padding-right: 18px; }
  .id { display: block; padding: 0; border: 0; background: none; font-family: var(--font-mono); font-size: var(--text-id); font-weight: 650; color: var(--accent); cursor: pointer; } td small { display: block; overflow: hidden; text-overflow: ellipsis; color: var(--text-4); font-size: var(--text-sm); }
  .ch { font-size: var(--text-md); color: var(--error); } .ch.up { color: var(--success); } .bad { color: var(--error); font-weight: 650; } .warn { color: #a86b00; font-weight: 650; }
  .none { padding: 24px 18px; cursor: default; } .more { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px; padding: 10px 18px; border-top: 1px solid var(--border-1); }
  /* compact */
  .card-head { gap: 8px; padding-bottom: 10px !important; }
  .card-head .fchips { gap: 5px; } .card-head .fchips > button { height: 26px; padding: 0 10px; font-size: 12px; }
  table { font-size: 12.5px; }
  th { height: 30px; font-size: 11.5px; } td { height: 34px; }
  th, td { padding: 0 6px; } .ck { width: 32px; padding-left: 12px; } .rk { width: 40px; font-size: 11.5px; } td:last-child, th:last-child { padding-right: 12px; }
  td.l { min-width: 220px; max-width: 380px; }
  .sw { display: flex; align-items: baseline; gap: 8px; min-width: 0; }
  .id { flex: none; display: inline; font-size: 12px; }
  td .sw small { flex: 1; min-width: 0; white-space: nowrap; font-size: 11.5px; }
  td :global(.m) { gap: 6px; } td :global(.m b) { font-size: 13.5px; min-width: 24px; } td :global(.m em) { width: 20px; height: 20px; border-radius: 6px; font-size: 11px; }
  .ch { font-size: 12px; }
  .more { padding: 6px 12px; }
  .hl { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 18px; padding: 8px 14px; border-top: 1px solid var(--line-soft); color: var(--text-3); font-size: 12px; }
  .hl span { display: inline-flex; align-items: center; gap: 6px; } .hl :global(svg) { color: #c48a00; } .hl b { color: var(--text-1); font-weight: 620; }
  .cn { font-weight: 650; } .gold { display: inline-grid; place-items: center; color: #c48a00; }
  .bc { display: inline-grid; place-items: center; min-width: 20px; height: 18px; padding: 0 6px; border-radius: 999px; background: color-mix(in srgb, #c48a00 14%, transparent); color: #8a6100; font-size: 11px; }
  .sw :global(.bdg) { flex: none; }
  /* view switch */
  .vw button { display: inline-flex; align-items: center; gap: 5px; }
  /* browse: list left, score right */
  .br { display: grid; grid-template-columns: 320px minmax(0, 1fr); border-top: 1px solid var(--line-soft); min-height: 420px; }
  .bl { position: sticky; top: 0; display: flex; flex-direction: column; gap: 1px; max-height: calc(100vh - 230px); overflow: auto; padding: 4px 6px 8px; border-right: 1px solid var(--line-soft); outline: none; }
  .bl:focus-visible { box-shadow: inset 0 0 0 2px var(--ring); }
  .blh { position: sticky; top: -4px; z-index: 1; display: flex; justify-content: space-between; padding: 6px 6px 4px; background: var(--bg-elev); font-size: 11px; font-weight: 650; color: var(--text-3); text-transform: uppercase; letter-spacing: .04em; }
  .blh .muted { text-transform: none; letter-spacing: 0; font-weight: 500; }
  .bl > button { display: flex; align-items: center; gap: 8px; height: 38px; padding: 0 8px 0 4px; border: 0; border-radius: 8px; background: none; color: var(--text-1); font: inherit; text-align: left; cursor: pointer; transition: background .1s; }
  .bl > button:hover { background: var(--row-hover); }
  .bl > button.on { background: var(--sel); color: var(--sel-fg); }   /* soft selection, no side bar */
  .bl > button.on .brk, .bl > button.on .bt small { color: color-mix(in srgb, var(--sel-fg) 70%, transparent); }
  .brk { flex: none; width: 22px; text-align: right; font-size: 10.5px; color: var(--text-4); font-variant-numeric: tabular-nums; }
  .bt { flex: 1; min-width: 0; display: flex; flex-direction: column; line-height: 1.2; }
  .bt b { font-family: var(--font-mono); font-size: var(--text-id); font-weight: 650; color: var(--accent); }
  .bt small { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--text-4); font-size: 11px; }
  .bl :global(.m) { gap: 5px; } .bl :global(.m b) { font-size: 12.5px; min-width: 22px; } .bl :global(.m em) { width: 18px; height: 18px; border-radius: 5px; font-size: 10.5px; }
  .bd { min-width: 0; }
  .bd .empty { padding: 60px 20px; }
  @media (max-width: 860px) { .br { grid-template-columns: minmax(0, 1fr); } .bl { position: static; max-height: 260px; border-right: 0; border-bottom: 1px solid var(--line-soft); } }
  .sr-only { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
  @media (max-width: 640px) { .fd, .inis { width: 100%; } }
</style>

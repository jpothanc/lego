<script lang="ts">
  import { glide } from '$lib/glide';
  // One SWCI's score: what it is made of, how it moved, and the items that cost points.
  // The same for the risk team and for the lead, who sees only their own.
  import { api } from '$lib/api';
  import Chart, { type ChartTheme } from './Chart.svelte';
  import Modal from './Modal.svelte';
  import ScoreMark from './ScoreMark.svelte';
  import Select from './Select.svelte';
  import WorkItemDialog from './WorkItemDialog.svelte';
  import { fmtDate, fmtDateTime } from '$lib/format';
  import { personName } from '$lib/session.svelte';
  import { GRADE_FILL, gradeColor, KINDS, keyFor, kindOf, periods, type ScoreDetail, type ScoreRow } from '$lib/score';
  import { toast } from '$lib/toast.svelte';

  // inline: in the page (the Scorecard's browse view) instead of a dialog; it follows id and period as they change.
  let { id, period = keyFor(new Date(), 'quarter'), onclose, inline = false }: { id: number; period?: string; onclose: () => void; inline?: boolean } = $props();
  // svelte-ignore state_referenced_locally
  let key = $state(period);
  $effect(() => { key = period; });
  let d = $state<ScoreDetail | null>(null);
  let error = $state('');
  let openId = $state<number | null>(null);
  let all = $state(false);
  let writing = $state(false);
  let note = $state('');
  let busy = $state(false);

  let turn = 0;
  async function load(k: string) {
    const t = ++turn;
    try { const r = await api.get<ScoreDetail>(`/api/v1/scores/${id}?period=${k}`); if (t === turn) { d = r; error = ''; } }
    catch (e) { if (t === turn) error = (e as Error).message; }
  }
  $effect(() => { void id; all = false; writing = false; load(key); });
  const name = (u: string | null) => (u ? (d?.names[u.toLowerCase()] ?? personName(u)) : '–');
  const options = $derived.by(() => { const o = periods(kindOf(key)); return o.some((x) => x.value === key) ? o : [...o, { value: key, label: d?.period.label ?? key }]; });
  const cost = $derived((d?.rows ?? []).filter((r) => r.why.length));
  const shown = $derived(all ? (d?.rows ?? []) : cost.slice(0, 12));
  const before = $derived(d ? d.trend[d.trend.length - 2]?.score ?? null : null);
  const change = $derived(d && d.score !== null && before !== null ? d.score - before : null);
  const part = (r: ScoreRow) => [r.finished ? 'reported finished ' + fmtDate(r.finished) : 'not reported finished', r.moved && 'the date was moved', r.paused > 0 && `clock paused ${r.paused} day${r.paused === 1 ? '' : 's'}`, r.carry && 'from an earlier period'].filter(Boolean).join(' · ');

  const opt = $derived((t: ChartTheme) => {
    const pts = d?.trend ?? [];
    return {
      grid: { left: 4, right: 14, top: 28, bottom: 4, containLabel: true },
      tooltip: { trigger: 'axis', formatter: (p: any[]) => { const x = pts[p[0].dataIndex]; return `<b>${x.label}${x.running ? ' so far' : ''}</b><br/>` + (x.score === null ? `Not enough history (${x.items} item${x.items === 1 ? '' : 's'})` : `Score <b>${x.score}</b> ${x.grade}, from ${x.items} items`); } },
      xAxis: { type: 'category', boundaryGap: true, data: pts.map((x) => x.label), axisTick: { show: false }, axisLine: { lineStyle: { color: t.grid } }, axisLabel: { color: t.muted, fontSize: 10, hideOverlap: true } },
      yAxis: { type: 'value', min: 0, max: 100, interval: 25, axisLabel: { color: t.muted, fontSize: 10 }, splitLine: { lineStyle: { color: t.grid, type: 'dashed' } } },
      series: [
        { type: 'bar', barMaxWidth: 46, z: 1, itemStyle: { borderRadius: [7, 7, 3, 3] }, data: pts.map((x) => ({ value: x.score, itemStyle: { color: x.grade ? GRADE_FILL[x.grade] : t.muted, opacity: x.running ? 0.6 : 1 } })),
          label: { show: true, position: 'top', distance: 7, color: t.text, fontSize: 12, fontWeight: 700, formatter: (p: any) => (p.value === null || p.value === undefined ? '' : `${p.value} ${pts[p.dataIndex].grade}`) } },
      ],
    };
  });

  async function send() {
    busy = true;
    try { d = await api.post<ScoreDetail>(`/api/v1/scores/${id}/notes`, { period: key, body: note.trim() }); note = ''; writing = false; toast('Note added', 'ok', 1800); }
    catch (e) { toast((e as Error).message, 'error', 5000); }
    finally { busy = false; }
  }
</script>

{#if inline}
  <div class="inl" class:stale={!!d && d.application.id !== id}>
    {#if d}<div class="ih"><b class="mono">{d.application.swci}</b><span>{d.application.name}</span></div>{/if}
    {@render body()}
  </div>
{:else}
  <Modal title={d ? `${d.application.swci} · ${d.application.name}` : 'Score'} {onclose} width={860}>{@render body()}</Modal>
{/if}

{#snippet body()}
  {#if error && !d}<div class="empty"><strong>Couldn't load the score</strong>{error}<br /><br /><button class="btn sm" onclick={() => load(key)}>Retry</button></div>
  {:else if !d}<div class="skeleton" style="height:360px"></div>
  {:else}
    <div class="bar"><div class="seg" use:glide role="group" aria-label="Kind of period">{#each KINDS as k}<button class:on={kindOf(key) === k.value} aria-pressed={kindOf(key) === k.value} onclick={() => (key = keyFor(new Date(d!.period.start), k.value))}>{k.label}</button>{/each}</div>
      <div class="sel"><Select size="sm" searchable={false} value={key} {options} label="Period" onchange={(v) => v && (key = v)} /></div>
      <span class="muted small">{d.period.running ? 'Still running, so it can change' : d.frozen_at ? `Final since ${fmtDate(d.frozen_at)}` : 'Becomes final 3 days after the period ends'}</span></div>

    <div class="top">
      <div class="now"><ScoreMark size="lg" score={d.score} grade={d.grade} {change} />
        <p>{#if d.score === null}Not enough history: {d.items} item{d.items === 1 ? ' was' : 's were'} due, and it takes {d.period.min_items} to judge.{:else}{d.items - d.late} of {d.items} items on time{#if d.carried}, {d.carried} still overdue from before{/if}.{/if}</p>
        <p class="muted small">Lead {d.period.running || !d.lead_then ? '' : 'at the time '}{d.period.running || !d.lead_then ? (d.lead?.display_name ?? 'none') : name(d.lead_then)}</p></div>
      <div class="parts">{#each d.period.parts as p (p.key)}{@const v = d.parts[p.key]}
        <div class="part"><span>{p.label}<small>counts {p.weight}%</small></span><div class="track"><i style="width:{v ?? 0}%;background:{v === null || v === undefined ? 'transparent' : gradeColor(v >= 90 ? 'A' : v >= 75 ? 'B' : v >= 60 ? 'C' : 'D')}"></i></div><b>{v ?? '–'}</b></div>{/each}</div>
    </div>

    <div class="ot"><h3>Over time</h3><div class="key">{#each [['A', '90+'], ['B', '75+'], ['C', '60+'], ['D', 'below 60']] as [g, r]}<span><i style="background:{GRADE_FILL[g]}"></i><b>{g}</b> {r}</span>{/each}</div></div>
    <Chart option={opt} height={210} />
    {#each d.lead_changes as c}<p class="muted small">Lead changed {fmtDate(c.at)}: {name(c.old)} to {name(c.new)}</p>{/each}

    <h3>{all ? 'All items' : 'What cost points'} <span class="muted">{all ? d.rows.length : cost.length}</span></h3>
    {#each shown as r (r.id)}
      <button class="line" onclick={() => (openId = r.id)} title="Open its history"><span class="w"><b>{r.title}</b><small class="muted">{r.initiative_name ?? r.label} · due {fmtDate(r.due)} · {part(r)}</small></span>
        <span class="y" class:ok={!r.why.length}>{r.why.length ? r.why.join(', ') : 'full marks'}</span>{#if r.weight > 1}<em title="The initiative's priority makes it count more">×{r.weight}</em>{/if}</button>
    {:else}<p class="muted">{d.rows.length ? 'Nothing: every item got full marks.' : 'Nothing was due in this period.'}</p>{/each}
    {#if d.rows.length > shown.length || all}<button class="btn ghost sm" onclick={() => (all = !all)}>{all ? 'Only what cost points' : cost.length > shown.length ? `Show all ${d.rows.length} items` : `Show the other ${d.rows.length - shown.length} too`}</button>{/if}

    <h3>Notes</h3>
    {#each d.notes as n}<div class="note"><b>{name(n.actor)}</b> <span class="muted small">{fmtDateTime(n.at)}</span><p>{n.body}</p></div>{/each}
    {#if writing}<textarea rows="3" maxlength="2000" bind:value={note} placeholder="What should the risk team and the lead know about this score?" aria-label="Note"></textarea>
      <div class="row acts"><button class="btn primary sm" disabled={busy || !note.trim()} onclick={send}>Add note</button><button class="btn ghost sm" onclick={() => (writing = false)}>Cancel</button></div>
    {:else}<button class="btn sm" onclick={() => (writing = true)}>{d.notes.length ? 'Add a note' : 'Comment or dispute'}</button>{/if}
    <details><summary>How the score works</summary>
      <p>Each item is judged on the date agreed for it. Full marks for reporting it finished by then; after that the mark falls to zero over 30 days. The time the risk team takes to sign off or to send something back never counts. A block reported before the date pauses the clock for up to 14 days. Moving a date counts only if it was moved before it passed. Items pushed back with a reason, withdrawn or never prioritised don't count.</p>
      <p>Items of critical initiatives count double, high ones one and a half times. A is 90 or more, B 75, C 60. The score belongs to the SWCI, not to a person.</p></details>
  {/if}
{/snippet}
{#if openId !== null}<WorkItemDialog id={openId} onclose={() => (openId = null)} onchanged={() => load(key)} />{/if}

<style>
  .bar { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; margin-bottom: 18px; } .sel { width: 150px; }
  .top { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.5fr); gap: 28px; } .now p { margin: 10px 0 0; } .now p + p { margin-top: 4px; }
  .parts { display: flex; flex-direction: column; gap: 10px; } .part { display: grid; grid-template-columns: 170px minmax(60px, 1fr) 32px; align-items: center; gap: 12px; } .part span { font-size: var(--text-md); font-weight: 600; line-height: 1.3; } .part small { display: block; font-weight: 400; color: var(--text-4); font-size: var(--text-sm); } .part b { text-align: right; font-family: var(--font-display); font-variant-numeric: tabular-nums; }
  .track { height: 8px; border-radius: 5px; background: var(--bg-3); overflow: hidden; } .track i { display: block; height: 100%; border-radius: 5px; }
  h3 { margin: 24px 0 8px; font-size: 14px; } h3 span { font-weight: 500; }
  .ot { display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 0 16px; } .key { display: flex; flex-wrap: wrap; gap: 4px 14px; font-size: var(--text-sm); color: var(--text-3); } .key span { display: inline-flex; align-items: center; gap: 5px; } .key i { width: 10px; height: 10px; border-radius: 3px; }
  .line { display: flex; align-items: center; gap: 14px; width: 100%; padding: 9px 10px; border: 0; border-radius: 10px; background: none; font: inherit; text-align: left; color: var(--text-1); cursor: pointer; } .line:hover { background: var(--row-hover); }
  .w { flex: 1; min-width: 0; display: flex; flex-direction: column; line-height: 1.4; } .w b { font-weight: 600; } .w b, .w small { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } .y { max-width: 42%; text-align: right; font-size: var(--text-md); color: var(--error); } .y.ok { color: var(--success); } .line em { font-style: normal; font-weight: 650; color: var(--text-4); }
  .note { padding: 8px 0; } .note p { margin: 2px 0 0; white-space: pre-wrap; } textarea { width: 100%; } .acts { margin-top: 8px; }
  .inl { padding: 14px 18px 18px; transition: opacity .15s; } .inl.stale { opacity: .55; }
  .ih { display: flex; align-items: baseline; gap: 10px; margin-bottom: 12px; min-width: 0; } .ih b { font-size: 15px; color: var(--accent); } .ih span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 15px; font-weight: 650; }
  .inl .bar { margin-bottom: 12px; } .inl h3 { margin-top: 18px; }
  details { margin-top: 22px; color: var(--text-3); } summary { cursor: pointer; font-weight: 600; } details p { margin: 8px 0 0; max-width: 75ch; }
  @media (max-width: 640px) { .top { grid-template-columns: minmax(0, 1fr); gap: 18px; } .part { grid-template-columns: 130px minmax(40px, 1fr) 30px; } .line { flex-wrap: wrap; gap: 4px 12px; } .w { flex-basis: 100%; } .y { max-width: none; text-align: left; } .w small { white-space: normal; } }
</style>

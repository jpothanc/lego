<script lang="ts">
  import NotifyDialog from '$lib/components/NotifyDialog.svelte';
  import AlertDialog from '$lib/components/AlertDialog.svelte';
  import { onLive } from '$lib/live.svelte';
  // One application: pick what it works on next, order it, set the date, email
  // the SWCI, follow and sign off.
  import { page } from '$app/state';
  import { api } from '$lib/api';
  import DataGrid from '$lib/components/DataGrid.svelte';
  import type { Mail } from '$lib/components/EmailChoice.svelte';
  import PrioritiseDialog, { type PrioItem } from '$lib/components/PrioritiseDialog.svelte';
  import QuickPrioritise from '$lib/components/QuickPrioritise.svelte';
  import SwciRail from '$lib/components/SwciRail.svelte';
  import { goto } from '$app/navigation';
  import MailPreview from '$lib/components/MailPreview.svelte';
  import Icon from '$lib/components/Icon.svelte';
  import ScoreChip from '$lib/components/ScoreChip.svelte';
  import WorkItemDialog from '$lib/components/WorkItemDialog.svelte';
  import WorkList from '$lib/components/WorkList.svelte';
  import { fmtDate } from '$lib/format';
  import type { GridColumn } from '$lib/grid';
  import { STATUS } from '$lib/schema';
  import { risksOn, session, teamOf } from '$lib/session.svelte';
  import { toast } from '$lib/toast.svelte';
  import { REPORTED, type AppRow, type AppWork, type Candidate, type WorkItem } from '$lib/work';

  const id = $derived(Number(page.params.id));
  const base = $derived(`/api/v1/work/applications/${id}`);
  let d = $state<AppWork | null>(null);
  let error = $state('');
  let seq = 0;
  async function load() {
    const n = ++seq;
    try { const r = await api.get<AppWork>(base); if (n === seq) { if (!risksOn()) r.candidates = r.candidates.filter((c) => c.kind === 'item'); d = r; error = ''; } }
    catch (e) { if (n === seq) error = (e as Error).message; }
  }
  $effect(() => { void id; d = null; selected = []; if (session.me) load(); });
  // Something new arrived (live updates): reload at once.
  $effect(() => onLive(() => { load(); loadUnsent(); }));
  let unsent = $state(0);
  let notifying = $state(false);
  async function loadUnsent() { try { unsent = (await api.get<{ total: number }>(`/api/v1/work/notices?app_id=${id}`)).total; } catch { unsent = 0; } }
  $effect(() => { void id; if (session.me) loadUnsent(); });
  const open = $derived((d?.items ?? []).filter((w) => w.state === 'open').sort((a, b) => a.rank - b.rank));
  const done = $derived((d?.items ?? []).filter((w) => w.state === 'done'));
  let openId = $state<number | null>(null);

  // ── choose ───────────────────────────────────────────────────────────
  let selected = $state<(string | number)[]>([]);
  const key = (c: Candidate) => `${c.kind}:${c.ref_id}`;
  const cols: GridColumn<Candidate>[] = [
    { key: 'source', label: 'From', width: 210 }, { key: 'label', label: 'ID', width: 110, text: (c) => (c.kind === 'risk' ? c.label : '') }, { key: 'title', label: 'Title', width: 360 },
    { key: 'severity', label: 'Severity', width: 100 }, { key: 'score', label: 'Score', width: 80, align: 'right' },
    { key: 'status', label: 'Status', width: 130, text: (c) => (c.kind === 'item' ? STATUS[c.status]?.label ?? c.status : c.status) }, { key: 'due_date', label: 'Due', width: 110 },
  ];
  let prio = $state<PrioItem[] | null>(null);
  const picked = $derived<PrioItem[]>(d ? d.candidates.filter((c) => selected.includes(key(c))).map((c) => ({ app: { id: d!.application.id, swci: d!.application.swci, name: d!.application.name }, kind: c.kind, ref_id: c.ref_id, title: c.title, sub: c.label, due: c.due_date })) : []);
  // The other SWCIs, beside this page.
  let apps = $state.raw<AppRow[]>(api.last<{ items: AppRow[] }>('/api/v1/work/overview')?.items ?? []);
  let railView = $state<'all' | 'todo'>('all');
  let railFind = $state('');
  async function loadApps() { try { apps = (await api.get<{ items: AppRow[] }>('/api/v1/work/overview')).items; } catch { /* the page works without the list */ } }
  $effect(() => { if (session.me) loadApps(); });
  // The next one with something to prioritise, further down or from the top again.
  const next = $derived.by(() => {
    const i = apps.findIndex((a) => a.id === id), n = [...apps.slice(i + 1), ...apps.slice(0, Math.max(0, i))].find((a) => a.todo > 0 && a.can_manage);
    return n ? { label: `Next: ${n.swci}`, go: () => goto('/work/' + n.id, { noScroll: true }) } : null;
  });
  const reload = () => { load(); loadApps(); };
  function openForm() { prio = picked; }
  async function move(i: number, by: -1 | 1) {
    const ids = open.map((w) => w.id);
    [ids[i], ids[i + by]] = [ids[i + by], ids[i]];
    try { await api.put(base + '/order', { ids }); } catch (e) { toast((e as Error).message, 'error'); }
    load();
  }

  let nudge = $state(false);

  let mailOpen = $state(false);
</script>

<div class="page dense" class:wide={apps.length > 1}>
  {#if apps.length > 1}<SwciRail {apps} {id} bind:view={railView} bind:find={railFind} />{/if}
  <div class="main"><a class="small back" href="/work"><Icon name="arrowLeft" size={13} />Priorities</a>
  {#if error}<div class="card empty"><strong>Not available</strong>{error}</div>
  {:else if !d}<div class="skeleton" style="height:300px"></div>
  {:else}
    <div class="page-head">
      <div><h1><span class="mono">{d.application.swci}</span> {d.application.name}</h1>
        <div class="sub">{#if d.application.crew}Crew {d.application.crew} ·&nbsp;{/if}{teamOf(d.application.stream_id)?.name ?? 'No stream'} ·
          Lead: {#if d.leads.length}{#each d.leads as l, i}{i ? (d.leads[i - 1].is_default ? ' · Delegate: ' : ', ') : ''}<b>{l.display_name}</b>{/each}{:else}<span class="amber">none yet</span>{/if}{#if d.application.email_group} · Email group: {d.application.email_group}{/if}</div></div>
      <div class="row">
        {#if d.can_manage}<a class="btn sm" href={risksOn() ? '/work?tab=contacts' : '/admin?tab=swcis'}><Icon name="team" size={13} />Lead and delegate</a>
          <button class="btn sm primary" disabled={!open.some((w) => !REPORTED.includes(w.status))} onclick={() => (nudge = true)}><Icon name="bell" size={13} />Send alert</button>
          {#if unsent}<button class="btn sm primary" onclick={() => (notifying = true)} title="Email this SWCI's leads only what changed since their last email"><Icon name="send" size={13} />Notify leads · {unsent}</button>{/if}
          <button class="btn sm" disabled={!open.some((w) => !REPORTED.includes(w.status))} onclick={() => (mailOpen = true)}><Icon name="message" size={13} />Email the SWCI</button>{/if}
      </div>
    </div>

    <section class="card">
      <div class="card-head"><h3>Priorities</h3><span class="muted small">{open.length} open</span></div>
      {#key id}<WorkList items={[...open, ...done]} one height="min(300px, 38vh)" onopen={(x) => (openId = x)} onchanged={load} none={d.can_manage ? 'Nothing prioritised. Choose from the list below.' : 'Nothing prioritised.'}>
        {#snippet lead(w: WorkItem)}{@const i = open.indexOf(w)}{#if d!.can_manage && open.length > 1 && i >= 0}<span class="mv"><button disabled={i === 0} onclick={() => move(i, -1)} aria-label="Move up" title="Higher priority"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6"><path d="m6 15 6-6 6 6" /></svg></button><b>{i + 1}</b><button disabled={i === open.length - 1} onclick={() => move(i, 1)} aria-label="Move down" title="Lower priority"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6"><path d="m6 9 6 6 6-6" /></svg></button></span>{/if}{/snippet}
      </WorkList>{/key}
    </section>

    {#if d.can_manage}
      <section class="card">
        <div class="card-head"><h3>Choose what to work on next</h3><span class="muted small">{d.candidates.length} {risksOn() ? 'open risks and initiative rows on this application' : 'items not prioritised yet'}</span></div>
        <div class="qb">{#key id}<QuickPrioritise items={picked} leads={{ [d.application.id]: d.leads }} onmore={openForm} ondone={() => { selected = []; reload(); }} {next} />{/key}</div>
        <DataGrid rows={d.candidates} columns={d.candidates.some((c) => c.kind === 'risk') ? cols : cols.filter((c) => !['label', 'severity', 'score'].includes(c.key))} rowKey={key} selectable bind:selected onrowopen={(c) => (selected = selected.includes(key(c)) ? selected.filter((x) => x !== key(c)) : [...selected, key(c)])} height="min(320px, 40vh)" storageKey="work-cand" exportName={`candidates-${d.application.swci}`}>
          {#snippet empty()}<strong>Nothing left to prioritise</strong>Everything on this SWCI is prioritised or done.{/snippet}
          {#snippet cell(c: Candidate, k: GridColumn<Candidate>)}
            {#if k.key === 'label'}{#if c.kind === 'risk'}<a class="mono" href="/risks/{c.ref_id}">{c.label}</a>{/if}
            {:else if k.key === 'score'}<ScoreChip score={c.score} label={false} />
            {:else if k.key === 'due_date'}{c.due_date ? fmtDate(c.due_date) : ''}
            {:else}{k.text ? k.text(c) : (c as any)[k.key] ?? ''}{/if}
          {/snippet}
        </DataGrid>
      </section>
    {/if}
  {/if}</div>
</div>

{#if notifying}<NotifyDialog appId={id} onclose={() => (notifying = false)} ondone={() => { notifying = false; loadUnsent(); load(); }} />{/if}
{#if openId !== null}<WorkItemDialog id={openId} onclose={() => (openId = null)} onchanged={reload} />{/if}

{#if prio && d}<PrioritiseDialog items={prio} leads={{ [d.application.id]: d.leads }} groups={d.application.email_group ? [d.application.id] : []} onclose={() => (prio = null)} ondone={() => { selected = []; reload(); }} />{/if}

{#if nudge && d}<AlertDialog apps={[{ id, swci: d.application.swci }]} about="The leads of {d.application.swci}" onclose={() => (nudge = false)} ondone={() => { nudge = false; load(); }} />{/if}

{#if mailOpen && d}<MailPreview title="Email the SWCI · {d.application.swci}" load={(message) => api.post(base + '/email/preview', { message: message || undefined })}
  send={async (message, to) => { await api.post(base + '/email/send', { message: message || undefined, confirm_recipients: to }); load(); }} onclose={() => (mailOpen = false)} />{/if}

<style>
  .page.wide { display: grid; grid-template-columns: 240px minmax(0, 1fr); gap: 10px; align-items: start; } .main { min-width: 0; } .qb { padding: 0 12px 2px; } @media (max-width: 1100px) { .page.wide { display: block; } }
  .back { display: inline-flex; align-items: center; gap: 4px; color: var(--text-3); margin-bottom: 4px; } section { margin-bottom: 10px; } section .card-head { padding-bottom: 4px !important; } section:has(.mv), section:last-child { padding-bottom: 6px; }
  h1 { font-size: 20px; } h1 .mono { color: var(--accent); font-size: var(--text-id); font-weight: 650; } .sub { margin-top: 1px; } .amber { color: var(--warning); }
  .mv { flex: none; display: flex; align-items: center; justify-content: center; gap: 1px; width: 54px; } .mv b { font-size: var(--text-sm); font-variant-numeric: tabular-nums; } .mv button { display: grid; place-items: center; width: 18px; height: 20px; padding: 0; border: 0; border-radius: 7px; background: none; color: var(--text-4); cursor: pointer; opacity: 0; transition: opacity .12s; } :global(.r:hover) .mv button, .mv button:focus-visible { opacity: 1; } .mv button:hover:not(:disabled) { background: var(--wash); color: var(--text-1); } .mv button:disabled { visibility: hidden; }
  @media (hover: none) { .mv button { opacity: 1; } }
</style>

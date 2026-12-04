<script lang="ts">
  // Prioritise the selected items with one click on a date. For one SWCI the lead is chosen right here (its
  // lead first); across several, each SWCI's lead gets theirs. The last step can be undone. Anything more
  // (note, a lead per item, dates per item, email) is behind "More…".
  import { api, ApiError } from '$lib/api';
  import DatePicker from './DatePicker.svelte';
  import Select from './Select.svelte';
  import Icon from './Icon.svelte';
  import type { PrioItem } from './PrioritiseDialog.svelte';
  import { session } from '$lib/session.svelte';
  import { toast } from '$lib/toast.svelte';
  import { defaultLead, isoIn, leadOptions, nextFriday, type Lead } from '$lib/work';

  let { items, onmore, ondone, next, leads = {} }:
    { items: PrioItem[]; onmore: () => void; ondone: () => void; next?: { label: string; go: () => void } | null; leads?: Record<number, Lead[]> } = $props();
  const DATES = [{ label: 'Next Friday', v: nextFriday() }, { label: '1 week', v: isoIn(7) }, { label: '2 weeks', v: isoIn(14) }, { label: '3 weeks', v: isoIn(21) }, { label: '4 weeks', v: isoIn(28) }].sort((a, b) => a.v.localeCompare(b.v));
  const short = (v: string) => new Date(v + 'T12:00:00').toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' });
  const plural = (n: number, w: string) => `${n} ${w}${n === 1 ? '' : 's'}`;
  let busy = $state('');
  let last = $state<{ ids: number[]; text: string } | null>(null);
  const swcis = $derived(new Set(items.map((i) => i.app.id)).size);
  // Who gets them: one SWCI, so one choice. Back to its lead whenever the SWCI changes.
  const one = $derived(swcis === 1 ? items[0].app.id : null);
  const theirs = $derived(one === null ? [] : leads[one] ?? []);
  const leadOpts = $derived(leadOptions(theirs));
  let who = $state<string | null>(null);
  let whoFor = -1;
  $effect(() => { if (one !== null && one !== whoFor) { whoFor = one; who = defaultLead(theirs); } });
  const whoName = $derived(theirs.find((l) => l.user_id === who)?.display_name ?? '');
  const own = $derived(items.length > 0 && items.every((i) => i.due && i.due.slice(0, 10) >= isoIn(0)));
  const mails = $derived(!!session.me?.mail?.on && session.me.mail.work);

  // One click is enough for a few; for a lot, ask once.
  const MANY = 50;
  let sure = $state<{ date: string | null } | null>(null);
  $effect(() => { void items.length; sure = null; });
  async function give(date: string | null, yes = false) {
    if (busy || !items.length) return;
    if (items.length > MANY && !yes) { sure = { date }; return; }
    sure = null;
    const xs = items, by = new Map<number, PrioItem[]>();
    for (const i of xs) by.set(i.app.id, [...(by.get(i.app.id) ?? []), i]);
    const ids: number[] = [], failed: string[] = [];
    let at = 0;
    for (const [a, list] of by) {
      busy = by.size > 1 ? `${++at} of ${by.size} SWCIs…` : 'Saving…';
      try {
        const r = await api.post<{ ids: number[] }>(`/api/v1/work/applications/${a}/prioritise`, {
          due_date: date ?? list[0].due!.slice(0, 10), assignee: (one === a && who) || undefined, entries: list.map((i) => ({ kind: i.kind, ref_id: i.ref_id, due_date: date ? undefined : i.due!.slice(0, 10) })) });
        ids.push(...r.ids);
      } catch (e) { failed.push(`${list[0].app.swci}: ${e instanceof ApiError ? Object.values(e.fieldErrors)[0] ?? e.message : (e as Error).message}`); }
    }
    busy = '';
    const early = date ? xs.filter((i) => i.due && i.due.slice(0, 10) < date).length : 0;
    if (ids.length) last = { ids, text: `${plural(ids.length, 'item')} given to ${one !== null && whoName ? whoName : swcis > 1 ? 'each SWCI lead' : 'the SWCI lead'} ${date ? `by ${short(date)}` : 'by their own dates'}${early && !failed.length ? `. ${early} ${early === 1 ? 'has' : 'have'} an earlier date of ${early === 1 ? 'its' : 'their'} own` : ''}` };
    if (failed.length) toast(failed.length > 2 ? `${failed.slice(0, 2).join('. ')}. And ${failed.length - 2} more` : failed.join('. '), 'error', 8000);
    ondone();
  }
  async function undo() {
    const ids = last!.ids; last = null;
    let n = 0, e1 = '';
    busy = 'Undoing…';
    for (const id of ids) try { await api.post(`/api/v1/work/items/${id}/withdraw`, { version: 1, comment: 'Undone' }); n++; } catch (e) { e1 = (e as Error).message; }
    busy = '';
    toast(n === ids.length ? `${plural(n, 'item')} taken back` : `${n} of ${ids.length} taken back. ${e1}`, n === ids.length ? 'ok' : 'error', 5000);
    ondone();
  }
</script>

<div class="qp" class:on={items.length > 0} aria-live="polite">
  {#if busy}<b>{busy}</b>
  {:else if sure && items.length}
    <b>Prioritise {plural(items.length, 'item')}{swcis > 1 ? ` in ${swcis} SWCIs` : ''} {sure.date ? `by ${short(sure.date)}` : 'by their own dates'}?</b><button class="btn sm primary" onclick={() => give(sure!.date, true)}>Prioritise</button><button class="btn sm" onclick={() => (sure = null)}>Cancel</button>
  {:else if items.length}
    <b>{plural(items.length, 'item')}{swcis > 1 ? ` in ${swcis} SWCIs` : ''}</b>
    {#if one !== null && leadOpts.length > 1}<span class="by">to</span><span class="who"><Select size="sm" bind:value={who} options={leadOpts} label="SWCI lead" /></span>
    {:else if one !== null && leadOpts.length === 1}<span class="by">to</span><b class="nm">{leadOpts[0].label}</b>
    {:else if one !== null}<span class="warn">No SWCI lead yet</span>
    {:else}<span class="by">to each SWCI's lead,</span>{/if}<span class="by">done by</span>
    {#each DATES as d (d.label)}<button class="d" title="{short(d.v)}. Goes to {whoName || 'the SWCI lead'}{mails ? ', who is emailed' : ''}" onclick={() => give(d.v)}>{d.label}<small>{short(d.v).replace(/^\w+,? /, '')}</small></button>{/each}
    {#if own}<button class="d" title="Each item by its own date" onclick={() => give(null)}>Own date</button>{/if}
    <span class="pick"><DatePicker size="sm" value="" min={isoIn(0)} clearable={false} label="Another date" onchange={(v) => v && give(v)} /></span>
    <button class="btn ghost sm" title="Note, a lead per item, dates per item, email" onclick={onmore}>More…</button>
  {:else if last}
    <span class="ok"><Icon name="check" size={13} /></span><span class="done">{last.text}</span><button class="btn ghost sm" onclick={undo}>Undo</button>{#if next}<button class="btn sm primary" onclick={() => { last = null; next!.go(); }}>{next.label}<Icon name="chevronRight" size={13} /></button>{/if}
  {:else}<span class="hint">Tick items, then click a date</span>{#if next}<button class="btn ghost sm" onclick={next.go}>{next.label}<Icon name="chevronRight" size={13} /></button>{/if}{/if}
</div>

<style>
  .qp { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; min-height: 34px; } b { font-weight: 640; white-space: nowrap; } .by, .hint { color: var(--text-4); } .d { display: inline-flex; align-items: baseline; gap: 6px; height: 30px; padding: 0 12px; border: 0; border-radius: 999px; background: var(--sel); color: var(--sel-fg); font: inherit; font-size: 12.5px; font-weight: 640; line-height: 30px; cursor: pointer; transition: background .14s; } .d:hover { background: var(--sel-2); } .d:active { transform: scale(.97); } .d small { font-size: 11px; font-weight: 500; opacity: .75; } .pick { width: 132px; } .who { width: 190px; } .nm { color: var(--text-1); } .warn { color: #b45309; font-weight: 600; } .ok { display: grid; place-items: center; width: 22px; height: 22px; border-radius: 50%; background: var(--success-soft); color: var(--success); }
  @media (max-width: 760px) { .d { height: 36px; } }
</style>

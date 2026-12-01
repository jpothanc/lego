<script module lang="ts">
  export interface PrioItem { app: { id: number; swci: string; name: string }; kind: 'risk' | 'item'; ref_id: number; title: string; sub: string; color?: string; due: string | null }
</script>

<script lang="ts">
  // Prioritise: when and what to say on one side, the items by SWCI on the other. Tick some items and
  // a date goes to those; with nothing ticked it goes to all that have no date of their own yet.
  import { onMount } from 'svelte';
  import { api, ApiError } from '$lib/api';
  import DatePicker from './DatePicker.svelte';
  import EmailChoice, { type Mail } from './EmailChoice.svelte';
  import Icon from './Icon.svelte';
  import Modal from './Modal.svelte';
  import SearchBox from './SearchBox.svelte';
  import Select from './Select.svelte';
  import { fmtDate } from '$lib/format';
  import { session } from '$lib/session.svelte';
  import { toast } from '$lib/toast.svelte';
  import { defaultLead, isoIn, leadOptions, nextFriday, type Lead } from '$lib/work';

  let { items, leads, groups = [], onclose, ondone }:
    { items: PrioItem[]; leads: Record<number, Lead[]>; groups?: number[]; onclose: () => void; ondone: () => void } = $props();
  interface Line extends PrioItem { key: string; own: string | null; lead: string | null; edit: boolean }
  // svelte-ignore state_referenced_locally
  let lines = $state<Line[]>(items.map((i) => ({ ...i, key: `${i.app.id}:${i.kind}:${i.ref_id}`, own: null, lead: null, edit: false })));
  let due = $state(nextFriday());
  let note = $state('');
  // svelte-ignore state_referenced_locally
  let who = $state<Record<number, string | null>>(Object.fromEntries(items.map((i) => [i.app.id, defaultLead(leads[i.app.id] ?? [])])));
  let email = $state(!!session.me?.mail?.on && session.me.mail.work);
  let find = $state('');
  let busy = $state(false);
  let bad = $state<Record<number, string>>({});
  let badLine = $state<Record<string, string>>({});
  let anything = $state(false);

  // Start on the dates, not inside a text box (which is where a window puts the cursor by itself).
  let quick: HTMLDivElement;
  onMount(() => { const t = setTimeout(() => quick?.querySelector<HTMLElement>('button.on')?.focus({ preventScroll: true }), 30); return () => clearTimeout(t); });

  const PAGE = 60;
  let cap = $state(PAGE);
  const QUICK = [{ label: 'End of next week', v: nextFriday() }, { label: '1 week', v: isoIn(7) }, { label: '2 weeks', v: isoIn(14) }, { label: '3 weeks', v: isoIn(21) }, { label: '4 weeks', v: isoIn(28) }, { label: '6 weeks', v: isoIn(42) }, { label: '2 months', v: isoIn(61) }];
  const short = (v: string) => new Date(v + 'T12:00:00').toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' });
  const byApp = (xs: Line[]) => [...xs.reduce((m, l) => m.set(l.app.id, [...(m.get(l.app.id) ?? []), l]), new Map<number, Line[]>())];
  const all = $derived(byApp(lines));
  const hits = $derived.by(() => { const w = find.trim().toLowerCase().split(/\s+/).filter(Boolean); return lines.filter((l) => w.every((x) => `${l.app.swci} ${l.app.name} ${l.title} ${l.sub}`.toLowerCase().includes(x))); });
  const shown = $derived(byApp(hits.slice(0, cap)));
  $effect(() => { void find; cap = PAGE; });

  // ── ticked items ──
  let ticked = $state<string[]>([]);
  let lastTick: string | null = null;
  const dateOf = (l: Line) => l.own ?? due;
  const tickedLines = $derived(lines.filter((l) => ticked.includes(l.key)));
  const rest = $derived(lines.filter((l) => !l.own).length);
  const target = $derived(tickedLines.length ? tickedLines : lines.length === 1 ? lines : lines.filter((l) => !l.own));
  // The date the buttons show as chosen: that of the ticked items if they agree, otherwise of all the others.
  const current = $derived(tickedLines.length ? (new Set(tickedLines.map(dateOf)).size === 1 ? dateOf(tickedLines[0]) : '') : rest || !lines.length ? due : '');
  function tick(l: Line, e?: MouseEvent) {
    const on = !ticked.includes(l.key), flat = shown.flatMap(([, xs]) => xs.map((x) => x.key));
    const a = lastTick ? flat.indexOf(lastTick) : -1, b = flat.indexOf(l.key);
    const keys = e?.shiftKey && a >= 0 && b >= 0 ? flat.slice(Math.min(a, b), Math.max(a, b) + 1) : [l.key];
    ticked = on ? [...new Set([...ticked, ...keys])] : ticked.filter((k) => !keys.includes(k));
    lastTick = l.key;
  }
  const allIn = (xs: Line[]) => xs.length > 0 && xs.every((l) => ticked.includes(l.key));
  function tickAll(xs: Line[]) { const k = xs.map((l) => l.key); ticked = allIn(xs) ? ticked.filter((x) => !k.includes(x)) : [...new Set([...ticked, ...k])]; lastTick = null; }
  let said = $state('');
  function setDate(v: string) {
    if (!v) return;
    if (tickedLines.length) {
      for (const l of tickedLines) { l.own = v; l.edit = false; }
      said = `${plural(tickedLines.length, 'item')} by ${short(v)}`;
      ticked = []; lastTick = null;       // ready for the next few
    } else { due = v; if (lines.length === 1) lines[0].own = null; said = ''; }
  }
  function sameAsRest() { for (const l of tickedLines) l.own = null; ticked = []; said = ''; }
  const dates = $derived([...lines.reduce((m, l) => m.set(dateOf(l), (m.get(dateOf(l)) ?? 0) + 1), new Map<string, number>())].sort(([a], [b]) => (a < b ? -1 : 1)));
  function tickDate(d: string) { tickAll(lines.filter((l) => dateOf(l) === d)); }

  const noLead = $derived(all.filter(([a]) => !(leads[a] ?? []).some((l) => l.active) && !groups.includes(a)));
  // Finishing after the item's own date (it expires, say) is usually a mistake.
  const after = $derived(lines.filter((l) => l.due && (l.own ?? due) > l.due.slice(0, 10)));
  const plural = (n: number, w: string) => `${n} ${w}${n === 1 ? '' : 's'}`;

  const body = (a: number, xs: Line[]) => ({ due_date: due, note: note.trim() || undefined, assignee: who[a] || undefined,
    entries: xs.map((l) => ({ kind: l.kind, ref_id: l.ref_id, due_date: l.own || undefined, assignee: l.lead || undefined })) });
  function remove(l: Line) { ticked = ticked.filter((k) => k !== l.key); lines = lines.filter((x) => x.key !== l.key); if (!lines.length) close(); else if (lines.length === 1 && lines[0].own) { due = lines[0].own; lines[0].own = null; ticked = []; } }
  function close() { onclose(); if (anything) ondone(); }
  async function save() {
    busy = true; bad = {}; badLine = {};
    let n = 0; const mailed = new Set<string>(), left: Line[] = [];
    for (const [a, xs] of byApp(lines)) {
      try {
        const r = await api.post<{ ids: number[]; emailed?: string[] }>(`/api/v1/work/applications/${a}/prioritise`, { ...body(a, xs), ...(session.me?.mail?.on ? { email } : {}) });
        n += r.ids.length; r.emailed?.forEach((e) => mailed.add(e.toLowerCase())); anything = true;
      } catch (e) {
        left.push(...xs);
        const f = e instanceof ApiError ? e.fieldErrors : {};
        for (const [k, v] of Object.entries(f)) { const m = k.match(/^entries\.(\d+)\./); if (m && xs[Number(m[1])]) badLine[xs[Number(m[1])].key] = v; }
        bad[a] = Object.values(f)[0] ?? (e as Error).message;
      }
    }
    busy = false;
    if (n) toast(`${plural(n, 'item')} prioritised${mailed.size ? ` · email on its way to ${mailed.size} ${mailed.size === 1 ? 'address' : 'addresses'}` : ''}`, 'ok', 4000);
    // What went through is done; what didn't stays here with the reason.
    if (left.length) { lines = left; ticked = ticked.filter((k) => left.some((l) => l.key === k)); } else close();
  }
</script>

<Modal title="Prioritise {plural(lines.length, 'item')}" onclose={close} width={960}>
  <div class="g">
    <div class="plan">
      <section><h4>Done by</h4>
        {#if lines.length > 1}<div class="for" class:on={tickedLines.length > 0} aria-live="polite">{#if tickedLines.length}<Icon name="check" size={14} /><b>{plural(tickedLines.length, 'ticked item')}</b><button type="button" onclick={() => (ticked = [])}>Clear</button>
          {:else if said}<Icon name="check" size={14} /><span>{said}. {rest ? `Tick the next ones, or choose for the other ${rest}` : 'Tick others to change them'}</span>
          {:else}<span>{rest === lines.length ? `All ${rest} items. Tick some to give them another date` : rest ? `The other ${plural(rest, 'item')}` : 'Every item has its own date. Tick some to change them'}</span>{/if}</div>{/if}
        <div class="quick" bind:this={quick}>{#each QUICK as q (q.label)}<button type="button" class:on={current === q.v} aria-pressed={current === q.v} disabled={!target.length} onclick={() => setDate(q.v)}><b>{q.label}</b><span>{short(q.v)}</span></button>{/each}
          <div class="own" class:on={!!current && !QUICK.some((q) => q.v === current)}><b>Other date</b>{#key `${current}|${ticked.length}`}<DatePicker size="sm" value={current} onchange={(v) => v && setDate(v)} disabled={!target.length} min={isoIn(0)} clearable={false} label="Done by" />{/key}</div></div>
        {#if tickedLines.some((l) => l.own)}<button type="button" class="back" onclick={sameAsRest}>Same date as the rest</button>{/if}
        {#if after.length}<p class="warn"><Icon name="alert" size={13} />{plural(after.length, 'item')} {after.length === 1 ? 'has' : 'have'} an earlier date of {after.length === 1 ? 'its' : 'their'} own. <button type="button" onclick={() => { for (const l of after) l.own = l.due!.slice(0, 10) < isoIn(0) ? isoIn(0) : l.due!.slice(0, 10); }}>Use {after.length === 1 ? 'it' : 'those'}</button></p>{/if}</section>
      <section><h4>Note <span>optional</span></h4><textarea bind:value={note} rows="3" maxlength="1000" placeholder="What the SWCI leads should know" aria-label="Note"></textarea></section>
      <section><h4>Tell them</h4><EmailChoice kind="work" who="the leads{groups.length ? ' and the email group' : ''}" bind:value={email} disabled={!due || !lines.length} draft={() => api.post('/api/v1/work/applications/' + all[0][0] + '/email/draft', body(all[0][0], all[0][1])) as Promise<Mail>} />
        {#if all.length > 1}<p class="hint">The preview shows {all[0][1][0].app.swci}. Everyone gets one email with all their items.</p>{/if}
        {#if noLead.length}<p class="warn"><Icon name="alert" size={13} />{noLead.length === 1 ? `${noLead[0][1][0].app.swci} has` : `${noLead.length} SWCIs have`} no lead, so nobody is told.</p>{/if}</section>
    </div>

    <div class="list">
      {#if lines.length > 1}<div class="sel"><button type="button" class="cb" role="checkbox" aria-checked={allIn(hits) ? 'true' : ticked.length ? 'mixed' : 'false'} aria-label="Tick {find ? 'all found' : 'all'}" onclick={() => tickAll(hits)}><u>{#if allIn(hits)}<Icon name="check" size={12} />{:else if ticked.length}<s></s>{/if}</u>{ticked.length ? `${ticked.length} of ${lines.length} ticked` : find ? `Tick all ${hits.length} found` : 'Tick all'}</button>
        {#if dates.length > 1}<div class="fchips ds">{#each dates.slice(0, 6) as [d, n] (d)}{@const xs = lines.filter((l) => dateOf(l) === d)}<button type="button" class:on={allIn(xs)} title="Tick these {n}" onclick={() => tickDate(d)}>{d ? short(d).replace(/^\w+,? /, '') : 'no date'}<b>{n}</b></button>{/each}{#if dates.length > 6}<span>+{dates.length - 6} dates</span>{/if}</div>{/if}</div>{/if}
      {#if lines.length > 8}<div class="lh"><SearchBox size="sm" bind:value={find} placeholder="Find among {lines.length} items…" ariaLabel="Find an item" /></div>{/if}
      <div class="scroll">
        {#each shown as [a, xs] (a)}{@const app = xs[0].app}{@const opts = leadOptions(leads[a] ?? [])}{@const n = all.find(([x]) => x === a)?.[1].length ?? 0}
          <div class="app" class:err={!!bad[a]}>
            <div class="ah"><div class="an">{#if lines.length > 1}{@const mine = hits.filter((l) => l.app.id === a)}<button type="button" class="cb" role="checkbox" aria-checked={allIn(mine) ? 'true' : mine.some((l) => ticked.includes(l.key)) ? 'mixed' : 'false'} aria-label="Tick all of {app.swci}" onclick={() => tickAll(mine)}><u>{#if allIn(mine)}<Icon name="check" size={12} />{:else if mine.some((l) => ticked.includes(l.key))}<s></s>{/if}</u></button>{/if}<b>{app.swci}</b><span title={app.name}>{app.name}</span><em>{n}</em></div>
              <div class="as">{#if opts.length}<Select size="sm" bind:value={who[a]} options={opts} placeholder="All leads" label="Lead of {app.swci}" />{:else}<span class="warn">No lead yet</span>{/if}</div></div>
            {#if bad[a]}<p class="field-error">{bad[a]}</p>{/if}
            {#each xs as l (l.key)}{@const d = l.own ?? due}{@const on = ticked.includes(l.key)}
              <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
              <div class="it" class:ed={l.edit} class:tk={on} class:one={lines.length === 1} onclick={(e) => { if (lines.length > 1 && !(e.target as HTMLElement).closest('button, input, label, .ov')) { if (e.shiftKey) getSelection()?.removeAllRanges(); tick(l, e); } }}>
                {#if lines.length > 1}<button type="button" class="cb" role="checkbox" aria-checked={on} aria-label="Tick {l.title}" onclick={(e) => tick(l, e)}><u>{#if on}<Icon name="check" size={12} />{/if}</u></button>{/if}
                <i style="background:{l.color ?? 'var(--border-3)'}"></i><div class="tx"><b title={l.title}>{l.title}</b><small title={l.sub}>{l.sub}</small></div>
                <button type="button" class="dt" class:own={!!l.own && l.own !== due} class:late={!!l.due && d > l.due.slice(0, 10)} aria-expanded={l.edit} title={l.due && d > l.due.slice(0, 10) ? `Its own date is ${fmtDate(l.due)}` : 'Change the date or lead of this item'} onclick={() => (l.edit = !l.edit)}>{d ? short(d).replace(/^\w+,? /, '') : 'Date'}{#if l.lead && l.lead !== who[a]}<Icon name="user" size={12} />{/if}<Icon name="chevronDown" size={12} /></button>
                <button type="button" class="x" aria-label="Leave out {l.title}" title="Leave out" onclick={() => remove(l)}><Icon name="x" size={13} /></button>
                {#if l.edit}<div class="ov"><label>Done by<DatePicker size="sm" value={l.own ?? due} onchange={(v) => (l.own = v || null)} min={isoIn(0)} clearable={false} label="Date of {l.title}" /></label>
                  {#if opts.length > 1}<label>Lead<Select size="sm" value={l.lead ?? who[a]} onchange={(v) => (l.lead = v)} options={opts} placeholder="All leads" label="Lead of {l.title}" /></label>{/if}
                  {#if l.own || l.lead}<button type="button" class="btn ghost sm" onclick={() => { l.own = null; l.lead = null; l.edit = false; }}>Same as all</button>{/if}</div>{/if}
                {#if badLine[l.key]}<span class="field-error">{badLine[l.key]}</span>{/if}
              </div>
            {/each}
          </div>
        {:else}<p class="none">Nothing matches “{find}”.</p>{/each}
        {#if hits.length > cap}<button type="button" class="btn ghost sm more" onclick={() => (cap += PAGE)}>Show {Math.min(PAGE, hits.length - cap)} more of {hits.length - cap}</button>{/if}
      </div>
    </div>
  </div>
  {#snippet footer()}<div class="sum"><b>{plural(lines.length, 'item')}</b>{#if all.length > 1}{' '}on {plural(all.length, 'SWCI')}{/if}{#if dates.length === 1 && dates[0][0]}, by <b>{short(dates[0][0])}</b>{:else if dates.length > 1}, <span>{dates.length} different dates</span>{/if}</div>
    <button class="btn" onclick={close}>Cancel</button><button class="btn primary" disabled={busy || !due || !lines.length} onclick={save}>{busy ? 'Prioritising…' : `Prioritise ${lines.length}`}</button>{/snippet}
</Modal>

<style>
  .for { display: flex; align-items: center; gap: 8px; min-height: 38px; margin-bottom: 9px; padding: 8px 12px; border-radius: 13px; background: var(--wash-2); color: var(--text-3); font-size: var(--text-md); line-height: 1.35; } .for :global(svg) { flex: none; } .for.on { background: var(--sel); color: var(--sel-fg); } .for button { margin-left: auto; padding: 2px 8px; border: 0; border-radius: 8px; background: none; color: inherit; font: inherit; font-weight: 600; opacity: .75; cursor: pointer; } .for button:hover { opacity: 1; } .back { margin-top: 8px; padding: 6px 10px; border: 0; border-radius: 10px; background: none; color: var(--text-2); font: inherit; font-weight: 600; cursor: pointer; } .back:hover { background: var(--wash); } .quick button:disabled { opacity: .5; cursor: default; }
  .cb { display: inline-flex; align-items: center; gap: 10px; padding: 0; border: 0; background: none; color: var(--text-2); font: inherit; font-weight: 600; cursor: pointer; } .cb u { display: grid; place-items: center; width: 20px; height: 20px; border-radius: 7px; background: var(--bg-elev); box-shadow: inset 0 0 0 1.5px var(--border-3); text-decoration: none; transition: background .12s, box-shadow .12s; } .cb[aria-checked='true'] u, .cb[aria-checked='mixed'] u { background: var(--mark); color: var(--mark-fg); box-shadow: none; } .cb s { width: 10px; height: 2px; border-radius: 2px; background: currentColor; }
  .ds { margin-left: auto; } .sel { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 14px; min-height: 32px; margin-bottom: 8px; padding: 0 18px; }   .g { display: grid; grid-template-columns: 320px minmax(0, 1fr); gap: 28px; } .plan { display: flex; flex-direction: column; gap: 20px; } h4 { margin: 0 0 9px; font-size: 13.5px; font-weight: 650; } h4 span { font-weight: 400; color: var(--text-4); }
  .quick { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; } .quick > * { display: flex; flex-direction: column; align-items: flex-start; gap: 3px; padding: 11px 13px; border: 0; border-radius: 15px; background: var(--wash-2); color: var(--text-1); font: inherit; text-align: left; transition: background .15s, transform .15s; } .quick button { cursor: pointer; } .quick button:hover { background: var(--wash); } .quick button:active { transform: scale(.97); } .quick b { font-size: var(--text-md); font-weight: 650; } .quick span { font-size: var(--text-sm); color: var(--text-3); } .quick button.on { background: var(--sel); color: var(--sel-fg); } .quick button.on span { color: inherit; opacity: .85; } .own { padding-bottom: 8px !important; } .own.on { box-shadow: inset 0 0 0 2px var(--mark); }
  textarea { width: 100%; border-radius: 13px; } .hint { margin: 8px 0 0; color: var(--text-4); font-size: var(--text-sm); } .warn { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; margin: 9px 0 0; color: var(--warning); font-size: var(--text-sm); font-weight: 550; } .warn button { padding: 0; border: 0; background: none; font: inherit; font-weight: 700; color: inherit; text-decoration: underline; cursor: pointer; }
  .list { display: flex; flex-direction: column; min-width: 0; min-height: 0; } .lh { display: flex; margin-bottom: 10px; } .lh :global(> *) { flex: 1; } .scroll { max-height: min(540px, 58vh); overflow: auto; border-radius: 18px; background: var(--wash-2); padding: 6px; }
  .app + .app { margin-top: 6px; } .ah { position: sticky; top: -6px; z-index: 2; display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 9px 10px; border-radius: 12px; background: var(--bg-2); } .an { min-width: 0; display: flex; align-items: center; gap: 8px; } .an b { flex: none; font-family: var(--font-mono); color: var(--accent); font-weight: 650; } .an span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--text-3); } .an em { flex: none; padding: 1px 8px; border-radius: 999px; background: var(--bg-elev); font-style: normal; font-size: var(--text-sm); font-weight: 650; color: var(--text-3); } .as { flex: none; width: 176px; } .as .warn { margin: 0; justify-content: flex-end; } .app.err .ah { background: var(--error-soft); } .app > .field-error { margin: 6px 10px; }
  .it { display: grid; grid-template-columns: 22px 8px minmax(0, 1fr) auto auto; align-items: center; gap: 4px 12px; padding: 8px 8px 8px 12px; border-radius: 13px; transition: background .12s; } .it:hover { background: var(--row-hover); } .it:not(.one) { cursor: pointer; } .it.one { grid-template-columns: 8px minmax(0, 1fr) auto auto; } .it.tk { background: var(--sel-row); } .it.ed { background: var(--bg-elev); box-shadow: var(--shadow-sm); } .it > i { width: 8px; height: 8px; border-radius: 50%; } .tx { min-width: 0; line-height: 1.4; } .tx b, .tx small { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } .tx b { font-weight: 600; } .tx small { color: var(--text-4); font-size: var(--text-sm); }
  .dt { display: inline-flex; align-items: center; gap: 5px; padding: 5px 9px; border: 0; border-radius: 10px; background: none; font: inherit; font-size: var(--text-md); color: var(--text-3); cursor: pointer; } .dt:hover, .ed .dt { background: var(--wash); color: var(--text-1); } .dt.own { color: var(--info); font-weight: 650; } .dt.late { color: var(--warning); font-weight: 650; }
  .x { display: grid; place-items: center; width: 28px; height: 28px; padding: 0; border: 0; border-radius: 50%; background: none; color: var(--text-4); cursor: pointer; opacity: .55; } .it:hover .x, .x:focus-visible { opacity: 1; } .x:hover { background: var(--error-soft); color: var(--error); } .ov { grid-column: 3 / -1; cursor: default; display: flex; flex-wrap: wrap; align-items: flex-end; gap: 10px; padding: 4px 0 4px; } .ov label { display: flex; flex-direction: column; gap: 3px; width: 165px; font-size: var(--text-sm); font-weight: 600; color: var(--text-3); } .it > .field-error { grid-column: 3 / -1; } .one .ov, .one > .field-error { grid-column: 2 / -1; }
  .none { padding: 26px; text-align: center; color: var(--text-4); } .more { width: 100%; justify-content: center; margin-top: 4px; } .sum { margin-right: auto; color: var(--text-3); } .sum b { color: var(--text-1); font-weight: 650; } .sum span { color: var(--info); }
  @media (max-width: 860px) { .g { grid-template-columns: minmax(0, 1fr); gap: 20px; } .list { order: -1; } .scroll { max-height: 42vh; } } @media (max-width: 480px) { .as { width: 130px; } .sum { flex-basis: 100%; } }
</style>

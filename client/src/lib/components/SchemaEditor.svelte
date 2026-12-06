<script lang="ts">
  // Column designer used by initiatives, templates and the paste wizard. Type a name and press
  // Enter (the type is guessed, several can be pasted), drag to order, and set up the chosen
  // column beside the list. Below: how the rows will look.
  import { onDestroy, tick } from 'svelte';
  import { draft, TYPES, typeLabel, type ColType, type Draft } from '$lib/schema';
  import Icon from './Icon.svelte';

  let { rows = $bindable(), errors = {}, keepHidden = false }:
    { rows: Draft[]; errors?: Record<number, string>; /** existing columns are hidden (data kept) rather than dropped */ keepHidden?: boolean } = $props();

  const ICON: Record<ColType, string> = {
    text: 'M5 7V5h14v2M12 5v14M9 19h6', number: 'M10 4 8 20M16 4l-2 16M4 9h16M4 15h16', date: 'M4 6h16v14H4zM4 10h16M8 3v4M16 3v4',
    boolean: 'M4 12l5 5L20 6', dropdown: 'M4 6h16M4 12h10M4 18h7M16 15l3 3 3-3', multiselect: 'M4 6l2 2 3-4M4 14l2 2 3-4M13 6h8M13 15h8',
    url: 'M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7L12 5M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7L12 19', user: 'M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2M12 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z',
  };
  const TINT: Record<ColType, string> = { text: '#64748b', number: '#4f6bed', date: '#0d7f75', boolean: '#1f8a5b', dropdown: '#a86b00', multiselect: '#c4501c', url: '#17739f', user: '#c2366b' };
  const SAMPLE: Record<ColType, string> = { text: 'Text', number: '42', date: '11 Dec 2026', boolean: 'Yes', dropdown: 'Choice', multiselect: 'One, two', url: 'example.com', user: 'Alex Kim' };
  const HAS = (t: string) => t === 'dropdown' || t === 'multiselect';
  const NO_KEY = ['boolean', 'multiselect'];
  /** A first guess from the name; only ever for a column that is new. */
  function guess(n: string): ColType {
    const s = ' ' + n.toLowerCase().replace(/[^a-z0-9%#]+/g, ' ') + ' ';
    if (/ (url|link|wiki|website|confluence|jira link|plan url) /.test(s)) return 'url';
    if (/ (owner|person|contact|assignee|approver|manager|reviewer|engineer) $/.test(s)) return 'user';
    if (/ (date|expires|expiry|expiration|deadline|when|due|since|until|cutover|scheduled|renewal) | on $/.test(s)) return 'date';
    if (/^ (is|has|needs|can) | (enabled|required|needed|vaulted|encrypted|approved|compliant|y n|yes no) /.test(s)) return 'boolean';
    if (/ (count|number of|total|amount|cost|price|size|age|days|hours|cores|licences|licenses|gb|percent|%|score|qty|quantity) /.test(s)) return 'number';
    return 'text';
  }

  // Blank starters are noise here: the box below the list is where a column begins.
  // svelte-ignore state_referenced_locally
  if (rows.some((r) => !r.key && !r.label.trim())) rows = rows.filter((r) => r.key || r.label.trim());
  let host = $state<HTMLElement | null>(null);
  let box = $state<HTMLInputElement | null>(null);
  let sel = $state<number | null>(null);
  let fresh = $state('');
  let choice = $state('');
  let asText = $state(false);
  const shown = $derived(rows.filter((r) => r.active));
  const hidden = $derived(rows.filter((r) => !r.active));
  const cur = $derived(shown.find((r) => r.uid === sel) ?? null);
  const next = $derived(fresh.trim() ? guess(fresh) : null);
  const choices = (r: Draft) => r.optText.split('\n').map((x) => x.trim()).filter(Boolean);
  const twice = (r: Draft) => !!r.label.trim() && shown.some((x) => x.uid !== r.uid && x.label.trim().toLowerCase() === r.label.trim().toLowerCase());
  const missing = (r: Draft) => HAS(r.type) && !choices(r).length;

  // Anything the server refused opens by itself.
  $effect(() => { const bad = rows.find((r) => errors[r.uid]); if (bad) sel = bad.uid; });
  // Columns from a template or a paste arrive later; keep something sensible chosen.
  $effect(() => { if (sel !== null && !shown.some((r) => r.uid === sel)) sel = null; });
  $effect(() => { void sel; choice = ''; asText = false; });

  function pick(uid: number) { sel = sel === uid && narrow() ? null : uid; }
  const narrow = () => (host?.clientWidth ?? 999) < 640;
  async function addNames(names: string[], stay = true) {
    const have = new Set(shown.map((r) => r.label.trim().toLowerCase())), made: Draft[] = [];
    for (const n of names.map((x) => x.trim().slice(0, 120))) if (n && !have.has(n.toLowerCase())) { have.add(n.toLowerCase()); made.push(draft({ label: n, type: guess(n) })); }
    if (!made.length) return;
    rows = [...shown, ...made, ...hidden];
    if (!narrow()) sel = made[made.length - 1].uid;
    await tick();
    host?.querySelector('.cols')?.scrollTo({ top: 1e6, behavior: 'smooth' });
    if (stay) box?.focus();
  }
  const taken = $derived(shown.some((r) => r.label.trim().toLowerCase() === fresh.trim().toLowerCase()));
  // A name typed but not entered is still meant, so leaving the box (to press Save, say) adds it.
  function left(e: FocusEvent) { if ((e.relatedTarget as HTMLElement | null)?.closest('.add') || !fresh.trim() || taken) return; const n = fresh; fresh = ''; addNames([n], false); }
  function add() { if (taken) return; const n = fresh; fresh = ''; addNames([n]); }
  function key(e: KeyboardEvent) { if (e.key === 'Enter') { e.preventDefault(); e.stopPropagation(); add(); } }
  // A row of headings from Excel, or a list: every one becomes a column.
  function pasted(e: ClipboardEvent) {
    const t = e.clipboardData?.getData('text') ?? '';
    const parts = t.split(/[\t\r\n]+/).map((x) => x.trim()).filter(Boolean);
    if (parts.length > 1) { e.preventDefault(); fresh = ''; addNames(parts.slice(0, 60)); }
  }
  function remove(r: Draft) {
    const i = shown.findIndex((x) => x.uid === r.uid), near = shown[i + 1] ?? shown[i - 1];
    if (keepHidden && r.key) { r.active = false; r.isKey = false; rows = [...rows]; } else rows = rows.filter((x) => x.uid !== r.uid);
    sel = near && !narrow() ? near.uid : null;
  }
  function setType(r: Draft, t: ColType) { r.type = t; if (NO_KEY.includes(t) && r.isKey) r.isKey = false; }
  // Several columns may identify a row together (e.g. host + port).
  function setKey(r: Draft) { r.isKey = !r.isKey; rows = [...rows]; }
  const keyCount = $derived(rows.filter((x) => x.isKey && x.active).length);
  function addChoice(r: Draft, text: string) { const c = choices(r); for (const t of text.split(/[\r\n\t]+/).map((x) => x.trim())) if (t && !c.includes(t)) c.push(t); r.optText = c.join('\n'); choice = ''; }
  function choiceKey(e: KeyboardEvent, r: Draft) {
    if (e.key === 'Enter') { e.preventDefault(); e.stopPropagation(); if (choice.trim()) addChoice(r, choice); }
    else if (e.key === 'Backspace' && !choice) r.optText = choices(r).slice(0, -1).join('\n');
  }

  // ── order: drag with mouse or finger, or the arrow keys on the handle ──
  let drag = $state<number | null>(null);
  function to(uid: number, j: number) {
    const a = [...shown], i = a.findIndex((r) => r.uid === uid);
    if (i < 0 || j < 0 || j >= a.length || i === j) return;
    a.splice(j, 0, ...a.splice(i, 1));
    rows = [...a, ...hidden];
  }
  // Listens on the window: the row moves in the page while it is dragged, which would lose a captured pointer.
  function down(e: PointerEvent, uid: number) {
    if (e.button) return;
    e.preventDefault(); drag = uid;
    const stop = () => { drag = null; removeEventListener('pointermove', moved); removeEventListener('pointerup', stop); removeEventListener('pointercancel', stop); };
    addEventListener('pointermove', moved); addEventListener('pointerup', stop); addEventListener('pointercancel', stop);
    undo = stop;
  }
  let undo: (() => void) | null = null;
  onDestroy(() => undo?.());
  function moved(e: PointerEvent) {
    if (drag === null) return;
    const list = host?.querySelector('.cols');
    if (list) { const b = list.getBoundingClientRect(); if (e.clientY < b.top + 24) list.scrollTop -= 10; else if (e.clientY > b.bottom - 24) list.scrollTop += 10; }
    const els = [...(host?.querySelectorAll<HTMLElement>('.col') ?? [])];
    const j = els.findIndex((x) => { const b = x.getBoundingClientRect(); return e.clientY >= b.top && e.clientY <= b.bottom; });
    if (j >= 0) to(drag, j);
  }
  async function keys(e: KeyboardEvent, uid: number, i: number) {
    if (e.key !== 'ArrowUp' && e.key !== 'ArrowDown') return;
    e.preventDefault(); to(uid, i + (e.key === 'ArrowUp' ? -1 : 1));
    await tick(); host?.querySelector<HTMLElement>(`[data-h="${uid}"]`)?.focus();
  }
</script>

{#snippet glyph(t: ColType, size = 16)}<svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d={ICON[t] ?? ICON.text} /></svg>{/snippet}
{#snippet toggle(on: boolean, label: string, hint: string, set: () => void, off = false)}
  <label class="tg" class:off><span><b>{label}</b><small>{hint}</small></span><span class="sw"><input type="checkbox" role="switch" checked={on} disabled={off} onchange={set} aria-label={label} /><i></i></span></label>
{/snippet}

{#snippet inspector(r: Draft)}
  <div class="insp" style="--t:{TINT[r.type]}">
    <label class="fd">Name<input class="nm" bind:value={r.label} maxlength="120" class:invalid={!!errors[r.uid] || twice(r)} placeholder="Column name" /></label>
    {#if errors[r.uid]}<span class="field-error">{errors[r.uid]}</span>{:else if twice(r)}<span class="field-error">Another column has this name</span>{/if}
    <div class="fd"><span>Type</span><div class="types" role="radiogroup" aria-label="Type">{#each TYPES as t (t.value)}<button type="button" role="radio" aria-checked={r.type === t.value} class:on={r.type === t.value} style="--t:{TINT[t.value]}" title={t.hint} onclick={() => setType(r, t.value)}>{@render glyph(t.value, 17)}<span>{t.label}</span></button>{/each}</div></div>
    {#if HAS(r.type)}
      <div class="fd"><span class="ch">Choices{#if choices(r).length}<em>{choices(r).length}</em>{/if}<button type="button" onclick={() => (asText = !asText)}>{asText ? 'As tags' : 'As text'}</button></span>
        {#if asText}<textarea bind:value={r.optText} rows="5" placeholder="One choice per line" aria-label="Choices, one per line"></textarea>
        {:else}<div class="tags">{#each choices(r) as c, i (c)}<span class="tag">{c}<button type="button" aria-label="Remove {c}" onclick={() => (r.optText = choices(r).filter((_, k) => k !== i).join('\n'))}><Icon name="x" size={11} /></button></span>{/each}
          <input bind:value={choice} maxlength="200" placeholder={choices(r).length ? 'Add another…' : 'Type a choice, Enter'} aria-label="Add a choice" onkeydown={(e) => choiceKey(e, r)} onblur={() => { if (choice.trim()) addChoice(r, choice); }}
            onpaste={(e) => { const t = e.clipboardData?.getData('text') ?? ''; if (/[\r\n\t]/.test(t.trim())) { e.preventDefault(); addChoice(r, t); } }} /></div>{/if}
        {#if missing(r)}<small class="need">Add at least one choice</small>{/if}</div>
    {/if}
    <div class="tgs">{@render toggle(r.isKey || r.required, 'Required', r.isKey ? 'Always, because it identifies the row' : 'A row can’t be saved without it', () => (r.required = !r.required), r.isKey)}
      {@render toggle(r.isKey, 'Identifies the row', NO_KEY.includes(r.type) ? `Not possible for ${typeLabel(r.type).toLowerCase()}` : keyCount > 1 && r.isKey ? 'Together with the other ID columns it identifies a row; pasting or resyncing the same values updates it' : keyCount && !r.isKey ? 'Add to the ID columns: the row is then identified by all of them together' : 'Unique; pasting or resyncing the same value updates that row', () => setKey(r), NO_KEY.includes(r.type))}</div>
    <label class="fd">Help text<input bind:value={r.help} maxlength="300" placeholder="Optional, shown under the field" /></label>
    <button type="button" class="rm" onclick={() => remove(r)}><Icon name={keepHidden && r.key ? 'eyeOff' : 'trash'} size={13} />{keepHidden && r.key ? 'Hide this column (its data is kept)' : 'Remove this column'}</button>
  </div>
{/snippet}

<div class="se" bind:this={host}>
  {#if errors[0]}<div class="field-error">{errors[0]}</div>{/if}
  <div class="g">
    <div class="left">
      <div class="add" style="--t:{next ? TINT[next] : 'var(--text-4)'}"><span class="gl">{#if next}{@render glyph(next)}{:else}<Icon name="plus" size={16} />{/if}</span><input bind:this={box} bind:value={fresh} maxlength="120" placeholder={shown.length ? 'Add a column…' : 'Name your first column…'} aria-label="Add a column" onkeydown={key} onpaste={pasted} onblur={left} />{#if next && taken}<small class="need dup">Already there</small>{:else if next}<button type="button" onclick={add}>{typeLabel(next)} <kbd>↵</kbd></button>{/if}</div>
      <div class="cols" role="list">
        {#each shown as r, i (r.uid)}
          <div class="col" role="listitem" class:sel={sel === r.uid} class:drag={drag === r.uid} class:err={!!errors[r.uid] || twice(r) || missing(r)} style="--t:{TINT[r.type]}">
            <button type="button" class="hd" data-h={r.uid} aria-label="Move {r.label}: drag, or arrow keys" title="Drag to move" onpointerdown={(e) => down(e, r.uid)} onkeydown={(e) => keys(e, r.uid, i)}><svg width="10" height="16" viewBox="0 0 10 16" fill="currentColor" aria-hidden="true"><circle cx="2" cy="3" r="1.4" /><circle cx="8" cy="3" r="1.4" /><circle cx="2" cy="8" r="1.4" /><circle cx="8" cy="8" r="1.4" /><circle cx="2" cy="13" r="1.4" /><circle cx="8" cy="13" r="1.4" /></svg></button>
            <button type="button" class="body" aria-expanded={sel === r.uid} onclick={() => pick(r.uid)}><span class="gl">{@render glyph(r.type)}</span><span class="tx"><b>{r.label || 'No name'}</b><small>{typeLabel(r.type)}{HAS(r.type) ? ` · ${choices(r).length || 'no'} choice${choices(r).length === 1 ? '' : 's'}` : ''}{!r.key && keepHidden ? ' · new' : ''}</small></span>
              {#if r.isKey}<em class="k">ID</em>{:else if r.required}<em>Required</em>{/if}</button>
          </div>
          {#if cur && sel === r.uid}<div class="inline">{@render inspector(r)}</div>{/if}
        {:else}<div class="none"><b>No columns yet</b>Type a name above and press Enter.<br />Or paste a row of headings from Excel.</div>{/each}
      </div>
      {#if keepHidden && hidden.length}<div class="hid"><span>Hidden, data kept</span>{#each hidden as h (h.uid)}<button type="button" onclick={() => { h.active = true; rows = [...rows]; sel = h.uid; }} title="Show again"><Icon name="eye" size={12} />{h.label}</button>{/each}</div>{/if}
    </div>
    <div class="right">{#if cur}{@render inspector(cur)}{:else}<div class="idle"><span><Icon name="columns" size={22} /></span><b>{shown.length ? 'Choose a column to set it up' : 'Columns describe each row'}</b><small>{shown.length ? 'Drag the dots to change the order' : 'A host and its version, an account and when it expires…'}</small></div>{/if}</div>
  </div>
  {#if shown.length}<div class="pv"><span>Preview</span><div class="pt"><table><thead><tr>{#each shown as r (r.uid)}<th class:on={sel === r.uid} style="--t:{TINT[r.type]}"><button type="button" onclick={() => (sel = r.uid)}>{@render glyph(r.type, 12)}{r.label || 'No name'}{#if r.isKey || r.required}<i>*</i>{/if}</button></th>{/each}</tr></thead><tbody><tr>{#each shown as r (r.uid)}<td class:on={sel === r.uid}>{HAS(r.type) && choices(r).length ? (r.type === 'dropdown' ? choices(r)[0] : choices(r).slice(0, 2).join(', ')) : SAMPLE[r.type]}</td>{/each}</tr></tbody></table></div></div>{/if}
</div>

<style>
  .se { container-type: inline-size; display: flex; flex-direction: column; gap: 14px; } .g { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.12fr); gap: 22px; } .left { display: flex; flex-direction: column; gap: 10px; min-width: 0; }
  .gl { flex: none; display: grid; place-items: center; width: 34px; height: 34px; border-radius: 11px; color: color-mix(in srgb, var(--t) 78%, var(--text-1)); background: color-mix(in srgb, var(--t) 15%, transparent); transition: background .18s, color .18s; }
  .add { display: flex; align-items: center; gap: 10px; padding: 6px; border-radius: 17px; background: var(--wash); transition: box-shadow .15s; } .add:focus-within { box-shadow: inset 0 0 0 2px var(--mark); } .add input { flex: 1; min-width: 0; padding: 0; border: 0 !important; background: none !important; box-shadow: none !important; outline: none !important; font-size: 14px; } .add > button { flex: none; display: inline-flex; align-items: center; gap: 7px; padding: 7px 10px; border: 0; border-radius: 12px; background: var(--mark); color: var(--mark-fg); font: inherit; font-size: var(--text-sm); font-weight: 650; cursor: pointer; } kbd { font: inherit; opacity: .6; }
  .cols { display: flex; flex-direction: column; gap: 2px; max-height: 470px; overflow: auto; margin: 0 -6px; padding: 0 6px; } .col { display: flex; align-items: center; border-radius: 15px; transition: background .12s, box-shadow .12s, transform .12s; } .col:hover { background: var(--row-hover); } .col.sel { background: var(--wash); } .col.drag { background: var(--bg-elev); box-shadow: var(--shadow-md); transform: scale(1.015); position: relative; z-index: 2; } .col.err .tx small { color: var(--error); }
  .hd { flex: none; display: grid; place-items: center; width: 24px; align-self: stretch; padding: 0; border: 0; border-radius: 12px; background: none; color: var(--text-4); opacity: .4; cursor: grab; touch-action: none; } .col:hover .hd, .hd:focus-visible { opacity: 1; } .drag .hd { cursor: grabbing; } .body { flex: 1; min-width: 0; display: flex; align-items: center; gap: 12px; padding: 8px 12px 8px 2px; border: 0; background: none; color: var(--text-1); font: inherit; text-align: left; cursor: pointer; } .sel .gl { background: var(--t); color: #fff; } .tx { flex: 1; min-width: 0; line-height: 1.35; } .tx b, .tx small { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } .tx b { font-weight: 620; } .tx small { color: var(--text-4); font-size: var(--text-sm); }
  .body em { flex: none; padding: 2px 8px; border-radius: 999px; font-style: normal; font-size: 11px; font-weight: 650; color: var(--text-3); background: var(--wash); } .body em.k { color: var(--accent); background: var(--accent-soft); } .none { padding: 34px 16px; text-align: center; color: var(--text-4); line-height: 1.6; } .none b { display: block; color: var(--text-1); font-size: 15px; }
  .hid { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; color: var(--text-4); font-size: var(--text-sm); } .hid button { display: inline-flex; align-items: center; gap: 5px; padding: 4px 9px; border: 0; border-radius: 999px; background: var(--wash); color: var(--text-2); font: inherit; cursor: pointer; } .hid button:hover { color: var(--text-1); background: var(--bg-3); }
  .right { min-width: 0; } .right > .insp { padding: 18px; border-radius: 20px; background: var(--wash-2); } .insp { display: flex; flex-direction: column; gap: 15px; } .fd { display: flex; flex-direction: column; gap: 6px; font-size: var(--text-md); font-weight: 620; color: var(--text-2); } .fd input, .fd textarea { font-weight: 400; } .nm { font-size: 16px !important; font-weight: 650 !important; } .insp > .field-error { margin-top: -9px; }
  .types { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 6px; } .types button { display: flex; flex-direction: column; align-items: center; gap: 6px; padding: 11px 4px 9px; border: 0; border-radius: 14px; background: var(--bg-elev); color: var(--text-3); font: inherit; font-size: 11px; font-weight: 600; line-height: 1.2; text-align: center; cursor: pointer; transition: color .14s, background .14s, transform .14s; } .types button :global(svg) { color: color-mix(in srgb, var(--t) 78%, var(--text-1)); } .types button:hover { color: var(--text-1); } .types button:active { transform: scale(.95); } .types .on { background: var(--t); color: #fff; } .types .on :global(svg) { color: #fff; } .types .on:hover { color: #fff; }
  .ch { display: flex; align-items: center; gap: 7px; } .ch em { padding: 0 7px; border-radius: 999px; background: var(--wash); font-style: normal; font-size: 11px; } .ch button { margin-left: auto; padding: 0; border: 0; background: none; color: var(--text-4); font: inherit; font-size: var(--text-sm); cursor: pointer; } .ch button:hover { color: var(--text-1); } .tags { display: flex; flex-wrap: wrap; gap: 5px; max-height: 150px; overflow: auto; padding: 7px; border-radius: 14px; background: var(--field, var(--bg-elev)); box-shadow: inset 0 0 0 1px var(--field-line, var(--border-2)); } .tags:focus-within { box-shadow: inset 0 0 0 2px var(--t); } .tag { display: inline-flex; align-items: center; gap: 3px; max-width: 100%; padding: 3px 4px 3px 10px; border-radius: 999px; background: color-mix(in srgb, var(--t) 14%, transparent); color: var(--text-1); font-weight: 550; overflow-wrap: anywhere; } .tag button { display: grid; place-items: center; width: 20px; height: 20px; padding: 0; border: 0; border-radius: 50%; background: none; color: var(--text-3); cursor: pointer; } .tag button:hover { background: var(--wash); color: var(--text-1); } .tags input { flex: 1; min-width: 110px; padding: 3px 5px; border: 0 !important; background: none !important; box-shadow: none !important; outline: none !important; } .dup { margin-right: 10px; font-size: var(--text-sm); } .need { color: var(--error); font-weight: 500; }
  .tgs { display: flex; flex-direction: column; border-radius: 15px; background: var(--bg-elev); } .tg { display: flex; align-items: center; justify-content: space-between; gap: 14px; padding: 10px 14px; cursor: pointer; } .tg + .tg { border-top: 1px solid var(--line-soft); } .tg b { display: block; font-weight: 620; } .tg small { color: var(--text-4); font-size: var(--text-sm); } .tg.off { cursor: default; } .tg.off b { color: var(--text-3); } .sw { position: relative; flex: none; width: 38px; height: 22px; } .sw input { position: absolute; inset: 0; width: 100%; height: 100%; margin: 0; opacity: 0; cursor: inherit; } .sw i { position: absolute; inset: 0; border-radius: 999px; background: var(--border-3); transition: background .2s; pointer-events: none; } .sw i::after { content: ''; position: absolute; top: 3px; left: 3px; width: 16px; height: 16px; border-radius: 50%; background: #fff; transition: transform .22s cubic-bezier(.3, 1.4, .5, 1); } .sw input:checked + i { background: #1f9d6b; } .sw input:checked + i::after { transform: translateX(16px); } .sw input:disabled + i { opacity: .5; } .sw input:focus-visible + i { outline: 2px solid var(--accent); outline-offset: 2px; }
  .rm { align-self: flex-start; display: inline-flex; align-items: center; gap: 7px; padding: 6px 10px; margin: -2px -10px -4px; border: 0; border-radius: 11px; background: none; color: var(--text-4); font: inherit; font-size: var(--text-md); cursor: pointer; } .rm:hover { background: var(--error-soft); color: var(--error); }
  .idle { height: 100%; min-height: 260px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 4px; padding: 20px; border-radius: 20px; background: var(--wash-2); text-align: center; } .idle span { display: grid; place-items: center; width: 54px; height: 54px; margin-bottom: 8px; border-radius: 18px; background: var(--wash); color: var(--text-3); } .idle small { color: var(--text-4); } .inline { display: none; }
  .pv > span { display: block; margin-bottom: 6px; font-size: var(--text-sm); font-weight: 600; color: var(--text-4); } .pt { overflow-x: auto; border-radius: 15px; background: var(--wash-2); } table { border-collapse: collapse; min-width: 100%; font-size: var(--text-md); } th, td { padding: 9px 14px; text-align: left; white-space: nowrap; max-width: 220px; overflow: hidden; text-overflow: ellipsis; } th button { display: inline-flex; align-items: center; gap: 6px; padding: 0; border: 0; background: none; color: var(--text-2); font: inherit; font-weight: 620; cursor: pointer; } th button :global(svg) { color: color-mix(in srgb, var(--t) 78%, var(--text-1)); } th i { color: var(--accent); font-style: normal; } td { border-top: 1px solid var(--line-soft); color: var(--text-4); } th.on, td.on { background: var(--wash); }
  @container (max-width: 640px) { .g { grid-template-columns: minmax(0, 1fr); } .right { display: none; } .inline { display: block; padding: 8px 4px 16px 28px; } .cols { max-height: none; } }
  @media (prefers-reduced-motion: reduce) { .col, .sw i, .sw i::after, .types button { transition: none; } }
</style>

<script lang="ts">
  // Date field in place of the browser's own: type a date ("11 dec", "15/01/2027",
  // "+14", "tomorrow") or pick it. The value is always YYYY-MM-DD or ''.
  import { onMount, tick } from 'svelte';
  import { portal } from '$lib/portal';

  let { value = $bindable(), min, max, invalid = false, disabled = false, size = 'md', label = '', id, autoOpen = false, clearable = true, onchange, onclose }:
    { value?: string | null; min?: string; max?: string; invalid?: boolean; disabled?: boolean; size?: 'sm' | 'md'; label?: string; id?: string;
      autoOpen?: boolean; clearable?: boolean; onchange?: (v: string) => void; onclose?: (changed: boolean) => void } = $props();

  const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  const LONG = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
  const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  const day = (s: string) => new Date(s + 'T00:00:00');
  const plus = (s: string, n: number) => { const d = day(s); d.setDate(d.getDate() + n); return iso(d); };
  const show = (s?: string | null) => { if (!s) return ''; const d = day(s.slice(0, 10)); return isNaN(+d) ? '' : `${d.getDate()} ${MON[d.getMonth()]} ${d.getFullYear()}`; };
  const today = iso(new Date());
  const allowed = (s: string) => (!min || s >= min) && (!max || s <= max);

  let open = $state(false);
  let text = $state(show(value));
  let typing = $state(false);
  let bad = $state(false);
  let view = $state({ y: 0, m: 0 });
  let cur = $state(today);
  let pickYear = $state(false);
  let box = $state<HTMLDivElement | null>(null);
  let pop = $state<HTMLDivElement | null>(null);
  let input = $state<HTMLInputElement | null>(null);
  let pos = $state({ left: 0, top: 0, up: false });
  let changed = false;
  $effect(() => { const v = value; if (!typing) { text = show(v); bad = false; } });

  function valid(y: number, m: number, d: number): string | null {
    const x = new Date(y, m - 1, d);
    return x.getFullYear() === y && x.getMonth() === m - 1 && x.getDate() === d ? iso(x) : null;
  }
  function parse(raw: string): string | null {
    const s = raw.trim().toLowerCase();
    if (s === 'today') return today;
    if (s === 'tomorrow') return plus(today, 1);
    let m = s.match(/^\+(\d{1,4})\s*(d|w)?/);
    if (m) return plus(today, Number(m[1]) * (m[2] === 'w' ? 7 : 1));
    m = s.match(/^(\d{4})-(\d{1,2})-(\d{1,2})$/);
    if (m) return valid(+m[1], +m[2], +m[3]);
    m = s.match(/^(\d{1,2})[./-](\d{1,2})(?:[./-](\d{2}|\d{4}))?$/);         // day first, like paste
    if (m) return valid(m[3] ? (m[3].length === 2 ? 2000 + +m[3] : +m[3]) : new Date().getFullYear(), +m[2], +m[1]);
    m = s.match(/^(\d{1,2})\s*([a-z]{3,9})\.?,?\s*(\d{4})?$/) ?? null;
    const n = m ? null : s.match(/^([a-z]{3,9})\.?\s*(\d{1,2}),?\s*(\d{4})?$/);
    const [dd, mm, yy] = m ? [m[1], m[2], m[3]] : n ? [n[2], n[1], n[3]] : ['', '', ''];
    const k = mm ? MON.findIndex((x) => x.toLowerCase() === mm.slice(0, 3)) : -1;
    return k >= 0 ? valid(yy ? +yy : new Date().getFullYear(), k + 1, +dd) : null;
  }
  function put(v: string) {
    typing = false; bad = false; text = show(v);
    if (v !== (value ?? '')) { value = v; changed = true; onchange?.(v); }
  }
  function commitText(): boolean {
    if (!typing) return true;
    if (!text.trim()) { if (clearable) put(''); else { typing = false; text = show(value); } return true; }
    const v = parse(text);
    if (!v || !allowed(v)) { bad = true; return false; }
    put(v);
    return true;
  }
  function look(s: string) { cur = s; const d = day(s); view = { y: d.getFullYear(), m: d.getMonth() }; }
  function place() {
    if (!box) return;
    const r = box.getBoundingClientRect(), H = 372, W = 304;
    const up = window.innerHeight - r.bottom < H && r.top > window.innerHeight - r.bottom;
    pos = { left: Math.max(8, Math.min(r.left, window.innerWidth - W - 8)), top: up ? Math.max(8, r.top - H - 6) : Math.min(r.bottom + 6, window.innerHeight - 180), up };
  }
  function openIt() {
    if (disabled || open) return;
    changed = false; pickYear = false;
    const v = value?.slice(0, 10) || today;
    look(min && v < min ? min : v); place(); open = true;
  }
  function closeIt(refocus = false) {
    if (!open) return;
    open = false;
    if (refocus) input?.focus();
    onclose?.(changed);
  }
  function pick(s: string) { if (allowed(s)) { put(s); closeIt(true); } }
  function step(n: number) { const d = new Date(view.y, view.m + n, 1); view = { y: d.getFullYear(), m: d.getMonth() }; }
  async function move(n: number) { const s = plus(cur, n); if (allowed(s)) look(s); await tick(); }
  function keys(e: KeyboardEvent) {
    if (e.key === 'Escape' && open) { e.preventDefault(); e.stopPropagation(); typing = false; text = show(value); bad = false; closeIt(true); return; }
    if (e.key === 'Enter') { e.preventDefault(); e.stopPropagation(); if (typing) { if (commitText()) closeIt(); } else if (open) pick(cur); else openIt(); return; }
    if (e.key === 'Tab') { commitText(); closeIt(); return; }
    const N: Record<string, number> = { ArrowUp: -7, ArrowDown: 7, PageUp: -28, PageDown: 28 };
    if (!open && e.key === 'ArrowDown') { e.preventDefault(); openIt(); return; }
    if (open && e.key in N) { e.preventDefault(); e.stopPropagation(); typing = false; move(N[e.key]); }
    else if (open && !typing && (e.key === 'ArrowLeft' || e.key === 'ArrowRight')) { e.preventDefault(); e.stopPropagation(); move(e.key === 'ArrowLeft' ? -1 : 1); }
  }
  function outside(e: MouseEvent) {
    const t = e.target as Node;
    if (!open || box?.contains(t) || pop?.contains(t)) return;
    commitText(); closeIt();
  }
  // Monday first; six rows, so the popup never changes height.
  const cells = $derived.by(() => {
    const first = new Date(view.y, view.m, 1), start = plus(iso(first), -((first.getDay() + 6) % 7));
    return Array.from({ length: 42 }, (_, i) => plus(start, i));
  });
  const QUICK = $derived([['Today', today], ['1 week', plus(today, 7)], ['2 weeks', plus(today, 14)], ['3 weeks', plus(today, 21)], ['1 month', plus(today, 30)]].filter(([, s]) => allowed(s)));

  onMount(() => {
    if (autoOpen) { input?.focus(); openIt(); }
    const mv = () => { if (open) place(); };
    window.addEventListener('scroll', mv, true); window.addEventListener('resize', mv);
    return () => { window.removeEventListener('scroll', mv, true); window.removeEventListener('resize', mv); };
  });
</script>

<svelte:window onmousedown={outside} />

<div class="dp {size}" class:open class:invalid={invalid || bad} class:disabled bind:this={box}>
  <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="5" width="18" height="16" rx="4" /><path d="M3 10h18M8 3v4M16 3v4" /></svg>
  <input bind:this={input} {id} {disabled} bind:value={text} placeholder="Pick a date" aria-label={label || undefined} aria-invalid={invalid || bad} aria-haspopup="dialog" aria-expanded={open} autocomplete="off"
    title={bad ? 'That date isn’t valid or isn’t allowed here' : undefined} onclick={openIt} oninput={() => { typing = true; bad = false; }} onblur={() => { if (!open) commitText(); }} onkeydown={keys} />
  {#if clearable && value && !disabled}<button type="button" tabindex="-1" class="x" aria-label="Clear date" onclick={(e) => { e.preventDefault(); e.stopPropagation(); put(''); closeIt(); }}>×</button>{/if}
</div>

{#if open}
  <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
  <div class="pop pop-surface" role="dialog" aria-label="Choose a date" tabindex="-1" bind:this={pop} use:portal style="left:{pos.left}px;top:{pos.top}px" onmousedown={(e) => e.preventDefault()} onkeydown={keys}>
    <div class="top">
      <button type="button" class="t" onclick={() => (pickYear = !pickYear)}>{LONG[view.m]} {view.y} <svg class:r={pickYear} width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6"><path d="m6 9 6 6 6-6" /></svg></button>
      <button type="button" class="a" aria-label={pickYear ? 'Previous year' : 'Previous month'} onclick={() => step(pickYear ? -12 : -1)}><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4"><path d="m15 6-6 6 6 6" /></svg></button>
      <button type="button" class="a" aria-label={pickYear ? 'Next year' : 'Next month'} onclick={() => step(pickYear ? 12 : 1)}><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4"><path d="m9 6 6 6-6 6" /></svg></button>
    </div>
    {#if pickYear}
      <div class="months">{#each MON as x, i}<button type="button" class:on={i === view.m} onclick={() => { view = { y: view.y, m: i }; pickYear = false; }}>{x}</button>{/each}</div>
    {:else}
      <div class="g wd" aria-hidden="true">{#each ['Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa', 'Su'] as w}<span>{w}</span>{/each}</div>
      <div class="g">{#each cells as c (c)}<button type="button" tabindex="-1" class:out={Number(c.slice(5, 7)) - 1 !== view.m} class:we={[0, 6].includes(day(c).getDay())} class:today={c === today} class:on={c === value?.slice(0, 10)} class:cur={c === cur}
        disabled={!allowed(c)} aria-label={show(c)} aria-current={c === today ? 'date' : undefined} onclick={() => pick(c)}>{Number(c.slice(8))}</button>{/each}</div>
    {/if}
    <div class="q">{#each QUICK as [l, s]}<button type="button" class:on={s === value} onclick={() => pick(s)}>{l}</button>{/each}</div>
  </div>
{/if}

<style>
  .dp { display: inline-flex; align-items: center; gap: 8px; width: 100%; min-width: 128px; height: 36px; padding: 0 10px; border: 1px solid var(--field-line); border-radius: 10px; background: var(--field); color: var(--text-4); cursor: text; vertical-align: middle; transition: border-color .15s, box-shadow .15s, background .15s; }
  .dp.sm { height: 30px; border-radius: 9px; padding: 0 8px; gap: 6px; }
  .dp:hover { border-color: var(--border-3); }
  .dp:focus-within, .dp.open { border-color: var(--focus); box-shadow: 0 0 0 4px var(--ring); background: var(--bg-1); color: var(--accent); }
  .dp.disabled { opacity: .5; pointer-events: none; }
  .dp input:not([type='checkbox']) { flex: 1; width: 100%; min-width: 0; margin: 0; height: auto; padding: 0; border: 0; background: none; box-shadow: none; outline: none; color: var(--text-1); font-size: var(--text-md); font-weight: 500; font-variant-numeric: tabular-nums; }
  .dp svg { flex: none; }
  .x { flex: none; width: 18px; height: 18px; padding: 0; border: 0; border-radius: 50%; background: none; color: var(--text-4); font-size: 15px; line-height: 1; cursor: pointer; } .x:hover { background: var(--wash); color: var(--text-1); }
  .pop { position: fixed; z-index: 220; width: 304px; outline: none; font-size: var(--text-md); color: var(--text-1); user-select: none; }
  :global(:root body) .pop { padding: 12px; }
  .pop button { border: 0; background: none; font: inherit; color: inherit; cursor: pointer; }
  .top { display: flex; align-items: center; gap: 4px; margin-bottom: 8px; }
  .t { margin-right: auto; display: inline-flex; gap: 6px; align-items: center; padding: 5px 8px; border-radius: 9px; font-family: var(--font-display); font-size: 14px !important; font-weight: 650 !important; letter-spacing: -.015em; } .t:hover, .a:hover { background: var(--wash); }
  .t svg { transition: transform .18s; color: var(--text-4); } .t .r { transform: rotate(180deg); }
  .a { width: 30px; height: 30px; display: grid; place-items: center; border-radius: 9px; color: var(--text-3) !important; }
  .g { display: grid; grid-template-columns: repeat(7, 1fr); gap: 2px; } .wd { margin-bottom: 4px; color: var(--text-4); font-size: var(--text-sm); font-weight: 600; text-align: center; }
  .g button { height: 34px; padding: 0; border-radius: 10px; font-weight: 500; font-variant-numeric: tabular-nums; transition: background .1s; position: relative; }
  .g .we { color: var(--text-3); } .g .out { color: var(--text-4); opacity: .55; }
  .g button:hover:not(:disabled) { background: var(--wash); } .g button:disabled { opacity: .22; cursor: not-allowed; }
  .g .cur { box-shadow: inset 0 0 0 1.5px var(--border-2); }
  .g .today { color: var(--accent); font-weight: 700; opacity: 1; } .g .today::after { content: ''; position: absolute; left: 50%; bottom: 4px; width: 4px; height: 4px; margin-left: -2px; border-radius: 50%; background: currentColor; }
  .g .on, .g .on:hover:not(:disabled) { color: #fff; opacity: 1; font-weight: 700; background: #e60000; }
  .months { display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; height: 234px; } .months button { border-radius: 11px; font-weight: 600; } .months button:hover { background: var(--wash); } .months .on { background: var(--accent-soft); color: var(--accent-muted); }
  .q { display: flex; gap: 4px; margin-top: 10px; padding-top: 10px; border-top: 1px solid var(--border-1); }
  .q button { flex: auto; padding: 6px 5px; border-radius: 8px; font-size: var(--text-sm); font-weight: 600; background: var(--wash); color: var(--text-2); } .q button:hover, .q .on { background: var(--accent-soft); color: var(--accent-muted); }
</style>

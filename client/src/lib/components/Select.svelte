<script module lang="ts">
  export interface SelectOption { value: string; label: string; color?: string | null; hint?: string; disabled?: boolean }
</script>

<script lang="ts">
  // Styled dropdown picker that replaces native <select>: colour dots, type to
  // search, full keyboard support, and an optional free-text entry for
  // suggestion lists. The menu is position:fixed so it is never clipped by
  // grids, drawers or modals.
  import { onMount, tick } from 'svelte';
  import { portal } from '$lib/portal';

  let {
    value = $bindable(),
    options,
    placeholder = 'Select…',
    searchable,
    clearable = false,
    allowCustom = false,
    size = 'md',
    invalid = false,
    disabled = false,
    autoOpen = false,
    label = '',
    remoteSearch,
    remoteMinChars = 2,
    searchPlaceholder,
    onchange,
    onclose
  }: {
    value?: string | null; options: SelectOption[]; placeholder?: string; searchable?: boolean;
    clearable?: boolean; allowCustom?: boolean; size?: 'sm' | 'md'; invalid?: boolean; disabled?: boolean;
    autoOpen?: boolean; label?: string;
    /** When set, typing queries a remote directory (e.g. Active Directory). */
    remoteSearch?: (q: string) => Promise<SelectOption[]>;
    remoteMinChars?: number;
    searchPlaceholder?: string;
    onchange?: (v: string | null) => void; onclose?: (changed: boolean) => void;
  } = $props();

  let open = $state(false);
  let q = $state('');
  let hi = $state(0);
  let trigger = $state<HTMLButtonElement | null>(null);
  let menu = $state<HTMLDivElement | null>(null);
  let search = $state<HTMLInputElement | null>(null);
  let pos = $state({ left: 0, top: 0, width: 220, up: false, maxH: 300 });
  let changed = false;
  let remoteHits = $state<SelectOption[]>([]);
  let remoteBusy = $state(false);

  const withSearch = $derived(searchable ?? (!!remoteSearch || allowCustom || options.length > 7));
  const current = $derived(options.find((o) => o.value === value) || remoteHits.find((o) => o.value === value));
  const filtered = $derived.by(() => {
    const s = q.trim().toLowerCase();
    if (remoteSearch && s.length >= remoteMinChars) {
      const base = remoteHits.length ? remoteHits : options.filter((o) =>
        o.label.toLowerCase().includes(s) || o.value.toLowerCase().includes(s) || (o.hint ?? '').toLowerCase().includes(s));
      if (value && !base.some((o) => o.value === value)) {
        const keep = options.find((o) => o.value === value) || current;
        if (keep) return [keep, ...base];
      }
      return base;
    }
    if (!s) return options;
    return options.filter((o) => o.label.toLowerCase().includes(s) || o.value.toLowerCase().includes(s) || (o.hint ?? '').toLowerCase().includes(s));
  });
  const customOffer = $derived(allowCustom && q.trim() && !filtered.some((o) => o.value.toLowerCase() === q.trim().toLowerCase())
    && !options.some((o) => o.value.toLowerCase() === q.trim().toLowerCase()) ? q.trim() : '');
  const count = $derived(filtered.length + (customOffer ? 1 : 0));
  const searchPh = $derived(searchPlaceholder
    || (remoteSearch ? `Type ${remoteMinChars}+ letters to search…` : allowCustom ? 'Search or type a new value…' : 'Search…'));

  $effect(() => {
    if (!remoteSearch || !open) return;
    const query = q.trim();
    if (query.length < remoteMinChars) {
      remoteHits = [];
      remoteBusy = false;
      return;
    }
    let cancelled = false;
    remoteBusy = true;
    const t = window.setTimeout(async () => {
      try {
        const hits = await remoteSearch(query);
        if (!cancelled) remoteHits = hits;
      } catch {
        if (!cancelled) remoteHits = [];
      } finally {
        if (!cancelled) remoteBusy = false;
      }
    }, 220);
    return () => { cancelled = true; clearTimeout(t); };
  });

  function place() {
    if (!trigger) return;
    const r = trigger.getBoundingClientRect();
    const below = window.innerHeight - r.bottom - 8;
    const above = r.top - 8;
    const up = below < 220 && above > below;
    pos = { left: Math.min(r.left, window.innerWidth - Math.max(r.width, 220) - 8), top: up ? r.top - 4 : r.bottom + 4,
            width: Math.max(r.width, 220), up, maxH: Math.max(160, Math.min(340, up ? above : below)) };
  }
  async function show() {
    if (disabled || open) return;
    changed = false;
    q = '';
    place();
    open = true;
    hi = Math.max(0, filtered.findIndex((o) => o.value === value));
    await tick();
    (withSearch ? search : menu)?.focus();
    menu?.querySelector('.on')?.scrollIntoView({ block: 'nearest' });
  }
  function hide(refocus = true) {
    if (!open) return;
    open = false;
    if (refocus) trigger?.focus();
    onclose?.(changed);
  }
  function pick(v: string | null) {
    if (v !== value) { value = v; changed = true; onchange?.(v); }
    hide();
  }
  function choose(i: number) {
    if (i < filtered.length) { if (!filtered[i].disabled) pick(filtered[i].value); }
    else if (customOffer) pick(customOffer);
  }
  function keys(e: KeyboardEvent) {
    if (!open) {
      if (['Enter', ' ', 'ArrowDown', 'F4'].includes(e.key)) { e.preventDefault(); show(); }
      return;
    }
    e.stopPropagation();
    if (e.key === 'ArrowDown') { e.preventDefault(); hi = Math.min(count - 1, hi + 1); scrollHi(); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); hi = Math.max(0, hi - 1); scrollHi(); }
    else if (e.key === 'Home') { e.preventDefault(); hi = 0; scrollHi(); }
    else if (e.key === 'End') { e.preventDefault(); hi = count - 1; scrollHi(); }
    else if (e.key === 'Enter') { e.preventDefault(); choose(hi); }
    else if (e.key === 'Escape') { e.preventDefault(); hide(); }
    else if (e.key === 'Tab') { hide(false); }
  }
  async function scrollHi() { await tick(); menu?.querySelector('.hi')?.scrollIntoView({ block: 'nearest' }); }
  function outside(e: MouseEvent) {
    if (!open) return;
    const t = e.target as Node;
    if (menu?.contains(t) || trigger?.contains(t)) return;
    hide(false);
  }
  $effect(() => { void q; hi = 0; });

  onMount(() => {
    if (autoOpen) show();
    const onScroll = (e: Event) => { if (open && !menu?.contains(e.target as Node)) place(); };
    window.addEventListener('scroll', onScroll, true);
    window.addEventListener('resize', place);
    return () => { window.removeEventListener('scroll', onScroll, true); window.removeEventListener('resize', place); };
  });
</script>

<svelte:window onmousedown={outside} />

<button bind:this={trigger} type="button" class="sel {size}" class:invalid class:open {disabled}
  aria-haspopup="listbox" aria-expanded={open} aria-label={label || undefined}
  onclick={() => (open ? hide() : show())} onkeydown={keys}>
  {#if current}
    {#if current.color}<i style="background:{current.color}"></i>{/if}
    <span class="v">{current.label}</span>
  {:else if value && allowCustom}
    <span class="v">{value}</span>
  {:else}
    <span class="ph">{placeholder}</span>
  {/if}
  {#if clearable && value}
    <span class="clr" role="button" tabindex="-1" aria-label="Clear" onclick={(e) => { e.stopPropagation(); pick(null); }}
      onkeydown={() => {}}>×</span>
  {/if}
  <svg class="chev" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><path d="m6 9 6 6 6-6" /></svg>
</button>

{#if open}
  <div bind:this={menu} use:portal class="menu" class:up={pos.up} role="listbox" tabindex="-1" onkeydown={keys}
    style="left:{pos.left}px; top:{pos.top}px; width:{pos.width}px; max-height:{pos.maxH}px">
    {#if withSearch}
      <div class="search">
        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="7" /><path d="m21 21-4.3-4.3" /></svg>
        <input bind:this={search} bind:value={q} placeholder={searchPh} onkeydown={keys} />
        {#if q}<button type="button" class="x" onclick={() => { q = ''; search?.focus(); }} aria-label="Clear search" title="Clear">×</button>{/if}
      </div>
    {/if}
    <div class="opts">
      {#each filtered as o, i (o.value)}
        <button type="button" role="option" aria-selected={o.value === value} class:hi={i === hi} class:on={o.value === value}
          disabled={o.disabled} onmouseenter={() => (hi = i)} onclick={() => pick(o.value)}>
          {#if o.color}<i style="background:{o.color}"></i>{/if}
          <span class="l">{o.label}</span>
          {#if o.hint}<span class="h">{o.hint}</span>{/if}
          {#if o.value === value}<svg class="tick" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4"><path d="M20 6 9 17l-5-5" /></svg>{/if}
        </button>
      {/each}
      {#if customOffer}
        <button type="button" class="custom" class:hi={hi === filtered.length} onmouseenter={() => (hi = filtered.length)} onclick={() => pick(customOffer)}>
          Use “<b>{customOffer}</b>”</button>
      {/if}
      {#if remoteBusy}<div class="none">Searching…</div>
      {:else if !count}<div class="none">{remoteSearch && q.trim().length < remoteMinChars ? `Type at least ${remoteMinChars} characters` : 'No matches'}</div>{/if}
    </div>
  </div>
{/if}

<style>
  .sel {
    display: flex; align-items: center; gap: 7px; width: 100%; height: 36px; padding: 0 10px 0 12px;
    background: var(--field); color: var(--text-1); border: 1px solid var(--field-line); border-radius: 10px;
    font: inherit; font-size: var(--text-md); text-align: left; cursor: pointer; transition: border-color 0.12s, box-shadow 0.12s;
  }
  .sel.sm { height: 30px; font-size: var(--text-md); padding: 0 8px 0 10px; border-radius: 9px; }
  .sel:hover:not(:disabled) { border-color: var(--border-3); }
  .sel:focus-visible, .sel.open { outline: none; border-color: var(--focus); box-shadow: 0 0 0 4px var(--ring); background: var(--bg-1); }
  .sel:disabled { opacity: 0.55; cursor: not-allowed; }
  .sel.invalid { border-color: var(--error); }
  .v { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-weight: 500; }
  .ph { flex: 1; color: var(--text-4); }
  i { width: 8px; height: 8px; border-radius: 50%; flex: none; }
  .chev { flex: none; color: var(--text-4); transition: transform 0.15s; }
  .open .chev { transform: rotate(180deg); }
  .clr { flex: none; width: 16px; height: 16px; display: grid; place-items: center; border-radius: 50%; color: var(--text-4); font-size: 14px; line-height: 1; }
  .clr:hover { background: var(--bg-3); color: var(--text-1); }
  .menu {
    position: fixed; z-index: 200; display: flex; flex-direction: column; overflow: hidden;
    background: var(--glass); border: 0; border-radius: 14px; backdrop-filter: blur(22px) saturate(1.7);
    box-shadow: 0 0 0 1px var(--glass-line), var(--shadow-float); animation: pop 0.17s cubic-bezier(.2, .9, .25, 1); outline: none;
  }
  .menu.up { transform: translateY(-100%); animation-name: popup; }
  @keyframes pop { from { opacity: 0; margin-top: -4px; } }
  @keyframes popup { from { opacity: 0; margin-top: 4px; } }
  .search { display: flex; align-items: center; gap: 8px; padding: 10px 13px; border-bottom: 1px solid var(--border-1); color: var(--text-4); }
  .search input { flex: 1; border: 0; background: transparent; padding: 0; outline: none; font-size: var(--text-md); min-width: 0; }
  .x {
    flex: none; width: 18px; height: 18px; border: 0; border-radius: 50%; background: none;
    color: var(--text-4); cursor: pointer; font-size: 14px; line-height: 1; display: grid; place-items: center; padding: 0;
  }
  .x:hover { background: var(--bg-3); color: var(--text-1); }
  .opts { overflow: auto; padding: 6px; }
  .opts button {
    display: flex; align-items: center; gap: 8px; width: 100%; padding: 8px 10px; border: 0; border-radius: 9px;
    background: none; color: var(--text-1); font: inherit; font-size: var(--text-md); text-align: left; cursor: pointer;
  }
  .opts button.hi { background: var(--wash); }
  .opts button.on { font-weight: 600; }
  .opts button:disabled { opacity: 0.45; cursor: not-allowed; }
  .l { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .h { color: var(--text-4); font-size: var(--text-sm); }
  .tick { color: var(--accent); flex: none; }
  .custom { color: var(--accent) !important; }
  .none { padding: 10px; color: var(--text-4); font-size: var(--text-md); text-align: center; }
</style>

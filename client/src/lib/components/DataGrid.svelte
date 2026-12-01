<script lang="ts" generics="T">
  // Shared data grid. Virtualised rows (thousands stay smooth), click or
  // Shift-click multi-column sort, per-column filters, and Excel-style cell
  // selection: click / Shift-click / drag, arrow keys, Ctrl+C copies as
  // tab-separated text, Ctrl+A selects all. Header and right-click menus copy
  // a column, row or everything and export CSV. Columns resize by dragging.
  // mode="server": sorting is delegated (onsort) and rows are one page.
  import type { Snippet } from 'svelte';
  import { onMount, tick } from 'svelte';
  import { colText, colValue, compare, copyText, download, matches, toCSV, toTSV, type GridColumn } from '$lib/grid';
  import { toast } from '$lib/toast.svelte';
  import { pushEscape } from '$lib/escape';
  import Icon from './Icon.svelte';

  type Key = string | number;
  let {
    rows,
    columns,
    rowKey,
    mode = 'client',
    sort = '',
    onsort,
    selectable = false,
    selected = $bindable<Key[]>([]),
    cell,
    onrowopen,
    onedit,
    groupBy,
    height = 'calc(100vh - 250px)',
    exportName = 'export',
    loading = false,
    toolbar,
    empty,
    rowClass,
    storageKey,
    showToolbar = true,
    countLabel,
    fullscreen = true,
    title = '',
    rowMenu
  }: {
    rows: T[]; columns: GridColumn<T>[]; rowKey: (r: T) => Key;
    mode?: 'client' | 'server'; sort?: string; onsort?: (spec: string) => void;
    selectable?: boolean; selected?: Key[]; cell?: Snippet<[T, GridColumn<T>]>;
    onrowopen?: (r: T) => void; onedit?: (r: T, c: GridColumn<T>) => void; groupBy?: (r: T) => string;
    height?: string; exportName?: string; loading?: boolean; toolbar?: Snippet; empty?: Snippet;
    rowClass?: (r: T) => string; storageKey?: string; showToolbar?: boolean; countLabel?: string;
    fullscreen?: boolean; title?: string;
    /** Row actions shown first in the right-click menu (open, copy link, assign, …). */
    rowMenu?: (row: T, col: GridColumn<T>) => { label: string; hint?: string; act: () => void; sep?: boolean; disabled?: boolean; danger?: boolean }[];
  } = $props();

  // ── full screen ─────────────────────────────────────────────────────
  let full = $state(false);
  $effect(() => {
    if (!full) return;
    const pop = pushEscape(() => (full = false));
    const prev = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    queueMicrotask(() => scroller?.focus({ preventScroll: true }));
    return () => { pop(); document.body.style.overflow = prev; };
  });

  const H = 34;
  const CB = 36;

  // ── widths (resizable, remembered per grid) ──────────────────────────
  function loadWidths(): Record<string, number> {
    if (!storageKey) return {};
    try { return JSON.parse(localStorage.getItem('lego.grid.' + storageKey) || '{}'); } catch { return {}; }
  }
  let widths = $state<Record<string, number>>(loadWidths());
  const w = (c: GridColumn<T>) => widths[c.key] ?? c.width ?? 140;
  const totalW = $derived((selectable ? CB : 0) + columns.reduce((s, c) => s + w(c), 0));
  function saveWidths() {
    if (storageKey) try { localStorage.setItem('lego.grid.' + storageKey, JSON.stringify(widths)); } catch { /* ignore */ }
  }
  let resizing: { key: string; x: number; w: number } | null = null;
  function startResize(e: MouseEvent, c: GridColumn<T>) {
    e.preventDefault(); e.stopPropagation();
    resizing = { key: c.key, x: e.clientX, w: w(c) };
    const move = (ev: MouseEvent) => { if (resizing) widths[resizing.key] = Math.max(48, resizing.w + ev.clientX - resizing.x); };
    const up = () => { resizing = null; saveWidths(); window.removeEventListener('mousemove', move); window.removeEventListener('mouseup', up); };
    window.addEventListener('mousemove', move);
    window.addEventListener('mouseup', up);
  }
  function autosize(c: GridColumn<T>) {
    const sample = view.slice(0, 300).map((r) => colText(c, r).length);
    const chars = Math.max(c.label.length + 3, ...sample, 4);
    widths[c.key] = Math.min(520, Math.max(60, chars * 7.4 + 24));
    saveWidths();
  }

  // ── sort + filter ────────────────────────────────────────────────────
  interface SortPart { key: string; desc: boolean }
  let clientSort = $state<SortPart[]>([]);
  let filters = $state<Record<string, string>>({});
  let showFilters = $state(false);
  let quick = $state('');

  const sortSpec = $derived<SortPart[]>(mode === 'server'
    ? sort.split(',').filter(Boolean).map((p) => ({ key: p.replace(/^-/, ''), desc: p.startsWith('-') }))
    : clientSort);
  const sortKeyOf = (c: GridColumn<T>) => (mode === 'server' ? c.sortKey ?? c.key : c.key);

  const view = $derived.by(() => {
    if (mode === 'server') return rows;
    let out = rows;
    const q = quick.trim().toLowerCase();
    const active = Object.entries(filters).filter(([, v]) => v.trim());
    if (q || active.length) {
      const byKey = new Map(columns.map((c) => [c.key, c]));
      out = out.filter((r) => {
        if (q && !columns.some((c) => colText(c, r).toLowerCase().includes(q))) return false;
        for (const [k, f] of active) {
          const c = byKey.get(k);
          if (c && !matches(colText(c, r), colValue(c, r), f)) return false;
        }
        return true;
      });
    }
    if (clientSort.length) {
      const parts = clientSort.map((s) => ({ c: columns.find((c) => c.key === s.key)!, desc: s.desc })).filter((p) => p.c);
      out = [...out].sort((a, b) => {
        for (const p of parts) {
          const d = compare(colValue(p.c, a), colValue(p.c, b));
          if (d) return p.desc ? -d : d;
        }
        return 0;
      });
    }
    return out;
  });

  function clickSort(e: MouseEvent, c: GridColumn<T>) {
    if (c.sortable === false || resizing) return;
    const key = sortKeyOf(c);
    const cur = sortSpec.find((s) => s.key === key);
    let next: SortPart[];
    if (e.shiftKey) {
      next = cur ? sortSpec.map((s) => (s.key === key ? { ...s, desc: !s.desc } : s)) : [...sortSpec, { key, desc: false }];
    } else if (!cur) next = [{ key, desc: false }];
    else if (!cur.desc) next = [{ key, desc: true }];
    else next = mode === 'server' ? [{ key, desc: false }] : [];
    applySort(next);
  }
  function applySort(next: SortPart[]) {
    if (mode === 'server') onsort?.(next.map((s) => (s.desc ? '-' : '') + s.key).join(','));
    else clientSort = next;
  }
  function sortMark(c: GridColumn<T>) {
    const i = sortSpec.findIndex((s) => s.key === sortKeyOf(c));
    if (i < 0) return '';
    return (sortSpec[i].desc ? '▼' : '▲') + (sortSpec.length > 1 ? String(i + 1) : '');
  }
  const activeFilters = $derived(Object.values(filters).filter((v) => v.trim()).length);

  // ── flattened items (groups) + virtualisation ───────────────────────
  type Item = { kind: 'row'; row: T; i: number } | { kind: 'group'; key: string; count: number };
  const items = $derived.by<Item[]>(() => {
    if (!groupBy) return view.map((row, i) => ({ kind: 'row' as const, row, i }));
    const order: string[] = [];
    const m = new Map<string, number[]>();
    view.forEach((r, i) => { const g = groupBy(r); if (!m.has(g)) { m.set(g, []); order.push(g); } m.get(g)!.push(i); });
    const out: Item[] = [];
    for (const g of order) {
      out.push({ kind: 'group', key: g, count: m.get(g)!.length });
      for (const i of m.get(g)!) out.push({ kind: 'row', row: view[i], i });
    }
    return out;
  });
  const itemIndexOf = $derived.by(() => {
    const a: number[] = new Array(view.length);
    items.forEach((it, idx) => { if (it.kind === 'row') a[it.i] = idx; });
    return a;
  });

  let scroller = $state<HTMLDivElement | null>(null);
  let scrollTop = $state(0);
  let viewH = $state(600);
  const start = $derived(Math.max(0, Math.floor(scrollTop / H) - 8));
  const end = $derived(Math.min(items.length, Math.ceil((scrollTop + viewH) / H) + 8));
  const visibleItems = $derived(items.slice(start, end));

  // ── cell selection ───────────────────────────────────────────────────
  let anchor = $state<{ r: number; c: number } | null>(null);
  let focus = $state<{ r: number; c: number } | null>(null);
  let dragging = false;
  const rect = $derived(anchor && focus ? {
    r0: Math.min(anchor.r, focus.r), r1: Math.max(anchor.r, focus.r),
    c0: Math.min(anchor.c, focus.c), c1: Math.max(anchor.c, focus.c)
  } : null);
  const selCount = $derived(rect ? (rect.r1 - rect.r0 + 1) * (rect.c1 - rect.c0 + 1) : 0);
  const inSel = (r: number, c: number) => !!rect && r >= rect.r0 && r <= rect.r1 && c >= rect.c0 && c <= rect.c1;
  // New rows / filter / sort means old cell coordinates point at other data.
  $effect(() => { void rows; void quick; void filters; void clientSort; void sort; anchor = focus = null; });

  function interactive(t: EventTarget | null) {
    // Links stay clickable for navigation, but are not "interactive" for
    // selection / dbl-click / keyboard — those are handled by the cell.
    return !!(t as HTMLElement)?.closest?.('button, input, select, textarea, label, .ec, [contenteditable]');
  }
  function isFormControl(t: EventTarget | null) {
    return !!(t as HTMLElement)?.closest?.('button, input, select, textarea, label, .ec, [contenteditable]');
  }
  function isNavLink(t: EventTarget | null) {
    return !!(t as HTMLElement)?.closest?.('a[href]');
  }
  function cellDown(e: MouseEvent, r: number, c: number) {
    if (e.button !== 0 || interactive(e.target)) return;
    // Don't start a drag-select when the user is following a link.
    if (isNavLink(e.target) && !e.shiftKey) return;
    if (e.shiftKey && anchor) focus = { r, c };
    else { anchor = { r, c }; focus = { r, c }; }
    dragging = true;
    scroller?.focus({ preventScroll: true });
    e.preventDefault();
  }
  function cellEnter(r: number, c: number) { if (dragging) focus = { r, c }; }
  function cellDbl(e: MouseEvent, row: T, col: GridColumn<T>) {
    if (interactive(e.target) || isNavLink(e.target)) return;
    if (col.editable?.(row) && onedit) onedit(row, col);
    else onrowopen?.(row);
  }

  async function ensureVisible(r: number) {
    if (!scroller) return;
    const idx = itemIndexOf[r] ?? r;
    const top = idx * H, headH = showFilters ? 2 * H : H;
    if (top < scroller.scrollTop) scroller.scrollTop = top;
    else if (top + H > scroller.scrollTop + scroller.clientHeight - headH) scroller.scrollTop = top + H - scroller.clientHeight + headH;
    await tick();
  }

  function keys(e: KeyboardEvent) {
    if (interactive(e.target) && e.target !== scroller) return;
    const mod = e.ctrlKey || e.metaKey;
    if (mod && e.key.toLowerCase() === 'c') { if (rect) { e.preventDefault(); copySelection(false); } return; }
    if (mod && e.key.toLowerCase() === 'a') { e.preventDefault(); selectAll(); return; }
    if (e.key === 'Escape') {
      // First Escape clears a cell selection; the next one closes full screen / dialogs.
      if (anchor) { anchor = focus = null; e.preventDefault(); e.stopPropagation(); }
      return;
    }
    if (!focus) {
      if (e.key.startsWith('Arrow') && view.length) { anchor = focus = { r: 0, c: 0 }; e.preventDefault(); }
      return;
    }
    const max = { r: view.length - 1, c: columns.length - 1 };
    let { r, c } = focus;
    const page = Math.max(1, Math.floor(viewH / H) - 2);
    switch (e.key) {
      case 'ArrowDown': r = Math.min(max.r, mod ? max.r : r + 1); break;
      case 'ArrowUp': r = Math.max(0, mod ? 0 : r - 1); break;
      case 'ArrowRight': c = Math.min(max.c, mod ? max.c : c + 1); break;
      case 'ArrowLeft': c = Math.max(0, mod ? 0 : c - 1); break;
      case 'PageDown': r = Math.min(max.r, r + page); break;
      case 'PageUp': r = Math.max(0, r - page); break;
      case 'Home': c = 0; if (mod) r = 0; break;
      case 'End': c = max.c; if (mod) r = max.r; break;
      case 'Enter': case 'F2': {
        e.preventDefault();
        const row = view[focus.r], col = columns[focus.c];
        if (row && col) { if (col.editable?.(row) && onedit) onedit(row, col); else if (e.key === 'Enter') onrowopen?.(row); }
        return;
      }
      case ' ': if (selectable) { e.preventDefault(); toggleRow(view[focus.r]); } return;
      default: return;
    }
    e.preventDefault();
    focus = { r, c };
    if (!e.shiftKey) anchor = { r, c };
    ensureVisible(r);
  }
  function selectAll() {
    if (!view.length) return;
    anchor = { r: 0, c: 0 };
    focus = { r: view.length - 1, c: columns.length - 1 };
  }

  // ── copy / export ────────────────────────────────────────────────────
  function grid(r0: number, r1: number, c0: number, c1: number, headers: boolean): string[][] {
    const cols = columns.slice(c0, c1 + 1);
    const out: string[][] = headers ? [cols.map((c) => c.label)] : [];
    for (let r = r0; r <= r1; r++) out.push(cols.map((c) => colText(c, view[r])));
    return out;
  }
  async function put(data: string[][], what: string) {
    const ok = await copyText(toTSV(data));
    toast(ok ? `Copied ${what}` : 'Copy failed — your browser blocked clipboard access', ok ? 'ok' : 'error', 2200);
  }
  function copySelection(headers: boolean) {
    if (!rect) return;
    const n = (rect.r1 - rect.r0 + 1) * (rect.c1 - rect.c0 + 1);
    put(grid(rect.r0, rect.r1, rect.c0, rect.c1, headers), n === 1 ? '1 cell' : `${n} cells`);
  }
  function copyColumn(ci: number, headers: boolean) {
    put(grid(0, view.length - 1, ci, ci, headers), `${view.length} values from “${columns[ci].label}”`);
  }
  function copyRows(r0: number, r1: number) {
    put(grid(r0, r1, 0, columns.length - 1, true), r0 === r1 ? '1 row' : `${r1 - r0 + 1} rows`);
  }
  function copyAll() { if (view.length) put(grid(0, view.length - 1, 0, columns.length - 1, true), `${view.length} rows`); }
  function exportCsv() {
    const stamp = new Date().toISOString().slice(0, 16).replace(/[-:T]/g, '');
    download(`${exportName}-${stamp}.csv`, toCSV(grid(0, view.length - 1, 0, columns.length - 1, true)));
    toast(`Exported ${view.length} rows`, 'ok', 2200);
  }

  // ── menus (header ⋮ and right-click) ────────────────────────────────
  interface MenuItem { label: string; hint?: string; act: () => void; sep?: boolean; disabled?: boolean; danger?: boolean; head?: boolean }
  let menu = $state<{ x: number; y: number; items: MenuItem[] } | null>(null);
  function openMenu(x: number, y: number, items: MenuItem[]) {
    menu = { x: Math.min(x, window.innerWidth - 260), y: Math.max(8, Math.min(y, window.innerHeight - items.length * 31 - 24)), items };
  }
  function headerMenu(e: MouseEvent, c: GridColumn<T>, ci: number) {
    e.stopPropagation();
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
    const key = sortKeyOf(c);
    const items: MenuItem[] = [];
    if (c.sortable !== false) {
      items.push({ label: 'Sort ascending', act: () => applySort([{ key, desc: false }]) });
      items.push({ label: 'Sort descending', act: () => applySort([{ key, desc: true }]) });
      if (sortSpec.length) items.push({ label: 'Clear sort', act: () => applySort([]), disabled: mode === 'server' });
    }
    if (mode === 'client' && c.filterable !== false)
      items.push({ label: 'Filter this column…', act: async () => { showFilters = true; await tick(); scroller?.querySelector<HTMLInputElement>(`[data-f="${c.key}"]`)?.focus(); }, sep: true });
    items.push({ label: 'Select column', act: () => { if (view.length) { anchor = { r: 0, c: ci }; focus = { r: view.length - 1, c: ci }; } }, sep: true });
    items.push({ label: 'Copy column', act: () => copyColumn(ci, false) });
    items.push({ label: 'Copy column with header', act: () => copyColumn(ci, true) });
    items.push({ label: 'Autosize column', act: () => autosize(c), sep: true });
    openMenu(r.left, r.bottom + 4, items);
  }
  function contextMenu(e: MouseEvent, r: number, c: number) {
    // Show the grid menu even on title / ID links — Esc / Cancel style UX, not the browser link menu.
    if (isFormControl(e.target)) return;
    e.preventDefault();
    if (!inSel(r, c)) { anchor = { r, c }; focus = { r, c }; }
    const row = view[r];
    const rs = rect ?? { r0: r, r1: r, c0: c, c1: c };
    const items: MenuItem[] = [
      { label: selCount > 1 ? `Copy ${selCount} cells` : 'Copy cell', hint: 'Ctrl+C', act: () => copySelection(false) },
      { label: 'Copy with headers', act: () => copySelection(true) },
      { label: rs.r1 > rs.r0 ? `Copy ${rs.r1 - rs.r0 + 1} rows` : 'Copy row', act: () => copyRows(rs.r0, rs.r1), sep: true },
      { label: `Copy column “${columns[c].label}”`, act: () => copyColumn(c, false) },
      { label: `Copy all ${view.length} rows`, act: copyAll, sep: true },
      { label: 'Export CSV', act: exportCsv }
    ];
    if (columns[c].editable?.(row) && onedit) items.unshift({ label: 'Edit cell', hint: 'F2', act: () => onedit!(row, columns[c]) });
    if (rowMenu) {
      const extra = rowMenu(row, columns[c]);
      if (extra.length) { items[0] = { ...items[0], sep: true }; items.unshift(...extra); }
    } else if (onrowopen) items.push({ label: 'Open', hint: 'Enter', act: () => onrowopen!(row), sep: true });
    openMenu(e.clientX, e.clientY, items);
  }
  function runMenu(it: MenuItem) { menu = null; if (!it.disabled) it.act(); }
  $effect(() => { if (menu) return pushEscape(() => (menu = null)); });

  // ── row checkboxes ───────────────────────────────────────────────────
  const viewKeys = $derived(view.map(rowKey));
  const allChecked = $derived(viewKeys.length > 0 && viewKeys.every((k) => chosen.has(k)));
  function toggleAll() { selected = allChecked ? selected.filter((k) => !viewKeys.includes(k)) : [...new Set([...selected, ...viewKeys])]; }
  const chosen = $derived(new Set(selected));     // looked up for every row drawn
  function toggleRow(r: T) { const k = rowKey(r); selected = selected.includes(k) ? selected.filter((x) => x !== k) : [...selected, k]; }

  export function focusGrid() { scroller?.focus({ preventScroll: true }); }

  onMount(() => {
    const up = () => (dragging = false);
    const close = (e: MouseEvent) => { if (menu && !(e.target as HTMLElement)?.closest?.('.gmenu')) menu = null; };
    window.addEventListener('mouseup', up);
    window.addEventListener('mousedown', close, true);
    return () => { window.removeEventListener('mouseup', up); window.removeEventListener('mousedown', close, true); };
  });
</script>

<div class="dg" class:full style="--h:{full ? 'calc(100vh - 58px)' : mode === 'client' && !loading ? `min(${height}, ${Math.max(240, view.length * 34 + 96)}px)` : height}">
  {#if showToolbar}
    <div class="tb">
      {#if full && title}<b class="ttl">{title}</b>{/if}
      {#if toolbar}{@render toolbar()}{/if}
      <span class="spacer"></span>
      {#if mode === 'client'}
        <div class="qs">
          <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="7" /><path d="m21 21-4.3-4.3" /></svg>
          <input bind:value={quick} placeholder="Search grid…" aria-label="Search grid" />
          {#if quick}<button class="x" onclick={() => (quick = '')} aria-label="Clear search">×</button>{/if}
        </div>
        <button class="ib" class:on={showFilters || activeFilters > 0} onclick={() => (showFilters = !showFilters)} aria-pressed={showFilters}
          title="Filter by column (text, >10, <2027-01-01, !exclude)" aria-label="Filter by column"><Icon name="filter" size={15} />{#if activeFilters}<b>{activeFilters}</b>{/if}</button>
        {#if activeFilters}<button class="btn ghost sm" onclick={() => (filters = {})}>Clear</button>{/if}
      {/if}
      <button class="ib" onclick={copyAll} title="Copy all rows (paste into Excel)" aria-label="Copy all rows"><Icon name="copy" size={15} /></button>
      <button class="ib" onclick={exportCsv} title="Download the rows shown as CSV" aria-label="Download CSV"><Icon name="download" size={15} /></button>
      {#if fullscreen}
        <button class="ib" class:on={full} onclick={() => (full = !full)} title={full ? 'Exit full screen (Esc)' : 'Full screen'}
          aria-label={full ? 'Exit full screen' : 'Full screen'}><Icon name={full ? 'minimize' : 'maximize'} size={15} /></button>
      {/if}
      <span class="cnt">
        {#if selCount > 1}<b>{selCount}</b> cells · {/if}
        {view.length.toLocaleString()}{#if mode === 'client' && view.length !== rows.length}&nbsp;of {rows.length.toLocaleString()}{/if}&nbsp;{countLabel ?? 'rows'}
      </span>
    </div>
  {/if}

  <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
  <div class="sc" class:loading bind:this={scroller} bind:clientHeight={viewH} tabindex="0" role="grid" aria-rowcount={view.length}
    onscroll={(e) => (scrollTop = (e.currentTarget as HTMLDivElement).scrollTop)} onkeydown={keys}>
    <table style="width:{totalW}px">
      <colgroup>
        {#if selectable}<col style="width:{CB}px" />{/if}
        {#each columns as c (c.key)}<col style="width:{w(c)}px" />{/each}
      </colgroup>
      <thead>
        <tr>
          {#if selectable}
            <th class="cb"><input type="checkbox" checked={allChecked} onchange={toggleAll} aria-label="Select all rows" /></th>
          {/if}
          {#each columns as c, ci (c.key)}
            <th class:sortable={c.sortable !== false} class:sorted={!!sortMark(c)} style:text-align={c.align}
              onclick={(e) => clickSort(e, c)} title={c.sortable !== false ? 'Sort · Shift-click to add a level' : undefined}>
              <span class="hl">{c.label}</span>
              {#if sortMark(c)}<span class="mark">{sortMark(c)}</span>{/if}
              <button class="hm" onclick={(e) => headerMenu(e, c, ci)} aria-label="Column menu for {c.label}">⋮</button>
              <!-- svelte-ignore a11y_no_static_element_interactions -->
              <span class="rz" onmousedown={(e) => startResize(e, c)} ondblclick={(e) => { e.stopPropagation(); autosize(c); }}></span>
            </th>
          {/each}
        </tr>
        {#if showFilters && mode === 'client'}
          <tr class="frow">
            {#if selectable}<th class="cb"></th>{/if}
            {#each columns as c (c.key)}
              <th>{#if c.filterable !== false}<input data-f={c.key} value={filters[c.key] ?? ''} placeholder="Filter…"
                oninput={(e) => (filters = { ...filters, [c.key]: (e.target as HTMLInputElement).value })} />{/if}</th>
            {/each}
          </tr>
        {/if}
      </thead>
      <tbody>
        <tr class="sp" style="height:{start * H}px"></tr>
        {#each visibleItems as it (it.kind === 'row' ? 'r' + String(rowKey(it.row)) : 'g' + it.key)}
          {#if it.kind === 'group'}
            <tr class="grp"><td colspan={columns.length + (selectable ? 1 : 0)}><b>{it.key}</b> <span>{it.count}</span></td></tr>
          {:else}
            {@const r = it.i}
            <tr class={rowClass?.(it.row) ?? ''} class:checked={selectable && chosen.has(rowKey(it.row))}>
              {#if selectable}
                <td class="cb"><input type="checkbox" checked={chosen.has(rowKey(it.row))} onchange={() => toggleRow(it.row)}
                  aria-label="Select row" /></td>
              {/if}
              {#each columns as c, ci (c.key)}
                <td class:sel={inSel(r, ci)} class:fc={focus?.r === r && focus?.c === ci} class:ed={!!c.editable?.(it.row)}
                  style:text-align={c.align}
                  onmousedown={(e) => cellDown(e, r, ci)} onmouseenter={() => cellEnter(r, ci)}
                  ondblclick={(e) => cellDbl(e, it.row, c)} oncontextmenu={(e) => contextMenu(e, r, ci)}>
                  {#if cell}{@render cell(it.row, c)}{:else}{colText(c, it.row)}{/if}
                </td>
              {/each}
            </tr>
          {/if}
        {/each}
        <tr class="sp" style="height:{Math.max(0, items.length - end) * H}px"></tr>
      </tbody>
    </table>
    {#if !rows.length && !loading}
      <div class="empty">{#if empty}{@render empty()}{:else}<strong>Nothing here yet</strong>{/if}</div>
    {:else if !view.length && !loading}
      <div class="empty"><strong>No rows match</strong>Clear the search or column filters.</div>
    {/if}
  </div>
</div>

{#if menu}
  <div class="gmenu" role="menu" style="left:{menu.x}px; top:{menu.y}px">
    {#each menu.items as it}
      {#if it.sep}<hr />{/if}
      {#if it.head}<div class="mh">{it.label}</div>{:else}
      <button role="menuitem" class:danger={it.danger} disabled={it.disabled} onclick={() => runMenu(it)}><span>{it.label}</span>{#if it.hint}<kbd>{it.hint}</kbd>{/if}</button>{/if}
    {/each}
  </div>
{/if}



<style>
  .dg { display: flex; flex-direction: column; min-width: 0; }
  .dg.full { position: fixed; inset: 0; z-index: 35; background: var(--bg-1); animation: grow 0.14s ease-out; }
  .dg.full .sc { min-height: 0; flex: 1; }
  @keyframes grow { from { opacity: 0; transform: scale(0.985); } }
  .ttl { font-size: var(--text-lg); margin-right: 8px; }
  .tb { display: flex; align-items: center; gap: 6px; padding: 8px 10px; border-bottom: 1px solid var(--border-1); flex-wrap: wrap; }
  .qs { display: flex; align-items: center; gap: 6px; height: 26px; padding: 0 8px; border: 1px solid var(--border-2); border-radius: var(--radius-sm); background: var(--bg-1); color: var(--text-4); width: 200px; }
  .qs:focus-within { border-color: var(--accent); }
  .qs input { border: 0; background: transparent; padding: 0; flex: 1; min-width: 0; outline: none; font-size: var(--text-md); }
  .x {
    flex: none; width: 18px; height: 18px; border: 0; border-radius: 50%; background: none;
    color: var(--text-4); cursor: pointer; font-size: 14px; line-height: 1; display: grid; place-items: center; padding: 0;
  }
  .x:hover { background: var(--bg-3); color: var(--text-1); }
  .btn.on { border-color: var(--text-1); }
  .n { margin-left: 4px; background: var(--accent-strong); color: #fff; border-radius: 999px; padding: 0 5px; font-size: var(--text-xs); }
  .cnt { font-size: var(--text-sm); color: var(--text-3); white-space: nowrap; margin-left: 4px; }
  .cnt b { color: var(--text-1); }

  .sc { position: relative; height: var(--h); min-height: 320px; overflow: auto; outline: none; transition: opacity 0.15s; }
  .sc.loading { opacity: 0.55; }
  .sc:focus-visible { box-shadow: inset 0 0 0 2px var(--accent-glow); }
  table { table-layout: fixed; border-collapse: separate; border-spacing: 0; font-size: var(--text-md); min-width: 100%; }
  th {
    position: sticky; top: 0; z-index: 2; height: 34px; padding: 0 22px 0 10px; text-align: left;
    background: var(--bg-2); border-bottom: 1px solid var(--border-2); border-right: 1px solid var(--border-1);
    color: var(--text-3); font-size: var(--text-sm); font-weight: 600; text-transform: uppercase; letter-spacing: 0.03em;
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis; user-select: none;
  }
  th.sortable { cursor: pointer; }
  th.sortable:hover { color: var(--text-1); }
  th.sorted { color: var(--text-1); }
  .hl { overflow: hidden; text-overflow: ellipsis; }
  .mark { margin-left: 4px; color: var(--accent); font-size: 9px; }
  .hm { position: absolute; right: 6px; top: 7px; width: 18px; height: 20px; border: 0; border-radius: 3px; background: none; color: var(--text-4); cursor: pointer; opacity: 0; font-size: 13px; line-height: 1; }
  th:hover .hm, .hm:focus-visible { opacity: 1; }
  .hm:hover { background: var(--bg-3); color: var(--text-1); }
  .rz { position: absolute; right: -3px; top: 0; bottom: 0; width: 7px; cursor: col-resize; z-index: 3; }
  .rz:hover { background: var(--accent-glow); }
  .frow th { top: 34px; height: 34px; padding: 3px 4px; background: var(--bg-1); text-transform: none; }
  .frow input { width: 100%; height: 26px; padding: 2px 6px; font-size: var(--text-sm); }
  .cb { width: 36px; padding: 0 !important; text-align: center !important; }
  td {
    height: 34px; padding: 0 10px; border-bottom: 1px solid var(--border-1); border-right: 1px solid transparent;
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis; vertical-align: middle; cursor: cell;
  }
  td.ed { cursor: text; }
  tbody tr:hover td { background: var(--row-hover); }
  tr.checked td { background: var(--row-selected); }
  td.sel { background: color-mix(in srgb, var(--accent) 9%, transparent) !important; }
  td.fc { box-shadow: inset 0 0 0 2px var(--accent); }
  .sp td, tr.sp { border: 0; padding: 0; }
  .grp td { background: var(--bg-2) !important; font-size: var(--text-md); cursor: default; }
  .grp span { color: var(--text-4); margin-left: 6px; }
  .empty { padding: 40px 16px; text-align: center; color: var(--text-3); }
  .empty strong { display: block; color: var(--text-2); margin-bottom: 4px; }

  .gmenu {
    position: fixed; z-index: 210; min-width: 220px; padding: 4px; background: var(--bg-elev);
    border: 1px solid var(--border-2); border-radius: var(--radius-md); box-shadow: var(--shadow-lg); animation: gpop 0.1s ease-out;
  }
  @keyframes gpop { from { opacity: 0; transform: translateY(-3px); } }
  .gmenu button { display: flex; justify-content: space-between; align-items: center; gap: 12px; width: 100%; padding: 7px 10px; border: 0; border-radius: var(--radius-sm); background: none; color: var(--text-1); font: inherit; font-size: var(--text-md); text-align: left; cursor: pointer; }
  .gmenu button:hover:not(:disabled) { background: var(--row-selected); }
  .gmenu button:disabled { opacity: 0.4; cursor: default; }
  .gmenu hr { border: 0; border-top: 1px solid var(--border-1); margin: 4px 2px; }
  .gmenu .mh { padding: 6px 10px 2px; font-size: var(--text-xs); font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; color: var(--text-4); }
  .gmenu button.danger { color: var(--error); }
  .gmenu { max-height: calc(100vh - 16px); overflow: auto; }
  .gmenu kbd { font-family: var(--font-mono); font-size: var(--text-xs); color: var(--text-4); }
</style>

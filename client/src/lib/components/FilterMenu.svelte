<script lang="ts">
  // Compact multi-select filter button ("Severity · 2").
  import Icon from './Icon.svelte';
  import { pushEscape } from '$lib/escape';

  let { label, options, selected = $bindable([]), onchange }:
    { label: string; options: { value: string; label: string; color?: string | null }[];
      selected: string[]; onchange?: (v: string[]) => void } = $props();

  let open = $state(false);
  let root: HTMLDivElement;

  // Long lists (hundreds of SWCIs): type to narrow, and only draw what can be read.
  const MAX = 80;
  let q = $state('');
  let box = $state<HTMLInputElement | null>(null);
  const long = $derived(options.length > 10);
  const hits = $derived.by(() => {
    const w = q.trim().toLowerCase().split(/\s+/).filter(Boolean);
    const m = options.filter((o) => w.every((x) => o.label.toLowerCase().includes(x)));
    return w.length || !long ? m : [...m.filter((o) => selected.includes(o.value)), ...m.filter((o) => !selected.includes(o.value))];
  });
  $effect(() => { if (open) { q = ''; queueMicrotask(() => box?.focus()); } });

  function toggle(v: string) {
    selected = selected.includes(v) ? selected.filter((x) => x !== v) : [...selected, v];
    onchange?.(selected);
  }
  $effect(() => { if (open) return pushEscape(() => (open = false)); });
  function clear() { selected = []; onchange?.(selected); }
  function outside(e: MouseEvent) { if (open && root && !root.contains(e.target as Node)) open = false; }
  const summary = $derived(
    selected.length === 0 ? '' : selected.length === 1 ? (options.find((o) => o.value === selected[0])?.label ?? selected[0]) : String(selected.length)
  );
</script>

<svelte:window onclick={outside} />

<div class="fm" bind:this={root}>
  <button type="button" class="btn sm" class:active={selected.length > 0} onclick={() => (open = !open)}
    aria-haspopup="listbox" aria-expanded={open}>
    {label}{#if summary}<span class="sum">· {summary}</span>{/if}
    <Icon name="chevronDown" size={13} />
  </button>
  {#if open}
    <div class="menu" role="listbox" aria-multiselectable="true">
      {#if long}<input class="find" bind:this={box} bind:value={q} placeholder="Type to find…" aria-label="Find in {label}" />{/if}
      {#each hits.slice(0, MAX) as o (o.value)}
        <label class="opt">
          <input type="checkbox" checked={selected.includes(o.value)} onchange={() => toggle(o.value)} />
          {#if o.color}<i style="background:{o.color}"></i>{/if}
          <span>{o.label}</span>
        </label>
      {:else}
        <div class="muted small" style="padding:8px">{q ? 'No matches' : 'No options'}</div>
      {/each}
      {#if hits.length > MAX}<div class="muted small" style="padding:6px 10px">{hits.length - MAX} more: type to narrow</div>{/if}
      {#if selected.length}
        <button type="button" class="btn ghost sm clear" onclick={clear}>Clear</button>
      {/if}
    </div>
  {/if}
</div>

<style>
  .fm { position: relative; }
  .btn.active { border-color: var(--accent); background: var(--accent-soft); color: var(--accent-muted); }
  .sum { max-width: 120px; overflow: hidden; text-overflow: ellipsis; }
  .menu {
    position: absolute; top: calc(100% + 4px); left: 0; z-index: 30; min-width: 200px; max-height: 320px; overflow: auto;
    background: var(--bg-elev); border: 1px solid var(--border-2); border-radius: var(--radius-md);
    box-shadow: var(--shadow-md); padding: 5px;
  }
  .opt { display: flex; align-items: center; gap: 8px; padding: 6px 8px; border-radius: var(--radius-sm); cursor: pointer; font-size: var(--text-md); }
  .opt:hover { background: var(--row-hover); }
  i { width: 8px; height: 8px; border-radius: 50%; flex: none; }
  .find { position: sticky; top: -6px; z-index: 1; width: 100%; margin-bottom: 4px; background: var(--bg-elev); }
  .clear { width: 100%; justify-content: center; margin-top: 4px; }
</style>

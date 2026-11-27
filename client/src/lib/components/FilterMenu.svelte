<script lang="ts">
  // Compact multi-select filter button ("Severity · 2").
  import Icon from './Icon.svelte';
  import { pushEscape } from '$lib/escape';

  let { label, options, selected = $bindable([]), onchange }:
    { label: string; options: { value: string; label: string; color?: string | null }[];
      selected: string[]; onchange?: (v: string[]) => void } = $props();

  let open = $state(false);
  let root: HTMLDivElement;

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
      {#each options as o (o.value)}
        <label class="opt">
          <input type="checkbox" checked={selected.includes(o.value)} onchange={() => toggle(o.value)} />
          {#if o.color}<i style="background:{o.color}"></i>{/if}
          <span>{o.label}</span>
        </label>
      {:else}
        <div class="muted small" style="padding:8px">No options</div>
      {/each}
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
  .clear { width: 100%; justify-content: center; margin-top: 4px; }
</style>

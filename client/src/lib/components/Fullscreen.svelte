<script lang="ts">
  // Full-screen region. Wrap any panel; the snippet gets `full` and `toggle`
  // so the caller places its own button and can resize content (grid heights,
  // chart sizes). Escape exits (after closing anything opened on top of it).
  import type { Snippet } from 'svelte';
  import { pushEscape } from '$lib/escape';
  import Icon from './Icon.svelte';

  let { title = '', children }: { title?: string; children: Snippet<[boolean, () => void]> } = $props();

  let full = $state(false);
  function toggle() { full = !full; }

  $effect(() => {
    if (!full) return;
    const pop = pushEscape(() => (full = false));
    const prev = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => { pop(); document.body.style.overflow = prev; };
  });
</script>

<div class="fs" class:full>
  {#if full}
    <div class="bar">
      <b>{title}</b>
      <span class="spacer"></span>
      <span class="muted small">Press <kbd>Esc</kbd> to exit</span>
      <button class="btn sm" onclick={toggle}><Icon name="minimize" size={14} />Exit full screen</button>
    </div>
  {/if}
  <div class="body">{@render children(full, toggle)}</div>
</div>

<style>
  .fs { min-width: 0; }
  .fs.full {
    position: fixed; inset: 0; z-index: 35; display: flex; flex-direction: column;
    background: var(--bg-0); border-top: 3px solid var(--accent-strong); animation: grow 0.14s ease-out;
  }
  @keyframes grow { from { opacity: 0; transform: scale(0.985); } }
  .bar { display: flex; align-items: center; gap: 10px; padding: 10px 18px; border-bottom: 1px solid var(--border-1); background: var(--bg-1); }
  .bar b { font-size: var(--text-lg); }
  kbd { font-family: var(--font-mono); font-size: var(--text-xs); border: 1px solid var(--border-2); border-radius: 3px; padding: 0 4px; }
  .full .body { flex: 1; min-height: 0; overflow: auto; padding: 14px 18px 18px; }
</style>

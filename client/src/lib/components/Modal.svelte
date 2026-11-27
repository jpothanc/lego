<script lang="ts">
  import type { Snippet } from 'svelte';
  import Icon from './Icon.svelte';
  import { pushEscape } from '$lib/escape';

  let { title, onclose, width = 520, zIndex = 50, children, footer }:
    { title: string; onclose: () => void; width?: number; zIndex?: number; children: Snippet; footer?: Snippet } = $props();

  let dialogEl: HTMLDivElement | undefined = $state();

  // Escape closes this dialog only (not a dropdown or view underneath).
  // Focus the first text field so the user can type immediately.
  $effect(() => {
    const release = pushEscape(() => onclose());
    const t = window.setTimeout(() => {
      const root = dialogEl;
      if (!root) return;
      const field = root.querySelector<HTMLElement>(
        'input:not([type="hidden"]):not([type="file"]):not([type="checkbox"]):not([type="radio"]):not([disabled]), textarea:not([disabled]), select:not([disabled])'
      );
      if (field) {
        field.focus();
        if (field instanceof HTMLInputElement && field.type === 'text' && field.value) field.select();
        return;
      }
      root.focus();
    }, 0);
    return () => { clearTimeout(t); release(); };
  });
</script>

<div class="overlay" role="presentation" style="z-index:{zIndex}">
  <div class="modal" role="dialog" aria-modal="true" aria-label={title} style="max-width:{width}px"
    tabindex="-1" bind:this={dialogEl}>
    <header>
      <h2>{title}</h2>
      <button class="btn ghost sm" onclick={onclose} aria-label="Close"><Icon name="x" /></button>
    </header>
    <div class="body">{@render children()}</div>
    {#if footer}<footer>{@render footer()}</footer>{/if}
  </div>
</div>

<style>
  .overlay {
    position: fixed; inset: 0; z-index: 50; background: var(--overlay);
    display: grid; place-items: center; padding: 16px; backdrop-filter: blur(2px);
  }
  .modal {
    width: 100%; max-height: calc(100vh - 32px); display: flex; flex-direction: column;
    background: var(--bg-1); border: 1px solid var(--border-2); border-radius: var(--radius-lg);
    box-shadow: var(--shadow-lg); outline: none;
  }
  header { display: flex; align-items: center; justify-content: space-between; padding: 14px 16px 10px; }
  .body { padding: 4px 16px 16px; overflow: auto; }
  footer { display: flex; justify-content: flex-end; gap: 8px; padding: 12px 16px; border-top: 1px solid var(--border-1); }
</style>

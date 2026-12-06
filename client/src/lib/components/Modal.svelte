<script lang="ts">
  import type { Snippet } from 'svelte';
  import Icon from './Icon.svelte';
  import { pushEscape } from '$lib/escape';
  import { portal } from '$lib/portal';
  import { track } from '$lib/usage.svelte';
  import { untrack } from 'svelte';

  let { title, onclose, width = 520, zIndex = 50, children, footer, feature }:
    { title: string; onclose: () => void; width?: number; zIndex?: number; children: Snippet; footer?: Snippet;
      /** The name it counts under in Administration > Usage, when the title holds names (defaults to the title). */
      feature?: string } = $props();
  // Administration > Usage: each dialog opened counts once.
  $effect(() => { untrack(() => track('Dialog', feature ?? title.split(' · ')[0])); });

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
    // Where the person was, to go back to when this closes.
    const before = document.activeElement as HTMLElement | null;
    return () => { clearTimeout(t); release(); if (before?.isConnected) before.focus({ preventScroll: true }); };
  });

  // Tab stays inside the dialog.
  function trap(e: KeyboardEvent) {
    if (e.key !== 'Tab' || !dialogEl) return;
    const all = [...dialogEl.querySelectorAll<HTMLElement>('a[href], button:not([disabled]), input:not([disabled]), textarea:not([disabled]), [tabindex="0"]')].filter((x) => x.offsetParent !== null && x.tabIndex >= 0);
    if (!all.length) return;
    const first = all[0], last = all[all.length - 1], at = document.activeElement;
    if (e.shiftKey && (at === first || at === dialogEl)) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && at === last) { e.preventDefault(); first.focus(); }
  }
</script>

<!-- At the end of <body>: inside a blurred or transformed parent (the header) it would be trapped and cut off. -->
<div class="overlay" role="presentation" use:portal style="z-index:{zIndex}">
  <div class="modal" role="dialog" aria-modal="true" aria-label={title} style="max-width:{width}px"
    tabindex="-1" bind:this={dialogEl} onkeydown={trap}>
    <header>
      <h2>{title}</h2>
      <button class="cls" onclick={onclose} aria-label="Close" title="Close (Esc)"><Icon name="x" size={15} /></button>
    </header>
    <div class="body">{@render children()}</div>
    {#if footer}<footer>{@render footer()}</footer>{/if}
  </div>
</div>

<style>
  .overlay {
    position: fixed; inset: 0; z-index: 50; background: var(--overlay);
    display: grid; place-items: center; padding: 16px; backdrop-filter: blur(10px) saturate(1.25); animation: veil .2s ease-out;
  }
  @keyframes veil { from { opacity: 0; } }
  @keyframes rise-in { from { opacity: 0; transform: translateY(18px) scale(.965); } }
  @keyframes sheet { from { transform: translateY(100%); } }
  .modal {
    width: 100%; max-height: calc(100vh - 32px); display: flex; flex-direction: column;
    background: var(--bg-1); border: 0; border-radius: 22px; overflow: hidden;
    box-shadow: 0 0 0 1px var(--glass-line), 0 2px 8px rgba(8, 10, 18, .1), 0 44px 110px -24px rgba(8, 10, 18, .5); outline: none;
    animation: rise-in .3s cubic-bezier(.2, 1.05, .3, 1);
  }
  header { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 22px 24px 14px; }
  h2 { font-size: 19px; font-weight: 680; letter-spacing: -.025em; min-width: 0; overflow-wrap: anywhere; }
  .cls { flex: none; width: 34px; height: 34px; display: grid; place-items: center; padding: 0; border: 0; border-radius: 50%; background: var(--wash); color: var(--text-3); cursor: pointer; transition: background .15s, color .15s, transform .25s cubic-bezier(.2, .8, .2, 1); }
  .cls:hover { background: var(--sel); color: var(--sel-fg); transform: rotate(90deg); }
  .body { padding: 4px 24px 24px; overflow: auto; }
  footer { display: flex; justify-content: flex-end; align-items: center; flex-wrap: wrap; gap: 10px; padding: 16px 24px; border-top: 1px solid var(--border-1); background: color-mix(in srgb, var(--bg-2) 70%, transparent); }
  @media (max-width: 640px) {
    .overlay { padding: 0; place-items: end stretch; }
    .modal { max-width: none !important; max-height: 92vh; border-radius: 24px 24px 0 0; animation: sheet .32s cubic-bezier(.2, .9, .25, 1); }
    footer > :global(.btn) { flex: 1; justify-content: center; }
  }
</style>

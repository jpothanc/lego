<script module lang="ts">
  export type EditKind = 'text' | 'number' | 'date' | 'select' | 'bool';
</script>

<script lang="ts">
  // In-place grid editor. Pickers open immediately and save on choice;
  // text saves on Enter or blur; Escape cancels.
  import { onMount } from 'svelte';
  import Select from './Select.svelte';

  let { kind, value, options = [], allowCustom = false, onsave, oncancel }:
    { kind: EditKind; value: any; options?: { value: string; label: string; color?: string | null; hint?: string }[]; allowCustom?: boolean;
      onsave: (v: any) => void; oncancel: () => void } = $props();

  let el = $state<HTMLInputElement | null>(null);
  let draft = $state(kind === 'bool' ? !!value : (value ?? ''));
  let done = false;

  onMount(() => {
    el?.focus();
    if (kind === 'text') el?.select();
    try { if (kind === 'date') (el as any)?.showPicker?.(); } catch { /* needs a user gesture in some browsers */ }
  });

  function finish(v: any) {
    if (done) return;
    done = true;
    const unchanged = kind === 'bool' ? v === !!value : (v ?? '') === (value ?? '');
    unchanged ? oncancel() : onsave(v === '' ? null : v);
  }
  function commit() {
    const v = kind === 'number' ? (draft === '' ? null : Number(draft)) : kind === 'text' ? String(draft).trim() : draft;
    finish(v);
  }
  function cancel() { if (done) return; done = true; oncancel(); }
  function keys(e: KeyboardEvent) {
    e.stopPropagation();
    if (e.key === 'Escape') { e.preventDefault(); cancel(); }
    else if (e.key === 'Enter') { e.preventDefault(); commit(); }
  }
</script>

<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
<span class="ec" onclick={(e) => e.stopPropagation()} onmousedown={(e) => e.stopPropagation()}>
  {#if kind === 'select'}
    <Select size="sm" value={value ?? ''} {options} {allowCustom} autoOpen
      onchange={(v) => finish(v)} onclose={(changed) => { if (!changed) cancel(); }} />
  {:else if kind === 'bool'}
    <label class="b"><input bind:this={el} type="checkbox" bind:checked={draft} onchange={commit} onblur={cancel} onkeydown={keys} />
      {draft ? 'Yes' : 'No'}</label>
  {:else if kind === 'date'}
    <input bind:this={el} type="date" bind:value={draft} onchange={commit} onblur={commit} onkeydown={keys} />
  {:else}
    <input bind:this={el} type={kind === 'number' ? 'number' : 'text'} step="any" bind:value={draft}
      onblur={commit} onkeydown={keys} />
  {/if}
</span>

<style>
  .ec { display: block; min-width: 110px; }
  .ec input:not([type='checkbox']) {
    width: 100%; height: 26px; padding: 2px 6px; font-size: var(--text-md);
    border-color: var(--accent); box-shadow: 0 0 0 2px var(--accent-glow);
  }
  .b { display: flex; align-items: center; gap: 6px; font-size: var(--text-md); }
</style>

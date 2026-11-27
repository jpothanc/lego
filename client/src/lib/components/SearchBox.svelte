<script lang="ts">
  import Icon from './Icon.svelte';

  let {
    value = $bindable(''),
    placeholder = 'Search…',
    ariaLabel = 'Search',
    size = 'md',
    hint = '',
    oninput,
    onclear,
  }: {
    value?: string;
    placeholder?: string;
    ariaLabel?: string;
    size?: 'sm' | 'md';
    hint?: string;
    oninput?: () => void;
    onclear?: () => void;
  } = $props();

  function clear() {
    value = '';
    onclear?.();
    oninput?.();
  }
</script>

<div class="sb" class:sm={size === 'sm'}>
  <Icon name="search" size={size === 'sm' ? 13 : 14} />
  <input bind:value {placeholder} aria-label={ariaLabel} oninput={() => oninput?.()} />
  {#if value}
    <button type="button" class="x" onclick={clear} aria-label="Clear search" title="Clear">×</button>
  {:else if hint}
    <kbd>{hint}</kbd>
  {/if}
</div>

<style>
  .sb {
    display: flex; align-items: center; gap: 6px; flex: 1 1 260px; min-width: 180px;
    height: 30px; padding: 0 8px; border: 1px solid var(--border-2); border-radius: var(--radius-sm);
    background: var(--bg-1); color: var(--text-4);
  }
  .sb.sm { height: 26px; flex: 0 1 200px; min-width: 140px; }
  .sb:focus-within { border-color: var(--accent); }
  .sb input {
    border: 0; background: transparent; padding: 0; flex: 1; min-width: 0;
    outline: none; font: inherit; font-size: var(--text-md); color: var(--text-1);
  }
  .x {
    flex: none; width: 18px; height: 18px; border: 0; border-radius: 50%;
    background: none; color: var(--text-4); cursor: pointer; font-size: 14px; line-height: 1;
    display: grid; place-items: center; padding: 0;
  }
  .x:hover { background: var(--bg-3); color: var(--text-1); }
  kbd {
    flex: none; font-family: var(--font-mono); font-size: var(--text-xs);
    color: var(--text-4); border: 1px solid var(--border-2); border-radius: 4px; padding: 0 4px;
  }
  @media (max-width: 900px) { kbd { display: none; } }
</style>

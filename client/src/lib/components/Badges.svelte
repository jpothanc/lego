<script lang="ts">
  // What a SWCI earned in a period (server: scoring.badges). Compact: icons only, the name in the tooltip.
  import Icon from './Icon.svelte';
  import { BADGE, type Badge } from '$lib/score';

  let { items = [], compact = false }: { items?: Badge[]; compact?: boolean } = $props();
</script>

{#if items.length}
  <span class="bdg" class:compact>
    {#each items as b (b.key)}
      <span class="b" style="--c:{BADGE[b.key]?.color ?? '#64748b'}" title="{b.label}: {b.hint}"><Icon name={BADGE[b.key]?.icon ?? 'award'} size={compact ? 11 : 12} />{#if !compact}{b.label}{/if}</span>
    {/each}
  </span>
{/if}

<style>
  .bdg { display: inline-flex; flex-wrap: wrap; align-items: center; gap: 4px; vertical-align: middle; }
  .b { display: inline-flex; align-items: center; gap: 4px; height: 20px; padding: 0 8px 0 6px; border-radius: 999px; white-space: nowrap;
    background: color-mix(in srgb, var(--c) 12%, transparent); color: color-mix(in srgb, var(--c) 78%, var(--text-1)); font-size: 11px; font-weight: 600; }
  .compact .b { width: 20px; padding: 0; justify-content: center; }
</style>

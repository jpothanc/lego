<script lang="ts">
  import { sev, stat, tagOf } from '$lib/session.svelte';

  let { kind, code }: { kind: 'severity' | 'status' | 'tag'; code: string | null | undefined } = $props();

  const item = $derived(kind === 'severity' ? sev(code) : kind === 'status' ? stat(code) : code ? tagOf(code) : undefined);
  const color = $derived((item as any)?.color ?? '#94a3b8');
  const label = $derived(item?.label ?? code ?? '—');
</script>

<span class="badge {kind}" style="--c:{color}" title={label}>
  {#if kind !== 'tag'}<i></i>{/if}{label}
</span>

<style>
  .badge {
    display: inline-flex; align-items: center; gap: 6px;
    height: 20px; padding: 0 8px; border-radius: 999px;
    font-size: var(--text-sm); font-weight: 600; white-space: nowrap;
    color: color-mix(in srgb, var(--c) 72%, #000);
    background: color-mix(in srgb, var(--c) 11%, transparent);
    border: 1px solid color-mix(in srgb, var(--c) 28%, transparent);
  }
  :global(:root[data-theme='dark']) .badge { color: var(--c); }
  .badge.tag { font-weight: 500; }
  i { width: 6px; height: 6px; border-radius: 50%; background: var(--c); flex: none; }
</style>

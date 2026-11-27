<script lang="ts">
  // Compact score display: "20 Critical" in the band colour; "—" when unscored.
  import { band } from '$lib/scoring';
  let { score, label = true, title = '' }: { score: number | null | undefined; label?: boolean; title?: string } = $props();
  const b = $derived(band(score));
</script>

{#if b}
  <span class="sc" style="--c:{b.color}" title={title || `Score ${score} · ${b.label}`}><b>{score}</b>{#if label}<span>{b.label}</span>{/if}</span>
{:else}
  <span class="none" title="Not scored">—</span>
{/if}

<style>
  .sc { display: inline-flex; align-items: center; gap: 5px; height: 20px; padding: 0 7px; border-radius: 10px;
    background: color-mix(in srgb, var(--c) 13%, transparent); color: color-mix(in srgb, var(--c) 85%, var(--text-1));
    font-size: var(--text-sm); white-space: nowrap; }
  .sc b { font-variant-numeric: tabular-nums; font-weight: 650; }
  .none { color: var(--text-4); }
</style>

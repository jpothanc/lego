<script lang="ts">
  import { fmtNum } from '$lib/format';

  let { label, value, hint = '', tone = 'neutral', href = null, loading = false }:
    { label: string; value: number | string | null | undefined; hint?: string;
      tone?: 'neutral' | 'danger' | 'warn' | 'ok' | 'accent'; href?: string | null; loading?: boolean } = $props();
</script>

<svelte:element this={href ? 'a' : 'div'} {href} class="kpi card tone-{tone}" class:link={!!href}
  title={href ? 'Open these risks in the Explorer' : undefined}>
  <span class="label">{label}</span>
  {#if loading}
    <span class="skeleton" style="height:26px;width:60px;display:block"></span>
  {:else}
    <span class="value num">{typeof value === 'number' ? fmtNum(value) : (value ?? '—')}</span>
  {/if}
  {#if hint}<span class="hint">{hint}</span>{/if}
</svelte:element>

<style>
  .kpi { display: flex; flex-direction: column; gap: 4px; padding: 12px 14px; min-width: 0; color: inherit; position: relative; overflow: hidden; }
  .link { text-decoration: none; transition: border-color 0.12s, transform 0.12s; }
  .link:hover { text-decoration: none; border-color: var(--border-3); }
  .label { font-size: var(--text-sm); color: var(--text-3); font-weight: 600; text-transform: uppercase; letter-spacing: 0.04em; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .value { font-size: 24px; font-weight: 650; line-height: 1.1; letter-spacing: -0.02em; }
  .tone-danger .value { color: var(--error); }
  .tone-warn .value { color: var(--warning); }
  .tone-ok .value { color: var(--success); }
  .hint { font-size: var(--text-sm); color: var(--text-4); }
</style>

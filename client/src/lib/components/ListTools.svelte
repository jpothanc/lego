<script lang="ts">
  // Copy what a list shows (pastes into Excel as a table) or download it as CSV. Header row first.
  import Icon from './Icon.svelte';
  import { copyTable, exportCsv } from '$lib/copy';

  let { rows, name }: { rows: () => string[][]; name: string } = $props();
  const take = (fn: (r: string[][]) => void) => { const r = rows(); if (r.length > 1) fn(r); };
</script>

<span class="lt">
  <button class="btn ghost sm" onclick={() => take(copyTable)} title="Copy what is shown, to paste into Excel or an email"><Icon name="copy" size={13} />Copy</button>
  <button class="btn ghost sm" onclick={() => take((r) => exportCsv(name, r))} title="Download what is shown as CSV"><Icon name="download" size={13} />CSV</button>
</span>

<style>
  .lt { display: inline-flex; gap: 2px; flex: none; }
</style>

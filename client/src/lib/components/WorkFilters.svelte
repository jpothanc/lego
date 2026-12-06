<script lang="ts">
  // SWCI and initiative filters for a table of work items, choices taken from the items themselves.
  import FilterMenu from './FilterMenu.svelte';
  import Icon from './Icon.svelte';
  import type { WorkItem } from '$lib/work';

  let { items, swcis = $bindable([]), inis = $bindable([]) }: { items: WorkItem[]; swcis?: string[]; inis?: string[] } = $props();
  const swciOpts = $derived([...new Map(items.map((w) => [String(w.application.id), `${w.application.swci} ${w.application.name}`]))]
    .map(([value, label]) => ({ value, label })).sort((a, b) => a.label.localeCompare(b.label)));
  const iniOpts = $derived([...new Set(items.filter((w) => !swcis.length || swcis.includes(String(w.application.id))).map((w) => w.label))]
    .sort().map((x) => ({ value: x, label: x })));
</script>

<FilterMenu label="SWCI" bind:selected={swcis} options={swciOpts} />
<FilterMenu label="Initiative" bind:selected={inis} options={iniOpts} />
{#if swcis.length || inis.length}<button class="btn ghost sm" onclick={() => { swcis = []; inis = []; }}><Icon name="x" size={13} />Clear</button>{/if}

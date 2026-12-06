<script lang="ts">
  // Everything that holds one initiative up, for any number of SWCIs: search, sort, group by lead, export.
  import { goto } from '$app/navigation';
  import DataGrid from './DataGrid.svelte';
  import Modal from './Modal.svelte';
  import { explorerLink, heldUp, HELD, type HeldKind, type HeldRow, type Tower } from '$lib/explorer';
  import type { GridColumn } from '$lib/grid';

  let { d, ini, kind = '', onclose, link = explorerLink }: { d: Tower; ini: Tower['initiatives'][number]; kind?: HeldKind | ''; onclose: () => void;
    link?: (q: Record<string, string | number | undefined>) => string } = $props();
  let show = $state<HeldKind | ''>(kind);
  let byLead = $state(false);
  const all = $derived(heldUp(d, ini.id));
  const rows = $derived.by(() => {
    const r = all.filter((x) => !show || x[show]);
    return byLead ? [...r].sort((a, b) => a.lead.localeCompare(b.lead)) : r;
  });
  const cols: GridColumn<HeldRow>[] = [
    { key: 'swci', label: 'SWCI', width: 120 }, { key: 'name', label: 'Name', width: 190 }, { key: 'lead', label: 'Lead', width: 150 },
    { key: 'overdue', label: 'Overdue', width: 95, align: 'right' }, { key: 'blocked', label: 'Blocked', width: 95, align: 'right' },
    { key: 'unprioritised', label: 'Not prioritised', width: 130, align: 'right' },
    { key: 'pct', label: 'Finished', width: 110, align: 'right', text: (r) => `${r.finished} of ${r.total}` },
  ];
  // The address first: closing takes the initiative away with it.
  function leave(swci?: number) { const to = link({ ini: ini.id, swci, stage: show || undefined }); onclose(); goto(to); }
  const go = (r: HeldRow) => leave(r.id);
</script>

<Modal title="Holding up {ini.name}" {onclose} width={980}>
  <div class="row bar">
    <div class="seg" role="group" aria-label="Problem">
      <button class:on={!show} aria-pressed={!show} onclick={() => (show = '')}>All <b>{all.length}</b></button>
      {#each HELD as h}<button class:on={show === h.key} aria-pressed={show === h.key} style="--c:{h.color}" onclick={() => (show = show === h.key ? '' : h.key)}><i class="dot"></i>{h.label} <b>{all.filter((r) => r[h.key]).length}</b></button>{/each}
    </div>
    <span class="spacer"></span>
    <label class="row small"><input type="checkbox" bind:checked={byLead} /> Group by lead</label>
  </div>
  <DataGrid {rows} columns={cols} rowKey={(r) => r.id} height="min(52vh, 460px)" storageKey="held-up" exportName="lego-held-up" fullscreen={false} countLabel="SWCIs"
    groupBy={byLead ? (r) => r.lead : undefined} onrowopen={go}>
    {#snippet empty()}<strong>Nothing is holding it up</strong>No SWCI matches.{/snippet}
    {#snippet cell(r: HeldRow, c: GridColumn<HeldRow>)}
      {#if c.key === 'swci'}<button class="link mono" onclick={() => go(r)}>{r.swci}</button>
      {:else if c.key === 'pct'}{r.finished} of {r.total}
      {:else if c.key === 'overdue' || c.key === 'blocked' || c.key === 'unprioritised'}{@const n = r[c.key as HeldKind]}<span class:z={!n} style={n ? `color:${HELD.find((h) => h.key === c.key)!.color};font-weight:600` : ''}>{n}</span>
      {:else}{(r as any)[c.key]}{/if}
    {/snippet}
  </DataGrid>
  {#snippet footer()}<button class="btn" onclick={onclose}>Close</button><button class="btn primary" onclick={() => leave()}>Open {show ? 'these items' : 'all items'} in Explorer</button>{/snippet}
</Modal>

<style>
  .bar { flex-wrap: wrap; margin-bottom: 10px; }
  .link { border: 0; background: none; padding: 0; font: inherit; cursor: pointer; }
  .z { color: var(--text-4); }
</style>

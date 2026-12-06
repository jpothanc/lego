<script lang="ts">
  // The Risk team's external check for one or many items: closed there (done), or still open (back to the SWCI lead).
  import Icon from './Icon.svelte';
  import Modal from './Modal.svelte';

  let { mode, items, busy = false, onconfirm, onclose }: {
    mode: 'closed' | 'open'; items: { swci: string; label: string; title?: string }[]; busy?: boolean;
    onconfirm: (note: string) => void; onclose: () => void;
  } = $props();
  let note = $state('');
  const open = $derived(mode === 'open');
  const ready = $derived(!busy && (!open || !!note.trim()));
  const n = $derived(items.length);
  function go(e?: Event) { e?.preventDefault(); if (ready) onconfirm(note.trim()); }
</script>

<Modal title={open ? `Still open externally · ${n}` : `Close externally · ${n}`} {onclose} width={500}>
  <form class="vd" onsubmit={go}>
    <p class="lead">{#if open}They go back to their SWCI leads as <b>in progress</b>, with your reason.{:else}Confirmed closed in the external system: {n === 1 ? 'it is' : 'they are'} <b>done</b>, and the SWCI leads are told.{/if}</p>
    <ul class="list">
      {#each items.slice(0, 6) as it}<li><span class="mono swci">{it.swci}</span><span class="lbl">{it.label}</span>{#if it.title}<span class="muted ttl">{it.title}</span>{/if}</li>{/each}
      {#if n > 6}<li class="muted">and {n - 6} more</li>{/if}
    </ul>
    <label class="field">{open ? 'What is still open?' : 'Ticket or note'} {#if open}<span class="req">*</span>{:else}<span class="hint">optional, kept on each item</span>{/if}
      <textarea bind:value={note} rows="3" maxlength="1000" placeholder={open ? 'e.g. CHG4411 still open in ServiceNow' : 'e.g. CHG4411 closed'}
        onkeydown={(e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) go(e); }}></textarea></label>
    <button type="submit" hidden aria-hidden="true"></button>
  </form>
  {#snippet footer()}
    <span class="spacer"></span>
    <button class="btn" onclick={onclose}>Cancel</button>
    <button class="btn primary" disabled={!ready} onclick={() => go()}>{#if busy}Saving…{:else}<Icon name={open ? 'arrowLeft' : 'check'} size={13} />{open ? 'Send back' : n === 1 ? 'Close it' : `Close ${n}`}{/if}</button>
  {/snippet}
</Modal>

<style>
  .vd { display: flex; flex-direction: column; gap: 12px; }
  .lead { margin: 0; color: var(--text-2); font-size: var(--text-md); }
  .list { margin: 0; padding: 8px 10px; list-style: none; border-radius: 10px; background: var(--wash-2); display: flex; flex-direction: column; gap: 4px; font-size: var(--text-sm); }
  .list li { display: flex; gap: 8px; min-width: 0; }
  .swci { color: var(--accent); font-weight: 600; flex: none; }
  .lbl { font-weight: 600; flex: none; }
  .ttl { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  textarea { width: 100%; resize: vertical; margin-top: 4px; }
  .spacer { flex: 1; }
</style>

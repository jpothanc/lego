<script lang="ts">
  // A SWCI lead sets the same status on many items at once, with one note for all.
  import Icon from './Icon.svelte';
  import Modal from './Modal.svelte';
  import { needsComment, REPORT, REPORTED } from '$lib/work';

  let { items, busy = false, initial = 'in_progress', onconfirm, onclose }: {
    items: { swci: string; label: string; title: string }[]; busy?: boolean; initial?: string;
    onconfirm: (status: string, comment: string) => void; onclose: () => void;
  } = $props();
  // svelte-ignore state_referenced_locally
  let status = $state(initial);
  let comment = $state('');
  const n = $derived(items.length);
  const need = $derived(needsComment(status));
  const ready = $derived(!busy && (!need || !!comment.trim()));
  const finishing = $derived(REPORTED.includes(status));
  function go(e?: Event) { e?.preventDefault(); if (ready) onconfirm(status, comment.trim()); }
  const SAY: Record<string, string> = { completed: 'What was done (optional), e.g. the change number', affirmed: 'Note for the reviewer (optional)',
    blocked: 'What is blocking them? (required)', closed: 'Why are they not needed? (required)' };
</script>

<Modal title="Set status · {n} {n === 1 ? 'item' : 'items'}" {onclose} width={560}>
  <form class="bs" onsubmit={go}>
    <div class="fchips" role="radiogroup" aria-label="Status">
      {#each Object.entries(REPORT).filter(([k]) => k !== 'assigned') as [k, x]}<button type="button" role="radio" aria-checked={status === k} class:on={status === k} style="--c:{x.color}" onclick={() => (status = k)}>{k === 'closed' ? 'Not needed' : x.label}</button>{/each}
    </div>
    <p class="lead">{#if finishing}They go to the Risk team, who check the external system and close them there.{:else}Saved on each item, with your note in its history.{/if}</p>
    <ul class="list">
      {#each items.slice(0, 6) as it}<li><span class="mono swci">{it.swci}</span><span class="lbl">{it.label}</span><span class="muted ttl">{it.title}</span></li>{/each}
      {#if n > 6}<li class="muted">and {n - 6} more</li>{/if}
    </ul>
    <label class="field">Note {#if need}<span class="req">*</span>{:else}<span class="hint">optional, kept on each item</span>{/if}
      <textarea bind:value={comment} rows="3" maxlength="2000" placeholder={SAY[status] ?? 'A word on progress (optional)'}
        onkeydown={(e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) go(e); }}></textarea></label>
    <button type="submit" hidden aria-hidden="true"></button>
  </form>
  {#snippet footer()}
    <span class="spacer"></span>
    <button class="btn" onclick={onclose}>Cancel</button>
    <button class="btn primary" disabled={!ready} onclick={() => go()}>{#if busy}Saving…{:else}<Icon name="check" size={13} />{finishing ? `Send ${n} to verify` : `Set ${n}`}{/if}</button>
  {/snippet}
</Modal>

<style>
  .bs { display: flex; flex-direction: column; gap: 12px; }
  .lead { margin: 0; color: var(--text-2); font-size: var(--text-md); }
  .list { margin: 0; padding: 8px 10px; list-style: none; border-radius: 10px; background: var(--wash-2); display: flex; flex-direction: column; gap: 4px; font-size: var(--text-sm); }
  .list li { display: flex; gap: 8px; min-width: 0; }
  .swci { color: var(--accent); font-weight: 600; flex: none; }
  .lbl { font-weight: 600; flex: none; }
  .ttl { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  textarea { width: 100%; resize: vertical; margin-top: 4px; }
  .spacer { flex: 1; }
</style>

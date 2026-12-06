<script lang="ts">
  // A risk lead's sign-off of one or many reported items: accepted (on to Verify, or done), or sent back with a reason.
  import Icon from './Icon.svelte';
  import Modal from './Modal.svelte';

  let { accept, items, busy = false, onconfirm, onclose }: {
    accept: boolean; items: { swci: string; label: string; title?: string; said?: string | null }[]; busy?: boolean;
    onconfirm: (comment: string) => void; onclose: () => void;
  } = $props();
  let comment = $state('');
  const n = $derived(items.length);
  const ready = $derived(!busy && (accept || !!comment.trim()));
  function go(e?: Event) { e?.preventDefault(); if (ready) onconfirm(comment.trim()); }
</script>

<Modal title={accept ? `Sign off · ${n}` : `Send back · ${n}`} {onclose} width={540}>
  <form class="so" onsubmit={go}>
    <p class="lead">{#if accept}What the SWCI leads reported is accepted. Initiative rows they completed or affirmed go on to the Risk team's <b>Verify</b> queue; the rest are <b>done</b>. The SWCI leads are told.{:else}They go back to their SWCI leads as <b>in progress</b>, with your reason.{/if}</p>
    <ul class="list">
      {#each items.slice(0, 6) as it}<li><span class="mono swci">{it.swci}</span><span class="lbl">{it.label}</span><span class="muted ttl">{it.said ? `“${it.said}”` : it.title ?? ''}</span></li>{/each}
      {#if n > 6}<li class="muted">and {n - 6} more</li>{/if}
    </ul>
    <label class="field">{accept ? 'Note' : 'What is missing?'} {#if accept}<span class="hint">optional, kept on each item</span>{:else}<span class="req">*</span>{/if}
      <textarea bind:value={comment} rows="3" maxlength="2000" placeholder={accept ? 'e.g. Checked against the change records' : 'e.g. Attach the change number'}
        onkeydown={(e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) go(e); }}></textarea></label>
    <button type="submit" hidden aria-hidden="true"></button>
  </form>
  {#snippet footer()}
    <span class="spacer"></span>
    <button class="btn" onclick={onclose}>Cancel</button>
    <button class="btn primary" disabled={!ready} onclick={() => go()}>{#if busy}Saving…{:else}<Icon name={accept ? 'check' : 'arrowLeft'} size={13} />{accept ? (n === 1 ? 'Sign it off' : `Sign off ${n}`) : 'Send back'}{/if}</button>
  {/snippet}
</Modal>

<style>
  .so { display: flex; flex-direction: column; gap: 12px; }
  .lead { margin: 0; color: var(--text-2); font-size: var(--text-md); }
  .list { margin: 0; padding: 8px 10px; list-style: none; border-radius: 10px; background: var(--wash-2); display: flex; flex-direction: column; gap: 4px; font-size: var(--text-sm); }
  .list li { display: flex; gap: 8px; min-width: 0; }
  .swci { color: var(--accent); font-weight: 600; flex: none; }
  .lbl { font-weight: 600; flex: none; }
  .ttl { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  textarea { width: 100%; resize: vertical; margin-top: 4px; }
  .spacer { flex: 1; }
</style>

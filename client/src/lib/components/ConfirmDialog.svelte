<script lang="ts">
  import Modal from './Modal.svelte';
  import Icon from './Icon.svelte';
  import { answerConfirm, confirmDialog } from '$lib/confirm.svelte';

  let typed = $state('');
  const req = $derived(confirmDialog.current);
  const need = $derived(req?.requireText?.trim() || '');
  const canConfirm = $derived(!need || typed.trim() === need);

  $effect(() => {
    // Reset type-to-confirm whenever a new dialog opens.
    void req?.id;
    typed = '';
  });

  function cancel() { answerConfirm(false); }
  function ok() { if (canConfirm) answerConfirm(true); }
</script>

{#if req}
  <Modal title={req.title} onclose={cancel} width={440} zIndex={80} feature={`Confirm: ${req.confirmLabel ?? 'OK'}`}>
    <div class="body" class:danger={req.tone === 'danger'} class:warn={req.tone === 'warn'}>
      <div class="icon" aria-hidden="true">
        {#if req.tone === 'danger'}
          <Icon name="alert" size={18} />
        {:else if req.tone === 'warn'}
          <Icon name="alert" size={18} />
        {:else}
          <Icon name="check" size={18} />
        {/if}
      </div>
      <div class="copy">
        <p class="msg">{req.message}</p>
        {#if req.detail}<p class="detail muted">{req.detail}</p>{/if}
        {#if need}
          <label class="field type">
            <span>Type <b class="mono">{need}</b> to confirm</span>
            <input bind:value={typed} class="mono" autocomplete="off" spellcheck="false"
              onkeydown={(e) => { if (e.key === 'Enter') { e.preventDefault(); ok(); } }} />
          </label>
        {/if}
      </div>
    </div>
    {#snippet footer()}
      <button class="btn" onclick={cancel}>{req.cancelLabel || 'Cancel'}</button>
      <button
        class="btn"
        class:primary={req.tone !== 'danger'}
        class:danger={req.tone === 'danger'}
        class:solid={req.tone === 'danger'}
        disabled={!canConfirm}
        onclick={ok}
      >{req.confirmLabel || 'Confirm'}</button>
    {/snippet}
  </Modal>
{/if}

<style>
  .body { display: grid; grid-template-columns: 52px minmax(0, 1fr); gap: 16px; align-items: start; padding-top: 4px; }
  .icon {
    width: 52px; height: 52px; border-radius: 17px; display: grid; place-items: center;
    background: var(--accent-soft); color: var(--accent); box-shadow: inset 0 0 0 1px color-mix(in srgb, currentColor 22%, transparent);
  }
  .warn .icon { background: var(--warning-soft); color: var(--warning); }
  .danger .icon { background: color-mix(in srgb, var(--error) 14%, var(--bg-1)); color: var(--error); }
  .msg { margin: 0; font-size: var(--text-base); line-height: 1.45; color: var(--text-1); white-space: pre-wrap; }
  .detail { margin: 8px 0 0; font-size: var(--text-md); line-height: 1.45; white-space: pre-wrap; }
  .type { display: flex; flex-direction: column; gap: 6px; margin-top: 14px; font-size: var(--text-sm); color: var(--text-3); }
  .type input { font-size: var(--text-md); }
  .mono { font-family: var(--font-mono, ui-monospace, SFMono-Regular, Menlo, Consolas, monospace); }
</style>

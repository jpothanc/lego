<script lang="ts">
  import { api, ApiError } from '$lib/api';
  import { strong } from '$lib/password';
  import { toast } from '$lib/toast.svelte';
  import Modal from './Modal.svelte';
  import PasswordRules from './PasswordRules.svelte';

  let { login = '', onclose }: { login?: string; onclose: () => void } = $props();
  let current = $state('');
  let password = $state('');
  let confirm = $state('');
  let busy = $state(false);
  let errs = $state<Record<string, string>>({});
  let error = $state('');
  const ready = $derived(!!current && strong(password, login) && password === confirm);

  async function save(e?: Event) {
    e?.preventDefault();
    if (!ready || busy) return;
    busy = true; errs = {}; error = '';
    try {
      await api.post('/api/v1/auth/change-password', { current, password, confirm });
      toast('Password changed');
      onclose();
    } catch (x) {
      if (x instanceof ApiError) { errs = x.fieldErrors; error = Object.keys(errs).length ? '' : x.message; } else error = (x as Error).message;
    } finally { busy = false; }
  }
</script>

<Modal title="Change password" {onclose} width={440}>
  <form class="form" onsubmit={save}>
    <label class="field">Current password
      <input bind:value={current} type="password" autocomplete="current-password" class:invalid={!!errs.current} />
      {#if errs.current}<span class="field-error">{errs.current}</span>{/if}</label>
    <label class="field">New password
      <input bind:value={password} type="password" autocomplete="new-password" maxlength="128" class:invalid={!!errs.password} />
      {#if errs.password}<span class="field-error">{errs.password}</span>{/if}</label>
    <PasswordRules {password} {login} />
    <label class="field">Type it again
      <input bind:value={confirm} type="password" autocomplete="new-password" maxlength="128" class:invalid={!!errs.confirm || (!!confirm && confirm !== password)} />
      {#if errs.confirm}<span class="field-error">{errs.confirm}</span>{:else if confirm && confirm !== password}<span class="field-error">Not the same yet</span>{/if}</label>
    {#if error}<p class="field-error">{error}</p>{/if}
    <button type="submit" hidden aria-hidden="true"></button>
  </form>
  {#snippet footer()}<span class="spacer"></span><button class="btn" onclick={onclose}>Cancel</button>
    <button class="btn primary" disabled={!ready || busy} onclick={() => save()}>{busy ? 'Saving…' : 'Change password'}</button>{/snippet}
</Modal>

<style>
  .form { display: flex; flex-direction: column; gap: 12px; }
  .spacer { flex: 1; }
</style>

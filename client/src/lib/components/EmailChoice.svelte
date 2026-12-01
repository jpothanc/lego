<script module lang="ts">
  export interface Mail { subject: string; recipients: { email: string; name: string }[]; blocked: string | null; html: string; text: string }
</script>

<script lang="ts">
  // "Email them" on a form that assigns something: preset by Administration > Email, and can be
  // changed for this one. Preview shows exactly what would go out, and to whom.
  import MailPreview from './MailPreview.svelte';
  import { session } from '$lib/session.svelte';

  let { kind, who, value = $bindable(), draft, disabled = false }:
    { kind: 'initiative' | 'work'; who: string; value: boolean; draft: () => Promise<Mail>; disabled?: boolean } = $props();
  const mail = $derived(session.me?.mail);
  let shown = $state(false);
</script>

<div class="ec">
  {#if mail?.on}<label><input type="checkbox" bind:checked={value} {disabled} /> Email {who}</label>{:else}<span class="muted">Email is off, so {who} only get{who.endsWith('s') ? '' : 's'} a notice in Lego</span>{/if}
  {#if mail?.on && value !== mail[kind]}<span class="muted small">{value ? 'not sent automatically, but this time yes' : 'normally sent, but not this time'}</span>{/if}
  <button type="button" class="btn ghost sm" {disabled} onclick={() => (shown = true)}>Preview email</button>
</div>
{#if shown}<MailPreview title="Email preview" load={draft} onclose={() => (shown = false)} />{/if}

<style>
  .ec { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 12px; padding: 9px 12px; border-radius: 12px; background: var(--wash-2); font-size: var(--text-md); }
  label { display: inline-flex; align-items: center; gap: 8px; font-weight: 600; cursor: pointer; } .btn { margin-left: auto; }
</style>

<script lang="ts">
  // An email as it will arrive. With `send`, it can also be sent from here, with a message.
  import { ApiError } from '$lib/api';
  import type { Mail } from './EmailChoice.svelte';
  import Modal from './Modal.svelte';
  import { toast } from '$lib/toast.svelte';

  let { title, load, send, onclose }:
    { title: string; load: (message: string) => Promise<Mail>; send?: (message: string, to: string[]) => Promise<unknown>; onclose: () => void } = $props();
  let m = $state<Mail | null>(null);
  let error = $state('');
  let message = $state('');
  let busy = $state(false);
  let t: ReturnType<typeof setTimeout>;
  let turn = 0;
  async function refresh() {
    const n = ++turn;
    try { const r = await load(message.trim()); if (n === turn) { m = r; error = ''; } } catch (e) { if (n === turn) error = e instanceof ApiError ? Object.values(e.fieldErrors)[0] ?? e.message : String(e); }
  }
  $effect(() => { refresh(); return () => { clearTimeout(t); turn++; }; });
  async function go() {
    if (!m || !send) return;
    busy = true; error = '';
    try { await send(message.trim(), m.recipients.map((r) => r.email)); toast(`Email sent to ${m.recipients.length} ${m.recipients.length === 1 ? 'person' : 'people'}`, 'ok', 3500); onclose(); }
    catch (e) { error = (e as Error).message; if (e instanceof ApiError && e.status === 409) refresh(); } finally { busy = false; }
  }
</script>

<Modal {title} {onclose} width={760} zIndex={60}>
  {#if !m && !error}<div class="skeleton" style="height:420px"></div>{/if}
  {#if m}
    {#if m.recipients}<div class="small to"><b>To</b> {#each m.recipients as r (r.email)}<span class="chip" title={r.name}>{r.email}</span>{:else}<span class="muted">nobody</span>{/each}</div>{/if}
    <div class="small"><b>Subject</b> {m.subject}</div>
    {#if send}<label class="field">Message (optional)<textarea bind:value={message} rows="2" maxlength="2000" oninput={() => { clearTimeout(t); t = setTimeout(refresh, 400); }}></textarea></label>{/if}
    <iframe title="Email preview" sandbox="" srcdoc={m.html}></iframe>
    {#if m.blocked}<p class="warn small">{m.blocked}</p>{/if}
  {/if}
  {#if error}<div class="field-error">{error}</div>{/if}
  {#snippet footer()}<button class="btn" onclick={onclose}>{send ? 'Cancel' : 'Close'}</button>
    {#if send}<button class="btn primary" disabled={busy || !m || !!m.blocked} onclick={go}>{busy ? 'Sending…' : `Send to ${m?.recipients.length ?? 0}`}</button>{/if}{/snippet}
</Modal>

<style>
  iframe { display: block; width: 100%; height: min(520px, 55vh); margin-top: 12px; border: 1px solid var(--border-1); border-radius: 12px; background: #fff; }
  .to { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin-bottom: 6px; } .field { margin-top: 10px; } .warn { color: var(--warning); margin: 10px 0 0; }
</style>

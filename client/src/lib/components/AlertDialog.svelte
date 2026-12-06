<script lang="ts">
  // Alert the SWCI leads of some SWCIs: one notice in Lego each with their open items, and if chosen an email of them
  // with the message, previewed here as it will arrive.
  import { api, ApiError } from '$lib/api';
  import type { Mail } from './EmailChoice.svelte';
  import Icon from './Icon.svelte';
  import Modal from './Modal.svelte';
  import { personName, session } from '$lib/session.svelte';
  import { toast } from '$lib/toast.svelte';
  import { refreshInbox } from '$lib/inbox.svelte';
  import { untrack } from 'svelte';

  // items: the prioritised items picked, if any; then the alert can be about just them or everything open on their SWCIs.
  let { apps, items, about, onclose, ondone }: { apps: { id: number; swci: string }[]; items?: number[]; about?: string; onclose: () => void; ondone: () => void } = $props();
  let scope = $state<'these' | 'all'>('these');
  const only = $derived(items?.length && scope === 'these' ? items : undefined);
  type Preview = Mail & { leads: number; sample: string | null };
  const mailOn = $derived(!!session.me?.mail?.on);
  let msg = $state('');
  let email = $state(false);
  let busy = $state(false);
  let pv = $state<Preview | null>(null);
  let error = $state('');
  const ids = $derived(apps.map((a) => a.id));
  const names = $derived(apps.length > 8 ? `${apps.length} SWCIs` : apps.map((a) => a.swci).join(', '));

  let t: ReturnType<typeof setTimeout>;
  let turn = 0;
  async function refresh() {
    const n = ++turn;
    try { const r = await api.post<Preview>('/api/v1/work/alert/preview', { application_ids: ids, items: only, message: msg.trim() || undefined }); if (n === turn) { pv = r; error = ''; } }
    catch (e) { if (n === turn) error = e instanceof ApiError ? Object.values(e.fieldErrors)[0] ?? e.message : String(e); }
  }
  // The preview is there to look at even when email is off or not chosen; sending it is the switch.
  let look = $state(false);
  const showing = $derived(look || email);
  $effect(() => { void only; void ids; if (showing) untrack(refresh); return () => { clearTimeout(t); turn++; }; });
  const typed = () => { if (showing) { clearTimeout(t); t = setTimeout(refresh, 400); } };

  async function send() {
    busy = true;
    try {
      const r = await api.post<{ notified: string[]; items: number; emailed: string[] }>('/api/v1/work/alert', { application_ids: ids, items: only, message: msg.trim() || undefined, email });
      const who = r.notified.length > 4 ? `${r.notified.length} leads` : r.notified.map(personName).join(', ');
      toast(r.notified.length ? `Alert sent to ${who}${email ? r.emailed.length ? ` · emailed ${r.emailed.length}` : ' · no one to email' : ''}` : 'No one to alert: these SWCIs have no active lead',
        r.notified.length ? 'ok' : 'error', 4500);
      refreshInbox();
      ondone();
    } catch (e) { toast((e as Error).message, 'error', 6000); busy = false; }
  }
</script>

<Modal title="Alert the SWCI leads" {onclose} width={showing ? 760 : 480}>
  <p class="small" style="margin-top:0">{about ?? `The leads of ${names}`} get one notification in Lego with {only ? (only.length === 1 ? 'this item' : `these ${only.length} items`) : 'their open items'} and the next due date{email ? ', and the same as an email with your message' : ''}.</p>
  {#if items?.length}<div class="seg small sc" role="group" aria-label="What to alert about">
    <button class:on={scope === 'these'} aria-pressed={scope === 'these'} onclick={() => (scope = 'these')}>Just {items.length === 1 ? 'this item' : `these ${items.length} items`}</button>
    <button class:on={scope === 'all'} aria-pressed={scope === 'all'} onclick={() => (scope = 'all')}>Everything open on {apps.length === 1 ? apps[0].swci : `these ${apps.length} SWCIs`}</button>
  </div>{/if}
  <label class="field">Message <span class="hint">optional{email ? ', goes in the email' : ''}</span><textarea bind:value={msg} oninput={typed} rows="3" maxlength="1000" placeholder="e.g. Please update your status before Friday's review"></textarea></label>
  <div class="opts">
    <label class="em" title={mailOn ? '' : 'Email is turned off in Administration → Email'}><span class="tg"><input type="checkbox" role="switch" bind:checked={email} disabled={!mailOn} /><i></i></span>
      Also email them{#if !mailOn}<span class="muted"> · email is off</span>{/if}</label>
    {#if !email}<button class="btn ghost sm" class:on={look} aria-pressed={look} onclick={() => (look = !look)}><Icon name={look ? 'eyeOff' : 'eye'} size={13} />{look ? 'Hide email preview' : 'Preview email'}</button>{/if}
  </div>
  {#if showing}
    {#if !email}<p class="muted small" style="margin:8px 0 0">Preview only: {mailOn ? 'turn on Also email them to send it' : 'email is off, so this alert is sent in Lego only'}.</p>{/if}
    {#if pv}
      <div class="small to"><b>To</b> {#each pv.recipients as r (r.email)}<span class="chip" title={r.name}>{r.email}</span>{:else}<span class="muted">nobody</span>{/each}</div>
      <div class="small"><b>Subject</b> {pv.subject}</div>
      {#if pv.leads > 1 && pv.sample}<p class="muted small" style="margin:4px 0 0">Each lead gets their own items. This is what {pv.sample} gets.</p>{/if}
      {#if pv.html}<iframe title="Email preview" sandbox="" srcdoc={pv.html}></iframe>{/if}
      {#if pv.blocked && (email || mailOn)}<p class="warn small">{pv.blocked}</p>{/if}
    {:else if !error}<div class="skeleton" style="height:360px;margin-top:10px"></div>{/if}
    {#if error}<div class="field-error">{error}</div>{/if}
  {/if}
  {#snippet footer()}<span class="spacer"></span><button class="btn" onclick={onclose}>Cancel</button>
    <button class="btn primary" disabled={busy || (email && (!pv || !!pv.blocked))} onclick={send}><Icon name="bell" size={13} />{busy ? 'Sending…' : email ? 'Send alert and email' : 'Send alert'}</button>{/snippet}
</Modal>

<style>
  .sc { margin: 0 0 10px; }
  .opts { display: flex; align-items: center; flex-wrap: wrap; gap: 6px 16px; margin-top: 10px; }
  .em { display: inline-flex; align-items: center; gap: 8px; font-size: var(--text-md); cursor: pointer; }
  .tg { position: relative; flex: none; width: 30px; height: 17px; } .tg input { position: absolute; inset: 0; width: 100% !important; height: 100% !important; margin: 0; opacity: 0; cursor: pointer; } .tg input:disabled { cursor: default; }
  .tg i { position: absolute; inset: 0; border-radius: 999px; background: var(--border-3); pointer-events: none; transition: background .2s; }
  .tg i::after { content: ''; position: absolute; top: 2px; left: 2px; width: 13px; height: 13px; border-radius: 50%; background: #fff; transition: transform .2s; }
  .tg input:checked + i { background: #1f9d6b; } .tg input:checked + i::after { transform: translateX(13px); } .tg input:disabled + i { opacity: .5; }
  .to { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin: 12px 0 6px; }
  iframe { display: block; width: 100%; height: min(460px, 50vh); margin-top: 10px; border: 1px solid var(--border-1); border-radius: 12px; background: #fff; }
  .warn { color: var(--warning); margin: 10px 0 0; }
</style>

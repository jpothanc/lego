<script lang="ts">
  // About Lego: what it stands for, the version and when this copy was last updated.
  import Modal from './Modal.svelte';
  import Icon from './Icon.svelte';
  import { risksOn, supportLink } from '$lib/session.svelte';

  let { onclose }: { onclose: () => void } = $props();
  const support = $derived(supportLink());

  let api = $state<string | null>(null);
  $effect(() => { fetch('/health').then((r) => r.json()).then((h) => (api = h.version ?? null)).catch(() => {}); });
  const built = new Date(__APP_BUILT__);
  const when = built.toLocaleString('en-GB', { day: 'numeric', month: 'long', year: 'numeric', hour: '2-digit', minute: '2-digit' });
</script>

<Modal title="About Lego" {onclose} width={480}>
  <div class="hero">
    <svg width="52" height="52" viewBox="0 0 32 32" aria-hidden="true"><rect width="32" height="32" rx="10" fill="#e60000"/><rect x="7" y="13" width="18" height="11" rx="2" fill="#fff"/><circle cx="12" cy="11" r="2.6" fill="#fff"/><circle cx="20" cy="11" r="2.6" fill="#fff"/></svg>
    <div>
      <h2>LEGO</h2>
      <p class="full"><b>L</b>andscape of <b>E</b>nterprise <b>G</b>overnance and <b>O</b>perational Risk</p>
      <p class="tag">{risksOn() ? 'Risk Control Tower' : 'Initiatives and SWCIs'}: the risk team prioritises remediation work, SWCI leads report back, and every step is on record.</p>
    </div>
  </div>
  <dl>
    <dt>Version</dt><dd><span class="pill">v{__APP_VERSION__}</span>{#if api && api !== __APP_VERSION__}<span class="muted">API v{api}</span>{/if}</dd>
    {#if __APP_BUILD__}<dt>Build</dt><dd><code>{__APP_BUILD__}</code></dd>{/if}
    <dt>Last updated</dt><dd><time datetime={__APP_BUILT__}>{when}</time></dd>
    <dt>Developed by</dt><dd>Jessish Pothancheri</dd>
  </dl>
  <div class="links">
    <a class="btn sm" href="/help" onclick={onclose}><Icon name="help" size={13} />Help and user guide</a>
    {#if support}<a class="btn sm" href={support} target="_blank" rel="noreferrer"><Icon name="message" size={13} />Get support</a>{/if}
  </div>
</Modal>

<style>
  .hero { display: flex; gap: 16px; align-items: flex-start; padding: 4px 0 16px; border-bottom: 1px solid var(--border-1); }
  .hero svg { flex: none; }
  h2 { margin: 0; font-size: 22px; font-weight: 750; letter-spacing: .06em; }
  .full { margin: 2px 0 0; color: var(--text-2); font-size: 13.5px; }
  .full b { color: var(--accent); font-weight: 750; }
  .tag { margin: 8px 0 0; color: var(--text-3); font-size: var(--text-sm); line-height: 1.45; }
  dl { display: grid; grid-template-columns: 120px 1fr; gap: 10px 12px; margin: 16px 0 0; font-size: var(--text-md); }
  dt { color: var(--text-3); }
  dd { display: flex; align-items: center; gap: 8px; margin: 0; color: var(--text-1); font-weight: 550; }
  .pill { padding: 1px 9px; border-radius: 999px; background: var(--sel); color: var(--sel-fg); font-family: var(--font-mono); font-size: 12px; font-weight: 650; }
  code { font-family: var(--font-mono); font-size: 12px; color: var(--text-2); }
  .muted { color: var(--text-4); font-weight: 450; font-size: var(--text-sm); }
  .links { display: flex; gap: 8px; margin-top: 18px; }
</style>

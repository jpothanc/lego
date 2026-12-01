<script lang="ts">
  import { glide } from '$lib/glide';
  // Inbox of the risk team: what to sign off, what is blocked, and what they were told.
  import { api } from '$lib/api';
  import SwciInbox from './SwciInbox.svelte';
  import WorkItemDialog from './WorkItemDialog.svelte';
  import Icon from './Icon.svelte';
  import WorkLine from './WorkLine.svelte';
  import { refreshInbox } from '$lib/inbox.svelte';
  import { personName } from '$lib/session.svelte';
  import type { WorkItem } from '$lib/work';

  let items = $state.raw<WorkItem[] | null>(null);
  let error = $state('');
  let openId = $state<number | null>(null);
  async function load() {
    try { items = (await api.get<{ items: WorkItem[] }>('/api/v1/work/items?only=attention')).items; error = ''; } catch (e) { error = (e as Error).message; }
  }
  $effect(() => { load(); });
  const sign = $derived((items ?? []).filter((w) => w.can_sign));
  const verify = $derived((items ?? []).filter((w) => w.can_verify));
  const blocked = $derived((items ?? []).filter((w) => w.can_manage && w.state === 'open' && w.status === 'blocked'));
  const TABS = $derived([{ k: 'sign', label: 'To sign off', n: sign.length }, { k: 'verify', label: 'To verify', n: verify.length }, { k: 'blocked', label: 'Blocked', n: blocked.length }]);
  let cap = $state(50);
  let picked = $state('');
  const tab = $derived(picked || (TABS.find((t) => t.n)?.k ?? 'sign'));
</script>

{#snippet list(xs: WorkItem[], none: string)}
  <section class="card pad">{#each xs.slice(0, cap) as w (w.id)}<WorkLine {w} sub={w.label} quote={`${personName(w.status_by)}${w.last_comment ? `: “${w.last_comment}”` : ''}`} onopen={() => (openId = w.id)}>{#snippet actions()}<button class="btn sm" class:primary={w.can_sign || w.can_complete} onclick={() => (openId = w.id)}>{w.can_sign ? 'Sign off' : w.can_complete ? 'Mark complete' : w.can_verify ? 'Verify' : 'Open'}</button>{/snippet}</WorkLine>
    {:else}<div class="none"><span><Icon name="check" size={20} /></span>{none}</div>{/each}{#if xs.length > cap}<button class="btn ghost sm mr" onclick={() => (cap += 50)}>Show more of {xs.length - cap}</button>{/if}</section>
{/snippet}

<SwciInbox sub="What needs you, and what the SWCI leads reported." to="/explorer">
  {#if error}<div class="card empty"><strong>Couldn't load</strong>{error}<br /><br /><button class="btn sm" onclick={load}>Retry</button></div>
  {:else if items}
    <div class="tabs" use:glide>{#each TABS as t (t.k)}<button class:on={tab === t.k} aria-pressed={tab === t.k} onclick={() => { picked = t.k; cap = 50; }}>{t.label}{#if t.n}<b>{t.n}</b>{/if}</button>{/each}</div>
    {#if tab === 'sign'}{@render list(sign, 'Nothing is waiting for your sign-off.')}{:else if tab === 'verify'}{@render list(verify, 'Nothing to verify.')}{:else}{@render list(blocked, 'Nothing is blocked.')}{/if}
  {:else}<div class="skeleton" style="height:120px;margin-bottom:12px"></div>{/if}
</SwciInbox>

{#if openId !== null}<WorkItemDialog id={openId} onclose={() => (openId = null)} onchanged={() => { load(); refreshInbox(); }} />{/if}

<style>
  .mr { display: flex; margin: 4px auto; }
  section { margin-bottom: 24px; } .pad { padding: 8px 0; } .tabs b { min-width: 20px; padding: 1px 6px; border-radius: 999px; background: var(--wash); font-size: 11px; text-align: center; } .none { display: flex; align-items: center; justify-content: center; gap: 12px; padding: 32px; color: var(--text-3); } .none span { display: grid; place-items: center; width: 40px; height: 40px; border-radius: 13px; background: var(--success-soft); color: var(--success); }
</style>

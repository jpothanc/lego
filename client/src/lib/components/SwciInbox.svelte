<script lang="ts">
  import { glide } from '$lib/glide';
  // Inbox for SWCI leads: what the risk team sent. Opening one goes to My work.
  import type { Snippet } from 'svelte';
  import { goto } from '$app/navigation';
  import { api } from '$lib/api';
  import Icon from './Icon.svelte';
  import { ago } from '$lib/format';
  import { inbox, refreshInbox } from '$lib/inbox.svelte';
  import { risksOn } from '$lib/session.svelte';
  import type { InboxItem } from '$lib/types';

  let { sub = 'New priorities, alerts and sign-offs from the risk team.', to = '/my', children }: { sub?: string; to?: string; children?: Snippet } = $props();
  let items = $state<InboxItem[] | null>(null);
  let error = $state('');
  async function load() {
    try { const r = await api.get<{ items: InboxItem[]; unread: number }>('/api/v1/inbox?limit=200'); items = r.items; inbox.unread = r.unread; error = ''; }
    catch (e) { error = (e as Error).message; }
  }
  $effect(() => { load(); });
  function open(i: InboxItem) {
    if (!i.read) api.post('/api/v1/inbox/read', { ids: [i.id] }).then(refreshInbox).catch(() => {});
    if (i.risk_id && risksOn()) goto('/risks/' + i.risk_id); else goto(to);
  }
  async function readAll() {
    try { await api.post('/api/v1/inbox/read', {}); await load(); } catch (e) { error = (e as Error).message; }
  }
  let unread = $state(false);
  // Today, this week, earlier: how people remember when something came in.
  const groups = $derived.by(() => {
    const t0 = new Date(); t0.setHours(0, 0, 0, 0);
    const bucket = (d: string) => { const n = (t0.getTime() - Date.parse(d)) / 864e5; return n < 0 ? 'Today' : n < 1 ? 'Yesterday' : n < 7 ? 'This week' : 'Earlier'; };
    const list = (items ?? []).filter((i) => !unread || !i.read);
    return ['Today', 'Yesterday', 'This week', 'Earlier'].map((label) => ({ label, items: list.filter((i) => bucket(i.created_at) === label) })).filter((g) => g.items.length);
  });
  const look = (t: string): [string, string] => /signed off|complete|accepted/i.test(t) ? ['check', '#1f8a5b'] : /sent .*back|taken back|given to|still open/i.test(t) ? ['arrowLeft', '#c4501c'] : /alert|reminder|overdue/i.test(t) ? ['bell', '#a86b00'] : /score/i.test(t) ? ['award', '#17739f'] : /for you|yours|assigned/i.test(t) ? ['flag', '#4f6bed'] : ['message', '#64748b'];
</script>

<div class="page">
  <div class="page-head"><div><h1>Inbox</h1><div class="sub">{sub}</div></div>
    {#if items?.some((i) => !i.read)}<button class="btn sm" onclick={readAll}><Icon name="check" size={13} />Mark all read</button>{/if}</div>
  {@render children?.()}
  {#if error}<div class="card empty"><strong>Couldn't load your inbox</strong>{error}<br /><br /><button class="btn sm" onclick={load}>Retry</button></div>
  {:else if !items}<div class="skeleton" style="height:240px"></div>
  {:else if !items.length}<div class="card empty"><strong>No messages</strong>You'll be told here when something changes.</div>
  {:else}
    <div class="mh">{#if children}<h3>Messages</h3>{/if}<div class="seg" use:glide role="group" aria-label="Show"><button class:on={!unread} onclick={() => (unread = false)}>All <b>{items.length}</b></button><button class:on={unread} onclick={() => (unread = true)}>Unread <b>{items.filter((i) => !i.read).length}</b></button></div></div>
    {#each groups as g (g.label)}
      <h4>{g.label}</h4>
      <div class="card">{#each g.items as i (i.id)}<button class="line" class:unread={!i.read} onclick={() => open(i)}><span class="ic" style="--c:{look(i.title)[1]}"><Icon name={look(i.title)[0]} size={15} /></span><span class="main"><span class="t">{i.title}</span>{#if i.body}<span class="b">{i.body}</span>{/if}</span><span class="when">{ago(i.created_at)}</span>{#if !i.read}<em></em>{/if}</button>{/each}</div>
    {:else}<div class="card empty"><strong>All read</strong>Nothing new since you last looked.</div>{/each}
  {/if}
</div>

<style>
  .mh { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 6px; } .mh h3 { margin: 0; font-size: 17px; } .seg b { font-variant-numeric: tabular-nums; opacity: .6; } h4 { margin: 16px 4px 8px; font-size: var(--text-md); font-weight: 600; color: var(--text-4); } .card { padding: 6px; }
  .line { display: flex; align-items: center; gap: 12px; width: 100%; padding: 8px 14px 8px 10px; border: 0; border-radius: 15px; background: none; font: inherit; color: var(--text-1); text-align: left; cursor: pointer; transition: background .12s; } .line:hover { background: var(--row-hover); } .ic { flex: none; display: grid; place-items: center; width: 30px; height: 30px; border-radius: 10px; color: color-mix(in srgb, var(--c) 80%, var(--text-1)); background: color-mix(in srgb, var(--c) 14%, transparent); } .line:not(.unread) .ic { background: var(--wash); color: var(--text-4); } .line:not(.unread) .t { color: var(--text-2); } .unread .t { font-weight: 640; } .main { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 1px; overflow-wrap: anywhere; } .b { color: var(--text-3); font-size: var(--text-md); } .when { flex: none; color: var(--text-4); font-size: var(--text-md); } em { flex: none; width: 9px; height: 9px; border-radius: 50%; background: var(--accent-strong); }
</style>

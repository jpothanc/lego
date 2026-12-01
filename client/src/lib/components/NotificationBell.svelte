<script lang="ts">
  // Header bell: unread count + a quick list; the full view is /inbox.
  import { goto } from '$app/navigation';
  import { api } from '$lib/api';
  import Icon from '$lib/components/Icon.svelte';
  import { pushEscape } from '$lib/escape';
  import { ago } from '$lib/format';
  import { inbox, refreshInbox } from '$lib/inbox.svelte';
  import { isSwciLead, risksOn } from '$lib/session.svelte';
  import type { InboxItem } from '$lib/types';

  let open = $state(false);
  let items = $state<InboxItem[] | null>(null);
  $effect(() => { if (open) return pushEscape(() => (open = false)); });

  async function toggle() {
    open = !open;
    if (open) {
      items = null;
      try {
        const r = await api.get<{ items: InboxItem[]; unread: number }>('/api/v1/inbox?limit=12');
        items = r.items; inbox.unread = r.unread;
      } catch { items = []; }
    }
  }
  async function openItem(i: InboxItem) {
    open = false;
    if (!i.read) api.post('/api/v1/inbox/read', { ids: [i.id] }).then(refreshInbox).catch(() => {});
    if (isSwciLead()) goto('/my', { invalidateAll: true });
    else if (i.risk_id && risksOn()) goto(`/risks/${i.risk_id}`);
    else goto('/inbox');
  }
  async function readAll() {
    await api.post('/api/v1/inbox/read', {});
    items = (items ?? []).map((i) => ({ ...i, read: true }));
    inbox.unread = 0;
  }
  function outside(e: MouseEvent) { if (open && !(e.target as HTMLElement).closest('.bell')) open = false; }
</script>

<svelte:window onmousedown={outside} />

<div class="bell">
  <button class="btn ghost sm" onclick={toggle} aria-haspopup="dialog" aria-expanded={open}
    title={inbox.unread ? `${inbox.unread} unread` : 'Notifications'} aria-label="Notifications">
    <Icon name="bell" />
    {#if inbox.unread}<span class="n">{inbox.unread > 99 ? '99+' : inbox.unread}</span>{/if}
  </button>
  {#if open}
    <div class="panel" role="dialog" aria-label="Notifications">
      <div class="ph">
        <b>Notifications</b>
        <span class="spacer"></span>
        {#if inbox.unread}<button class="btn ghost sm" onclick={readAll}>Mark all read</button>{/if}
      </div>
      <div class="list">
        {#if items === null}
          {#each [1, 2, 3] as _}<div class="skeleton" style="height:40px;margin:6px 10px"></div>{/each}
        {:else}
          {#each items as i (i.id)}
            <button class="it" class:unread={!i.read} onclick={() => openItem(i)}>
              <span class="kind k-{i.kind}"></span>
              <span class="tx"><span class="t">{i.title}</span>
                {#if i.body}<span class="b">{i.body}</span>{/if}
                <span class="when">{ago(i.created_at)}</span></span>
            </button>
          {:else}
            <div class="none">You're all caught up.<br /><span class="muted small">{isSwciLead() || !risksOn() ? 'New priorities and reminders appear here.' : 'Follow a risk to hear about its changes.'}</span></div>
          {/each}
        {/if}
      </div>
      {#if !isSwciLead()}<a class="all" href="/inbox" onclick={() => (open = false)}>Open inbox →</a>{/if}
    </div>
  {/if}
</div>

<style>
  .bell { position: relative; }
  .bell > .btn { position: relative; }
  .n { position: absolute; top: 1px; right: 0; min-width: 16px; height: 16px; padding: 0 4px; border-radius: 8px;
    background: var(--accent-strong, var(--accent)); color: #fff; font-size: 10px; font-weight: 700; line-height: 16px; text-align: center; }
  .panel { position: absolute; right: 0; top: calc(100% + 6px); z-index: 40; width: 380px; max-width: calc(100vw - 24px);
    background: var(--bg-elev); border: 1px solid var(--border-2); border-radius: var(--radius-md); box-shadow: var(--shadow-lg);
    display: flex; flex-direction: column; overflow: hidden; }
  .ph { display: flex; align-items: center; padding: 8px 10px 8px 14px; border-bottom: 1px solid var(--border-1); }
  .list { max-height: 420px; overflow: auto; }
  .it { display: flex; gap: 10px; width: 100%; padding: 9px 14px; border: 0; border-bottom: 1px solid var(--border-1); background: none;
    text-align: left; font: inherit; color: var(--text-2); cursor: pointer; }
  .it:hover { background: var(--row-selected); }
  .it.unread { color: var(--text-1); }
  .it.unread .t { font-weight: 600; }
  .kind { flex: none; width: 8px; height: 8px; border-radius: 50%; margin-top: 6px; background: var(--border-3); }
  .it.unread .kind { background: var(--accent); }
  .it.unread .k-approval_request { background: #d97706; }
  .it.unread .k-mention { background: #2563eb; }
  .tx { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
  .t { font-size: var(--text-md); overflow-wrap: anywhere; }
  .b { font-size: var(--text-sm); color: var(--text-3); overflow: hidden; display: -webkit-box; -webkit-line-clamp: 2; line-clamp: 2; -webkit-box-orient: vertical; }
  .when { font-size: var(--text-xs, 11px); color: var(--text-4); }
  .none { padding: 26px 14px; text-align: center; color: var(--text-2); font-size: var(--text-md); }
  .all { display: block; padding: 9px 14px; text-align: center; font-size: var(--text-md); }
</style>

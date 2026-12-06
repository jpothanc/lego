<script lang="ts">
  // Inbox — what needs me (approvals, my team's unassigned queue, acceptances
  // ending) next to the notification feed from risks I follow.
  import { goto } from '$app/navigation';
  import { api, ApiError } from '$lib/api';
  import Badge from '$lib/components/Badge.svelte';
  import Icon from '$lib/components/Icon.svelte';
  import { glide } from '$lib/glide';
  import ScoreChip from '$lib/components/ScoreChip.svelte';
  import { ago, fmtDate, relDays } from '$lib/format';
  import { inbox, refreshInbox } from '$lib/inbox.svelte';
  import { personName, session, stat } from '$lib/session.svelte';
  import { toast } from '$lib/toast.svelte';
  import type { Approval, InboxItem, Risk } from '$lib/types';

  type Section = { items: Risk[]; total: number };
  interface Work {
    team_queue: Section; expiring: Section;
    awaiting_my_approval: { items: Approval[]; total: number };
    my_requests: { items: Approval[]; total: number };
  }
  let work = $state<Work | null>(null);
  let feed = $state<InboxItem[] | null>(null);
  let error = $state<string | null>(null);
  let show = $state<'all' | 'unread' | 'mention' | 'approval' | 'assigned'>('unread');      // read ones leave the list; All shows them

  async function load() {
    error = null;
    try {
      const [w, f] = await Promise.all([
        api.get<Work>('/api/v1/me/work'),
        api.get<{ items: InboxItem[]; unread: number }>('/api/v1/inbox?limit=200'),
      ]);
      work = w; feed = f.items; inbox.unread = f.unread;
    } catch (e) { error = e instanceof ApiError ? e.message : String(e); }
  }
  $effect(() => { if (session.me) load(); });

  const shown = $derived((feed ?? []).filter((i) =>
    show === 'all' ? true : show === 'unread' ? !i.read : show === 'approval' ? i.kind.startsWith('approval') : i.kind === show));
  const KIND: Record<string, string> = { change: 'Update', assigned: 'Assigned', team: 'Team queue', mention: 'Mention',
    approval_request: 'Approval', approval_decision: 'Decision', expiry: 'Expiry', work: 'Priority' };

  async function openItem(i: InboxItem) {
    if (!i.read) { i.read = true; api.post('/api/v1/inbox/read', { ids: [i.id] }).then(refreshInbox).catch(() => {}); }
    if (i.risk_id) goto(`/risks/${i.risk_id}`);
    else if (i.kind === 'work') goto('/work');
  }
  async function readAll() {
    await api.post('/api/v1/inbox/read', {});
    feed = (feed ?? []).map((i) => ({ ...i, read: true }));
    inbox.unread = 0;
  }
  async function takeIt(r: Risk) {
    try {
      await api.patch(`/api/v1/risks/${r.id}`, { version: r.version, remediation_owner: session.me!.user_id });
      toast(`${r.risk_key} is yours`, 'ok', 2500);
      load();
    } catch (e) { toast((e as Error).message, 'error'); }
  }
</script>

<div class="page dense">
  <div class="page-head">
    <div><h1>Inbox</h1><div class="sub">What needs you, and what changed on risks you follow</div></div>
  </div>

  {#if error}
    <div class="card empty"><strong>Couldn't load your inbox</strong>{error}<br /><br /><button class="btn" onclick={load}><Icon name="refresh" size={14} />Retry</button></div>
  {:else if !work || !feed}
    <div class="cols"><div class="skeleton" style="height:320px"></div><div class="skeleton" style="height:320px"></div></div>
  {:else}
    <div class="cols">
      <div class="needs">
        <section class="card">
          <div class="card-head"><h3><Icon name="shield" size={15} />Awaiting your approval</h3><span class="count">{work.awaiting_my_approval.total}</span></div>
          {#each work.awaiting_my_approval.items as a (a.id)}
            <a class="row-item" href="/risks/{a.risk_id}">
              <span class="mono key">{a.risk_key}</span>
              <span class="main"><span class="t">{a.risk_title}</span>
                <span class="small muted">{personName(a.requested_by)} → <b>{stat(a.to_status)?.label}</b>{#if a.expires_on} until {fmtDate(a.expires_on)}{/if} · {ago(a.requested_at)}</span>
                {#if a.reason}<span class="small q">“{a.reason}”</span>{/if}</span>
              {#if a.severity_code}<Badge kind="severity" code={a.severity_code} />{/if}
            </a>
          {:else}<div class="none">Nothing waiting on you.</div>{/each}
        </section>

        <section class="card">
          <div class="card-head"><h3><Icon name="layers" size={15} />Your streams' unassigned queue</h3><span class="count">{work.team_queue.total}</span></div>
          {#each work.team_queue.items as r (r.id)}
            <div class="row-item">
              <a class="mono key" href="/risks/{r.id}">{r.risk_key}</a>
              <span class="main"><a class="t" href="/risks/{r.id}">{r.title}</a>
                <span class="small muted">{r.team?.name}{#if r.due_date} · due {fmtDate(r.due_date)} <span class:late={r.is_overdue}>({relDays(r.days_to_due)})</span>{/if}</span></span>
              <ScoreChip score={r.inherent_score} label={false} />
              <Badge kind="severity" code={r.severity_code} />
              <button class="btn sm" onclick={() => takeIt(r)} title="Make yourself the remediation owner">Take it</button>
            </div>
          {:else}<div class="none">No unassigned items in your streams.</div>{/each}
          {#if work.team_queue.total > work.team_queue.items.length}<a class="more" href="/risks?my_teams=true&unassigned=true&open=true">All {work.team_queue.total} →</a>{/if}
        </section>

        <section class="card">
          <div class="card-head"><h3><Icon name="clock" size={15} />Your acceptances & deferrals ending (30 days)</h3><span class="count">{work.expiring.total}</span></div>
          {#each work.expiring.items as r (r.id)}
            <a class="row-item" href="/risks/{r.id}">
              <span class="mono key">{r.risk_key}</span>
              <span class="main"><span class="t">{r.title}</span>
                <span class="small muted">{stat(r.status_code)?.label} until <b>{fmtDate(r.accepted_until)}</b> — renew or fix before then</span></span>
              <ScoreChip score={r.residual_score ?? r.inherent_score} label={false} />
            </a>
          {:else}<div class="none">Nothing ending soon.</div>{/each}
        </section>

        <section class="card">
          <div class="card-head"><h3><Icon name="history" size={15} />Your requests in flight</h3><span class="count">{work.my_requests.total}</span></div>
          {#each work.my_requests.items as a (a.id)}
            <a class="row-item" href="/risks/{a.risk_id}">
              <span class="mono key">{a.risk_key}</span>
              <span class="main"><span class="t">{a.risk_title}</span>
                <span class="small muted">→ {stat(a.to_status)?.label} · waiting on <b>{personName(a.approver)}</b> · {ago(a.requested_at)}</span></span>
            </a>
          {:else}<div class="none">No open requests.</div>{/each}
        </section>
      </div>

      <section class="card feed">
        <div class="card-head">
          <h3><Icon name="bell" size={15} />Notifications</h3>
          <div class="small" use:glide role="group" aria-label="Show">
            {#each [['unread', 'Unread', 'mail'], ['all', 'All', 'inbox'], ['mention', 'Mentions', 'message'], ['assigned', 'Assigned', 'user'], ['approval', 'Approvals', 'check']] as [k, l, icon]}
              <button class:on={show === k} aria-pressed={show === k} onclick={() => (show = k as typeof show)}><Icon name={icon} size={13} />{l}{#if k === 'unread' && inbox.unread}<em>{inbox.unread}</em>{/if}</button>
            {/each}
          </div>
          <span class="spacer"></span>
          {#if inbox.unread}<button class="btn ghost sm" onclick={readAll}><Icon name="check" size={13} />Mark all read</button>{/if}
        </div>
        {#each shown as i (i.id)}
          <button class="note" class:unread={!i.read} onclick={() => openItem(i)}>
            <span class="kind k-{i.kind}">{KIND[i.kind] ?? i.kind}</span>
            <span class="main"><span class="t">{i.title}</span>{#if i.body}<span class="b">{i.body}</span>{/if}</span>
            <span class="when">{ago(i.created_at)}</span>
          </button>
        {:else}
          <div class="none big">
            {show === 'all' ? 'No notifications yet.' : show === 'unread' ? 'All read: nothing new since you last looked.' : 'Nothing here.'}{#if show === 'unread' && feed.length}<button class="btn sm" onclick={() => (show = 'all')}>Show read notifications</button>{/if}
            <span class="muted small">You follow risks you raise, own or work on — or use Follow on any risk.</span>
          </div>
        {/each}
      </section>
    </div>
  {/if}
</div>

<style>
  .cols { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 12px; align-items: start; }
  .needs { display: flex; flex-direction: column; gap: 12px; min-width: 0; }
  .card-head h3 { display: flex; align-items: center; gap: 7px; }
  .card-head h3 :global(svg) { color: var(--text-3); }
  .count { margin-left: auto; font-variant-numeric: tabular-nums; color: var(--text-3); font-size: var(--text-md); }
  .row-item { display: flex; align-items: center; gap: 10px; padding: 9px 14px; border-top: 1px solid var(--border-1); color: var(--text-1); text-decoration: none; }
  a.row-item:hover, .note:hover { background: var(--row-selected); text-decoration: none; }
  .key { flex: none; width: 84px; font-size: var(--text-sm); color: var(--text-2); }
  .main { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
  .t { color: var(--text-1); font-size: var(--text-md); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .q { font-style: italic; color: var(--text-2); }
  .late { color: var(--error); }
  .none { padding: 14px; color: var(--text-3); font-size: var(--text-md); border-top: 1px solid var(--border-1); }
  .none.big { display: flex; flex-direction: column; gap: 4px; align-items: center; padding: 40px 14px; color: var(--text-2); }
  .more { display: block; padding: 8px 14px; border-top: 1px solid var(--border-1); font-size: var(--text-md); }
  .feed .card-head { flex-wrap: wrap; gap: 8px; }
  .note { display: flex; gap: 10px; align-items: flex-start; width: 100%; padding: 10px 14px; border: 0; border-top: 1px solid var(--border-1);
    background: none; font: inherit; text-align: left; color: var(--text-2); cursor: pointer; }
  .note.unread { color: var(--text-1); }
  .note.unread .t { font-weight: 600; }
  .note .t { white-space: normal; overflow-wrap: anywhere; }
  .note .b { font-size: var(--text-sm); color: var(--text-3); overflow-wrap: anywhere; }
  .kind { flex: none; width: 76px; font-size: 10px; text-transform: uppercase; letter-spacing: .04em; color: var(--text-4); padding-top: 3px; }
  .note.unread .kind { color: var(--accent); }
  .note.unread .k-approval_request { color: #b45309; }
  .note.unread .k-mention { color: #2563eb; }
  .when { flex: none; font-size: var(--text-sm); color: var(--text-4); white-space: nowrap; }
  @media (max-width: 1100px) { .cols { grid-template-columns: 1fr; } }
</style>

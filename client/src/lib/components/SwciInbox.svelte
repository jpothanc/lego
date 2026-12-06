<script lang="ts">
  import { onLive } from '$lib/live.svelte';
  // Inbox. Messages from Lego (new priorities, sign-offs, sent back, alerts, scores), compact and filterable,
  // in a pane that scrolls on its own. The risk team also gets a "Needs you" pane beside it (WorkInbox).
  // Opening a message goes to the work it is about.
  import type { Snippet } from 'svelte';
  import { goto } from '$app/navigation';
  import { api } from '$lib/api';
  import Fullscreen from './Fullscreen.svelte';
  import { glide } from '$lib/glide';
  import Icon from './Icon.svelte';
  import SearchBox from './SearchBox.svelte';
  import Select from './Select.svelte';
  import { ago } from '$lib/format';
  import ListTools from './ListTools.svelte';
  import { copyOut } from '$lib/copy';
  import { inbox, refreshInbox } from '$lib/inbox.svelte';
  import { toast } from '$lib/toast.svelte';
  import { desktopPossible, live, setDesktopAlerts, setPopups } from '$lib/live.svelte';
  import { personName, risksOn } from '$lib/session.svelte';
  import type { InboxItem } from '$lib/types';

  let { sub = 'New priorities, alerts and sign-offs from the risk team.', to = '/my', needs }:
    { sub?: string; to?: string; needs?: Snippet<[string]> } = $props();

  let items = $state<InboxItem[] | null>(null);
  let error = $state('');
  async function load() {
    try { const r = await api.get<{ items: InboxItem[]; unread: number }>('/api/v1/inbox?limit=200'); items = r.items; inbox.unread = r.unread; error = ''; }
    catch (e) { error = (e as Error).message; }
  }
  $effect(() => { load(); });
  // Something new arrived (live updates): reload at once.
  $effect(() => onLive(() => load()));

  // What kind of message it is, from its wording: drives the icon, the colour and the type filter.
  type Kind = 'new' | 'chase' | 'comment' | 'back' | 'done' | 'alert' | 'score' | 'other';
  const KINDS: { k: Kind; label: string; icon: string; color: string }[] = [
    { k: 'new', label: 'New for you', icon: 'flag', color: '#4f6bed' }, { k: 'chase', label: 'Chases', icon: 'alert', color: '#b4530a' },
    { k: 'comment', label: 'Comments', icon: 'message', color: '#7c3aed' },
    { k: 'back', label: 'Sent back', icon: 'arrowLeft', color: '#c4501c' },
    { k: 'done', label: 'Done', icon: 'check', color: '#1f8a5b' }, { k: 'alert', label: 'Alerts', icon: 'bell', color: '#a86b00' },
    { k: 'score', label: 'Scores', icon: 'award', color: '#17739f' }, { k: 'other', label: 'Other', icon: 'message', color: '#64748b' }];
  const KIND = Object.fromEntries(KINDS.map((x) => [x.k, x])) as Record<Kind, (typeof KINDS)[number]>;
  const kindOf = (i: InboxItem): Kind => {
    const t = i.title;
    return /^[^·]* (mentioned you|commented) ·/i.test(t) ? 'comment' : /chasing|chased|^escalated/i.test(t) ? 'chase' : /recap/i.test(t) ? 'score' : /signed off|complete|accepted|closed externally|done/i.test(t) ? 'done' : /sent .*back|taken back|given to|still open/i.test(t) ? 'back'
      : /alert|reminder|overdue/i.test(t) ? 'alert' : /score/i.test(t) ? 'score' : /for you|yours|assigned|new /i.test(t) ? 'new' : 'other';
  };

  // ── filters ──────────────────────────────────────────────────────────
  let q = $state('');
  // Unread by default: once read (or Mark all read) a message leaves the list; All shows them again.
  let unread = $state(true);
  let kinds = $state<Kind[]>([]);
  let period = $state<'all' | '1' | '7' | '30'>('all');
  const PERIODS = [['1', 'Today'], ['7', '7 days'], ['30', '30 days'], ['all', 'All']] as const;
  const t0 = $derived.by(() => { const d = new Date(); d.setHours(0, 0, 0, 0); return d.getTime(); });
  const inPeriod = (i: InboxItem) => period === 'all' || Date.parse(i.created_at) >= t0 - (Number(period) - 1) * 864e5;
  const words = $derived(q.trim().toLowerCase().split(/\s+/).filter(Boolean));
  const hit = (i: InboxItem) => !words.length || words.every((w) => `${i.title} ${i.body ?? ''} ${personName(i.actor)}`.toLowerCase().includes(w));
  const base = $derived((items ?? []).filter((i) => inPeriod(i) && hit(i) && (!unread || !i.read)));
  const shown = $derived(base.filter((i) => !kinds.length || kinds.includes(kindOf(i))));
  const counts = $derived(Object.fromEntries(KINDS.map((x) => [x.k, base.filter((i) => kindOf(i) === x.k).length])) as Record<Kind, number>);
  const unreadN = $derived((items ?? []).filter((i) => !i.read).length);
  const filtered = $derived(!!(q.trim() || kinds.length || period !== 'all'));
  function clear() { q = ''; kinds = []; period = 'all'; }
  const toggleKind = (k: Kind) => (kinds = kinds.includes(k) ? kinds.filter((x) => x !== k) : [...kinds, k]);

  // Today, yesterday, this week, earlier: how people remember when something came in.
  const groups = $derived.by(() => {
    const bucket = (d: string) => { const n = (t0 - Date.parse(d)) / 864e5; return n < 0 ? 'Today' : n < 1 ? 'Yesterday' : n < 7 ? 'This week' : 'Earlier'; };
    return ['Today', 'Yesterday', 'This week', 'Earlier'].map((label) => ({ label, items: shown.filter((i) => bucket(i.created_at) === label) })).filter((g) => g.items.length);
  });

  // ── actions ──────────────────────────────────────────────────────────
  async function markRead(ids: number[]) {
    if (!ids.length) return;
    const was = items;
    items = (items ?? []).map((i) => (ids.includes(i.id) ? { ...i, read: true } : i));
    try { await api.post('/api/v1/inbox/read', { ids }); refreshInbox(); } catch (e) { items = was; error = (e as Error).message; }
  }
  function open(i: InboxItem) {
    if (!i.read) markRead([i.id]);
    if (i.risk_id && risksOn()) goto('/risks/' + i.risk_id); else goto(to);
  }
  const stamp = (i: InboxItem) => new Date(i.created_at).toLocaleString('en-GB');
  const copy = (i: InboxItem) => copyOut([i.title, i.body, [i.actor ? personName(i.actor) : '', stamp(i)].filter(Boolean).join(' · ')].filter(Boolean).join('\n'));
  const table = () => [['When', 'Type', 'Message', 'Details', 'From', 'Read'],
    ...shown.map((i) => [stamp(i), KIND[kindOf(i)].label, i.title, i.body ?? '', i.actor ? personName(i.actor) : '', i.read ? 'Yes' : 'No'])];
  const shownUnread = $derived(shown.filter((i) => !i.read).map((i) => i.id));
</script>

<Fullscreen title="Inbox">
  {#snippet children(full, toggle)}
    {@const h = full ? 'calc(100vh - 150px)' : 'calc(100vh - 220px)'}
    <div class="page dense" class:inner={full}>
      <div class="page-head">
        <div><h1>Inbox</h1><div class="sub">{sub}</div></div>
        <div class="row">
          <span class="lv" class:on={live.status === 'live'} title={live.status === 'live' ? 'New items appear here the moment they arrive' : live.status === 'off' ? 'Live updates are off: checked every few minutes' : 'Reconnecting: checked every few minutes meanwhile'}><i></i>{live.status === 'live' ? 'Live' : live.status === 'off' ? 'Not live' : 'Reconnecting…'}</span>
          <label class="da" title="Small cards for new items while Lego is open. The bell and this list update either way."><span>Pop-ups</span><span class="tg"><input type="checkbox" role="switch" checked={live.popups} onchange={(e) => setPopups(e.currentTarget.checked)} /><i></i></span></label>
          {#if desktopPossible()}<label class="da" title="Pop up new items on your desktop while Lego is in the background"><span>Desktop alerts</span><span class="tg"><input type="checkbox" role="switch" checked={live.desktop} onchange={async (e) => { const want = e.currentTarget.checked; const ok = await setDesktopAlerts(want); e.currentTarget.checked = ok; if (want && !ok) toast('Your browser blocked notifications for Lego', 'error', 5000); }} /><i></i></span></label>{/if}
          {#if !full}<button class="btn ghost sm" onclick={toggle} title="Full screen (Esc to leave)"><Icon name="maximize" size={14} />Full screen</button>{/if}
          <button class="btn ghost sm" onclick={load} title="Check for new messages" aria-label="Refresh"><Icon name="refresh" size={14} /></button>
        </div>
      </div>

      <div class="panes" class:two={!!needs}>
        {#if needs}<section class="card pane" style="--h:{h}">{@render needs(h)}</section>{/if}

        <section class="card pane msgs" style="--h:{h}">
          <div class="ph">
            <h3><Icon name="inbox" size={15} />Messages{#if unreadN}<b class="nb">{unreadN} new</b>{/if}</h3>
            <span class="spacer"></span>
            {#if shown.length}<ListTools rows={table} name="lego-inbox" />{/if}
            {#if shownUnread.length}<button class="btn ghost sm" onclick={() => markRead(shownUnread)} title={filtered ? 'The messages these filters show' : 'Everything'}><Icon name="check" size={13} />{filtered ? `Mark ${shownUnread.length} read` : 'Mark all read'}</button>{/if}
          </div>
          <div class="bar">
            <div class="q"><SearchBox bind:value={q} size="sm" placeholder="Search messages, SWCIs, people…" ariaLabel="Search messages" /></div>
            <span class="glide" use:glide role="group" aria-label="Read or unread">
              <button class:on={unread} aria-pressed={unread} onclick={() => (unread = true)}><Icon name="mail" size={15} />Unread<em>{unreadN}</em></button>
              <button class:on={!unread} aria-pressed={!unread} onclick={() => (unread = false)}><Icon name="inbox" size={15} />All<em>{items?.length ?? 0}</em></button>
            </span>
            <div class="per"><Select size="sm" value={period} options={PERIODS.map(([value, label]) => ({ value, label: value === 'all' ? 'Any time' : label }))} onchange={(v) => (period = (v ?? 'all') as typeof period)} label="When" /></div>
          </div>
          <div class="chips">
            <div class="fchips" role="group" aria-label="Type">
              {#each KINDS.filter((x) => counts[x.k] || kinds.includes(x.k)) as x (x.k)}
                <button class:on={kinds.includes(x.k)} aria-pressed={kinds.includes(x.k)} style="--c:{x.color}" onclick={() => toggleKind(x.k)}>{x.label}<b>{counts[x.k]}</b></button>
              {/each}
            </div>
            {#if filtered}<button class="btn ghost sm" onclick={clear}><Icon name="x" size={13} />Clear</button>{/if}
            <span class="spacer"></span><span class="cnt">{shown.length} of {items?.length ?? 0}</span>
          </div>

          <div class="pb">
            {#if error}<div class="empty"><strong>Couldn't load your inbox</strong>{error}<br /><br /><button class="btn sm" onclick={load}>Retry</button></div>
            {:else if !items}{#each Array(6) as _}<div class="skeleton" style="height:30px;margin:6px 10px"></div>{/each}
            {:else if !items.length}<div class="empty"><strong>No messages</strong>You'll be told here when something changes.</div>
            {:else if !shown.length}<div class="empty"><strong>{unread && !filtered ? 'All read' : 'Nothing matches'}</strong>{unread && !filtered ? 'Nothing new since you last looked.' : 'Try fewer filters.'}{#if unread && !filtered}<br /><br /><button class="btn sm" onclick={() => (unread = false)}>Show read messages</button>{/if}{#if filtered}<br /><br /><button class="btn sm" onclick={clear}>Clear filters</button>{/if}</div>
            {:else}
              {#each groups as g (g.label)}
                <h4>{g.label}<span>{g.items.length}</span></h4>
                {#each g.items as i (i.id)}
                  {@const k = KIND[kindOf(i)]}
                  <div class="line" class:unread={!i.read}>
                    <button class="hit" onclick={() => open(i)} title={i.body ? `${i.title}\n${i.body}` : i.title}>
                      <span class="ic" style="--c:{k.color}"><Icon name={k.icon} size={13} /></span>
                      <span class="t">{i.title}</span>{#if i.body}<span class="b">{i.body}</span>{/if}
                      {#if i.actor}<span class="who">{personName(i.actor)}</span>{/if}
                      <span class="when">{ago(i.created_at)}</span>
                    </button>
                    <button class="cp" onclick={() => copy(i)} title="Copy to clipboard" aria-label="Copy to clipboard"><Icon name="copy" size={13} /></button>
                    {#if !i.read}<button class="rd" onclick={() => markRead([i.id])} title="Mark read" aria-label="Mark read"><em></em></button>{:else}<span class="rd"></span>{/if}
                  </div>
                {/each}
              {/each}
              {#if (items?.length ?? 0) >= 200}<p class="muted small more">Showing your latest 200 messages.</p>{/if}
            {/if}
          </div>
        </section>
      </div>
    </div>
  {/snippet}
</Fullscreen>

<style>
  .inner { padding-top: 6px; }
  .panes { display: grid; grid-template-columns: minmax(0, 1fr); gap: 12px; align-items: start; }
  .panes.two { grid-template-columns: minmax(0, 1fr) minmax(0, 1.15fr); }
  .pane { display: flex; flex-direction: column; min-width: 0; height: max(320px, var(--h)); overflow: hidden; }
  .ph { display: flex; align-items: center; gap: 8px; padding: 12px 14px 8px; }
  .ph h3 { display: flex; align-items: center; gap: 8px; margin: 0; font-size: 14.5px; font-weight: 700; letter-spacing: -.01em; }
  .ph h3 :global(svg) { color: var(--text-3); }
  .nb { padding: 1px 8px; border-radius: 999px; background: var(--mark); color: var(--mark-fg); font-size: var(--text-xs); font-weight: 650; }
  .spacer { flex: 1; }
  .bar { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; padding: 4px 14px 8px; }
  .q { flex: 1 1 200px; min-width: 160px; display: flex; } .q > :global(.sb.sm) { flex: 1 1 auto; }
  .per { flex: none; width: 128px; }
  .chips { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; padding: 0 14px 10px; border-bottom: 1px solid var(--border-1); }
  .chips .fchips { gap: 6px; } .chips .fchips > button { height: 26px; padding: 0 10px; font-size: 12px; }
  .cnt { color: var(--text-4); font-size: var(--text-sm); font-variant-numeric: tabular-nums; }
  .pb { flex: 1; min-height: 0; overflow: auto; padding: 0 8px 8px; }
  h4 { position: sticky; top: 0; z-index: 1; display: flex; align-items: center; gap: 6px; margin: 0; padding: 12px 8px 5px; background: var(--bg-1); font-size: var(--text-sm); font-weight: 650; color: var(--text-3); }
  h4 span { padding: 0 6px; border-radius: 999px; background: var(--wash); color: var(--text-4); font-size: var(--text-xs); font-weight: 650; line-height: 16px; }
  .line { position: relative; display: flex; align-items: center; margin-bottom: 1px; border-radius: 10px; transition: background .12s; }
  .line:hover { background: var(--row-hover); }
  .hit { flex: 1; min-width: 0; display: flex; align-items: center; gap: 9px; height: 30px; padding: 0 4px 0 8px; border: 0; background: none; font: inherit; font-size: var(--text-md); color: var(--text-2); text-align: left; cursor: pointer; }
  .ic { flex: none; display: grid; place-items: center; width: 20px; height: 20px; border-radius: 6px; color: color-mix(in srgb, var(--c) 70%, var(--text-3)); background: color-mix(in srgb, var(--c) 10%, transparent); } .ic :global(svg) { width: 12px; height: 12px; }
  .unread .ic { color: color-mix(in srgb, var(--c) 80%, var(--text-1)); background: color-mix(in srgb, var(--c) 14%, transparent); }
  .t { flex: 0 1 auto; min-width: 0; max-width: 60%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .unread .t { color: var(--text-1); font-weight: 640; }
  .b { flex: 1 1 0; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--text-4); font-size: var(--text-sm); }
  .b::before { content: '· '; }
  .who { flex: none; max-width: 120px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--text-3); font-size: var(--text-sm); }
  .when { flex: none; width: 64px; text-align: right; color: var(--text-4); font-size: var(--text-sm); }
  .rd { flex: none; display: grid; place-items: center; width: 26px; height: 26px; border: 0; border-radius: 7px; background: none; cursor: pointer; }
  button.rd:hover { background: var(--wash); }
  .cp { flex: none; display: grid; place-items: center; width: 26px; height: 26px; border: 0; border-radius: 7px; background: none; color: var(--text-3); cursor: pointer; opacity: 0; transition: opacity .1s; }
  .line:hover .cp, .cp:focus-visible { opacity: 1; } .cp:hover { background: var(--wash); color: var(--text-1); }
  @media (hover: none) { .cp { opacity: 1; } }
  .rd em { width: 7px; height: 7px; border-radius: 50%; background: var(--mark); }
  .empty { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 2px; padding: 48px 16px; color: var(--text-3); text-align: center; }
  .empty strong { color: var(--text-1); }
  .more { text-align: center; margin: 10px 0 0; }
  @media (max-width: 1100px) { .panes.two { grid-template-columns: minmax(0, 1fr); } .pane { height: auto; } .pb { max-height: 70vh; } }
  @media (max-width: 640px) { .who { display: none; } .t { max-width: none; flex: 1 1 auto; } .b { display: none; } }
  .lv { display: inline-flex; align-items: center; gap: 6px; padding: 0 10px; height: 26px; border-radius: 999px; background: var(--wash-2); color: var(--text-3); font-size: var(--text-sm); font-weight: 600; }
  .lv i { width: 7px; height: 7px; border-radius: 50%; background: var(--text-4); } .lv.on { color: #1f7a55; } .lv.on i { background: #1f9d6b; box-shadow: 0 0 0 3px color-mix(in srgb, #1f9d6b 22%, transparent); }
  .da { display: inline-flex; align-items: center; gap: 8px; color: var(--text-2); font-size: var(--text-sm); font-weight: 600; cursor: pointer; }
  .da .tg { position: relative; flex: none; width: 32px; height: 18px; } .da .tg input { position: absolute; inset: 0; width: 100% !important; height: 100% !important; margin: 0; opacity: 0; cursor: pointer; }
  .da .tg i { position: absolute; inset: 0; border-radius: 999px; background: var(--border-3); pointer-events: none; transition: background .2s; }
  .da .tg i::after { content: ''; position: absolute; top: 2px; left: 2px; width: 14px; height: 14px; border-radius: 50%; background: #fff; transition: transform .2s; }
  .da .tg input:checked + i { background: #1f9d6b; } .da .tg input:checked + i::after { transform: translateX(14px); } .da .tg input:focus-visible + i { outline: 2px solid var(--focus); outline-offset: 2px; }
</style>

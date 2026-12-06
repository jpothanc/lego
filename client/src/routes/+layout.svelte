<script lang="ts">
  import '../app.css';
  import '../ui.css';
  import { onMount, type Snippet } from 'svelte';
  import { goto } from '$app/navigation';
  import { page } from '$app/state';
  import Icon from '$lib/components/Icon.svelte';
  import TowerHome from '$lib/components/TowerHome.svelte';
  import WorkInbox from '$lib/components/WorkInbox.svelte';
  import { explorerLink } from '$lib/explorer';
  import { can, initTheme, isCrew, isCrewOnly, isRestricted, isSwciLead, loadSession, risksOn, session, setTheme, signedIn, signOut, supportLink, theme } from '$lib/session.svelte';
  import SignIn from '$lib/components/SignIn.svelte';
  import ChangePassword from '$lib/components/ChangePassword.svelte';
  import { toast, toasts } from '$lib/toast.svelte';
  import QuickAdd from '$lib/components/QuickAdd.svelte';
  import GiveAccess from '$lib/components/GiveAccess.svelte';
  import ConfirmDialog from '$lib/components/ConfirmDialog.svelte';
  import ContextMenu from '$lib/components/ContextMenu.svelte';
  import { askConfirm } from '$lib/confirm.svelte';
  import Tip from '$lib/components/Tip.svelte';
  import WorldClock from '$lib/components/WorldClock.svelte';
  import SearchBox from '$lib/components/SearchBox.svelte';
  import { openQuickAdd, quick } from '$lib/quickadd.svelte';
  import SwciInbox from '$lib/components/SwciInbox.svelte';
  import RoleSwitch from '$lib/components/RoleSwitch.svelte';
  import StreamSwitch from '$lib/components/StreamSwitch.svelte';
  import ViewAs from '$lib/components/ViewAs.svelte';
  import { actAs, setActAs, setViewActing, setViewAs, viewActing, viewAs } from '$lib/viewas';
  import SwciHome from '$lib/components/SwciHome.svelte';
  import AboutDialog from '$lib/components/AboutDialog.svelte';
  import NotificationBell from '$lib/components/NotificationBell.svelte';
  import { inbox, startInboxPolling } from '$lib/inbox.svelte';
  import { live, setPopups, startLive, stopLive } from '$lib/live.svelte';
  import { startUsage, stopUsage, usageView } from '$lib/usage.svelte';

  let { children }: { children: Snippet } = $props();
  // View as: read-only until the Admin chooses to make changes as that person (to test a workflow end to end).
  let acting = $state(viewActing());
  async function actFor(on: boolean) {
    const name = session.me?.display_name ?? 'them', first = name.split(' ')[0];
    if (on && !(await askConfirm({ title: `Make changes as ${name}?`, confirmLabel: `Make changes as ${first}`,
      message: `What you do now is done as ${first}, with ${first}'s rights: items move, and the people involved are notified and emailed as if ${first} did it. The audit log records that you made each change. It stops when you switch it off or leave this view.` }))) return;
    setViewActing(on); acting = on;
    toast(on ? `Making changes as ${first}` : 'Read-only again', 'info', 3500);
  }
  $effect(() => { if (session.me) startInboxPolling(); });
  // Live updates for whoever is here, as they are viewing (View as, acting level); none when signed out.
  // Administration > Usage: screens and active minutes (lib/usage.svelte.ts).
  $effect(() => { if (session.me && !session.signin) startUsage(); else stopUsage(); });
  $effect(() => { if (session.me) usageView(page.route.id, page.url.searchParams.get('tab')); });
  $effect(() => { const m = session.me; if (m && !session.signin) startLive(`${m.user_id}|${m.viewed_by ?? ''}|${actAs() ?? ''}`); else stopLive(); });
  // Someone else (or nobody) was here before: start on their own home page. The same person again: stay put.
  async function afterSignIn() {
    const before = session.me?.user_id;
    await signedIn();
    if (before !== session.me?.user_id) { homed = false; goto('/', { replaceState: true }); }
  }
  let meMenu = $state(false);
  const LEVELS: Record<string, string> = { admin: 'Admin', user: 'User', swci_lead: 'SWCI lead', risk_member: 'Risk team', crew: 'Crew' };
  const levelLabel = (r: string) => LEVELS[r] ?? '';
  // Admin and Risk team, say: the levels this person can switch to (the server says which they hold).
  const otherLevels = $derived((session.me?.can_act_as ?? []).filter((r) => r !== session.me?.role));
  // Always: your notification settings live here too.
  const hasMeMenu = $derived(!!session.me);
  let changingPw = $state(false);
  let aboutOpen = $state(false);
  let myLogin = $state('');
  $effect(() => { if (changingPw) try { myLogin = localStorage.getItem('lego.login') ?? ''; } catch { /* storage blocked */ } });
  let search = $state('');
  let navOpen = $state(false);
  let sidebarCollapsed = $state(false);

  onMount(() => {
    initTheme();
    loadSession();
    try { sidebarCollapsed = localStorage.getItem('lego.sidebar') === 'collapsed'; } catch { /* storage blocked */ }
  });

  function toggleSidebar() {
    sidebarCollapsed = !sidebarCollapsed;
    try { localStorage.setItem('lego.sidebar', sidebarCollapsed ? 'collapsed' : 'expanded'); } catch { /* storage blocked */ }
  }

  // Risk team shares the risk-lead nav; only SWCI lead gets a restricted shell.
  const crewNav = $derived(session.me?.sees_crews ? [{ href: '/crews', label: 'Crews', icon: 'layers', match: (p: string) => p.startsWith('/crews') }] : []);
  // The Crew access level: risk team in their crews' streams, with the Crew view first (their home).
  const crewFirst = $derived(isCrew() ? [{ href: '/crews', label: 'Crew view', icon: 'target', match: (p: string) => p.startsWith('/crews') }] : []);
  const reportNav = $derived(isCrew() ? [] : [{ href: '/reports', label: 'Reports', icon: 'layers', match: (p: string) => p.startsWith('/reports') }]);
  const nav = $derived(isSwciLead() ? [{ href: '/my', label: 'My work', icon: 'check', match: (p: string) => !p.startsWith('/inbox') && !p.startsWith('/crews') },
    ...crewNav, { href: '/inbox', label: 'Inbox', icon: 'inbox', match: (p: string) => p.startsWith('/inbox'), badge: true }] : isCrewOnly() ? [
    ...crewNav, ...(session.me?.leads_swci ? [{ href: '/my', label: 'My work', icon: 'check', match: (p: string) => p.startsWith('/my') }] : []),
    { href: '/inbox', label: 'Inbox', icon: 'inbox', match: (p: string) => p.startsWith('/inbox'), badge: true }] : !risksOn() ? [
    ...crewFirst,
    { href: '/', label: 'Control Tower', icon: 'dashboard', match: (p: string) => p === '/' },
    { href: '/explorer', label: 'Explorer', icon: 'list', match: (p: string) => p.startsWith('/explorer') },
    ...(isCrew() ? [] : [{ href: '/work', label: 'Priorities', icon: 'check', match: (p: string) => p.startsWith('/work') }, ...crewNav]),
    { href: '/initiatives', label: 'Initiatives', icon: 'flag', match: (p: string) => p.startsWith('/initiatives') },
    ...(session.me?.leads_stream || can('admin.meta') ? [{ href: '/team', label: 'Team', icon: 'team', match: (p: string) => p === '/team' }] : []),
    ...(session.me?.can_rank ? [{ href: '/scorecard', label: 'Scorecard', icon: 'award', match: (p: string) => p.startsWith('/scorecard') }] : []),
    ...(session.me?.leads_swci ? [{ href: '/my', label: 'My work', icon: 'check', match: (p: string) => p.startsWith('/my') }] : []),
    { href: '/inbox', label: 'Inbox', icon: 'inbox', match: (p: string) => p.startsWith('/inbox'), badge: true },
    ...reportNav,
    ...(can('admin.meta') || can('admin.users') || can('admin.audit') || session.me?.leads_stream || session.me?.admin_of?.length ? [{ href: '/admin', label: 'Administration', icon: 'settings', match: (p: string) => p.startsWith('/admin') || p.startsWith('/streams') }] : [])
  ] : [
    ...crewFirst,
    { href: '/', label: 'Control Tower', icon: 'dashboard', match: (p: string) => p === '/' },
    { href: '/risks', label: 'Risk Explorer', icon: 'list', match: (p: string) => p.startsWith('/risks') && !page.url.searchParams.get('mine') },
    { href: '/explorer', label: 'Explorer', icon: 'grid', match: (p: string) => p.startsWith('/explorer') },
    { href: '/my', label: 'My work', icon: 'user', match: (p: string) => p === '/my' || p.startsWith('/my') },
    { href: '/inbox', label: 'Inbox', icon: 'inbox', match: (p: string) => p.startsWith('/inbox'), badge: true },
    ...(isCrew() ? [] : [{ href: '/work', label: 'Priorities', icon: 'check', match: (p: string) => p.startsWith('/work') }, ...crewNav]),
    { href: '/streams', label: 'Streams', icon: 'team', match: (p: string) => p.startsWith('/streams') },
    { href: '/applications', label: 'Applications', icon: 'apps', match: (p: string) => p.startsWith('/applications') },
    { href: '/initiatives', label: 'Initiatives', icon: 'flag', match: (p: string) => p.startsWith('/initiatives') },
    ...(session.me?.leads_stream || can('admin.meta') ? [{ href: '/team', label: 'Team', icon: 'team', match: (p: string) => p === '/team' }] : []),
    ...(session.me?.can_rank ? [{ href: '/scorecard', label: 'Scorecard', icon: 'award', match: (p: string) => p.startsWith('/scorecard') }] : []),
    ...reportNav,
    ...(can('admin.meta') || can('admin.users') || can('admin.audit') || can('admin.archive') ? [{ href: '/admin', label: 'Administration', icon: 'settings', match: (p: string) => p.startsWith('/admin') }] : [])
  ]);

  function submitSearch(e: Event) {
    e.preventDefault();
    const q = search.trim();
    if (!risksOn()) { goto(explorerLink({ q })); return; }
    goto(q ? `/risks?q=${encodeURIComponent(q)}` : '/risks');
  }
  function cycleTheme() {
    setTheme(theme.effective === 'dark' ? 'light' : 'dark');
  }
  $effect(() => { void page.url.pathname; navOpen = false; });

  // Risk pages keep their addresses; while they are hidden, old links land on what replaced them.
  // Priorities (/work) stays — risk leads still prioritise SWCI work there.
  let homed = false;      // the Crew view is a crew person's landing page, once per visit
  const moved = $derived.by(() => {
    if (!session.me || isSwciLead()) return null;
    const p = page.url.pathname;
    // Crew access opens on their Crew view; from there the whole risk-team app is theirs.
    if (isCrew() && p === '/' && !homed) { homed = true; return '/crews'; }
    if (isCrew() && p === '/work') return '/crews';
    if (isCrewOnly()) return p.startsWith('/crews') || p.startsWith('/help') || p.startsWith('/inbox') || (p.startsWith('/my') && session.me.leads_swci) ? null : '/crews';
    if (risksOn()) return null;
    if (p === '/work' && page.url.searchParams.get('tab') === 'contacts') return '/admin?tab=swcis';
    if (p.startsWith('/risks') || p.startsWith('/r/') || (p.startsWith('/my') && !session.me.leads_swci)) return '/explorer';
    const app = p.match(/^\/applications\/(\d+)/);
    return app ? '/work/' + app[1] : p.startsWith('/applications') ? '/admin?tab=swcis' : null;
  });
  $effect(() => { if (moved) goto(moved, { replaceState: true }); });

  // Keyboard: N = quick add, / = focus search, [ = collapse/expand sidebar (ignored while typing).
  function globalKeys(e: KeyboardEvent) {
    const t = e.target as HTMLElement;
    if (e.ctrlKey || e.metaKey || e.altKey || quick.open || (isRestricted() && e.key !== '[')) return;
    if (t && (t.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(t.tagName))) return;
    if ((e.key === 'n' || e.key === 'N') && can('risk.create') && risksOn()) { e.preventDefault(); openQuickAdd(); }
    else if (e.key === '/') { e.preventDefault(); (document.querySelector('.search .sb input') as HTMLInputElement | null)?.focus(); }
    else if (e.key === '[') { e.preventDefault(); toggleSidebar(); }
  }
</script>

<svelte:window onkeydown={globalKeys} />

<div class="shell">
  <aside class:open={navOpen} class:collapsed={sidebarCollapsed}>
    <div class="brand-row">
      {#if sidebarCollapsed}
        <button
          class="btn ghost sm collapse-btn expand-only"
          onclick={toggleSidebar}
          aria-label="Expand sidebar"
          title="Expand sidebar  ["
        >
          <Icon name="chevronRight" size={16} />
        </button>
      {:else}
        <a class="brand" href="/" title="Lego">
          <svg width="34" height="34" viewBox="0 0 32 32" aria-hidden="true"><rect width="32" height="32" rx="10" fill="#e60000"/><rect x="7" y="13" width="18" height="11" rx="2" fill="#fff"/><circle cx="12" cy="11" r="2.6" fill="#fff"/><circle cx="20" cy="11" r="2.6" fill="#fff"/></svg>
          <span><b>Lego</b><small>{risksOn() ? 'Risk Control Tower' : 'Initiatives and SWCIs'}</small></span>
        </a>
        <button
          class="btn ghost sm collapse-btn"
          onclick={toggleSidebar}
          aria-label="Collapse sidebar"
          title="Collapse sidebar  ["
        >
          <Icon name="arrowLeft" size={15} />
        </button>
      {/if}
    </div>
    <nav>
      {#each nav as n}
        <a href={n.href} class:active={n.match(page.url.pathname)} title={n.label}>
          <Icon name={n.icon} /><span>{n.label}</span>
          {#if 'badge' in n && inbox.unread}<em class="nb">{inbox.unread > 99 ? '99+' : inbox.unread}</em>{/if}
        </a>
      {/each}
    </nav>
    <div class="side-foot">
      {#if session.me}
        <div class="me-wrap">
          <button class="me" class:menu={hasMeMenu} title={session.me.display_name} aria-haspopup={hasMeMenu ? 'menu' : undefined}
            aria-expanded={meMenu} onclick={() => { if (hasMeMenu) meMenu = !meMenu; }}>
            <span class="avatar">{session.me.display_name.slice(0, 1).toUpperCase()}</span>
            <span class="who"><b>{session.me.display_name}</b><small>{levelLabel(session.me.role ?? '') || session.me.roles.join(', ')}{#if otherLevels.length}<i class="lvl-more">&nbsp;· {otherLevels.length + 1} roles</i>{/if}</small></span>
            {#if hasMeMenu}<Icon name="more" size={15} />{/if}
          </button>
          {#if meMenu}
            <!-- svelte-ignore a11y_no_static_element_interactions, a11y_click_events_have_key_events -->
            <div class="me-shade" onclick={() => (meMenu = false)}></div>
            <div class="me-menu" role="menu">
              <span class="me-menu-h">Notifications</span>
              <label class="me-sw" title="Small cards for new items while Lego is open. The bell and your lists update either way.">
                <Icon name="bell" size={14} /><span><b>Pop-up notifications</b><small>{live.popups ? 'On: new items pop up briefly' : 'Off: the bell still counts them'}</small></span>
                <span class="tg"><input type="checkbox" role="switch" checked={live.popups} onchange={(e) => setPopups(e.currentTarget.checked)} /><i></i></span>
              </label>
              {#if otherLevels.length || session.me.signed_in_with_password}<hr />{/if}
              {#if otherLevels.length}
                <span class="me-menu-h">Acting as {levelLabel(session.me.role ?? '')}</span>
                {#each otherLevels as lvl}
                  <button role="menuitem" onclick={() => { meMenu = false; setActAs(lvl === session.me?.can_act_as?.[0] ? null : lvl); }}><Icon name="refresh" size={14} />Switch to {levelLabel(lvl)}</button>
                {/each}
              {/if}
              {#if session.me.signed_in_with_password}
                {#if otherLevels.length}<hr />{/if}
                <button role="menuitem" onclick={() => { meMenu = false; changingPw = true; }}><Icon name="shield" size={14} />Change password</button>
                <button role="menuitem" onclick={() => { meMenu = false; signOut(); }}><Icon name="arrowLeft" size={14} />Sign out</button>
              {/if}
              <hr />
              <a role="menuitem" href="/help" onclick={() => (meMenu = false)}><Icon name="help" size={14} />Help and user guide</a>
              <button role="menuitem" onclick={() => { meMenu = false; aboutOpen = true; }}><Icon name="info" size={14} />About Lego</button>
              {#if supportLink()}<a role="menuitem" href={supportLink()} target="_blank" rel="noreferrer" onclick={() => (meMenu = false)}><Icon name="message" size={14} />Get support</a>{/if}
            </div>
          {/if}
        </div>
      {/if}
      <div class="foot-links">
        <a class="api-link" href="/help">Help</a>
        <button class="api-link" onclick={() => (aboutOpen = true)}>About</button>
        {#if !isRestricted()}<a class="api-link" href="/docs" target="_blank" rel="noreferrer" title="API docs">API docs ↗</a>{/if}
      </div>
    </div>
  </aside>

  <div class="main">
    {#if session.me?.viewed_by}
      {@const first = session.me.display_name.split(' ')[0]}
      <div class="viewing" class:acting role="status">
        <Icon name={acting ? 'edit' : 'eye'} size={14} />
        {#if acting}<span>Acting as <b>{session.me.display_name}</b> · changes are made as {first}, with {first}'s rights, and the audit log records that you made them.</span>
          <button class="btn sm" onclick={() => actFor(false)}>Stop making changes</button>
        {:else}<span>Viewing as <b>{session.me.display_name}</b> · read-only.</span>
          <button class="btn sm" onclick={() => actFor(true)} title="To try a workflow end to end as {first}"><Icon name="edit" size={13} />Make changes as {first}</button>{/if}
        <button class="btn sm" onclick={() => setViewAs(null)}><Icon name="arrowLeft" size={13} />Back to {session.me.view_as?.find((u) => u.is_default)?.display_name ?? 'you'}</button>
      </div>
    {/if}
    <header>
      <button class="btn ghost sm burger" onclick={() => (navOpen = !navOpen)} aria-label="Menu"><Icon name="list" /></button>
      {#if !isRestricted()}<form class="search" onsubmit={submitSearch} role="search">
        <SearchBox bind:value={search} placeholder={risksOn() ? 'Search risks, SWCIs, owners, CVEs…' : 'Search items, SWCIs, leads…'} ariaLabel="Global search" hint="↵" />
      </form>{/if}
      <span class="spacer"></span>
      <RoleSwitch />
      <StreamSwitch />
      <ViewAs />
      {#if !isRestricted()}<WorldClock />{/if}
      {#if can('risk.create') && risksOn()}
        <a class="btn sm" href="/risks/import" title="Bulk upload from Excel or CSV"><Icon name="download" size={14} />Import</a>
        <button class="btn primary sm" onclick={() => openQuickAdd()} title="Quick add (N)"><Icon name="plus" size={14} />New risk<kbd class="k">N</kbd></button>
      {/if}
      {#if session.me}<NotificationBell />{/if}
      <a class="btn ghost sm" href="/help" title="Help and user guide" aria-label="Help"><Icon name="help" /></a>
      <button class="btn ghost sm" onclick={cycleTheme} title="Toggle light / dark" aria-label="Toggle theme">
        <Icon name={theme.effective === 'dark' ? 'sun' : 'moon'} />
      </button>
    </header>

    <main>
      {#if session.loading && !session.meta}
        <div class="page"><div class="skeleton" style="height:28px;width:240px;margin-bottom:16px"></div>
          <div class="skeleton" style="height:120px"></div></div>
      {:else if session.denied}
        <div class="page">
          <div class="card empty denied">
            <Icon name="user" size={28} />
            <strong>{session.denied.reason === 'deactivated' ? 'Your access has been turned off' : 'You don’t have access to Lego yet'}</strong>
            {session.denied.message}
            {#if viewAs()}<br /><br /><button class="btn" onclick={() => setViewAs(null)}>Back to my own view</button>{/if}
          </div>
        </div>
      {:else if session.error}
        <div class="page">
          <div class="card empty">
            <strong>Lego can't reach its API</strong>
            {session.error}<br /><br />
            <button class="btn" onclick={loadSession}><Icon name="refresh" size={14} />Retry</button>
          </div>
        </div>
      {:else if isSwciLead()}
        <!-- Whatever the address, My work and Inbox are all this access level has. -->
        {#if page.url.pathname.startsWith('/inbox')}<SwciInbox />{:else if page.url.pathname.startsWith('/help')}{@render children()}{:else if page.url.pathname.startsWith('/crews') && session.me?.sees_crews}{@render children()}{:else}<SwciHome />{/if}
      {:else if moved}
        <div class="page"><div class="skeleton" style="height:120px"></div></div>
      {:else if !risksOn() && session.me && page.url.pathname === '/'}<TowerHome />
      {:else if !risksOn() && session.me && page.url.pathname.startsWith('/inbox')}<WorkInbox />
      {:else if !risksOn() && session.me && page.url.pathname.startsWith('/my')}<SwciHome />
      {:else}
        {@render children()}
      {/if}
    </main>
  </div>
</div>

<div class="toasts" aria-live="polite">
  {#each toasts as t (t.id)}
    {#if t.kind === 'live'}
      <div class="lt" role="status"><span class="lt-i"><Icon name="bell" size={13} /></span><span class="lt-t" title={t.text}>{t.text}</span>
        {#if t.href}<a href={t.href}>{t.linkText ?? 'Open'}</a>{/if}<button class="lt-x" aria-label="Dismiss" onclick={() => { const i = toasts.findIndex((x) => x.id === t.id); if (i >= 0) toasts.splice(i, 1); }}><Icon name="x" size={12} /></button></div>
    {:else}
    <div class="toast {t.kind}"><Icon name={t.kind === 'error' ? 'alert' : t.kind === 'info' ? 'bell' : 'check'} size={15} />{t.text}
      {#if t.href}<a href={t.href}>{t.linkText ?? 'Open'} →</a>{/if}</div>
    {/if}
  {/each}
</div>

{#if session.signin}<SignIn again={!!session.me} onsigned={afterSignIn} />{/if}
{#if changingPw}<ChangePassword login={myLogin} onclose={() => (changingPw = false)} />{/if}
{#if aboutOpen}<AboutDialog onclose={() => (aboutOpen = false)} />{/if}
{#if !isRestricted() && risksOn()}<QuickAdd />{/if}
<GiveAccess />
<ConfirmDialog />
<ContextMenu />
<Tip />

<style>
  .shell { display: flex; min-height: 100vh; }
  aside {
    width: var(--sidebar-w); flex: none; position: sticky; top: 0; height: 100vh;
    display: flex; flex-direction: column; gap: 6px; padding: 16px 12px;
    background: var(--bg-1); border-right: 1px solid var(--border-1);
    transition: width 0.18s ease, padding 0.18s ease;
    overflow: hidden;
  }
  .brand-row {
    display: flex; align-items: flex-start; justify-content: space-between; gap: 4px;
    padding-bottom: 8px;
  }
  .brand { display: flex; align-items: center; gap: 10px; min-width: 0; padding: 4px 8px; color: var(--text-1); text-decoration: none; }
  .brand span { display: flex; flex-direction: column; line-height: 1.15; min-width: 0; }
  .brand svg { width: 34px; height: 34px; flex: none; border-radius: 11px;  }
  .brand b { font-family: var(--font-display); font-size: 18px; font-weight: 700; letter-spacing: -0.03em; }
  .brand small { font-size: var(--text-sm); color: var(--text-4); white-space: nowrap; }
  .collapse-btn { flex: none; margin-top: 2px; color: var(--text-4); }
  .collapse-btn:hover { color: var(--text-1); }
  nav { display: flex; flex-direction: column; gap: 3px; margin-top: 8px; }
  nav a {
    display: flex; align-items: center; gap: 12px; height: 40px; padding: 0 12px; border-radius: 12px; transition: background .16s, color .16s, box-shadow .16s;
    color: var(--text-2); font-size: var(--text-base); font-weight: 500; text-decoration: none;
    white-space: nowrap;
  }
  nav a:hover { background: var(--wash); color: var(--text-1); }
  nav a.active { background: var(--accent-soft); color: var(--accent-muted); font-weight: 600; }
  nav a.active :global(svg) { color: var(--accent); }
  nav a :global(svg) { flex: none; }
  nav a { position: relative; }
  nav a .nb { margin-left: auto; min-width: 18px; height: 18px; padding: 0 5px; border-radius: 9px; background: var(--accent-strong, var(--accent));
    color: #fff; font-size: 10px; font-weight: 700; font-style: normal; line-height: 18px; text-align: center; }
  aside.collapsed nav a .nb { position: absolute; top: 2px; right: 4px; min-width: 14px; height: 14px; line-height: 14px; font-size: 9px; padding: 0 3px; }
  .side-foot { margin-top: auto; display: flex; flex-direction: column; gap: 10px; padding: 8px; border-top: 1px solid var(--border-1); }
  .me-wrap { position: relative; }
  .me { display: flex; align-items: center; gap: 9px; min-width: 0; width: 100%; padding: 4px; border: 0; border-radius: 12px; background: none; color: inherit; font: inherit; text-align: left; cursor: default; }
  .me.menu { cursor: pointer; } .me.menu:hover { background: var(--wash-2); }
  .me :global(svg:last-child) { margin-left: auto; flex: none; color: var(--text-3); }
  .me-shade { position: fixed; inset: 0; z-index: 60; }
  .me-menu { position: absolute; left: 0; right: 0; bottom: calc(100% + 6px); z-index: 61; display: flex; flex-direction: column; padding: 5px; border: 1px solid var(--border-1); border-radius: 12px; background: var(--bg-1); box-shadow: 0 10px 30px rgba(0, 0, 0, .14); }
  .me-menu button { display: flex; align-items: center; gap: 8px; height: 30px; padding: 0 9px; border: 0; border-radius: 8px; background: none; color: var(--text-1); font: inherit; font-size: var(--text-sm); text-align: left; cursor: pointer; }
  .me-menu a { display: flex; align-items: center; gap: 8px; height: 30px; padding: 0 9px; border-radius: 8px; color: var(--text-1); font-size: var(--text-sm); text-decoration: none; }
  .me-menu :is(button, a):hover { background: var(--wash-2); }
  .foot-links { display: flex; align-items: center; gap: 12px; }
  button.api-link { padding: 0; border: 0; background: none; font: inherit; font-size: var(--text-sm); cursor: pointer; }
  .api-link:hover { color: var(--text-2); }
  .viewing { display: flex; align-items: center; gap: 8px; padding: 6px 16px; background: var(--sel); color: var(--sel-fg); font-size: var(--text-sm); border-bottom: 1px solid var(--border-1); }
  .viewing span { flex: 1; min-width: 0; }
  .viewing.acting { background: var(--warning-soft); color: var(--text-1); border-bottom-color: color-mix(in srgb, var(--warning) 40%, transparent); } .viewing.acting :global(svg) { color: var(--warning); }
  .me-menu-h { padding: 5px 9px 3px; color: var(--text-3); font-size: var(--text-xs); }
  .me-menu hr { margin: 4px 2px; border: 0; border-top: 1px solid var(--border-1); }
  .lvl-more { font-style: normal; color: var(--text-3); }
  .avatar { width: 34px; height: 34px; flex: none; border-radius: 12px; background: var(--accent-strong); color: #fff; display: grid; place-items: center; font-weight: 700; font-size: 12px; }
  .who { display: flex; flex-direction: column; line-height: 1.2; min-width: 0; }
  .who b { font-size: var(--text-md); }
  .who small { font-size: var(--text-xs); color: var(--text-4); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .api-link { font-size: var(--text-sm); color: var(--text-4); white-space: nowrap; }
  .denied { display: flex; flex-direction: column; align-items: center; gap: 6px; max-width: 520px; margin: 40px auto; }
  .main { flex: 1; min-width: 0; display: flex; flex-direction: column; }
  header {
    position: sticky; top: 0; z-index: 20; height: var(--header-h);
    display: flex; align-items: center; gap: 10px; padding: 0 22px;
    background: color-mix(in srgb, var(--bg-0) 72%, transparent); backdrop-filter: blur(18px) saturate(1.6);
    border-bottom: 1px solid var(--line-soft);
  }
  .search {
    display: flex; align-items: center; flex: 0 1 520px; min-width: 150px;
    background: transparent; border: 0; padding: 0;
  }
  .search :global(.sb) { width: 100%; min-width: 0; flex: 1 1 auto; height: 38px !important; border-radius: 13px !important; }
  header > :global(*) { flex-shrink: 0; }
  header > .search { flex-shrink: 1; }
  /* Less room: the "View as" caption goes first, then the search narrows; nothing overlaps. */
  @media (max-width: 1240px) { header :global(.va > .muted) { display: none; } header :global(.va .w) { width: 220px; } }
  @media (max-width: 1080px) { header :global(.va .w) { width: 180px; } header { gap: 8px; } }
  @media (max-width: 900px) { .search { min-width: 110px; } header :global(.va .w) { width: 160px; } header { gap: 6px; } }
  .burger { display: none; }
  kbd { font-family: var(--font-mono); font-size: var(--text-xs); color: var(--text-4); border: 1px solid var(--border-2); border-radius: 4px; padding: 0 4px; }
  .k { border-color: rgba(255,255,255,0.45); color: rgba(255,255,255,0.85); margin-left: 2px; }
  .toast a { margin-left: 6px; font-weight: 600; }
  main { flex: 1; }
  .toasts { position: fixed; right: 22px; bottom: 22px; z-index: 240; display: flex; flex-direction: column; gap: 8px; }
  .toast {
    display: flex; align-items: center; gap: 12px; padding: 12px 18px 12px 12px; max-width: 440px; font-weight: 500;
    background: var(--glass); backdrop-filter: blur(22px) saturate(1.7); border-radius: 16px;
    box-shadow: 0 0 0 1px var(--glass-line), var(--shadow-float); font-size: var(--text-base); animation: toast-in .38s cubic-bezier(.2, 1.15, .3, 1);
  }
  @keyframes toast-in { from { opacity: 0; transform: translateY(24px) scale(.94); } }
  .toast :global(svg) { flex: none; width: 30px; height: 30px; padding: 7px; border-radius: 10px; background: var(--wash); }
  .toast.ok :global(svg) { color: var(--success); background: var(--success-soft); }
  .toast.error :global(svg) { color: var(--error); background: var(--error-soft); }
  /* Live pop-ups: small, one line, out of the way. */
  .lt { display: flex; align-items: center; gap: 8px; align-self: flex-end; max-width: 360px; height: 36px; padding: 0 6px 0 8px; border-radius: 12px;
    background: var(--glass); backdrop-filter: blur(16px) saturate(1.3); box-shadow: 0 0 0 1px var(--glass-line), 0 8px 24px -10px rgba(14, 18, 32, .3);
    font-size: 12.5px; color: var(--text-1); animation: lt-in .22s cubic-bezier(.2, .9, .3, 1); }
  @keyframes lt-in { from { opacity: 0; transform: translateX(16px); } }
  .lt-i { flex: none; display: grid; place-items: center; width: 22px; height: 22px; border-radius: 7px; background: var(--sel); color: var(--sel-fg); }
  .lt-t { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-weight: 550; }
  .lt a { flex: none; padding: 0 6px; font-weight: 650; font-size: 12px; }
  .lt-x { flex: none; display: grid; place-items: center; width: 22px; height: 22px; padding: 0; border: 0; border-radius: 7px; background: none; color: var(--text-4); cursor: pointer; }
  .lt-x:hover { background: var(--wash); color: var(--text-1); }
  .me-sw { display: flex; align-items: center; gap: 10px; padding: 6px 10px; cursor: pointer; line-height: 1.3; }
  .me-sw > span:nth-child(2) { flex: 1; min-width: 0; display: flex; flex-direction: column; } .me-sw b { font-weight: 600; font-size: var(--text-md); } .me-sw small { color: var(--text-4); font-size: var(--text-sm); }
  .me-sw .tg { position: relative; flex: none; width: 32px; height: 18px; } .me-sw .tg input { position: absolute; inset: 0; width: 100% !important; height: 100% !important; margin: 0; opacity: 0; cursor: pointer; }
  .me-sw .tg i { position: absolute; inset: 0; border-radius: 999px; background: var(--border-3); pointer-events: none; transition: background .2s; }
  .me-sw .tg i::after { content: ''; position: absolute; top: 2px; left: 2px; width: 14px; height: 14px; border-radius: 50%; background: #fff; transition: transform .2s; }
  .me-sw .tg input:checked + i { background: #1f9d6b; } .me-sw .tg input:checked + i::after { transform: translateX(14px); }

  /* Desktop collapsed rail — icons only */
  @media (min-width: 901px) {
    aside.collapsed {
      width: var(--sidebar-collapsed-w);
      padding-left: 8px; padding-right: 8px;
    }
    aside.collapsed .brand-row { justify-content: center; padding-bottom: 6px; }
    aside.collapsed .expand-only {
      width: 34px; height: 34px; margin: 0; color: var(--text-2);
      display: inline-flex; align-items: center; justify-content: center;
    }
    aside.collapsed .expand-only:hover { color: var(--text-1); background: var(--bg-3); }
    aside.collapsed nav a span,
    aside.collapsed .who,
    aside.collapsed .foot-links { display: none; }
    aside.collapsed nav a { justify-content: center; padding: 0; gap: 0; width: 44px; margin: 0 auto; }
    aside.collapsed .side-foot { align-items: center; padding: 8px 0; }
    aside.collapsed .me { justify-content: center; }
  }

  @media (max-width: 900px) {
    aside { position: fixed; z-index: 40; left: 0; transform: translateX(-100%); transition: transform 0.26s cubic-bezier(.2, .8, .2, 1); width: var(--sidebar-w); }
    aside.open { transform: none; box-shadow: 0 0 0 100vmax rgba(8, 10, 18, .5), var(--shadow-lg); }
    .burger { display: inline-flex; }
    .collapse-btn { display: none; }
    header { padding: 0 16px; }
    kbd { display: none; }
  }
</style>

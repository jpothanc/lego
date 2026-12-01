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
  import { can, initTheme, isSwciLead, loadSession, risksOn, session, setTheme, theme } from '$lib/session.svelte';
  import { toasts } from '$lib/toast.svelte';
  import QuickAdd from '$lib/components/QuickAdd.svelte';
  import GiveAccess from '$lib/components/GiveAccess.svelte';
  import ConfirmDialog from '$lib/components/ConfirmDialog.svelte';
  import WorldClock from '$lib/components/WorldClock.svelte';
  import SearchBox from '$lib/components/SearchBox.svelte';
  import { openQuickAdd, quick } from '$lib/quickadd.svelte';
  import SwciInbox from '$lib/components/SwciInbox.svelte';
  import StreamSwitch from '$lib/components/StreamSwitch.svelte';
  import ViewAs from '$lib/components/ViewAs.svelte';
  import { setViewAs, viewAs } from '$lib/viewas';
  import SwciHome from '$lib/components/SwciHome.svelte';
  import NotificationBell from '$lib/components/NotificationBell.svelte';
  import { inbox, startInboxPolling } from '$lib/inbox.svelte';

  let { children }: { children: Snippet } = $props();
  $effect(() => { if (session.me) startInboxPolling(); });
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
  const nav = $derived(isSwciLead() ? [{ href: '/my', label: 'My work', icon: 'check', match: (p: string) => !p.startsWith('/inbox') },
    { href: '/inbox', label: 'Inbox', icon: 'inbox', match: (p: string) => p.startsWith('/inbox'), badge: true }] : !risksOn() ? [
    { href: '/', label: 'Control Tower', icon: 'dashboard', match: (p: string) => p === '/' },
    { href: '/explorer', label: 'Explorer', icon: 'list', match: (p: string) => p.startsWith('/explorer') },
    { href: '/work', label: 'Priorities', icon: 'check', match: (p: string) => p.startsWith('/work') },
    { href: '/initiatives', label: 'Initiatives', icon: 'flag', match: (p: string) => p.startsWith('/initiatives') },
    ...(session.me?.leads_stream || can('admin.meta') ? [{ href: '/team', label: 'Team', icon: 'team', match: (p: string) => p === '/team' }] : []),
    ...(session.me?.can_rank ? [{ href: '/scorecard', label: 'Scorecard', icon: 'award', match: (p: string) => p.startsWith('/scorecard') }] : []),
    ...(session.me?.leads_swci ? [{ href: '/my', label: 'My work', icon: 'check', match: (p: string) => p.startsWith('/my') }] : []),
    { href: '/inbox', label: 'Inbox', icon: 'inbox', match: (p: string) => p.startsWith('/inbox'), badge: true },
    { href: '/reports', label: 'Reports', icon: 'layers', match: (p: string) => p.startsWith('/reports') },
    ...(can('admin.meta') || can('admin.users') || can('admin.audit') || session.me?.leads_stream ? [{ href: '/admin', label: 'Administration', icon: 'settings', match: (p: string) => p.startsWith('/admin') || p.startsWith('/streams') }] : [])
  ] : [
    { href: '/', label: 'Control Tower', icon: 'dashboard', match: (p: string) => p === '/' },
    { href: '/risks', label: 'Risk Explorer', icon: 'list', match: (p: string) => p.startsWith('/risks') && !page.url.searchParams.get('mine') },
    { href: '/explorer', label: 'Explorer', icon: 'grid', match: (p: string) => p.startsWith('/explorer') },
    { href: '/my', label: 'My work', icon: 'user', match: (p: string) => p === '/my' || p.startsWith('/my') },
    { href: '/inbox', label: 'Inbox', icon: 'inbox', match: (p: string) => p.startsWith('/inbox'), badge: true },
    { href: '/work', label: 'Priorities', icon: 'check', match: (p: string) => p.startsWith('/work') },
    { href: '/streams', label: 'Streams', icon: 'team', match: (p: string) => p.startsWith('/streams') },
    { href: '/applications', label: 'Applications', icon: 'apps', match: (p: string) => p.startsWith('/applications') },
    { href: '/initiatives', label: 'Initiatives', icon: 'flag', match: (p: string) => p.startsWith('/initiatives') },
    ...(session.me?.leads_stream || can('admin.meta') ? [{ href: '/team', label: 'Team', icon: 'team', match: (p: string) => p === '/team' }] : []),
    ...(session.me?.can_rank ? [{ href: '/scorecard', label: 'Scorecard', icon: 'award', match: (p: string) => p.startsWith('/scorecard') }] : []),
    { href: '/reports', label: 'Reports', icon: 'layers', match: (p: string) => p.startsWith('/reports') },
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
  const moved = $derived.by(() => {
    if (!session.me || isSwciLead() || risksOn()) return null;
    const p = page.url.pathname;
    if (p === '/work' && page.url.searchParams.get('tab') === 'contacts') return '/admin?tab=swcis';
    if (p.startsWith('/risks') || p.startsWith('/r/') || (p.startsWith('/my') && !session.me.leads_swci)) return '/explorer';
    const app = p.match(/^\/applications\/(\d+)/);
    return app ? '/work/' + app[1] : p.startsWith('/applications') ? '/admin?tab=swcis' : null;
  });
  $effect(() => { if (moved) goto(moved, { replaceState: true }); });

  // Keyboard: N = quick add, / = focus search, [ = collapse/expand sidebar (ignored while typing).
  function globalKeys(e: KeyboardEvent) {
    const t = e.target as HTMLElement;
    if (e.ctrlKey || e.metaKey || e.altKey || quick.open || (isSwciLead() && e.key !== '[')) return;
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
        <div class="me" title={session.me.display_name}>
          <span class="avatar">{session.me.display_name.slice(0, 1).toUpperCase()}</span>
          <span class="who"><b>{session.me.display_name}</b><small>{session.me.role === 'admin' ? 'Admin' : session.me.role === 'user' ? 'User' : session.me.role === 'swci_lead' ? 'SWCI lead' : session.me.role === 'risk_member' ? 'Risk team' : session.me.roles.join(', ')}</small></span>
        </div>
      {/if}
      {#if !isSwciLead()}<a class="api-link" href="/docs" target="_blank" rel="noreferrer" title="API docs">API docs ↗</a>{/if}
    </div>
  </aside>

  <div class="main">
    <header>
      <button class="btn ghost sm burger" onclick={() => (navOpen = !navOpen)} aria-label="Menu"><Icon name="list" /></button>
      {#if !isSwciLead()}<form class="search" onsubmit={submitSearch} role="search">
        <SearchBox bind:value={search} placeholder={risksOn() ? 'Search risks, SWCIs, owners, CVEs…' : 'Search items, SWCIs, leads…'} ariaLabel="Global search" hint="↵" />
      </form>{/if}
      <span class="spacer"></span>
      <StreamSwitch />
      <ViewAs />
      {#if !isSwciLead()}<WorldClock />{/if}
      {#if can('risk.create') && risksOn()}
        <a class="btn sm" href="/risks/import" title="Bulk upload from Excel or CSV"><Icon name="download" size={14} />Import</a>
        <button class="btn primary sm" onclick={() => openQuickAdd()} title="Quick add (N)"><Icon name="plus" size={14} />New risk<kbd class="k">N</kbd></button>
      {/if}
      {#if session.me}<NotificationBell />{/if}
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
        {#if page.url.pathname.startsWith('/inbox')}<SwciInbox />{:else}<SwciHome />{/if}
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
    <div class="toast {t.kind}"><Icon name={t.kind === 'error' ? 'alert' : 'check'} size={15} />{t.text}
      {#if t.href}<a href={t.href}>{t.linkText ?? 'Open'} →</a>{/if}</div>
  {/each}
</div>

{#if !isSwciLead() && risksOn()}<QuickAdd />{/if}
<GiveAccess />
<ConfirmDialog />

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
  .me { display: flex; align-items: center; gap: 9px; min-width: 0; }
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
    display: flex; align-items: center; width: min(520px, 100%);
    background: transparent; border: 0; padding: 0; min-width: 0;
  }
  .search :global(.sb) { width: 100%; flex: 1 1 auto; height: 38px !important; border-radius: 13px !important; }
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
    aside.collapsed .api-link { display: none; }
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

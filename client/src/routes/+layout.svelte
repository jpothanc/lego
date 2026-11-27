<script lang="ts">
  import '../app.css';
  import { onMount, type Snippet } from 'svelte';
  import { goto } from '$app/navigation';
  import { page } from '$app/state';
  import Icon from '$lib/components/Icon.svelte';
  import { can, initTheme, loadSession, session, setTheme, theme } from '$lib/session.svelte';
  import { toasts } from '$lib/toast.svelte';
  import QuickAdd from '$lib/components/QuickAdd.svelte';
  import ConfirmDialog from '$lib/components/ConfirmDialog.svelte';
  import WorldClock from '$lib/components/WorldClock.svelte';
  import SearchBox from '$lib/components/SearchBox.svelte';
  import { openQuickAdd, quick } from '$lib/quickadd.svelte';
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

  const nav = $derived([
    { href: '/', label: 'Control Tower', icon: 'dashboard', match: (p: string) => p === '/' },
    { href: '/risks', label: 'Risk Explorer', icon: 'list', match: (p: string) => p.startsWith('/risks') && !page.url.searchParams.get('mine') },
    { href: '/my', label: 'My work', icon: 'user', match: (p: string) => p === '/my' || p.startsWith('/my') },
    { href: '/inbox', label: 'Inbox', icon: 'inbox', match: (p: string) => p.startsWith('/inbox'), badge: true },
    { href: '/streams', label: 'Streams', icon: 'team', match: (p: string) => p.startsWith('/streams') },
    { href: '/applications', label: 'Applications', icon: 'apps', match: (p: string) => p.startsWith('/applications') },
    { href: '/initiatives', label: 'Initiatives', icon: 'flag', match: (p: string) => p.startsWith('/initiatives') },
    { href: '/reports', label: 'Reports', icon: 'layers', match: (p: string) => p.startsWith('/reports') },
    ...(can('admin.meta') || can('admin.users') || can('admin.audit') || can('admin.archive') ? [{ href: '/admin', label: 'Administration', icon: 'settings', match: (p: string) => p.startsWith('/admin') }] : [])
  ]);

  function submitSearch(e: Event) {
    e.preventDefault();
    const q = search.trim();
    goto(q ? `/risks?q=${encodeURIComponent(q)}` : '/risks');
  }
  function cycleTheme() {
    setTheme(theme.effective === 'dark' ? 'light' : 'dark');
  }
  $effect(() => { void page.url.pathname; navOpen = false; });

  // Keyboard: N = quick add, / = focus search, [ = collapse/expand sidebar (ignored while typing).
  function globalKeys(e: KeyboardEvent) {
    const t = e.target as HTMLElement;
    if (e.ctrlKey || e.metaKey || e.altKey || quick.open) return;
    if (t && (t.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(t.tagName))) return;
    if ((e.key === 'n' || e.key === 'N') && can('risk.create')) { e.preventDefault(); openQuickAdd(); }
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
          <svg width="26" height="26" viewBox="0 0 32 32" aria-hidden="true"><rect width="32" height="32" rx="7" fill="var(--accent-strong)"/><rect x="7" y="13" width="18" height="11" rx="2" fill="#fff"/><circle cx="12" cy="11" r="2.6" fill="#fff"/><circle cx="20" cy="11" r="2.6" fill="#fff"/></svg>
          <span><b>Lego</b><small>Risk Control Tower</small></span>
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
          <span class="who"><b>{session.me.display_name}</b><small>{session.me.role === 'admin' ? 'Admin' : session.me.role === 'user' ? 'User' : session.me.roles.join(', ')}</small></span>
        </div>
      {/if}
      <a class="api-link" href="/docs" target="_blank" rel="noreferrer" title="API docs">API docs ↗</a>
    </div>
  </aside>

  <div class="main">
    <header>
      <button class="btn ghost sm burger" onclick={() => (navOpen = !navOpen)} aria-label="Menu"><Icon name="list" /></button>
      <form class="search" onsubmit={submitSearch} role="search">
        <SearchBox bind:value={search} placeholder="Search risks, SWCIs, owners, CVEs…" ariaLabel="Global search" hint="↵" />
      </form>
      <span class="spacer"></span>
      <WorldClock />
      {#if can('risk.create')}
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

<QuickAdd />
<ConfirmDialog />

<style>
  .shell { display: flex; min-height: 100vh; }
  aside {
    width: var(--sidebar-w); flex: none; position: sticky; top: 0; height: 100vh;
    display: flex; flex-direction: column; gap: 6px; padding: 14px 10px;
    background: var(--bg-1); border-right: 1px solid var(--border-1);
    border-top: 3px solid var(--accent-strong);
    transition: width 0.18s ease, padding 0.18s ease;
    overflow: hidden;
  }
  .brand-row {
    display: flex; align-items: flex-start; justify-content: space-between; gap: 4px;
    padding-bottom: 8px;
  }
  .brand { display: flex; align-items: center; gap: 10px; min-width: 0; padding: 4px 8px; color: var(--text-1); text-decoration: none; }
  .brand span { display: flex; flex-direction: column; line-height: 1.15; min-width: 0; }
  .brand b { font-size: 15px; letter-spacing: -0.01em; }
  .brand small { font-size: var(--text-sm); color: var(--text-4); white-space: nowrap; }
  .collapse-btn { flex: none; margin-top: 2px; color: var(--text-4); }
  .collapse-btn:hover { color: var(--text-1); }
  nav { display: flex; flex-direction: column; gap: 2px; }
  nav a {
    display: flex; align-items: center; gap: 10px; height: 34px; padding: 0 10px; border-radius: var(--radius-sm);
    color: var(--text-2); font-size: var(--text-base); font-weight: 500; text-decoration: none;
    white-space: nowrap;
  }
  nav a:hover { background: var(--bg-3); color: var(--text-1); }
  nav a.active { background: var(--nav-active-bg); color: var(--text-1); font-weight: 600; }
  nav a.active :global(svg) { color: var(--accent); }
  nav a :global(svg) { flex: none; }
  nav a { position: relative; }
  nav a .nb { margin-left: auto; min-width: 18px; height: 18px; padding: 0 5px; border-radius: 9px; background: var(--accent-strong, var(--accent));
    color: #fff; font-size: 10px; font-weight: 700; font-style: normal; line-height: 18px; text-align: center; }
  aside.collapsed nav a .nb { position: absolute; top: 2px; right: 4px; min-width: 14px; height: 14px; line-height: 14px; font-size: 9px; padding: 0 3px; }
  .side-foot { margin-top: auto; display: flex; flex-direction: column; gap: 10px; padding: 8px; border-top: 1px solid var(--border-1); }
  .me { display: flex; align-items: center; gap: 9px; min-width: 0; }
  .avatar { width: 28px; height: 28px; flex: none; border-radius: 50%; background: var(--text-1); color: var(--bg-1); display: grid; place-items: center; font-weight: 700; font-size: 12px; }
  .who { display: flex; flex-direction: column; line-height: 1.2; min-width: 0; }
  .who b { font-size: var(--text-md); }
  .who small { font-size: var(--text-xs); color: var(--text-4); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .api-link { font-size: var(--text-sm); color: var(--text-4); white-space: nowrap; }
  .denied { display: flex; flex-direction: column; align-items: center; gap: 6px; max-width: 520px; margin: 40px auto; }
  .main { flex: 1; min-width: 0; display: flex; flex-direction: column; }
  header {
    position: sticky; top: 0; z-index: 20; height: var(--header-h);
    display: flex; align-items: center; gap: 10px; padding: 0 22px;
    background: color-mix(in srgb, var(--bg-1) 94%, transparent); backdrop-filter: blur(8px);
    border-top: 3px solid var(--accent-strong);
    border-bottom: 1px solid var(--border-1);
  }
  .search {
    display: flex; align-items: center; width: min(520px, 100%);
    background: transparent; border: 0; padding: 0; min-width: 0;
  }
  .search :global(.sb) { width: 100%; flex: 1 1 auto; height: 32px; }
  .burger { display: none; }
  kbd { font-family: var(--font-mono); font-size: var(--text-xs); color: var(--text-4); border: 1px solid var(--border-2); border-radius: 4px; padding: 0 4px; }
  .k { border-color: rgba(255,255,255,0.45); color: rgba(255,255,255,0.85); margin-left: 2px; }
  .toast a { margin-left: 6px; font-weight: 600; }
  main { flex: 1; }
  .toasts { position: fixed; right: 18px; bottom: 18px; z-index: 60; display: flex; flex-direction: column; gap: 8px; }
  .toast {
    display: flex; align-items: center; gap: 8px; padding: 10px 14px; max-width: 420px;
    background: var(--bg-elev); border: 1px solid var(--border-2); border-radius: var(--radius-md);
    box-shadow: var(--shadow-lg); font-size: var(--text-md);
  }
  .toast.ok :global(svg) { color: var(--success); }
  .toast.error { border-color: color-mix(in srgb, var(--error) 50%, var(--border-2)); }
  .toast.error :global(svg) { color: var(--error); }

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
    aside.collapsed nav a { justify-content: center; padding: 0; gap: 0; }
    aside.collapsed .side-foot { align-items: center; padding: 8px 0; }
    aside.collapsed .me { justify-content: center; }
  }

  @media (max-width: 900px) {
    aside { position: fixed; z-index: 40; left: 0; transform: translateX(-100%); transition: transform 0.18s; box-shadow: var(--shadow-lg); width: var(--sidebar-w); }
    aside.open { transform: none; }
    .burger { display: inline-flex; }
    .collapse-btn { display: none; }
    header { padding: 0 16px; }
    kbd { display: none; }
  }
</style>

<script lang="ts">
  import { glide } from '$lib/glide';
  import DatePicker from '$lib/components/DatePicker.svelte';
  import { STAGES } from '$lib/explorer';
  import { risksOn } from '$lib/session.svelte';
  import { goto } from '$app/navigation';
  import { page } from '$app/state';
  import { api, ApiError } from '$lib/api';
  import Badge from '$lib/components/Badge.svelte';
  import InitiativeForm from '$lib/components/InitiativeForm.svelte';
  import CloneChoice, { cloneBody, type CloneData } from '$lib/components/CloneChoice.svelte';
  import EmailChoice, { type Mail } from '$lib/components/EmailChoice.svelte';
  import FilterMenu from '$lib/components/FilterMenu.svelte';
  import Icon from '$lib/components/Icon.svelte';
  import Modal from '$lib/components/Modal.svelte';
  import SearchBox from '$lib/components/SearchBox.svelte';
  import Select from '$lib/components/Select.svelte';
  import { askConfirm } from '$lib/confirm.svelte';
  import { ago, fmtDate, relDays } from '$lib/format';
  import { isRiskMember, personName, reloadMeta, session } from '$lib/session.svelte';
  import { toast } from '$lib/toast.svelte';
  import { copyOut } from '$lib/copy';
  import { openMenu } from '$lib/menu.svelte';
  import InitiativeCardDialog, { type CardTab } from '$lib/components/InitiativeCardDialog.svelte';
  import type { Initiative, InitiativeLink } from '$lib/types';
  import type { Template } from '$lib/schema';

  function ownersLabel(ini: Initiative) {
    const list = ini.owners?.length
      ? ini.owners.map((o) => o.display_name || personName(o.user_id) || o.user_id)
      : (ini.owner_name || personName(ini.owner) || ini.owner) ? [ini.owner_name || personName(ini.owner) || ini.owner!] : [];
    if (!list.length) return null;
    if (list.length <= 2) return list.join(', ');
    return `${list[0]} +${list.length - 1}`;
  }

  function isMine(ini: Initiative) {
    if (ini.mine != null) return !!ini.mine;
    const me = session.me?.user_id?.toLowerCase();
    if (!me) return false;
    if (ini.owners?.length) return ini.owners.some((o) => o.user_id.toLowerCase() === me);
    return (ini.owner || '').toLowerCase() === me;
  }

  let items = $state<Initiative[] | null>(null);
  let error = $state<string | null>(null);
  let tick = $state(0);
  let q = $state('');
  // Admins, stream leads and risk leads set up initiatives (the server decides).
  let templates = $state<Template[]>([]);
  let canManage = $state(false);
  let template = $state<string | null>(null);
  let riskMembers = $state<{ user_id: string; display_name: string; streams?: number[] }[]>([]);
  $effect(() => {
    api.get<{ items: Template[]; can_define: boolean }>('/api/v1/schema-templates')
      .then((r) => { templates = r.items; canManage = r.can_define; }).catch(() => {});
    api.get<{ items: { user_id: string; display_name: string; streams?: number[] }[] }>('/api/v1/risk-members')
      .then((r) => { riskMembers = r.items; }).catch(() => {});
  });

  // Filters in the address: mine=1, status=open|closed|archived|all (open = default).
  const sp = $derived(page.url.searchParams);
  const scope = $derived(sp.get('mine') === '1' ? 'mine' : 'all');
  const status = $derived((() => {
    const v = sp.get('status');
    return v === 'closed' || v === 'archived' || v === 'all' ? v : 'open';
  })());
  const showArchived = $derived(status === 'archived');
  function setParam(key: string, value: string | null) {
    const p = new URLSearchParams(sp);
    if (value) p.set(key, value); else p.delete(key);
    const s = p.toString();
    goto('/initiatives' + (s ? '?' + s : ''), { replaceState: true, keepFocus: true, noScroll: true });
  }
  function setScope(v: 'all' | 'mine') { setParam('mine', v === 'mine' ? '1' : null); }
  function setStatus(v: 'open' | 'closed' | 'archived' | 'all') { setParam('status', v === 'open' ? null : v); }

  $effect(() => {
    void tick; void showArchived; void canManage;
    if (showArchived && !canManage) { items = []; error = null; return; }
    api.get<{ items: Initiative[] }>('/api/v1/initiatives/board' + (showArchived ? '?archived=1' : ''))
      .then((r) => { items = r.items; error = null; })
      .catch((e) => (error = e instanceof ApiError ? e.message : String(e)));
  });

  const fitsStatus = (i: Initiative) =>
    showArchived ? true
      : status === 'all' ? true
        : status === 'closed' ? i.status === 'complete'
          : i.status !== 'complete';
  const openCount = $derived((items ?? []).filter((i) => i.status !== 'complete').length);
  const closedCount = $derived((items ?? []).filter((i) => i.status === 'complete').length);
  const archivedCount = $derived(showArchived ? (items ?? []).length : null);
  const mineCount = $derived((items ?? []).filter((i) => isMine(i) && fitsStatus(i)).length);
  const allCount = $derived((items ?? []).filter((i) => fitsStatus(i)).length);

  const filtered = $derived.by(() => {
    if (!items) return null;
    const needle = q.trim().toLowerCase();
    return items.filter((i) => {
      if (!fitsStatus(i)) return false;
      if (scope === 'mine' && !isMine(i)) return false;
      if (!needle) return true;
      return [i.name, i.code, i.note || '', i.priority_label, i.target_date || '', ownersLabel(i) || '']
        .join(' ').toLowerCase().includes(needle);
    });
  });

  const PRIORITY = [
    { value: '1', label: 'Critical' }, { value: '2', label: 'High' },
    { value: '3', label: 'Normal' }, { value: '4', label: 'Low' },
  ];

  let editOpen = $state(false);
  let editing = $state<Initiative | null>(null);
  let cloning = $state<Initiative | null>(null);
  let cloneData = $state<CloneData>({ rows: false, due: 'none' });
  let f = $state<{ name: string; note: string; priority: string; target_date: string; color: string; active: boolean; owners: string[]; links: InitiativeLink[]; stream_id?: number | null }>({
    name: '', note: '', priority: '2', target_date: '', color: '#e60000', active: true, owners: [], links: [{ label: '', url: '' }], stream_id: null,
  });
  let errs = $state<Record<string, string>>({});
  let busy = $state(false);

  function linkRows(links?: InitiativeLink[] | null): InitiativeLink[] {
    const rows = (links ?? []).map((l) => ({ label: l.label || '', url: l.url || '' }));
    return rows.length ? rows : [{ label: '', url: '' }];
  }
  function filledLinks(rows: InitiativeLink[]): InitiativeLink[] {
    return rows.map((l) => ({ label: l.label.trim(), url: l.url.trim() })).filter((l) => l.label && l.url);
  }
  let email = $state(false);
  const added = $derived(f.owners.filter((u) => cloning || !editing?.owners?.some((o) => o.user_id.toLowerCase() === u.toLowerCase())));
  const mailOn = () => !!session.me?.mail?.on && session.me.mail.initiative;
  const draft = () => api.post<Mail>(`/api/v1/initiatives/email/draft${editing && !cloning ? '?id=' + editing.id : ''}`, { name: f.name.trim(), note: f.note.trim() || null,
    priority: Number(f.priority), target_date: f.target_date || null, owners: f.owners, links: filledLinks(f.links) });
  const told = (r: { emailed?: string[] }) => (r.emailed?.length ? ` · email on its way to ${r.emailed.length} ${r.emailed.length === 1 ? 'person' : 'people'}` : '');
  // The stream on screen, or the only one there is.
  const newStream = () => session.me?.stream ?? (session.me?.streams?.length === 1 ? session.me.streams[0].id : session.me?.streams?.length ? undefined : null);
  const streamName = (id?: number | null) => session.me?.streams?.find((s) => s.id === id);
  function startNew() {
    editing = null; cloning = null; template = null;
    f = { name: '', note: '', priority: '2', target_date: '', color: '#e60000', active: true, owners: [], links: [{ label: '', url: '' }], stream_id: newStream() };
    errs = {}; email = mailOn(); editOpen = true;
  }
  function startEdit(ini: Initiative) {
    editing = ini; cloning = null;
    f = {
      name: ini.name, note: ini.note || '', priority: String(ini.priority),
      target_date: ini.target_date || '', color: ini.color || '#e60000', active: ini.active,
      owners: (ini.owners?.map((o) => o.user_id) ?? (ini.owner ? [ini.owner] : [])),
      links: linkRows(ini.links), stream_id: ini.stream_id ?? null,
    };
    errs = {}; email = mailOn(); editOpen = true;
  }
  function startClone(ini: Initiative) {
    editing = null; cloning = ini; template = null; cloneData = { rows: false, due: 'none' };
    f = {
      name: `${ini.name} (copy)`, note: ini.note || '', priority: String(ini.priority),
      target_date: '', color: ini.color || '#e60000', active: true,
      owners: (ini.owners?.map((o) => o.user_id) ?? (ini.owner ? [ini.owner] : [])),
      links: linkRows(ini.links), stream_id: ini.stream_id ?? null,
    };
    errs = {}; email = mailOn(); editOpen = true;
  }
  async function save() {
    busy = true; errs = {};
    const body: Record<string, unknown> = {
      name: f.name.trim(), note: f.note.trim() || null, priority: Number(f.priority),
      target_date: f.target_date || null, color: f.color, active: f.active, owners: f.owners,
      ...(session.me?.streams && f.stream_id !== undefined && f.stream_id !== (editing ? editing.stream_id ?? null : undefined) ? { stream_id: f.stream_id } : {}),
      links: filledLinks(f.links), ...(session.me?.mail?.on ? { email } : {}),
    };
    try {
      if (editing) {
        const r = await api.patch<{ emailed?: string[] }>(`/api/v1/initiatives/${editing.id}`, { ...body, version: editing.version });
        toast('Initiative updated' + told(r));
      } else if (cloning) {
        const made = await api.post<Initiative>(`/api/v1/initiatives/${cloning.id}/clone`, { ...body, ...cloneBody(cloneData) });
        toast((cloneData.rows ? 'Cloned with its rows' : 'Cloned, columns only') + told(made as { emailed?: string[] }));
        editOpen = false; cloning = null; await reloadMeta();
        goto(`/initiatives/${made.id}`);
        return;
      } else {
        const made = await api.post<Initiative>('/api/v1/initiatives', body);
        const t = templates.find((x) => String(x.id) === template);
        if (t) await api.put(`/api/v1/initiatives/${made.id}/schema`, { columns: t.columns, key_column: t.key_column, template_name: t.name, version: 0 });
        toast('Initiative created' + told(made as { emailed?: string[] }));
        editOpen = false; await reloadMeta();
        goto(`/initiatives/${made.id}`);
        return;
      }
      editOpen = false; await reloadMeta(); tick++;
    } catch (e) {
      if (e instanceof ApiError) { errs = e.fieldErrors; if (!Object.keys(errs).length) toast(e.message, 'error'); }
    } finally { busy = false; }
  }
  async function archive(ini: Initiative) {
    if (!await askConfirm({
      title: `Archive ${ini.name}`,
      message: 'Move this initiative to the archive?',
      detail: 'It leaves the board. Risk leads and admins can restore it, or delete it permanently later. Rows and linked risks stay until permanent delete.',
      tone: 'danger', confirmLabel: 'Archive',
    })) return;
    try {
      await api.del(`/api/v1/initiatives/${ini.id}`);
      toast('Initiative archived'); await reloadMeta(); tick++;
    } catch (e) { toast(e instanceof ApiError ? e.message : String(e), 'error'); }
  }
  async function restore(ini: Initiative) {
    if (!await askConfirm({
      title: `Restore ${ini.name}`,
      message: 'Put this initiative back on the board?',
      confirmLabel: 'Restore',
    })) return;
    try {
      await api.post(`/api/v1/initiatives/${ini.id}/restore`);
      toast('Initiative restored'); await reloadMeta(); setStatus('open'); tick++;
    } catch (e) { toast(e instanceof ApiError ? e.message : String(e), 'error'); }
  }
  async function purge(ini: Initiative) {
    if (!await askConfirm({
      title: `Delete ${ini.name} forever`,
      message: 'Permanently erase this archived initiative?',
      detail: 'This cannot be undone. Rows, columns and SWCI work for this initiative are removed. Linked risks stay in the system.',
      tone: 'danger', confirmLabel: 'Delete forever', requireText: ini.name,
    })) return;
    try {
      await api.del(`/api/v1/initiatives/${ini.id}/purge`);
      toast('Initiative permanently deleted'); await reloadMeta(); tick++;
    } catch (e) { toast(e instanceof ApiError ? e.message : String(e), 'error'); }
  }

  async function setDone(ini: Initiative, done: boolean) {
    try {
      await api.post(`/api/v1/initiatives/${ini.id}/${done ? 'complete' : 'reopen'}`, { version: ini.version });
      toast(done ? `${ini.name} marked complete` : `${ini.name} reopened`); tick++;
    } catch (e) { toast(e instanceof ApiError ? e.message : String(e), 'error'); }
  }
  // Right-click a card: everything you may do with it. The stream's risk team edits; leads also clone and archive.
  function cardMenu(e: MouseEvent, ini: Initiative) {
    const manage = !!(ini.can_manage ?? canManage), edit = !!ini.can_edit || manage;
    if (showArchived) {
      openMenu(e, [manage && { label: 'Restore', icon: 'history', act: () => restore(ini) },
        manage && { label: 'Delete forever…', icon: 'trash', danger: true, act: () => purge(ini) }], ini.name);
      return;
    }
    const explorer = risksOn() ? `/risks?initiative=${ini.id}` : `/explorer?ini=${ini.id}`;
    openMenu(e, [
      { label: 'Open', icon: 'external', act: () => goto(`/initiatives/${ini.id}`) },
      edit && { label: 'Edit…', icon: 'edit', act: () => startEdit(ini) },
      edit && ini.status !== 'complete' && { label: ini.can_complete === false ? 'Mark complete (rows still open)' : 'Mark complete', icon: 'check', disabled: ini.can_complete === false, act: () => setDone(ini, true) },
      edit && ini.status === 'complete' && { label: 'Reopen', icon: 'refresh', act: () => setDone(ini, false) },
      manage && { label: 'Clone…', icon: 'layers', act: () => startClone(ini) },
      { label: 'Open in Explorer', icon: 'search', sep: true, act: () => goto(explorer) },
      { label: 'Copy name', icon: 'copy', act: () => copyOut(ini.name, 'Name') },
      manage && { label: 'Archive…', icon: 'inbox', danger: true, sep: true, act: () => archive(ini) },
    ], ini.name);
  }

  function targetLabel(d: string | null) {
    if (!d) return null;
    const dt = new Date(d + 'T00:00:00');
    return dt.toLocaleDateString(undefined, { month: 'short', year: 'numeric' });
  }

  const PREVIEW = 5;

  // A card's numbers open in a dialog right here: SWCIs, crews, overdue.
  let card = $state<{ ini: Initiative; tab: CardTab } | null>(null);
  const openCard = (ini: Initiative, tab: CardTab) => (card = { ini, tab });

  // Risk leads / admins arrange the board; order is shared for everyone.
  const canArrange = $derived(canManage && !showArchived);
  let dragId = $state<number | null>(null);
  let overId = $state<number | null>(null);
  let savingOrder = $state(false);

  function onDragStart(e: DragEvent, id: number) {
    if (!canArrange) { e.preventDefault(); return; }
    const t = e.target as HTMLElement | null;
    if (t?.closest?.('a, button, input, textarea, select')) { e.preventDefault(); return; }
    dragId = id;
    e.dataTransfer?.setData('text/plain', String(id));
    if (e.dataTransfer) e.dataTransfer.effectAllowed = 'move';
  }
  function onDragOver(e: DragEvent, id: number) {
    if (!canArrange || dragId == null || dragId === id) return;
    e.preventDefault();
    if (e.dataTransfer) e.dataTransfer.dropEffect = 'move';
    overId = id;
  }
  function onDragLeave(id: number) {
    if (overId === id) overId = null;
  }
  async function onDrop(e: DragEvent, targetId: number) {
    e.preventDefault();
    const fromId = dragId;
    dragId = null;
    overId = null;
    if (!canArrange || !items || fromId == null || fromId === targetId) return;
    const from = items.findIndex((i) => i.id === fromId);
    const to = items.findIndex((i) => i.id === targetId);
    if (from < 0 || to < 0) return;
    const next = items.slice();
    const [moved] = next.splice(from, 1);
    next.splice(to, 0, moved);
    items = next;
    savingOrder = true;
    try {
      await api.put('/api/v1/initiatives/order', { ids: next.map((i) => i.id) });
    } catch (err) {
      toast(err instanceof ApiError ? err.message : String(err), 'error', 5000);
      tick++;
    } finally {
      savingOrder = false;
    }
  }
  function onDragEnd() {
    dragId = null;
    overId = null;
  }
</script>

<div class="page dense">
  <div class="page-head">
    <div>
      <h1>Initiatives</h1>
      <div class="sub">{#if items}{filtered?.length ?? 0} shown{canArrange && !q ? '. Drag a card to arrange the board.' : '.'}{:else}What the risk team is working through{/if}</div>
    </div>
    <div class="row gap">
      <SearchBox bind:value={q} placeholder="Search initiatives…" ariaLabel="Search initiatives" size="sm" />
      <button class="btn ghost sm" disabled={!items} onclick={() => tick++} aria-label="Refresh" title="Refresh"><Icon name="refresh" size={14} /></button>
      {#if canManage}
        <a class="btn sm" href="/initiatives/templates"><Icon name="columns" size={13} />Templates</a>
        <button class="btn primary sm" onclick={startNew}><Icon name="plus" size={14} />New initiative</button>
      {/if}
    </div>
  </div>

  {#if items}
    <div class="filters">
      <div class="seg" use:glide role="group" aria-label="Whose initiatives">
        <button type="button" class:on={scope === 'all'} aria-pressed={scope === 'all'} onclick={() => setScope('all')}>
          All <b>{allCount}</b>
        </button>
        <button type="button" class:on={scope === 'mine'} class:toned={scope === 'mine'} style="--c:var(--accent-muted)"
          aria-pressed={scope === 'mine'} onclick={() => setScope('mine')}>
          <i class="dot"></i>Mine <b>{mineCount}</b>
        </button>
      </div>
      <div class="seg" use:glide role="group" aria-label="Initiative status">
        <button type="button" class="toned" class:on={status === 'open'} style="--c:#2563eb"
          aria-pressed={status === 'open'} onclick={() => setStatus('open')}>
          <i class="dot"></i>Open <b>{showArchived ? '—' : openCount}</b>
        </button>
        <button type="button" class="toned" class:on={status === 'closed'} style="--c:var(--success)"
          aria-pressed={status === 'closed'} onclick={() => setStatus('closed')}>
          <i class="dot"></i>Closed <b>{showArchived ? '—' : closedCount}</b>
        </button>
        {#if canManage}
          <button type="button" class="toned" class:on={status === 'archived'} style="--c:var(--text-3)"
            aria-pressed={status === 'archived'} onclick={() => setStatus('archived')}>
            <i class="dot"></i>Archive{#if archivedCount != null} <b>{archivedCount}</b>{/if}
          </button>
        {/if}
        <button type="button" class:on={status === 'all'} aria-pressed={status === 'all'} onclick={() => setStatus('all')}>
          Any status
        </button>
      </div>
    </div>
  {/if}

  {#if error}
    <div class="card empty"><strong>Couldn’t load initiatives</strong>{error}</div>
  {:else if !filtered}
    <div class="board">{#each Array(4) as _}<div class="card col skeleton-col">{#each Array(3) as __}<div class="skeleton" style="height:42px;margin:8px"></div>{/each}</div>{/each}</div>
  {:else if !items?.length}
    <div class="card empty">
      <Icon name="flag" size={28} />
      <strong>No focused initiatives yet</strong>
      <p class="muted">Create one for a deadline or theme — e.g. “PCI remediations — due Jan 2027” — then {risksOn() ? 'attach risks from the risk form' : 'set up its columns and add rows'}.</p>
      {#if canManage}<button class="btn primary sm" onclick={startNew}><Icon name="plus" size={14} />New initiative</button>{/if}
    </div>
  {:else if !filtered.length}
    <div class="card empty">
      {#if q.trim()}
        <strong>No matches for “{q.trim()}”</strong>
        <p class="muted">Try another name, note, or priority.</p>
        <button class="btn sm" onclick={() => (q = '')}>Clear search</button>
      {:else if scope === 'mine'}
        <strong>No initiatives assigned to you{status === 'open' ? ' that are open' : status === 'closed' ? ' that are closed' : ''}</strong>
        <p class="muted">Switch to All to see the team board{#if status === 'open' && closedCount}, or open Closed{/if}.</p>
        <button class="btn sm" onclick={() => setScope('all')}>Show all</button>
      {:else if status === 'open'}
        <strong>No open initiatives</strong>
        <p class="muted">{#if closedCount}{closedCount} completed {closedCount === 1 ? 'is' : 'are'} hidden by default.{:else}Nothing on the board yet.{/if}</p>
        {#if closedCount}<button class="btn sm" onclick={() => setStatus('closed')}>Show closed</button>{/if}
      {:else if status === 'closed'}
        <strong>No closed initiatives</strong>
        <p class="muted">Completed initiatives will show up here.</p>
        <button class="btn sm" onclick={() => setStatus('open')}>Show open</button>
      {:else if status === 'archived'}
        <strong>Archive is empty</strong>
        <p class="muted">Archived initiatives appear here. Restore them to the board, or delete forever.</p>
        <button class="btn sm" onclick={() => setStatus('open')}>Show open</button>
      {:else}
        <strong>Nothing matches</strong>
        <button class="btn sm" onclick={() => { setScope('all'); setStatus('open'); }}>Reset filters</button>
      {/if}
    </div>
  {:else}
    <div class="board" class:arranging={canArrange} class:saving={savingOrder}>
      {#each filtered as ini (ini.id)}
        {@const pct = ini.rows?.total ? Math.round(100 * ini.rows.done / ini.rows.total)
          : ini.total_count ? Math.round(100 * (ini.total_count - ini.open_count) / ini.total_count) : null}
        <article class="card col" class:done={ini.status === 'complete'} class:dragging={dragId === ini.id} class:drop-target={overId === ini.id && dragId !== ini.id} style="--c:{ini.color}"
          oncontextmenu={(e) => cardMenu(e, ini)} draggable={canArrange} ondragstart={(e) => onDragStart(e, ini.id)} ondragover={(e) => onDragOver(e, ini.id)} ondragleave={() => onDragLeave(ini.id)} ondrop={(e) => onDrop(e, ini.id)} ondragend={onDragEnd}>
          <div class="hd">
            <svg class="ring" viewBox="0 0 48 48" aria-hidden="true"><circle cx="24" cy="24" r="20" /><circle class="v" cx="24" cy="24" r="20" pathLength="100" stroke-dasharray="{pct ?? 0} 100" class:nil={!pct} /><text x="24" y="28.5">{pct === null ? '–' : pct}</text></svg>
            <div class="tt">{#if showArchived}<strong>{ini.name}</strong>{:else}<a href={`/initiatives/${ini.id}`}><strong>{ini.name}</strong></a>{/if}
              <span class="chips"><em class="p{ini.priority}">{ini.priority_label}</em>{#if ini.status === 'complete'}<em class="ok">Closed</em>{/if}{#if isMine(ini)}<em class="me">Yours</em>{/if}{#if !session.me?.stream && (session.me?.streams?.length ?? 0) > 1}<em class="str"><i style="background:{streamName(ini.stream_id)?.color ?? 'var(--text-4)'}"></i>{streamName(ini.stream_id)?.name ?? 'Shared'}</em>{/if}</span></div>
            {#if (ini.can_manage ?? canManage) || ini.can_edit}<div class="acts">
              {#if showArchived}
                {#if ini.can_manage ?? canManage}<button title="Restore" aria-label="Restore {ini.name}" onclick={() => restore(ini)}><Icon name="history" size={15} /></button><button title="Delete forever" aria-label="Delete {ini.name} forever" onclick={() => purge(ini)}><Icon name="trash" size={15} /></button>{/if}
              {:else}
                <button title="Edit" aria-label="Edit {ini.name}" onclick={() => startEdit(ini)}><Icon name="edit" size={15} /></button>{#if ini.can_manage ?? canManage}<button title="Clone" aria-label="Clone {ini.name}" onclick={() => startClone(ini)}><Icon name="layers" size={15} /></button><button title="Archive" aria-label="Archive {ini.name}" onclick={() => archive(ini)}><Icon name="inbox" size={15} /></button>{/if}
              {/if}</div>{/if}
          </div>
          {#if ini.note}<p class="note">{ini.note}</p>{/if}
          {#if ini.links?.length}<div class="links">{#each ini.links.slice(0, 3) as l}<a class="lnk" href={l.url} target="_blank" rel="noopener noreferrer" title={l.url}><Icon name="external" size={11} />{l.label}</a>{/each}{#if ini.links.length > 3}<span class="lnk">+{ini.links.length - 3}</span>{/if}</div>{/if}
          <div class="grow"></div>
          {#if ini.rows?.total}
            <div class="stages" aria-hidden="true">{#each STAGES as s}{@const n = ini.rows?.[s.value as keyof NonNullable<Initiative['rows']>] ?? 0}{#if n}<span style="--s:{s.color}; flex:{n}" title="{n} {s.label}"></span>{/if}{/each}</div>
            <div class="nums">{#each STAGES as s}{@const n = ini.rows?.[s.value as keyof NonNullable<Initiative['rows']>] ?? 0}{#if n}<span title="{n} {s.label}"><i style="background:{s.color}"></i><b>{n}</b> {s.label.toLowerCase()}</span>{/if}{/each}</div>
          {:else if !risksOn()}<p class="nil-rows">No rows yet. Open it to set up columns and add them.</p>{/if}
          {#if !risksOn() && ini.rows?.total && ini.facts}{@const fx = ini.facts}
            <div class="facts">
              <button type="button" onclick={() => openCard(ini, 'rows')} title="{fx.swci_rows} rows, each naming a SWCI{fx.no_swci ? `; ${fx.no_swci} have none` : ''}. Click to see them."><span>Rows</span><b>{ini.rows.total}{#if fx.no_swci}<small class="warn">{fx.no_swci} no SWCI</small>{/if}</b></button>
              <button type="button" onclick={() => openCard(ini, 'swcis')} title="{fx.swcis} different SWCIs behind the {ini.rows.total} rows. Click to see each one."><span>SWCIs</span><b>{fx.swcis}</b></button>
              <button type="button" onclick={() => openCard(ini, 'crews')} title="{fx.crews} crews own these SWCIs. Click to see and change them."><span>Crews</span><b>{fx.crews || '–'}</b></button>
              <button type="button" class:od={fx.overdue > 0} onclick={() => openCard(ini, 'overdue')} title="Open rows past their due date. Click to see them."><span>Overdue</span><b>{fx.overdue}</b></button>
            </div>{/if}
          {#if risksOn()}<div class="nums">{#if ini.total_count}<span><b>{ini.open_count}</b> open risks</span>{#if ini.overdue_count}<span class="od"><b>{ini.overdue_count}</b> overdue</span>{/if}{:else}<span>No open risks on this focus yet</span>{/if}</div>
            {#each (ini.risks ?? []).slice(0, PREVIEW) as r (r.id)}<button type="button" class="risk" class:od={r.is_overdue} onclick={() => goto(`/risks/${r.id}`)}><span class="mono">{r.risk_key}</span><b>{r.title}</b><Badge kind="severity" code={r.severity_code} />{#if r.due_date}<small>{fmtDate(r.due_date)}{#if r.days_to_due != null} · {relDays(r.days_to_due)}{/if}</small>{/if}</button>{/each}{/if}
          {#if ini.created_at || ini.facts?.last_activity}<div class="meta">
            {#if ini.created_at}<span title="Created {fmtDate(ini.created_at)}{ini.created_by ? ` by ${personName(ini.created_by) || ini.created_by}` : ''}"><Icon name="flag" size={12} />Started {fmtDate(ini.created_at)}{#if ini.created_by}&nbsp;· {personName(ini.created_by) || ini.created_by}{/if}</span>{/if}
            {#if ini.facts?.next_due}<span title="The next open row due">Next due {fmtDate(ini.facts.next_due)}</span>{/if}
            {#if ini.facts?.last_activity}<span title="Last change to a row">Active {ago(ini.facts.last_activity)}</span>{/if}
          </div>{/if}
          <div class="foot">
            {#if showArchived}<span>Archived{#if ini.archived_by} by {personName(ini.archived_by) || ini.archived_by}{/if}</span>
            {:else}<span class="who" class:on={!!ownersLabel(ini)}>{#if ownersLabel(ini)}<Icon name="user" size={13} />{ownersLabel(ini)}{:else}Nobody assigned{/if}</span>
              {#if ini.target_date}<span class="tg" class:late={ini.status !== 'complete' && ini.target_date < new Date().toISOString().slice(0, 10)}><Icon name="clock" size={13} />{targetLabel(ini.target_date)}</span>{/if}
              {#if risksOn()}<a href={`/risks?initiative=${ini.id}`}>Explorer</a>{:else if ini.status !== 'complete'}<a href={`/explorer?ini=${ini.id}`}>Explorer</a>{/if}{/if}
          </div>
        </article>
      {/each}
    </div>
  {/if}
</div>

{#if editOpen}
  <Modal title={editing ? 'Edit initiative' : cloning ? `Clone ${cloning.name}` : 'New initiative'}
    onclose={() => { editOpen = false; cloning = null; }} width={900}>
    <InitiativeForm bind:f errs={errs} people={riskMembers} {added} bind:email {draft} showActive={!!editing} top={cloning ? cloneTop : undefined} columns={!editing && !cloning && templates.length ? pickColumns : undefined} />
    {#snippet footer()}
      <button class="btn" onclick={() => { editOpen = false; cloning = null; }}>Cancel</button>
      <button class="btn primary" disabled={busy || !f.name.trim() || (!!session.me?.streams && f.stream_id === undefined)} title={f.stream_id === undefined ? 'Choose a stream first' : undefined} onclick={save}>{busy ? 'Saving…' : editing ? 'Save' : cloning ? 'Clone' : 'Create'}</button>
    {/snippet}
  </Modal>
{/if}

{#if card}<InitiativeCardDialog ini={card.ini} tab={card.tab} onclose={() => (card = null)} onchanged={() => tick++} />{/if}

{#snippet cloneTop()}{#if cloning}<CloneChoice id={cloning.id} bind:value={cloneData} />{/if}{/snippet}

{#snippet pickColumns()}<div class="field">Columns<div class="mt"><Select value={template} onchange={(v) => (template = v)} clearable placeholder="Set up later, or copy a template…" options={templates.map((t) => ({ value: String(t.id), label: t.name, hint: `${t.columns.length} columns` }))} /></div></div>{/snippet}

<style>
  .who.on { color: var(--text-1) !important; font-weight: 640; } .who.on :global(svg) { color: var(--mark); flex: none; }
  .chips .str { display: inline-flex; align-items: center; gap: 6px; } .chips .str i { width: 7px; height: 7px; border-radius: 50%; }
  .page-head { display: flex; justify-content: space-between; gap: 12px; align-items: center; flex-wrap: wrap; }
  .row.gap { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; } .row.gap :global(.sb) { flex: 1 1 220px; min-width: 180px; max-width: 300px; }
  .filters { display: flex; flex-wrap: wrap; gap: 8px; margin: -2px 0 10px; align-items: center; } .dot { width: 8px; height: 8px; border-radius: 50%; flex: none; background: var(--c); } .mt { margin-top: 6px; }
  .board { display: grid; grid-template-columns: repeat(auto-fill, minmax(270px, 1fr)); gap: 8px; } .board.saving { opacity: .85; pointer-events: none; }
  .col { position: relative; display: flex; flex-direction: column; gap: 7px; padding: 10px 12px; } .board.arranging .col { cursor: grab; } .col.dragging { opacity: .4; } .col.drop-target { background: var(--wash); } .col.done { opacity: .82; } .skeleton-col { min-height: 140px; }
  .hd { display: flex; align-items: flex-start; gap: 10px; } .ring { flex: none; width: 36px; height: 36px; } .ring circle { fill: none; stroke: color-mix(in srgb, var(--c) 16%, var(--bg-3)); stroke-width: 5; } .ring .v { stroke: var(--c); stroke-linecap: round; transform: rotate(-90deg); transform-origin: center; transition: stroke-dasharray .6s cubic-bezier(.2, .8, .2, 1); } .ring .nil { stroke: none; } .ring text { font-family: var(--font-display); font-size: 14px; font-weight: 700; text-anchor: middle; fill: var(--text-1); }
  .tt { flex: 1; min-width: 0; padding-top: 1px; } .tt a { color: inherit; text-decoration: none; } .tt a::after { content: ''; position: absolute; inset: 0; border-radius: inherit; } .tt strong { display: block; font-family: var(--font-display); font-size: 13.5px; font-weight: 650; letter-spacing: -.015em; line-height: 1.25; overflow-wrap: anywhere; } .tt a:hover strong { color: var(--accent); }
  .chips { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 4px; } .chips em { padding: 1px 8px; border-radius: 999px; font-style: normal; font-size: 11px; font-weight: 650; background: var(--wash); color: var(--text-3); } .chips .p1 { background: var(--error-soft); color: var(--error); } .chips .p2 { background: var(--warning-soft); color: var(--warning); } .chips .ok { background: var(--success-soft); color: var(--success); } .chips .me { background: var(--sel); color: var(--sel-fg); }
  .acts { position: relative; z-index: 1; display: flex; margin: -4px -6px 0 0; opacity: 0; transition: opacity .15s; } .col:hover .acts, .acts:focus-within { opacity: 1; } .acts button { display: grid; place-items: center; width: 26px; height: 26px; padding: 0; border: 0; border-radius: 50%; background: none; color: var(--text-4); cursor: pointer; } .acts button:hover { background: var(--wash); color: var(--text-1); }
  .note { margin: 0; color: var(--text-3); font-size: var(--text-md); line-height: 1.4; display: -webkit-box; -webkit-line-clamp: 1; line-clamp: 1; -webkit-box-orient: vertical; overflow: hidden; } .links { position: relative; z-index: 1; display: flex; flex-wrap: wrap; gap: 6px; } .lnk { display: inline-flex; align-items: center; gap: 5px; padding: 3px 10px; border-radius: 999px; font-size: var(--text-sm); font-weight: 600; color: var(--text-2); background: var(--wash); text-decoration: none; } a.lnk:hover { color: var(--text-1); background: var(--bg-3); } .grow { flex: 1; }
  .stages { display: flex; height: 6px; gap: 2px; border-radius: 6px; overflow: hidden; } .stages span { background: var(--s); min-width: 4px; } .nums { display: flex; flex-wrap: wrap; gap: 3px 13px; color: var(--text-3); font-size: var(--text-sm); } .nums span { display: inline-flex; align-items: center; gap: 5px; } .nums i { width: 7px; height: 7px; border-radius: 50%; } .nums b { color: var(--text-1); font-variant-numeric: tabular-nums; } .nums .od b, .od { color: var(--error); } .nil-rows { margin: 0; color: var(--text-4); }
  .risk { position: relative; z-index: 1; display: flex; align-items: center; gap: 8px; width: 100%; padding: 4px 8px; border: 0; border-radius: 8px; background: var(--wash-2); color: var(--text-1); font: inherit; font-size: var(--text-sm); text-align: left; cursor: pointer; } .risk:hover { background: var(--wash); } .risk b { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-weight: 600; } .risk small { color: var(--text-4); }
  .foot { display: flex; align-items: center; gap: 12px; padding-top: 7px; border-top: 1px solid var(--line-soft); color: var(--text-4); font-size: var(--text-sm); } .foot span { display: inline-flex; align-items: center; gap: 6px; } .who { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } .tg { font-weight: 600; color: var(--text-2); } .tg.late { color: var(--error); } .foot a { position: relative; z-index: 1; font-weight: 600; color: var(--text-2); } .foot a:hover { color: var(--accent); }
  .facts { position: relative; z-index: 1; display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 3px; }
  .facts button { display: flex; flex-direction: column; align-items: flex-start; min-width: 0; padding: 5px 9px 6px; border: 0; border-radius: 9px; background: var(--wash-2);
    color: var(--text-1); font: inherit; text-align: left; cursor: pointer; transition: background .12s, box-shadow .12s, transform .12s; }
  .facts button:hover { background: var(--sel); box-shadow: 0 0 0 1px color-mix(in srgb, var(--sel-fg) 25%, transparent) inset; transform: translateY(-1px); }
  .facts button:hover span { color: var(--sel-fg); }
  .facts button:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
  .facts span { white-space: nowrap; color: var(--text-4); font-size: 11px; font-weight: 600; }
  .facts b { display: flex; flex-direction: column; font-family: var(--font-display); font-size: 14px; font-weight: 700; font-variant-numeric: tabular-nums; line-height: 1.2; }
  .facts button.od b { color: var(--error); }
  .facts small { white-space: nowrap; font-family: inherit; font-size: 10.5px; font-weight: 550; } .facts small.warn { color: var(--warning); }
  .meta { display: flex; flex-wrap: wrap; gap: 3px 12px; color: var(--text-4); font-size: var(--text-sm); } .meta span { display: inline-flex; align-items: center; gap: 5px; }
  @media (hover: none) { .acts { opacity: 1; } }
</style>

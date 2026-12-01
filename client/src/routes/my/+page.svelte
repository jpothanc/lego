<script lang="ts">
  import DatePicker from '$lib/components/DatePicker.svelte';
  // Personal workbench — everything assigned to you, with enough detail to manage it.
  import { api, ApiError } from '$lib/api';
  import Badge from '$lib/components/Badge.svelte';
  import EvidencePanel from '$lib/components/EvidencePanel.svelte';
  import Icon from '$lib/components/Icon.svelte';
  import Modal from '$lib/components/Modal.svelte';
  import RiskReviewPane from '$lib/components/RiskReviewPane.svelte';
  import { explorerHref, toQuery } from '$lib/filters';
  import { ago, fmtDate, relDays } from '$lib/format';
  import { can, personName, session, stat } from '$lib/session.svelte';
  import { askConfirm } from '$lib/confirm.svelte';
  import { toast } from '$lib/toast.svelte';
  import type { Comment, Risk, Transition } from '$lib/types';

  type RoleFilter = 'all' | 'remediation' | 'risk_owner';
  type Focus = 'all' | 'overdue' | 'due_soon' | 'no_due';
  type ViewMode = 'cards' | 'review';

  const me = $derived(session.me?.user_id ?? '');
  const meta = $derived(session.meta!);

  function loadViewMode(): ViewMode {
    try {
      const v = localStorage.getItem('lego.my.view');
      if (v === 'cards' || v === 'review') return v;
    } catch { /* ignore */ }
    return 'cards';
  }

  let items = $state<Risk[]>([]);
  let total = $state(0);
  let loading = $state(true);
  let error = $state<string | null>(null);
  let role = $state<RoleFilter>('all');
  let focus = $state<Focus>('all');
  let dueWithin = $state<number | null>(null);
  let expanded = $state<number | null>(null);
  let busyId = $state<number | null>(null);
  let viewMode = $state<ViewMode>(loadViewMode());
  let selectedId = $state<number | null>(null);
  $effect(() => { try { localStorage.setItem('lego.my.view', viewMode); } catch { /* ignore */ } });

  let prompt = $state<null | {
    r: Risk; to_status: string; title: string; needReason: boolean; needEvidence: boolean;
  }>(null);
  let promptReason = $state('');
  let promptEvidence = $state('');
  let promptLinks = $state<{ label: string; url: string }[]>([]);
  let planEdit = $state<null | { id: number; version: number; text: string }>(null);
  let commentsById = $state<Record<number, Comment[]>>({});
  let commentsLoading = $state<number | null>(null);
  let noteById = $state<Record<number, string>>({});
  let postingId = $state<number | null>(null);

  async function load() {
    if (!me) return;
    loading = true; error = null;
    try {
      const q = toQuery({ mine: 'true', open: 'true' }, { sort: 'due_date', page_size: 250, page: 1 });
      const page = await api.get<{ items: Risk[]; total: number }>('/api/v1/risks' + q);
      items = page.items;
      total = page.total;
    } catch (e) {
      error = e instanceof ApiError ? e.message : String(e);
    } finally { loading = false; }
  }
  $effect(() => { void me; load(); });

  async function loadComments(riskId: number, force = false) {
    if (!force && commentsById[riskId]) return;
    commentsLoading = riskId;
    try {
      const r = await api.get<{ items: Comment[] }>(`/api/v1/risks/${riskId}/comments`);
      commentsById = { ...commentsById, [riskId]: r.items };
    } catch (e) {
      toast(e instanceof ApiError ? e.message : String(e), 'error');
    } finally { commentsLoading = null; }
  }

  function toggleExpand(id: number) {
    expanded = expanded === id ? null : id;
    if (expanded === id) loadComments(id);
  }

  async function postComment(r: Risk) {
    const body = (noteById[r.id] || '').trim();
    if (!body) return;
    postingId = r.id;
    try {
      const c = await api.post<Comment>(`/api/v1/risks/${r.id}/comments`, { body });
      commentsById = { ...commentsById, [r.id]: [c, ...(commentsById[r.id] || [])] };
      noteById = { ...noteById, [r.id]: '' };
      toast('Comment posted');
    } catch (e) {
      toast(e instanceof ApiError ? e.message : String(e), 'error');
    } finally { postingId = null; }
  }

  function canDeleteComment(c: Comment) {
    return c.kind !== 'evidence' && (c.created_by || '').toLowerCase() === me.toLowerCase();
  }

  async function removeComment(r: Risk, c: Comment) {
    if (!canDeleteComment(c)) return;
    if (!await askConfirm({ title: 'Delete comment', message: 'Remove this comment? This cannot be undone.', tone: 'danger', confirmLabel: 'Delete comment' })) return;
    try {
      await api.del(`/api/v1/risks/${r.id}/comments/${c.id}`);
      commentsById = {
        ...commentsById,
        [r.id]: (commentsById[r.id] || []).filter((x) => x.id !== c.id),
      };
      toast('Comment deleted');
    } catch (e) {
      toast(e instanceof ApiError ? e.message : String(e), 'error');
    }
  }

  function transitionsFor(r: Risk): Transition[] {
    return meta.transitions.filter((t) => t.from_status === r.status_code && (!t.permission || can(t.permission))
      && meta.statuses.some((s) => s.code === t.to_status && s.active));
  }

  function rolesOn(r: Risk): string[] {
    const out: string[] = [];
    if (r.remediation_owner === me) out.push('Remediation');
    if (r.risk_owner === me) out.push('Risk owner');
    return out;
  }

  const filtered = $derived.by(() => {
    let rows = items;
    if (role === 'remediation') rows = rows.filter((r) => r.remediation_owner === me);
    else if (role === 'risk_owner') rows = rows.filter((r) => r.risk_owner === me);

    if (dueWithin !== null) {
      rows = rows.filter((r) => r.days_to_due !== null && r.days_to_due >= 0 && r.days_to_due <= dueWithin!);
    }
    if (focus === 'overdue') rows = rows.filter((r) => r.is_overdue);
    else if (focus === 'due_soon') rows = rows.filter((r) => r.days_to_due !== null && r.days_to_due >= 0 && r.days_to_due <= 7);
    else if (focus === 'no_due') rows = rows.filter((r) => !r.due_date);

    return rows;
  });

  const kpis = $derived.by(() => {
    const base = role === 'remediation' ? items.filter((r) => r.remediation_owner === me)
      : role === 'risk_owner' ? items.filter((r) => r.risk_owner === me)
        : items;
    return {
      open: base.length,
      overdue: base.filter((r) => r.is_overdue).length,
      due7: base.filter((r) => r.days_to_due !== null && r.days_to_due >= 0 && r.days_to_due <= 7).length,
      due30: base.filter((r) => r.days_to_due !== null && r.days_to_due >= 0 && r.days_to_due <= 30).length,
      noDue: base.filter((r) => !r.due_date).length,
    };
  });

  function replace(updated: Risk) {
    const i = items.findIndex((x) => x.id === updated.id);
    if (i >= 0) {
      // Drop from list if no longer mine / no longer open
      const stillMine = updated.remediation_owner === me || updated.risk_owner === me;
      if (!stillMine || !updated.is_open) items = items.filter((x) => x.id !== updated.id);
      else items = items.map((x) => (x.id === updated.id ? updated : x));
    }
  }

  async function move(r: Risk, to: string) {
    const t = transitionsFor(r).find((x) => x.to_status === to);
    if (!t) return;
    if (t.requires_reason || t.requires_evidence) {
      promptReason = ''; promptEvidence = ''; promptLinks = [];
      prompt = {
        r, to_status: to,
        title: t.label || (`Move to ${stat(to)?.label ?? to}`),
        needReason: t.requires_reason, needEvidence: t.requires_evidence,
      };
      return;
    }
    await doMove(r, to);
  }

  async function doMove(r: Risk, to: string, reason?: string, evidence?: string, links?: { label: string; url: string }[]) {
    busyId = r.id;
    try {
      const updated = await api.post<Risk>(`/api/v1/risks/${r.id}/transition`, {
        to_status: to, version: r.version, reason, evidence,
        evidence_links: links?.length ? links : undefined,
      });
      replace(updated);
      prompt = null;
      toast(`Moved to ${stat(updated.status_code)?.label ?? updated.status_code}`);
    } catch (e) {
      if (e instanceof ApiError) {
        toast(Object.values(e.fieldErrors)[0] ?? e.message, 'error');
        if (e.status === 409) load();
      } else toast(String(e), 'error');
    } finally { busyId = null; }
  }

  async function saveDue(r: Risk, due: string) {
    busyId = r.id;
    try {
      const updated = await api.patch<Risk>(`/api/v1/risks/${r.id}`, {
        version: r.version, due_date: due || null,
      });
      replace(updated);
      toast('Due date updated');
    } catch (e) {
      toast(e instanceof ApiError ? e.message : String(e), 'error');
      if (e instanceof ApiError && e.status === 409) load();
    } finally { busyId = null; }
  }

  async function savePlan() {
    if (!planEdit) return;
    busyId = planEdit.id;
    try {
      const updated = await api.patch<Risk>(`/api/v1/risks/${planEdit.id}`, {
        version: planEdit.version, remediation_plan: planEdit.text.trim() || null,
      });
      replace(updated);
      planEdit = null;
      toast('Remediation plan saved');
    } catch (e) {
      toast(e instanceof ApiError ? e.message : String(e), 'error');
      if (e instanceof ApiError && e.status === 409) load();
    } finally { busyId = null; }
  }

  function primaryApp(r: Risk) {
    return r.applications.find((a) => a.is_primary) ?? r.applications[0] ?? null;
  }

  $effect(() => {
    if (!filtered.length) { selectedId = null; return; }
    if (selectedId == null || !filtered.some((r) => r.id === selectedId)) {
      selectedId = filtered[0].id;
    }
  });

  function selectRisk(id: number) { selectedId = id; }
  function reviewNav(delta: number) {
    if (!filtered.length || selectedId == null) return;
    const i = filtered.findIndex((r) => r.id === selectedId);
    if (i < 0) return;
    const next = Math.max(0, Math.min(filtered.length - 1, i + delta));
    selectedId = filtered[next].id;
    void document.getElementById(`my-review-row-${selectedId}`)?.scrollIntoView({ block: 'nearest' });
  }
  function onReviewKey(e: KeyboardEvent) {
    if (viewMode !== 'review') return;
    const t = e.target as HTMLElement | null;
    if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.tagName === 'SELECT' || t.isContentEditable)) return;
    if (e.key === 'ArrowDown' || e.key === 'j') { e.preventDefault(); reviewNav(1); }
    else if (e.key === 'ArrowUp' || e.key === 'k') { e.preventDefault(); reviewNav(-1); }
    else if (e.key === 'Enter' && selectedId != null) {
      e.preventDefault();
      window.location.href = `/risks/${selectedId}`;
    }
  }
  function onReviewChanged(r: Risk) { replace(r); }
</script>

<div class="page">
  <div class="page-head">
    <div>
      <h1>My work</h1>
      <div class="sub">Risks where you are remediation owner or risk owner — review details and move them forward.</div>
    </div>
    <div class="head-actions">
      <div class="view-seg" role="group" aria-label="Layout">
        <button type="button" class:on={viewMode === 'cards'} onclick={() => (viewMode = 'cards')}>Cards</button>
        <button type="button" class:on={viewMode === 'review'} onclick={() => (viewMode = 'review')}>Quick review</button>
      </div>
      <a class="btn sm" href={explorerHref({ mine: 'true', open: 'true' })}><Icon name="list" size={13} />Open in Explorer</a>
      <button class="btn sm" onclick={load} disabled={loading}><Icon name="refresh" size={13} />Refresh</button>
    </div>
  </div>

  <div class="kpi-row">
    <button class="kpi" class:on={focus === 'all'} onclick={() => (focus = 'all')}>
      <span>Open</span><b>{kpis.open}</b>
    </button>
    <button class="kpi danger" class:on={focus === 'overdue'} onclick={() => (focus = 'overdue')}>
      <span>Overdue</span><b>{kpis.overdue}</b>
    </button>
    <button class="kpi warn" class:on={focus === 'due_soon'} onclick={() => (focus = 'due_soon')}>
      <span>Due ≤ 7d</span><b>{kpis.due7}</b>
    </button>
    <button class="kpi" class:on={dueWithin === 30 && focus === 'all'} onclick={() => { focus = 'all'; dueWithin = dueWithin === 30 ? null : 30; }}>
      <span>Due ≤ 30d</span><b>{kpis.due30}</b>
    </button>
    <button class="kpi" class:on={focus === 'no_due'} onclick={() => (focus = 'no_due')}>
      <span>No due date</span><b>{kpis.noDue}</b>
    </button>
  </div>

  <div class="controls card">
    <div class="seg" role="group" aria-label="Assignment role">
      <button type="button" class:on={role === 'all'} onclick={() => (role = 'all')}>All mine</button>
      <button type="button" class:on={role === 'remediation'} onclick={() => (role = 'remediation')}>Remediation</button>
      <button type="button" class:on={role === 'risk_owner'} onclick={() => (role = 'risk_owner')}>Risk owner</button>
    </div>

    <div class="due-wrap" class:on={dueWithin !== null}>
      <div class="due-label">
        <Icon name="clock" size={14} />
        <strong>{dueWithin === null ? 'Any due window' : dueWithin === 0 ? 'Due today' : `Due within ${dueWithin}d`}</strong>
      </div>
      <input
        class="due-range"
        type="range" min="0" max="30" step="1"
        value={dueWithin ?? 30}
        style={`--pct:${((dueWithin ?? 30) / 30) * 100}%`}
        aria-label="Due within days"
        oninput={(e) => { dueWithin = Number((e.currentTarget as HTMLInputElement).value); focus = 'all'; }}
      />
      <div class="presets">
        {#each [0, 7, 14, 30] as d}
          <button type="button" class="preset" class:on={dueWithin === d} onclick={() => { dueWithin = d; focus = 'all'; }}>{d === 0 ? 'Today' : `${d}d`}</button>
        {/each}
        <button type="button" class="preset" disabled={dueWithin === null} onclick={() => (dueWithin = null)}>Any</button>
      </div>
    </div>
  </div>

  {#if error}
    <div class="card empty"><strong>Couldn’t load your work</strong>{error}</div>
  {:else if loading && !items.length}
    <div class="card pad">{#each Array(6) as _}<div class="skeleton" style="height:72px;margin-bottom:8px"></div>{/each}</div>
  {:else if !filtered.length}
    <div class="card empty">
      <Icon name="check" size={22} />
      <strong>{items.length ? 'Nothing matches this focus' : 'Inbox zero'}</strong>
      <p>{items.length ? 'Try clearing the due window or switching role.' : 'No open risks are assigned to you right now.'}</p>
    </div>
  {:else if viewMode === 'review'}
    <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
    <div class="review-split card" tabindex="0" onkeydown={onReviewKey} role="region" aria-label="Quick review">
      <aside class="review-list">
        <div class="review-list-head muted small">
          {filtered.length} shown{#if filtered.length !== total} · {total} open{/if}
          <span class="hint-keys"><kbd>↑</kbd><kbd>↓</kbd> / <kbd>j</kbd><kbd>k</kbd></span>
        </div>
        <ul class="review-rows">
          {#each filtered as r (r.id)}
            {@const app = primaryApp(r)}
            <li>
              <button type="button" id={`my-review-row-${r.id}`} class="review-row" class:on={selectedId === r.id} class:late={r.is_overdue}
                onclick={() => selectRisk(r.id)} ondblclick={() => (window.location.href = `/risks/${r.id}`)}>
                <div class="rr-top">
                  <span class="mono key">{r.risk_key}</span>
                  <Badge kind="severity" code={r.severity_code} />
                  <Badge kind="status" code={r.status_code} />
                  {#each rolesOn(r) as roleLabel}<span class="role">{roleLabel}</span>{/each}
                  <span class="due" class:late={r.is_overdue} class:soon={r.days_to_due !== null && r.days_to_due >= 0 && r.days_to_due <= 7}>
                    {fmtDate(r.due_date)}{#if r.days_to_due !== null}<small>{relDays(r.days_to_due)}</small>{/if}
                  </span>
                </div>
                <div class="rr-title">{r.title}</div>
                <div class="rr-meta muted small">
                  {#if app}{app.swci} · {/if}
                  {#if r.team}{r.team.name} · {/if}
                  {personName(r.remediation_owner) || 'unassigned'}
                </div>
              </button>
            </li>
          {/each}
        </ul>
      </aside>
      <div class="review-detail">
        <RiskReviewPane riskId={selectedId} onchanged={onReviewChanged} />
      </div>
    </div>
  {:else}
    <div class="work-list">
      <div class="list-meta muted small">{filtered.length} shown{#if filtered.length !== total} · {total} open assigned to you{/if}</div>
      {#each filtered as r (r.id)}
        {@const app = primaryApp(r)}
        {@const moves = can('risk.transition') ? transitionsFor(r) : []}
        <article class="work card" class:late={r.is_overdue} class:busy={busyId === r.id}>
          <button class="main" onclick={() => toggleExpand(r.id)}>
            <div class="top">
              <Badge kind="severity" code={r.severity_code} />
              <Badge kind="status" code={r.status_code} />
              {#each rolesOn(r) as roleLabel}
                <span class="role">{roleLabel}</span>
              {/each}
              {#if commentsById[r.id]?.length}
                <span class="role comments-count"><Icon name="message" size={11} />{commentsById[r.id].length}</span>
              {/if}
              <span class="due" class:late={r.is_overdue} class:soon={r.days_to_due !== null && r.days_to_due >= 0 && r.days_to_due <= 7}>
                {fmtDate(r.due_date)}
                {#if r.days_to_due !== null}<small>{relDays(r.days_to_due)}</small>{/if}
              </span>
            </div>
            <div class="title-row">
              <a class="mono key" href="/risks/{r.id}" onclick={(e) => e.stopPropagation()}>{r.risk_key}</a>
              <a class="title" href="/risks/{r.id}" onclick={(e) => e.stopPropagation()}>{r.title}</a>
            </div>
            <div class="meta">
              {#if app}<a class="chip mono" href="/applications/{app.id}" onclick={(e) => e.stopPropagation()}>{app.swci}</a>
                <span class="muted">{app.name}</span>
              {:else}<span class="muted">No application</span>{/if}
              {#if r.team}<span class="teampill" style="--c:{r.team.color ?? '#9ca3af'}">{r.team.name}</span>{/if}
              {#if r.remediation_plan}<span class="plan-snip muted">{r.remediation_plan}</span>{/if}
            </div>
          </button>

          <div class="actions">
            {#each moves.slice(0, 3) as t}
              <button class="btn sm" disabled={busyId === r.id} style={t ? `--c:${stat(t.to_status)?.color ?? 'var(--border-2)'}` : undefined}
                onclick={() => move(r, t.to_status)}>
                {t.label || stat(t.to_status)?.label || t.to_status}
              </button>
            {/each}
            <a class="btn sm ghost" href="/risks/{r.id}">Open</a>
            <button class="btn sm ghost" onclick={() => toggleExpand(r.id)} aria-expanded={expanded === r.id}>
              <Icon name={expanded === r.id ? 'chevronDown' : 'chevronRight'} size={14} />
            </button>
          </div>

          {#if expanded === r.id}
            <div class="detail">
              <div class="detail-grid">
                <div>
                  <div class="lbl">Remediation owner</div>
                  <div>{personName(r.remediation_owner) || '— unassigned —'}</div>
                </div>
                <div>
                  <div class="lbl">Risk owner</div>
                  <div>{personName(r.risk_owner) || '—'}</div>
                </div>
                <div>
                  <div class="lbl">Due date</div>
                  {#if can('risk.update')}
                    <DatePicker size="sm" value={r.due_date ?? ''} disabled={busyId === r.id} label="Due date" onchange={(v) => saveDue(r, v)} />
                  {:else}{fmtDate(r.due_date)}{/if}
                </div>
                <div>
                  <div class="lbl">Category</div>
                  <div>{r.category_code}</div>
                </div>
              </div>
              <div class="plan-block">
                <div class="plan-head">
                  <div class="lbl">Remediation plan</div>
                  {#if can('risk.update') && planEdit?.id !== r.id}
                    <button class="btn ghost sm" onclick={() => (planEdit = { id: r.id, version: r.version, text: r.remediation_plan ?? '' })}>Edit</button>
                  {/if}
                </div>
                {#if planEdit?.id === r.id}
                  <textarea rows="4" bind:value={planEdit.text} placeholder="What will fix this, and by when?"></textarea>
                  <div class="plan-actions">
                    <button class="btn sm" onclick={() => (planEdit = null)}>Cancel</button>
                    <button class="btn sm primary" disabled={busyId === r.id} onclick={savePlan}>Save plan</button>
                  </div>
                {:else}
                  <p class="plan-body">{r.remediation_plan || 'No plan yet — add one so the next person knows the path.'}</p>
                {/if}
              </div>
              {#if r.description}
                <div class="desc">
                  <div class="lbl">Description</div>
                  <p>{r.description}</p>
                </div>
              {/if}

              <div class="thread evidence-block">
                <EvidencePanel riskId={r.id} compact />
              </div>

              <div class="thread">
                <div class="plan-head">
                  <div class="lbl">Discussion <span class="muted">{commentsById[r.id]?.length ?? 0}</span></div>
                  <button class="btn ghost sm" disabled={commentsLoading === r.id} onclick={() => loadComments(r.id, true)}>
                    <Icon name="refresh" size={12} />Refresh
                  </button>
                </div>
                <div class="compose">
                  <textarea
                    rows="3"
                    placeholder="Leave a note for owners and reviewers…"
                    value={noteById[r.id] ?? ''}
                    oninput={(e) => (noteById = { ...noteById, [r.id]: (e.currentTarget as HTMLTextAreaElement).value })}
                    onkeydown={(e) => {
                      if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
                        e.preventDefault();
                        postComment(r);
                      }
                    }}
                  ></textarea>
                  <div class="compose-actions">
                    <span class="muted small">Ctrl+Enter to post</span>
                    <button class="btn sm primary" disabled={postingId === r.id || !(noteById[r.id] || '').trim()}
                      onclick={() => postComment(r)}>
                      <Icon name="message" size={13} />Comment
                    </button>
                  </div>
                </div>
                {#if commentsLoading === r.id && !commentsById[r.id]}
                  <div class="muted small">Loading comments…</div>
                {:else}
                  <div class="comments">
                    {#each commentsById[r.id] || [] as c (c.id)}
                      <div class="comment" class:evidence={c.kind === 'evidence'}>
                        <div class="who">
                          <b>{personName(c.created_by) || c.created_by}</b>
                          {#if c.kind === 'evidence'}<span class="chip ok">evidence</span>{/if}
                          <span class="muted">· {ago(c.created_at)}</span>
                          {#if canDeleteComment(c)}
                            <button class="btn ghost sm danger del" onclick={() => removeComment(r, c)} aria-label="Delete comment">
                              <Icon name="trash" size={12} />
                            </button>
                          {/if}
                        </div>
                        <div class="body">{c.body}</div>
                      </div>
                    {:else}
                      <div class="muted small">No comments yet — start the thread.</div>
                    {/each}
                  </div>
                {/if}
              </div>
            </div>
          {/if}
        </article>
      {/each}
    </div>
  {/if}
</div>

{#if prompt}
  <Modal title={prompt.title} onclose={() => (prompt = null)} width={560}>
    <p class="muted small">{prompt.r.risk_key} · {prompt.r.title}</p>
    {#if prompt.needReason}
      <label class="field">Reason<textarea bind:value={promptReason} rows="3"></textarea></label>
    {/if}
    {#if prompt.needEvidence}
      <div style="margin-top:10px">
        {#key `p-${prompt.r.id}-${prompt.to_status}`}
          <EvidencePanel riskId={prompt.r.id} compact required deferSave bind:pendingLinks={promptLinks} />
        {/key}
        <label class="field" style="margin-top:8px">
          <span class="muted small">Optional note</span>
          <textarea bind:value={promptEvidence} rows="2" placeholder="Short note if needed…"></textarea>
        </label>
      </div>
    {/if}
    {#snippet footer()}
      <button class="btn" onclick={() => (prompt = null)}>Cancel</button>
      <button class="btn primary" disabled={busyId === prompt.r.id}
        onclick={() => doMove(prompt!.r, prompt!.to_status, promptReason || undefined, promptEvidence || undefined, promptLinks)}>Confirm</button>
    {/snippet}
  </Modal>
{/if}

<style>
  .page-head { display: flex; justify-content: space-between; gap: 12px; align-items: flex-start; flex-wrap: wrap; }
  .head-actions { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
  .view-seg {
    display: inline-flex; border: 1px solid var(--border-2); border-radius: var(--radius-sm); overflow: hidden;
  }
  .view-seg button {
    border: 0; background: none; padding: 4px 10px; font: inherit; font-size: var(--text-sm);
    color: var(--text-2); cursor: pointer;
  }
  .view-seg button + button { border-left: 1px solid var(--border-2); }
  .view-seg button.on { background: var(--row-selected); color: var(--text-1); font-weight: 600; }
  .review-split {
    display: grid; grid-template-columns: minmax(280px, 40%) 1fr; gap: 0; overflow: hidden;
    min-height: 420px; height: calc(100vh - 320px); outline: none;
  }
  .review-list {
    display: flex; flex-direction: column; min-width: 0; border-right: 1px solid var(--border-1); background: var(--bg-1);
  }
  .review-list-head {
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    padding: 8px 12px; border-bottom: 1px solid var(--border-1);
  }
  .hint-keys { display: inline-flex; gap: 3px; align-items: center; }
  .hint-keys kbd {
    font-family: var(--font-mono); font-size: 10px; border: 1px solid var(--border-2);
    border-radius: 3px; padding: 0 4px; color: var(--text-3);
  }
  .review-rows { list-style: none; margin: 0; padding: 0; overflow: auto; flex: 1; }
  .review-row {
    display: flex; flex-direction: column; gap: 4px; width: 100%; text-align: left;
    padding: 10px 12px; border: 0; border-bottom: 1px solid var(--border-1);
    background: transparent; color: inherit; font: inherit; cursor: pointer;
  }
  .review-row:hover { background: var(--row-hover); }
  .review-row.on { background: var(--row-selected); box-shadow: inset 3px 0 0 var(--accent); }
  .rr-top { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
  .rr-top .due { margin-left: auto; }
  .rr-title { font-weight: 560; font-size: var(--text-md); line-height: 1.3; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
  .rr-meta { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .review-detail { min-width: 0; overflow: auto; background: var(--bg-elev); }
  .kpi-row { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 8px; margin: 12px 0; }
  .kpi {
    text-align: left; border: 1px solid var(--tile-border); background: var(--tile-bg); border-radius: var(--radius-md);
    padding: 10px 12px; cursor: pointer; display: flex; flex-direction: column; gap: 2px; color: inherit; font: inherit;
    box-shadow: var(--shadow-sm);
  }
  .kpi span { font-size: var(--text-xs); color: var(--text-4); font-weight: 600; text-transform: uppercase; letter-spacing: 0.03em; }
  .kpi b { font-size: var(--text-xl); font-variant-numeric: tabular-nums; }
  .kpi.on { border-color: var(--accent); background: var(--accent-soft); }
  .kpi.danger.on, .kpi.danger b { color: var(--error); }
  .kpi.warn.on, .kpi.warn b { color: var(--warning); }

  .controls { display: flex; flex-wrap: wrap; gap: 14px; align-items: center; padding: 10px 12px; margin-bottom: 12px; }
  .seg {
    display: grid; grid-template-columns: repeat(3, auto); gap: 0; padding: 3px;
    background: var(--bg-2); border: 1px solid var(--border-1); border-radius: var(--radius-md);
  }
  .seg button {
    height: 30px; padding: 0 12px; border: 0; border-radius: calc(var(--radius-md) - 2px);
    background: transparent; color: var(--text-3); font: inherit; font-size: var(--text-sm); font-weight: 600; cursor: pointer;
  }
  .seg button.on { background: var(--bg-1); color: var(--text-1); box-shadow: var(--shadow-sm); }

  .due-wrap { display: grid; grid-template-columns: 150px minmax(140px, 1fr) auto; gap: 10px; align-items: center; flex: 1; min-width: 260px; }
  .due-wrap.on .due-label strong { color: var(--due); }
  .due-label { display: flex; align-items: center; gap: 6px; font-size: var(--text-sm); color: var(--text-3); }
  .due-label strong { color: var(--text-1); font-variant-numeric: tabular-nums; }
  .due-range {
    -webkit-appearance: none; appearance: none; width: 100%; height: 18px; background: transparent; cursor: pointer; margin: 0;
  }
  .due-range::-webkit-slider-runnable-track {
    height: 3px; border-radius: 999px; border: 0;
    background: linear-gradient(to right,
      var(--due) 0%,
      var(--due) var(--pct),
      var(--bg-3) var(--pct), var(--bg-3) 100%);
  }
  .due-range::-webkit-slider-thumb {
    -webkit-appearance: none; width: 12px; height: 12px; margin-top: -4.5px; border-radius: 50%;
    background: var(--due); border: 0; box-shadow: 0 0 0 2px var(--bg-1), var(--shadow-sm);
  }
  .due-range::-moz-range-track { height: 3px; border-radius: 999px; background: var(--bg-3); border: 0; }
  .due-range::-moz-range-progress { height: 3px; border-radius: 999px; background: var(--due); }
  .due-range::-moz-range-thumb {
    width: 12px; height: 12px; border-radius: 50%; background: var(--due);
    border: 0; box-shadow: 0 0 0 2px var(--bg-1), var(--shadow-sm);
  }
  .presets { display: flex; gap: 4px; flex-wrap: wrap; }
  .preset {
    height: 24px; padding: 0 8px; border-radius: 999px; border: 1px solid var(--border-2);
    background: var(--bg-1); color: var(--text-3); font: inherit; font-size: var(--text-xs); font-weight: 600; cursor: pointer;
  }
  .preset.on {
    background: var(--due-soft);
    border-color: color-mix(in srgb, var(--due) 45%, var(--border-2));
    color: var(--due);
  }
  .preset:disabled { opacity: 0.4; cursor: default; }

  .list-meta { margin: 0 2px 8px; }
  .work-list { display: flex; flex-direction: column; gap: 8px; }
  .work { display: grid; grid-template-columns: 1fr auto; gap: 0; overflow: hidden; }
  .work.late { border-color: color-mix(in srgb, var(--error) 35%, var(--tile-border)); }
  .work.busy { opacity: 0.7; }
  .main {
    text-align: left; border: 0; background: transparent; padding: 12px 14px; cursor: pointer;
    color: inherit; font: inherit; display: flex; flex-direction: column; gap: 6px; min-width: 0;
  }
  .top { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
  .role {
    height: 20px; padding: 0 8px; border-radius: 999px; font-size: var(--text-xs); font-weight: 600;
    background: var(--bg-3); color: var(--text-3); border: 1px solid var(--border-1);
  }
  .due { margin-left: auto; font-size: var(--text-sm); font-variant-numeric: tabular-nums; display: inline-flex; gap: 6px; align-items: baseline; }
  .due small { color: var(--text-4); font-size: var(--text-xs); }
  .due.soon small { color: var(--warning); }
  .due.late, .due.late small { color: var(--error); font-weight: 600; }
  .title-row { display: flex; gap: 10px; align-items: baseline; min-width: 0; }
  .key { color: var(--text-3); font-size: var(--text-sm); flex: none; }
  .title { color: var(--text-1); font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .title:hover, .key:hover { color: var(--accent); }
  .meta { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; font-size: var(--text-sm); color: var(--text-3); min-width: 0; }
  .plan-snip { max-width: 420px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .teampill {
    display: inline-flex; align-items: center; height: 20px; padding: 0 8px; border-radius: 999px;
    font-size: var(--text-xs); font-weight: 600;
    color: color-mix(in srgb, var(--c) 70%, var(--text-1)); background: color-mix(in srgb, var(--c) 12%, transparent);
  }
  .actions {
    display: flex; flex-wrap: wrap; gap: 4px; align-items: center; justify-content: flex-end;
    padding: 10px 12px; border-left: 1px solid var(--border-1);
  }
  .detail {
    grid-column: 1 / -1; border-top: 1px solid var(--border-1); padding: 12px 14px 14px;
    background: var(--bg-2); display: flex; flex-direction: column; gap: 12px;
  }
  .detail-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; }
  .lbl { font-size: var(--text-xs); font-weight: 600; color: var(--text-4); text-transform: uppercase; letter-spacing: 0.03em; margin-bottom: 4px; }
  .plan-block textarea { width: 100%; font: inherit; }
  .plan-head { display: flex; justify-content: space-between; align-items: center; }
  .plan-body, .desc p { margin: 0; font-size: var(--text-sm); color: var(--text-2); line-height: 1.45; white-space: pre-wrap; }
  .plan-actions { display: flex; gap: 6px; justify-content: flex-end; margin-top: 8px; }
  .comments-count { display: inline-flex; align-items: center; gap: 4px; }
  .thread {
    border-top: 1px solid var(--border-1); padding-top: 12px; display: flex; flex-direction: column; gap: 10px;
  }
  .compose {
    display: flex; flex-direction: column; gap: 8px; padding: 10px;
    background: var(--bg-1); border: 1px solid var(--border-1); border-radius: var(--radius-md);
  }
  .compose textarea { width: 100%; font: inherit; resize: vertical; min-height: 64px; }
  .compose-actions { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
  .comments { display: flex; flex-direction: column; gap: 8px; }
  .comment {
    padding: 10px 12px; background: var(--bg-1); border: 1px solid var(--border-1);
    border-radius: var(--radius-md);
  }
  .comment.evidence { border-color: color-mix(in srgb, var(--success) 35%, var(--border-1)); }
  .who { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; font-size: var(--text-sm); margin-bottom: 4px; }
  .who .del { margin-left: auto; height: 22px; padding: 0 6px; }
  .comment .body { font-size: var(--text-sm); color: var(--text-2); line-height: 1.45; white-space: pre-wrap; }
  .pad { padding: 12px; }
  .empty { padding: 40px 16px; text-align: center; color: var(--text-3); display: flex; flex-direction: column; align-items: center; gap: 6px; }
  .empty p { margin: 0; font-size: var(--text-sm); max-width: 420px; }
  .field { display: flex; flex-direction: column; gap: 4px; margin-top: 10px; font-size: var(--text-sm); color: var(--text-3); font-weight: 600; }
  .field textarea { font-weight: 400; color: var(--text-1); }
  @media (max-width: 960px) {
    .kpi-row { grid-template-columns: repeat(2, 1fr); }
    .due-wrap { grid-template-columns: 1fr; }
    .work { grid-template-columns: 1fr; }
    .actions { border-left: 0; border-top: 1px solid var(--border-1); justify-content: flex-start; }
    .detail-grid { grid-template-columns: 1fr 1fr; }
    .due { margin-left: 0; }
    .review-split { grid-template-columns: 1fr; height: auto; }
    .review-list { max-height: 42vh; border-right: 0; border-bottom: 1px solid var(--border-1); }
  }
</style>

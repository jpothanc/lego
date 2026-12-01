<script lang="ts">
  import DatePicker from '$lib/components/DatePicker.svelte';
  import { page } from '$app/state';
  import { goto } from '$app/navigation';
  import { api, ApiError } from '$lib/api';
  import Badge from '$lib/components/Badge.svelte';
  import EvidencePanel from '$lib/components/EvidencePanel.svelte';
  import Icon from '$lib/components/Icon.svelte';
  import Modal from '$lib/components/Modal.svelte';
  import RiskForm from '$lib/components/RiskForm.svelte';
  import { ago, fmtDate, fmtDateTime, fmtValue, humanize, relDays } from '$lib/format';
  import { can, cat, personName, riskFields, riskLink, session, sev, stat } from '$lib/session.svelte';
  import { copyHtml, copyText } from '$lib/grid';
  import { pushEscape } from '$lib/escape';
  import { riskShareHtml, riskSharePlain, riskShareSubject } from '$lib/shareRisk';
  import { askConfirm } from '$lib/confirm.svelte';
  import { toast } from '$lib/toast.svelte';
  import type { AllowedTransition, AuditEvent, Comment, Risk } from '$lib/types';
  import Select from '$lib/components/Select.svelte';
  import ScoreChip from '$lib/components/ScoreChip.svelte';
  import { scaleLabel } from '$lib/scoring';
  import { refreshInbox } from '$lib/inbox.svelte';

  const id = $derived(Number(page.params.id));
  let risk = $state<Risk | null>(null);
  let error = $state<string | null>(null);
  let editing = $state(false);
  let tab = $state<'activity' | 'comments'>('activity');
  let history = $state<AuditEvent[]>([]);
  let comments = $state<Comment[]>([]);
  let evidenceTick = $state(0);

  async function load() {
    error = null;
    try {
      risk = await api.get<Risk>(`/api/v1/risks/${id}`);
      loadSide();
      loadFollow();
      // Opening a risk reads its notifications.
      api.post('/api/v1/inbox/read', { risk_id: id }).then(() => refreshInbox()).catch(() => {});
      const move = page.url.searchParams.get('move');
      const t = move && risk.allowed_transitions?.find((x) => x.to_status === move);
      if (t) { startTransition(t); goto(`/risks/${id}`, { replaceState: true, keepFocus: true, noScroll: true }); }
    } catch (e) { error = e instanceof ApiError ? e.message : String(e); }
  }

  // ── follow ───────────────────────────────────────────────────────────
  let follow = $state<{ following: boolean; followers: number } | null>(null);
  async function loadFollow() {
    try { follow = await api.get(`/api/v1/risks/${id}/follow`); } catch { follow = null; }
  }
  async function toggleFollow() {
    if (!follow) return;
    try {
      if (follow.following) {
        await api.del(`/api/v1/risks/${id}/follow`);
        follow = await api.get(`/api/v1/risks/${id}/follow`);
      } else follow = await api.post(`/api/v1/risks/${id}/follow`, {});
      toast(follow!.following ? 'Following — changes will reach your inbox' : 'Unfollowed', 'ok', 2200);
    } catch (e) { toast((e as Error).message, 'error'); }
  }

  // ── approvals ────────────────────────────────────────────────────────
  let decision = $state<{ kind: 'approve' | 'reject'; note: string; err: string } | null>(null);
  let decBusy = $state(false);
  async function decide() {
    if (!risk?.pending_approval || !decision) return;
    decBusy = true;
    try {
      await api.post(`/api/v1/approvals/${risk.pending_approval.id}/${decision.kind}`, { note: decision.note || undefined });
      toast(decision.kind === 'approve' ? 'Approved — the step is done' : 'Rejected — the requester was told why');
      decision = null; load();
    } catch (e) {
      if (e instanceof ApiError && e.fieldErrors.note && decision) decision.err = e.fieldErrors.note;
      else { toast((e as Error).message, 'error'); decision = null; load(); }
    } finally { decBusy = false; }
  }
  async function cancelRequest() {
    if (!risk?.pending_approval) return;
    if (!await askConfirm({ title: 'Withdraw request', message: 'Withdraw this approval request?', confirmLabel: 'Withdraw' })) return;
    try { await api.post(`/api/v1/approvals/${risk.pending_approval.id}/cancel`, {}); toast('Request withdrawn'); load(); }
    catch (e) { toast((e as Error).message, 'error'); }
  }
  async function loadSide() {
    const [h, c] = await Promise.all([
      api.get<{ items: AuditEvent[] }>(`/api/v1/risks/${id}/history`),
      api.get<{ items: Comment[] }>(`/api/v1/risks/${id}/comments`)
    ]);
    history = h.items; comments = c.items;
    evidenceTick += 1;
  }
  $effect(() => { void id; editing = false; risk = null; load(); });

  // ── lifecycle ────────────────────────────────────────────────────────
  let tr = $state<AllowedTransition | null>(null);
  let trReason = $state('');
  let trEvidence = $state('');
  let trPendingLinks = $state<{ label: string; url: string }[]>([]);
  let trErr = $state<Record<string, string>>({});
  let trBusy = $state(false);
  let trApprover = $state<string | null>(null);
  let trExpires = $state('');
  let approvers = $state<{ value: string; label: string; hint?: string }[]>([]);
  let approversLoading = $state(false);
  const needsDialog = (t: AllowedTransition) => t.requires_reason || t.requires_evidence || t.requires_approval || t.requires_expiry;
  function plusDays(n: number) { return new Date(Date.now() + n * 864e5).toISOString().slice(0, 10); }
  function startTransition(t: AllowedTransition) {
    tr = t; trReason = ''; trEvidence = ''; trPendingLinks = []; trErr = {}; trApprover = null;
    trExpires = t.requires_expiry ? plusDays(t.requires_approval ? 180 : 30) : '';
    if (t.requires_approval && risk) {
      approvers = []; approversLoading = true;
      api.get<{ user_id: string; display_name: string }[]>(`/api/v1/risks/${risk.id}/approvers?to_status=${encodeURIComponent(t.to_status)}`)
        .then((us) => { approvers = us.map((u) => ({ value: u.user_id, label: u.display_name, hint: u.user_id }));
          if (us.length === 1) trApprover = us[0].user_id; })
        .catch(() => (approvers = []))
        .finally(() => (approversLoading = false));
    }
    if (!needsDialog(t)) doTransition();
  }
  async function doTransition() {
    if (!tr || !risk) return;
    trBusy = true; trErr = {};
    try {
      risk = await api.post<Risk>(`/api/v1/risks/${risk.id}/transition`, {
        to_status: tr.to_status, version: risk.version,
        reason: trReason || undefined,
        evidence: trEvidence || undefined,
        evidence_links: trPendingLinks.length ? trPendingLinks : undefined,
        approver: tr.requires_approval ? trApprover || undefined : undefined,
        expires_on: tr.requires_expiry ? trExpires || undefined : undefined,
      });
      if (risk.pending_approval) toast(`Sent to ${personName(risk.pending_approval.approver)} for approval`);
      else toast(`Moved to ${stat(risk.status_code)?.label ?? risk.status_code}`);
      tr = null; loadSide();
    } catch (e) {
      if (e instanceof ApiError) {
        trErr = e.fieldErrors;
        if (!Object.keys(trErr).length) { toast(e.message, 'error'); tr = null; if (e.status === 409) load(); }
      }
    } finally { trBusy = false; }
  }

  // ── comments ─────────────────────────────────────────────────────────
  let note = $state('');
  async function addNote() {
    if (!note.trim() || !risk) return;
    try {
      await api.post(`/api/v1/risks/${risk.id}/comments`, { body: note });
      note = ''; loadSide();
    } catch (e) { toast((e as Error).message, 'error'); }
  }
  async function removeComment(c: Comment) {
    if (!risk || c.kind === 'evidence') return;
    if (!await askConfirm({ title: 'Delete comment', message: 'Remove this comment? This cannot be undone.', tone: 'danger', confirmLabel: 'Delete comment' })) return;
    try {
      await api.del(`/api/v1/risks/${risk.id}/comments/${c.id}`);
      comments = comments.filter((x) => x.id !== c.id);
      toast('Comment deleted');
      loadSide();
    } catch (e) { toast(e instanceof ApiError ? e.message : String(e), 'error'); }
  }
  const myId = $derived((session.me?.user_id || '').toLowerCase());
  function canDeleteComment(c: Comment) {
    return c.kind !== 'evidence' && (c.created_by || '').toLowerCase() === myId;
  }

  // ── share ────────────────────────────────────────────────────────────
  let shareOpen = $state(false);
  $effect(() => { if (shareOpen) return pushEscape(() => (shareOpen = false)); });
  function shareLabels() {
    if (!risk) throw new Error('no risk');
    return {
      severity: sev(risk.severity_code)?.label ?? risk.severity_code,
      status: stat(risk.status_code)?.label ?? risk.status_code,
      category: cat(risk.category_code)?.label ?? risk.category_code,
      owner: personName(risk.remediation_owner) || 'unassigned',
      due: risk.due_date ? fmtDate(risk.due_date) : '—',
      link: riskLink(risk.risk_key),
    };
  }
  async function copyShare(withTitle: boolean) {
    if (!risk) return;
    const link = riskLink(risk.risk_key);
    const ok = await copyText(withTitle ? `${risk.risk_key} · ${risk.title}\n${link}` : link);
    toast(ok ? (withTitle ? 'Title and link copied' : 'Link copied') : 'Copy failed', ok ? 'ok' : 'error', 2500);
    shareOpen = false;
  }
  async function copyBrandedCard() {
    if (!risk) return;
    const labels = shareLabels();
    const ok = await copyHtml(riskShareHtml(risk, labels), riskSharePlain(risk, labels));
    toast(ok ? 'HTML card copied — paste into email or chat' : 'Copy failed', ok ? 'ok' : 'error', 3200);
    shareOpen = false;
  }
  async function emailShare() {
    if (!risk) return;
    const labels = shareLabels();
    const ok = await copyHtml(riskShareHtml(risk, labels), riskSharePlain(risk, labels));
    const subject = riskShareSubject(risk, labels.severity);
    location.href = `mailto:?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(riskSharePlain(risk, labels))}`;
    toast(ok ? 'HTML card copied — paste into the email for the branded version' : 'Opened email draft', ok ? 'ok' : 'error', 4200);
    shareOpen = false;
  }
  function outsideShare(e: MouseEvent) { if (shareOpen && !(e.target as HTMLElement).closest('.share')) shareOpen = false; }

  // ── archive ──────────────────────────────────────────────────────────
  let archiving = $state(false);
  async function archiveRisk() {
    if (!risk) return;
    if (!await askConfirm({
      title: `Archive ${risk.risk_key}`,
      message: 'Move this risk to the archive?',
      detail: 'It leaves Explorer and My work. Admins can restore it from Administration → Archive.',
      tone: 'warn',
      confirmLabel: 'Archive risk',
    })) return;
    archiving = true;
    try {
      await api.del(`/api/v1/risks/${risk.id}`);
      toast(`${risk.risk_key} archived`);
      goto('/risks');
    } catch (e) {
      toast(e instanceof ApiError ? e.message : String(e), 'error');
    } finally { archiving = false; }
  }

  const ACTION: Record<string, string> = {
    created: 'raised the risk', updated: 'updated details', status_changed: 'changed status',
    owner_changed: 'changed ownership', due_date_changed: 'changed the due date',
    commented: 'commented', comment_removed: 'removed a comment',
    evidence_added: 'added evidence', evidence_removed: 'removed evidence',
    archived: 'archived the risk', restored: 'restored the risk', purged: 'permanently deleted the risk',
    approval_requested: 'asked for approval', approval_approved: 'approved the request',
    approval_rejected: 'rejected the request', approval_cancelled: 'withdrew the approval request',
    acceptance_expired: 'acceptance expired — back for review',
  };
  function show(field: string, v: any): string {
    if (field === 'status_code') return stat(v)?.label ?? fmtValue(v);
    if (field === 'severity_code') return sev(v)?.label ?? fmtValue(v);
    if (field === 'category_code') return cat(v)?.label ?? fmtValue(v);
    if (field === 'due_date' || field === 'accepted_until') return v ? fmtDate(v) : '—';
    if (field === 'likelihood' || field === 'residual_likelihood') return v ? scaleLabel('likelihood', v) : '—';
    if (field === 'impact' || field === 'residual_impact') return v ? scaleLabel('impact', v) : '—';
    if (field === 'approver' || field === 'approved_by' || field === 'requested_by') return personName(v) || fmtValue(v);
    return fmtValue(v);
  }
  function fieldLabel(f: string): string {
    if (f.startsWith('attributes.')) return session.meta?.fields.find((d) => d.entity === 'risk' && d.key === f.slice(11))?.label ?? f.slice(11);
    return humanize(f);
  }
  const fields = $derived(risk ? riskFields(risk.category_code) : []);
  const extraAttrs = $derived(risk ? Object.keys(risk.attributes).filter((k) => !fields.some((f) => f.key === k)) : []);
</script>

<svelte:window onmousedown={outsideShare} />

<div class="page">
  <a class="small back" href="/risks"><Icon name="arrowLeft" size={13} />Risk Explorer</a>

  {#if error}
    <div class="card empty"><strong>Risk not available</strong>{error}</div>
  {:else if !risk}
    <div class="skeleton" style="height:32px;width:50%;margin:10px 0 16px"></div>
    <div class="skeleton" style="height:260px"></div>
  {:else if editing}
    <div class="page-head"><div><h1>Edit {risk.risk_key}</h1><div class="sub">Version {risk.version} · changes are audited</div></div></div>
    <div class="narrow">
      <RiskForm {risk} onsaved={(r) => { risk = r; editing = false; toast('Saved'); loadSide(); }} oncancel={() => (editing = false)} />
    </div>
  {:else}
    <div class="head">
      <div class="title-block">
        <div class="row small muted"><span class="mono">{risk.risk_key}</span>·<span>{cat(risk.category_code)?.label}</span>·<span>raised {ago(risk.created_at)} by {risk.created_by}</span></div>
        <h1>{risk.title}</h1>
        <div class="row wrap">
          <Badge kind="severity" code={risk.severity_code} />
          <Badge kind="status" code={risk.status_code} />
          {#if risk.is_overdue}<span class="chip danger"><Icon name="alert" size={12} />{relDays(risk.days_to_due)}</span>
          {:else if risk.days_to_due !== null && risk.days_to_due <= 15}<span class="chip warn"><Icon name="clock" size={12} />{relDays(risk.days_to_due)}</span>{/if}
          {#each risk.initiatives ?? [] as i}
            <a class="chip" href={`/initiatives/${i.id}`} title={i.note || i.name} style="--c:{i.color}"><i class="idot" style="background:{i.color}"></i>{i.name}</a>
          {/each}
          {#each risk.tags as t}<Badge kind="tag" code={t} />{/each}
        </div>
      </div>
      <div class="acts">
        {#if !risk.pending_approval}
          {#each risk.allowed_transitions ?? [] as t (t.to_status)}
            <button class="btn sm" style="--c:{t.color}" onclick={() => startTransition(t)}
              title={t.requires_approval ? 'Needs a second person to approve' : ''}>
              <i class="dot"></i>{t.label}{#if t.requires_approval}<Icon name="shield" size={12} />{/if}</button>
          {/each}
        {/if}
        {#if follow}
          <button class="btn sm" class:following={follow.following} onclick={toggleFollow}
            title={follow.following ? 'You get its changes in your inbox. Click to stop.' : 'Get its changes in your inbox'}>
            <Icon name={follow.following ? 'eye' : 'eyeOff'} size={13} />{follow.following ? 'Following' : 'Follow'}
            {#if follow.followers}<span class="muted small">{follow.followers}</span>{/if}</button>
        {/if}
        <div class="share">
          <button class="btn sm" onclick={() => (shareOpen = !shareOpen)} aria-haspopup="menu" aria-expanded={shareOpen}><Icon name="link" size={13} />Share</button>
          {#if shareOpen}
            <div class="sharemenu" role="menu">
              <div class="sl mono">{riskLink(risk.risk_key)}</div>
              <button role="menuitem" onclick={() => copyShare(false)}><Icon name="link" size={13} />Copy link</button>
              <button role="menuitem" onclick={() => copyShare(true)}><Icon name="message" size={13} />Copy title + link</button>
              <button role="menuitem" onclick={copyBrandedCard}><Icon name="layers" size={13} />Copy HTML card</button>
              <button role="menuitem" onclick={emailShare}><Icon name="message" size={13} />Email…</button>
            </div>
          {/if}
        </div>
        {#if risk.can_edit}<button class="btn sm primary" onclick={() => (editing = true)}><Icon name="edit" size={13} />Edit</button>{/if}
        {#if risk.can_archive || can('risk.archive') || can('risk.update')}
          <button class="btn sm danger" disabled={archiving} onclick={archiveRisk} title="Move to archive">
            <Icon name="trash" size={13} />{archiving ? 'Archiving…' : 'Archive'}
          </button>
        {/if}
      </div>
    </div>

    {#if risk.pending_approval}
      {@const pa = risk.pending_approval}
      <div class="approval">
        <Icon name="shield" size={18} />
        <div class="ap-text">
          <b>Awaiting approval: {stat(pa.from_status)?.label} → {stat(pa.to_status)?.label}</b>
          <span class="small">{personName(pa.requested_by)} asked <b>{personName(pa.approver)}</b> {ago(pa.requested_at)}{#if pa.expires_on}&nbsp;· until {fmtDate(pa.expires_on)}{/if}</span>
          {#if pa.reason}<span class="small reason-q">“{pa.reason}”</span>{/if}
          {#if pa.evidence}<span class="small muted">Evidence: {pa.evidence}</span>{/if}
        </div>
        <div class="ap-acts">
          {#if pa.can_decide}
            <button class="btn sm primary" onclick={() => (decision = { kind: 'approve', note: '', err: '' })}><Icon name="check" size={13} />Approve</button>
            <button class="btn sm" onclick={() => (decision = { kind: 'reject', note: '', err: '' })}>Reject</button>
          {/if}
          {#if pa.can_cancel}<button class="btn sm ghost" onclick={cancelRequest}>Withdraw</button>{/if}
        </div>
      </div>
    {/if}

    <div class="layout">
      <div class="col-main">
        <div class="card">
          <div class="card-head"><h3>Description</h3></div>
          <div class="card-body prose">{risk.description || '—'}</div>
        </div>
        <div class="card">
          <div class="card-head"><h3>Remediation plan</h3></div>
          <div class="card-body prose">{risk.remediation_plan || 'No plan recorded yet.'}</div>
        </div>
        <div class="card">
          <div class="card-body">
            {#key `${risk.id}-${evidenceTick}`}
              <EvidencePanel riskId={risk.id} />
            {/key}
          </div>
        </div>
        {#if fields.length || extraAttrs.length}
          <div class="card">
            <div class="card-head"><h3>Additional details</h3></div>
            <div class="card-body"><dl class="kv">
              {#each fields as f (f.key)}
                <dt>{f.label}</dt>
                <dd>{#if f.data_type === 'url' && risk.attributes[f.key]}<a href={risk.attributes[f.key]} target="_blank" rel="noreferrer">{risk.attributes[f.key]}</a>
                  {:else}{fmtValue(risk.attributes[f.key])}{/if}</dd>
              {/each}
              {#each extraAttrs as k}<dt class="muted">{k} <small>(retired)</small></dt><dd>{fmtValue(risk.attributes[k])}</dd>{/each}
            </dl></div>
          </div>
        {/if}

        <div class="card">
          <div class="tabs">
            <button class:on={tab === 'activity'} onclick={() => (tab = 'activity')}><Icon name="history" size={14} />Activity <span class="muted">{history.length}</span></button>
            <button class:on={tab === 'comments'} onclick={() => (tab = 'comments')}><Icon name="message" size={14} />Comments <span class="muted">{comments.length}</span></button>
          </div>
          <div class="card-body">
            {#if tab === 'activity'}
              <ol class="timeline">
                {#each history as h (h.id)}
                  <li>
                    <div class="who"><b>{h.actor}</b> {ACTION[h.action] ?? h.action} <span class="muted" title={fmtDateTime(h.at)}>· {ago(h.at)}</span></div>
                    {#if h.action !== 'created'}
                      {#each h.changes as c}
                        <div class="chg"><span class="f">{fieldLabel(c.field)}</span>
                          {#if c.old !== null && c.old !== undefined}<span class="old">{show(c.field, c.old)}</span> →{/if}
                          <span class="new">{show(c.field, c.new)}</span></div>
                      {/each}
                    {/if}
                    {#if h.reason}<div class="reason">“{h.reason}”</div>{/if}
                  </li>
                {:else}<li class="muted">No activity yet.</li>{/each}
              </ol>
            {:else}
              <div class="compose">
                <textarea bind:value={note} rows="2" placeholder="Add a comment for owners and reviewers…"></textarea>
                <button class="btn sm primary" disabled={!note.trim()} onclick={addNote}>Post</button>
              </div>
              {#each comments as c (c.id)}
                <div class="comment" class:evidence={c.kind === 'evidence'}>
                  <div class="who">
                    <b>{c.created_by}</b>
                    {#if c.kind === 'evidence'}<span class="chip ok">evidence</span>{/if}
                    <span class="muted">· {ago(c.created_at)}</span>
                    {#if canDeleteComment(c)}
                      <button class="btn ghost sm danger del" onclick={() => removeComment(c)} aria-label="Delete comment">
                        <Icon name="trash" size={12} />
                      </button>
                    {/if}
                  </div>
                  <div class="prose">{c.body}</div>
                </div>
              {:else}<div class="muted small">No comments yet.</div>{/each}
            {/if}
          </div>
        </div>
      </div>

      <div class="col-side">
        <div class="card">
          <div class="card-head"><h3>Applications</h3></div>
          <div class="card-body apps">
            {#each risk.applications as a (a.id)}
              <a href="/applications/{a.id}" class="app">
                <span><b class="mono">{a.swci}</b>{#if a.is_primary}<span class="chip accent">primary</span>{/if}</span>
                <span class="muted small">{a.name}{a.owner ? ' · ' + a.owner : ''}</span>
              </a>
            {/each}
          </div>
        </div>
        <div class="card">
          <div class="card-head"><h3>Risk score</h3><span class="muted small">likelihood × impact</span></div>
          <div class="card-body scores">
            {#each [['Inherent', 'before controls', risk.inherent_score, risk.likelihood, risk.impact], ['Residual', 'after controls', risk.residual_score, risk.residual_likelihood, risk.residual_impact]] as [name, sub, s, l, i]}
              <div class="score-row">
                <div><b>{name}</b> <span class="muted small">{sub}</span></div>
                <ScoreChip score={s as number | null} />
                {#if l && i}<div class="muted small li">{scaleLabel('likelihood', l as number)} × {scaleLabel('impact', i as number)}</div>
                {:else}<div class="muted small li">Not scored{#if risk.can_edit} · <button class="linkish" onclick={() => (editing = true)}>score it</button>{/if}</div>{/if}
              </div>
            {/each}
            {#if risk.accepted_until}
              <div class="acc" class:soon={risk.accepted_until <= plusDays(30)}>
                <Icon name="clock" size={13} />{stat(risk.status_code)?.label} until <b>{fmtDate(risk.accepted_until)}</b>
                <span class="muted small">— then back for review</span></div>
            {/if}
          </div>
        </div>
        <div class="card">
          <div class="card-head"><h3>Ownership & dates</h3></div>
          <div class="card-body"><dl class="kv one">
            <dt>Risk owner</dt><dd>{risk.risk_owner ? personName(risk.risk_owner) : '—'}</dd>
            <dt>Stream</dt><dd>{#if risk.team}<a href={`/streams/${risk.team.id}`} title="Stream page: workload, people and queue">{risk.team.name}</a>{:else}<span class="muted">No stream</span>{/if}</dd>
            <dt>Remediation owner</dt><dd>{#if risk.remediation_owner}{personName(risk.remediation_owner)}{:else}<span class="chip warn">unassigned</span>{/if}</dd>
            <dt>Due date</dt><dd class:late={risk.is_overdue}>{fmtDate(risk.due_date)} {#if risk.days_to_due !== null}<span class="muted small">({relDays(risk.days_to_due)})</span>{/if}</dd>
            <dt>Source</dt><dd>{risk.source_ref || '—'}</dd>
            <dt>Raised</dt><dd>{fmtDateTime(risk.created_at)}</dd>
            <dt>Last updated</dt><dd>{fmtDateTime(risk.updated_at)} <span class="muted small">by {risk.updated_by}</span></dd>
            {#if risk.closed_at}<dt>Closed</dt><dd>{fmtDateTime(risk.closed_at)}</dd>{/if}
          </dl></div>
        </div>
      </div>
    </div>
  {/if}
</div>

{#if decision && risk?.pending_approval}
  <Modal title={decision.kind === 'approve' ? 'Approve request' : 'Reject request'} onclose={() => (decision = null)} width={480}>
    <p class="muted small">{personName(risk.pending_approval.requested_by)} asked to move {risk.risk_key} to <b>{stat(risk.pending_approval.to_status)?.label}</b>{#if risk.pending_approval.expires_on} until {fmtDate(risk.pending_approval.expires_on)}{/if}.</p>
    <label class="field">{decision.kind === 'approve' ? 'Note (optional)' : 'Why not?'}{#if decision.kind === 'reject'} <span class="req">*</span>{/if}
      <textarea bind:value={decision.note} rows="3" class:invalid={!!decision.err}
        placeholder={decision.kind === 'approve' ? 'Conditions, follow-ups…' : 'What needs to change first'}></textarea>
      {#if decision.err}<span class="field-error">{decision.err}</span>{/if}</label>
    {#snippet footer()}
      <button class="btn" onclick={() => (decision = null)}>Cancel</button>
      <button class="btn primary" disabled={decBusy} onclick={decide}>{decBusy ? 'Saving…' : decision!.kind === 'approve' ? 'Approve' : 'Reject'}</button>
    {/snippet}
  </Modal>
{/if}

{#if tr && needsDialog(tr)}
  <Modal title={tr.label} onclose={() => (tr = null)} width={560}>
    <p class="muted small">Moves {risk?.risk_key} from <b>{stat(risk?.status_code)?.label}</b> to <b>{stat(tr.to_status)?.label}</b>{#if tr.requires_approval}&nbsp;once a second person approves{/if}.</p>
    {#if tr.requires_approval}
      <div class="field">
        <span>Approver <span class="req">*</span> <span class="muted small">· anyone allowed to take this step, except you</span></span>
        <Select bind:value={trApprover} options={approvers} placeholder={approversLoading ? 'Loading approvers…' : approvers.length ? 'Choose who approves…' : 'No one else can approve this step — ask an admin'}
          label="Approver" />
        {#if trErr.approver}<span class="field-error">{trErr.approver}</span>{/if}
      </div>
    {/if}
    {#if tr.requires_expiry}
      <div class="field">
        <span>{tr.requires_approval ? 'Accepted until' : 'Until'} <span class="req">*</span> <span class="muted small">· then it comes back for review automatically</span></span>
        <div class="row wrap">
          <span style="display:block;width:180px;margin-top:6px"><DatePicker bind:value={trExpires} min={plusDays(1)} max={plusDays(730)} label="End date" invalid={!!trErr.expires_on} /></span>
          {#each [[30, '30 days'], [90, '3 months'], [180, '6 months'], [365, '1 year']] as [n, l]}
            <button type="button" class="btn sm ghost" class:on={trExpires === plusDays(n as number)} onclick={() => (trExpires = plusDays(n as number))}>{l}</button>
          {/each}
        </div>
        {#if trErr.expires_on}<span class="field-error">{trErr.expires_on}</span>{/if}
      </div>
    {/if}
    {#if tr.requires_reason}
      <label class="field">Reason <span class="req">*</span>
        <textarea bind:value={trReason} rows="3" class:invalid={!!trErr.reason}></textarea>
        {#if trErr.reason}<span class="field-error">{trErr.reason}</span>{/if}</label>
    {/if}
    {#if tr.requires_evidence && risk}
      <div class="tr-ev" class:invalid={!!trErr.evidence}>
        {#key `tr-${risk.id}-${tr.to_status}`}
          <EvidencePanel
            riskId={risk.id}
            compact
            required
            deferSave
            bind:pendingLinks={trPendingLinks}
          />
        {/key}
        <label class="field" style="margin-top:10px">
          <span class="muted small">Optional note</span>
          <textarea bind:value={trEvidence} rows="2" placeholder="Short note if you are not attaching links or files…"
            class:invalid={!!trErr.evidence}></textarea>
        </label>
        {#if trErr.evidence}<span class="field-error">{trErr.evidence}</span>{/if}
      </div>
    {/if}
    {#snippet footer()}
      <button class="btn" onclick={() => (tr = null)}>Cancel</button>
      <button class="btn primary" disabled={trBusy || (tr!.requires_approval && !trApprover)} onclick={doTransition}>
        {trBusy ? 'Saving…' : tr!.requires_approval ? 'Request approval' : tr!.label}</button>
    {/snippet}
  </Modal>
{/if}

<style>
  .back { display: inline-flex; align-items: center; gap: 4px; color: var(--text-3); margin-bottom: 10px; }
  .head { display: flex; justify-content: space-between; gap: 16px; align-items: flex-start; margin-bottom: 16px; flex-wrap: wrap; }
  .title-block { display: flex; flex-direction: column; gap: 6px; min-width: 0; flex: 1 1 480px; }
  .title-block h1 { font-size: 22px; line-height: 1.25; }
  .wrap { flex-wrap: wrap; }
  .acts { display: flex; flex-wrap: wrap; gap: 6px; justify-content: flex-end; }
  .share { position: relative; }
  .sharemenu { position: absolute; right: 0; top: calc(100% + 4px); z-index: 30; min-width: 280px; padding: 6px; background: var(--bg-elev);
    border: 1px solid var(--border-2); border-radius: var(--radius-md); box-shadow: var(--shadow-lg); }
  .sharemenu .sl { padding: 6px 8px 8px; font-size: var(--text-sm); color: var(--text-3); border-bottom: 1px solid var(--border-1); margin-bottom: 4px; overflow-wrap: anywhere; }
  .sharemenu button { display: flex; align-items: center; gap: 8px; width: 100%; padding: 7px 9px; border: 0; border-radius: var(--radius-sm); background: none; color: var(--text-1); font: inherit; font-size: var(--text-md); cursor: pointer; text-align: left; }
  .sharemenu button:hover { background: var(--row-selected); }
  .acts .dot { width: 7px; height: 7px; border-radius: 50%; background: var(--c); }
  .idot { width: 7px; height: 7px; border-radius: 50%; display: inline-block; flex: none; }
  a.chip { text-decoration: none; display: inline-flex; align-items: center; gap: 5px; }
  .layout { display: grid; grid-template-columns: minmax(0, 1fr) 320px; gap: 12px; align-items: start; }
  .col-main, .col-side { display: flex; flex-direction: column; gap: 12px; min-width: 0; }
  .narrow { max-width: 880px; }
  .prose { white-space: pre-wrap; color: var(--text-1); font-size: var(--text-base); }
  .kv { display: grid; grid-template-columns: 160px 1fr; gap: 8px 12px; margin: 0; font-size: var(--text-md); }
  .kv.one { grid-template-columns: 130px 1fr; }
  .kv dt { color: var(--text-3); }
  .kv dd { margin: 0; overflow-wrap: anywhere; }
  .late { color: var(--error); }
  .apps { display: flex; flex-direction: column; gap: 6px; }
  .app { display: flex; flex-direction: column; gap: 2px; padding: 8px; border-radius: var(--radius-sm); border: 1px solid var(--border-1); color: var(--text-1); text-decoration: none; }
  .app:hover { border-color: var(--border-3); text-decoration: none; }
  .app .chip { margin-left: 6px; }
  .tabs { display: flex; gap: 2px; padding: 8px 8px 0; border-bottom: 1px solid var(--border-1); }
  .tabs button { display: flex; align-items: center; gap: 6px; padding: 8px 12px; border: 0; border-bottom: 2px solid transparent; background: none; color: var(--text-3); font: inherit; font-size: var(--text-md); font-weight: 500; cursor: pointer; }
  .tabs button.on { color: var(--text-1); border-bottom-color: var(--accent); }
  .timeline { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; }
  .timeline li { position: relative; padding: 0 0 14px 18px; border-left: 1px solid var(--border-2); margin-left: 4px; font-size: var(--text-md); }
  .timeline li::before { content: ''; position: absolute; left: -5px; top: 4px; width: 9px; height: 9px; border-radius: 50%; background: var(--bg-1); border: 2px solid var(--accent); }
  .chg { margin-top: 3px; color: var(--text-2); }
  .chg .f { color: var(--text-3); margin-right: 6px; }
  .chg .old { text-decoration: line-through; color: var(--text-4); }
  .chg .new { color: var(--text-1); font-weight: 500; }
  .reason { margin-top: 4px; color: var(--text-2); font-style: italic; }
  .compose { display: flex; gap: 8px; align-items: flex-end; margin-bottom: 14px; }
  .compose textarea { flex: 1; min-height: 52px; }
  .comment { padding: 10px 0; border-top: 1px solid var(--border-1); }
  .comment .who { display: flex; gap: 6px; align-items: center; font-size: var(--text-md); margin-bottom: 4px; }
  .comment .who .del { margin-left: auto; height: 22px; padding: 0 6px; }
  .following { color: var(--accent); }
  .approval { display: flex; gap: 12px; align-items: flex-start; padding: 12px 14px; margin: -4px 0 14px; border-radius: var(--radius-md);
    background: color-mix(in srgb, #d97706 9%, var(--bg-1)); border: 1px solid color-mix(in srgb, #d97706 35%, transparent); color: var(--text-1); }
  .approval :global(svg) { color: #b45309; flex: none; margin-top: 2px; }
  .ap-text { display: flex; flex-direction: column; gap: 3px; flex: 1; min-width: 0; }
  .reason-q { font-style: italic; color: var(--text-2); }
  .ap-acts { display: flex; gap: 6px; flex-wrap: wrap; }
  .scores { display: flex; flex-direction: column; gap: 10px; }
  .score-row { display: grid; grid-template-columns: 1fr auto; gap: 2px 8px; align-items: center; }
  .score-row .li { grid-column: 1 / -1; }
  .linkish { border: 0; background: none; padding: 0; color: var(--accent); font: inherit; cursor: pointer; }
  .acc { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; font-size: var(--text-md); padding-top: 8px; border-top: 1px solid var(--border-1); }
  .acc.soon { color: #b45309; }
  .btn.on { background: var(--row-selected); }
  :global(.modal) .field + .field, :global(.modal) .field + label.field { margin-top: 10px; }
  .tr-ev { margin-top: 12px; padding-top: 10px; border-top: 1px solid var(--border-1); }
  .tr-ev.invalid { outline: 1px solid color-mix(in srgb, var(--error) 50%, transparent); border-radius: var(--radius-md); padding: 8px; }
  @media (max-width: 1000px) { .layout { grid-template-columns: 1fr; } }
</style>

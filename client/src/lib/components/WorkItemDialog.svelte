<script lang="ts">
  import DatePicker from './DatePicker.svelte';
  // One prioritised item: what it is, its history, and the next action for
  // whoever is looking (SWCI lead reports, risk lead signs off or verifies).
  import { api, ApiError } from '$lib/api';
  import Icon from './Icon.svelte';
  import Modal from './Modal.svelte';
  import Select from './Select.svelte';
  import { askConfirm } from '$lib/confirm.svelte';
  import { ago, fmtDate, fmtDateTime, relDays } from '$lib/format';
  import { people, personName } from '$lib/session.svelte';
  import { toast } from '$lib/toast.svelte';
  import { isoIn, leadOptions, needsComment, REPORT, REPORTED, stage, WORK, type WorkDetail } from '$lib/work';

  let { id, onclose, onchanged }: { id: number; onclose: () => void; onchanged: () => void } = $props();
  let d = $state<WorkDetail | null>(null);
  let error = $state('');
  let status = $state('');
  let comment = $state('');
  let due = $state('');
  let lead = $state<string | null>(null);
  let editing = $state(false);
  let note = $state('');
  let errs = $state<Record<string, string>>({});
  let busy = $state(false);

  function take(x: WorkDetail) {
    const have = new Set(people.items.map((p) => p.user_id.toLowerCase()));
    const add = Object.entries(x.names ?? {}).filter(([u]) => !have.has(u)).map(([user_id, display_name]) => ({ user_id, display_name }));
    if (add.length) people.items = [...people.items, ...add];
    d = x; status = x.status === 'verify' ? x.reported_status ?? 'completed' : x.status; due = x.due_date; lead = x.assignee; note = x.note ?? ''; }
  async function load() {
    try { take(await api.get<WorkDetail>(`/api/v1/work/items/${id}`)); error = ''; }
    catch (e) { error = (e as Error).message; }
  }
  $effect(() => { void id; d = null; allFields = allPast = false; load(); });

  async function act(fn: () => Promise<WorkDetail | void>, msg: string, close = false) {
    busy = true; errs = {};
    try {
      const r = await fn();
      toast(msg, 'ok', 2500); comment = ''; editing = false;
      onchanged();
      if (r && !close) take(r); else onclose();
    } catch (e) {
      if (e instanceof ApiError) {
        errs = e.fieldErrors;
        if (!Object.keys(errs).length) toast(e.message, 'error', 5000);
        if (e.status === 409) load();
      } else toast(String(e), 'error');
    } finally { busy = false; }
  }
  const url = $derived(`/api/v1/work/items/${id}`);
  const report = () => act(() => api.post<WorkDetail>(url + '/report', { version: d!.version, status, comment: comment || undefined }),
    REPORTED.includes(status) && status !== d!.status && status !== d!.reported_status ? (d!.kind === 'item' ? 'Sent to the Risk team to verify' : 'Sent to the risk lead for sign-off') : 'Saved');
  // The Risk team: chase the SWCI lead (in-app and email); put back to Verify an item closed externally by mistake.
  let chaseNote = $state('');
  const chase = () => act(async () => { const r = await api.post<{ done: number[]; failed: { error: string }[]; emailed: string[] }>('/api/v1/work/chase', { items: [d!.id], note: chaseNote || undefined });
    if (!r.done.length) throw new ApiError(409, 'conflict', r.failed[0]?.error ?? 'Not chased', null, null); chaseNote = ''; return api.get<WorkDetail>(url); }, 'Chased: the SWCI lead is told by email and in Lego');
  let undoing = $state(false);
  const undo = () => act(() => api.post<WorkDetail>(url + '/undo-verify', { version: d!.version, reason: comment }), 'Back to Verify');
  const ack = (accept: boolean) => act(() => api.post<WorkDetail>(url + '/ack', { version: d!.version, accept, comment: comment || undefined }),
    accept ? 'Accepted' : 'Sent back to the risk team', !accept);
  const sign = (accept: boolean) => act(() => api.post<WorkDetail>(url + '/sign-off', { version: d!.version, accept, comment: comment || undefined }),
    accept ? (d!.kind === 'item' && d!.status !== 'closed' ? 'Accepted — verify externally' : 'Signed off') : 'Sent back',
    accept && !(d!.kind === 'item' && d!.status !== 'closed'));
  const external = (st: 'open' | 'closed') => act(() => api.post<WorkDetail>(url + '/external', { version: d!.version, status: st, note: comment || undefined }),
    st === 'closed' ? 'Closed externally: done' : 'Sent back — still open externally', true);
  const complete = () => act(() => api.post<WorkDetail>(url + '/complete', { version: d!.version, comment: comment || undefined }), 'Marked complete', true);
  const save = () => act(() => api.patch<WorkDetail>(url, { version: d!.version, due_date: due, note, ...(lead && lead !== d!.assignee ? { assignee: lead } : {}) }), 'Saved');
  async function withdraw() {
    if (!await askConfirm({ title: 'Remove from priorities', message: `Remove ${d!.label} from ${d!.application.swci}'s priorities?`,
      detail: 'The risk or row itself is not changed. SWCI leads stop seeing it here.', tone: 'warn', confirmLabel: 'Remove' })) return;
    act(() => api.post<void>(url + '/withdraw', { version: d!.version, comment: comment || undefined }), 'Removed', true);
  }
  const ACT: Record<string, string> = { assigned: 'prioritised it', status: 'set it to', comment: 'commented', changed: 'changed it', signed_off: 'signed it off',
    accepted: 'accepted it', sent_back: 'sent it back', withdrawn: 'removed it', emailed: 'emailed the SWCI', alerted: 'sent an alert',
    external_open: 'found it still open externally', external_closed: 'confirmed external closed', completed: 'marked it complete',
    chased: 'chased the SWCI lead', verify_undone: 'put it back to Verify', escalated: 'escalated it to the stream leads' };
  // Where it is in its life: item rows also go through the external check.
  // Initiative rows: the SWCI lead's report goes straight to the Risk team's external check. Risks: a lead signs off.
  const STEPS = $derived(d?.kind === 'item' ? ['Prioritised', 'In progress', 'Verify', 'Done'] : ['Prioritised', 'In progress', 'Sign-off', 'Done']);
  const at = $derived(!d ? 0 : d.state === 'done' ? STEPS.length - 1 : d.status === 'verify' || REPORTED.includes(d.status) ? 2 : d.status === 'assigned' ? 0 : 1);
  const ICON: Record<string, string> = { assigned: 'flag', status: 'refresh', comment: 'message', changed: 'edit', signed_off: 'check', accepted: 'check', sent_back: 'arrowLeft', withdrawn: 'x', emailed: 'mail', alerted: 'bell', external_open: 'alert', external_closed: 'check', completed: 'check', chased: 'bell', verify_undone: 'arrowLeft', escalated: 'alert' };
  const TONE: Record<string, string> = { assigned: '#4f6bed', accepted: '#1f8a5b', signed_off: '#1f8a5b', completed: '#1f8a5b', external_closed: '#1f8a5b', sent_back: '#c4501c', external_open: '#c4501c', withdrawn: '#c4501c', alerted: '#a86b00', emailed: '#17739f', chased: '#a86b00', verify_undone: '#c4501c', escalated: '#c4501c' };
  const RI: Record<string, string> = { assigned: 'clock', in_progress: 'refresh', blocked: 'alert', completed: 'check', affirmed: 'shield', closed: 'x' };
  const left = $derived(d ? Math.round((Date.parse(d.due_date) - Date.parse(isoIn(0))) / 864e5) : 0);
  const FIELDS = 8, PAST = 4;
  let allFields = $state(false);
  let allPast = $state(false);
  // Ctrl+Enter sends, where there is one obvious thing to send.
  const canReport = $derived(!!d && !busy && !(status === d.status && !comment.trim()) && !(needsComment(status) && !comment.trim()));
  const key = (e: KeyboardEvent, fn: () => void, ok: boolean) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey) && ok) { e.preventDefault(); fn(); } };
  const waiting = $derived(!!d && d.state === 'open' && (REPORTED.includes(d.status) || d.status === 'verify'));
  const who = (u: string) => (u.startsWith('system') ? 'Lego' : personName(u));

  // Comments: talk about the item, apart from its history. @login tells that person.
  const history = $derived(d ? d.updates.filter((u) => u.action !== 'discussed') : []);
  const talk = $derived(d ? d.updates.filter((u) => u.action === 'discussed').reverse() : []);
  let said = $state('');
  let talkEl = $state<HTMLTextAreaElement | null>(null);
  let q = $state<string | null>(null);
  let hi = $state(0);
  const hits = $derived(q === null || !d ? [] : (d.mentionable ?? []).filter((m) => m.user_id.includes(q!.toLowerCase()) || m.display_name.toLowerCase().includes(q!.toLowerCase())).slice(0, 6));
  function typed() {
    const before = talkEl ? said.slice(0, talkEl.selectionStart) : said;
    const m = /(?:^|\s)@([\w.\-]*)$/.exec(before);
    q = m ? m[1] : null; hi = 0;
  }
  function mention(user: string) {
    if (!talkEl) return;
    const at = talkEl.selectionStart, before = said.slice(0, at).replace(/@([\w.\-]*)$/, `@${user} `);
    said = before + said.slice(at); q = null;
    requestAnimationFrame(() => { talkEl?.focus(); talkEl?.setSelectionRange(before.length, before.length); });
  }
  function talkKey(e: KeyboardEvent) {
    if (hits.length) {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); hi = (hi + (e.key === 'ArrowDown' ? 1 : hits.length - 1)) % hits.length; return; }
      if (e.key === 'Enter' || e.key === 'Tab') { e.preventDefault(); mention(hits[hi].user_id); return; }
      if (e.key === 'Escape') { e.stopPropagation(); q = null; return; }
    }
    key(e, post, !!said.trim() && !busy);
  }
  async function post() {
    busy = true; errs = {};
    try { take(await api.post<WorkDetail>(url + '/comments', { body: said })); said = ''; q = null; onchanged(); }
    catch (e) { if (e instanceof ApiError) { errs = e.fieldErrors; if (!errs.body) toast(e.message, 'error', 5000); } else toast(String(e), 'error'); }
    finally { busy = false; }
  }
  const nameOf = (login: string) => d?.mentionable?.find((m) => m.user_id === login.toLowerCase())?.display_name;
  const parts = (text: string) => text.split(/((?:^|(?<=\s))@[\w.\-]+)/).filter(Boolean);
</script>

{#snippet say(placeholder: string, rows = 2, max = 2000, bad = false)}
  <textarea bind:value={comment} {rows} maxlength={max} {placeholder} aria-label="Comment" class:invalid={bad}></textarea>
{/snippet}

<Modal title={d ? `${d.application.swci} · ${d.label}` : 'Prioritised item'} {onclose} width={920}>
  {#if error}<div class="empty"><strong>Not available</strong>{error}</div>
  {:else if !d}<div class="skeleton" style="height:200px"></div>
  {:else}
    <div class="top"><h3>{d.subject?.title ?? d.title}</h3>
      {#if d.can_manage && d.state === 'open' && !editing}<button class="lk" onclick={() => (editing = true)}><Icon name="edit" size={13} />Date, lead and note</button>{/if}
      {#if d.subject?.href}<a class="lk" href={d.subject.href}>Open {d.kind === 'risk' ? 'risk' : 'initiative'}<Icon name="external" size={13} /></a>{/if}</div>
    <div class="meta">
      <span class="pill" style="--c:{d.state === 'done' ? '#1f8a5b' : WORK[d.status]?.color}"><i></i>{stage(d)}</span>
      <span class:late={d.overdue}><Icon name="clock" size={13} />{d.state === 'done' ? 'Was due' : 'Due'} <b>{fmtDate(d.due_date)}</b>{d.state === 'done' ? '' : `, ${relDays(left)}`}</span>
      <span title="Prioritised by {personName(d.assigned_by)}, {ago(d.assigned_at)}"><Icon name="user" size={13} /><b>{d.assignee ? personName(d.assignee) : 'All SWCI leads'}</b>, from {personName(d.assigned_by)} {ago(d.assigned_at)}</span>
      {#if d.external_status}<span class="ext" class:open={d.external_status === 'open'}>External {d.external_status}</span>{/if}
    </div>
    <ol class="steps" class:stuck={d.status === 'blocked' && d.state === 'open'}>{#each STEPS as x, i}<li class:past={i < at || d.state === 'done'} class:now={i === at && d.state !== 'done'} aria-current={i === at ? 'step' : undefined}><i></i><span>{i === 1 && i === at && d.status === 'blocked' ? 'Blocked' : x}</span></li>{/each}</ol>

    <div class="cols"><div class="main">
      {#if d.note && !editing}<p class="note"><Icon name="message" size={13} /><span>{d.note}</span></p>{/if}
      {#if d.external_note}<p class="note"><Icon name="eye" size={13} /><span>External: {d.external_note}{#if d.external_checked_by}<small> {personName(d.external_checked_by)}{d.external_checked_at ? `, ${ago(d.external_checked_at)}` : ''}</small>{/if}</span></p>{/if}

      {#if editing}
        <div class="box two">
          <label class="field">Due<span class="dtp"><DatePicker bind:value={due} min={isoIn(0)} clearable={false} label="Due" invalid={!!errs.due_date} /></span>{#if errs.due_date}<span class="field-error">{errs.due_date}</span>{/if}</label>
          <div class="field">SWCI lead<div class="dtp"><Select bind:value={lead} options={leadOptions(d.leads, d.assignee)} placeholder={d.leads.length ? 'All SWCI leads' : 'No lead yet'} disabled={!d.leads.length} label="SWCI lead" invalid={!!errs.assignee} /></div>{#if errs.assignee}<span class="field-error">{errs.assignee}</span>{/if}</div>
          <label class="field wide">Note for the SWCI leads<input bind:value={note} maxlength="1000" /></label>
          <div class="act wide"><button class="btn sm danger" onclick={withdraw}>Remove from priorities</button><span></span><button class="btn sm" onclick={() => { editing = false; take(d!); }}>Cancel</button><button class="btn sm primary" disabled={busy} onclick={save}>Save</button></div>
        </div>
      {:else if d.can_ack}
        <div class="box"><b class="ask">New from {personName(d.assigned_by)}. Will you take it on?</b>
          <div class="say" class:bad={!!errs.comment}>{@render say('Comment, needed to send it back')}<div class="act"><span>{#if errs.comment}<em>{errs.comment}</em>{/if}</span><button class="btn sm" disabled={busy} title="It leaves your list until the risk team prioritises it again" onclick={() => ack(false)}>Send back</button><button class="btn sm primary" disabled={busy} onclick={() => ack(true)}><Icon name="check" size={13} />Accept</button></div></div></div>
      {:else if d.can_sign}
        <div class="box"><b class="ask">{personName(d.status_by)} reports this as {WORK[d.status].label.toLowerCase()}</b>
          {#if d.status !== 'closed' && d.kind === 'item'}<small class="hint">Next the Risk team checks the external system and closes it there</small>{:else if d.kind === 'risk'}<small class="hint">This closes the priority only. The risk keeps its own lifecycle, evidence and approvals</small>{/if}
          <div class="say" class:bad={!!errs.comment}>{@render say('Comment, needed to send it back')}<div class="act"><span>{#if errs.comment}<em>{errs.comment}</em>{/if}</span><button class="btn sm" disabled={busy} onclick={() => sign(false)}>Send back</button><button class="btn sm primary" disabled={busy} onclick={() => sign(true)}><Icon name="check" size={13} />{d.kind === 'item' && d.status !== 'closed' ? 'Sign off to verify' : 'Sign off'}</button></div></div></div>
      {:else if d.can_verify}
        <div class="box"><b class="ask">{d.can_complete ? 'Recorded as closed externally. Mark it complete' : 'Is it closed in the external system?'}</b>
          <small class="hint">{d.can_complete ? 'Recorded before closing became one step' : 'Closed there: the item is done. Still open: it goes back to the SWCI lead with your reason'}</small>
          <div class="say" class:bad={!!errs.note || !!errs.comment}>{@render say('Ticket or note (needed if still open)', 2, 1000)}<div class="act"><span>{#if errs.note || errs.comment}<em>{errs.note || errs.comment}</em>{/if}</span><button class="btn sm" disabled={busy} onclick={() => external('open')}>Still open externally</button>{#if d.can_complete}<button class="btn sm primary" disabled={busy} onclick={complete}><Icon name="check" size={13} />Mark complete</button>{:else}<button class="btn sm primary" disabled={busy} onclick={() => external('closed')}><Icon name="check" size={13} />Close externally</button>{/if}</div></div></div>
      {:else if d.can_report}
        <div class="box">
          {#if waiting}<small class="hint">{d.status === 'verify' ? 'With the Risk team to verify in the external system. You can still change it until they do' : `Waiting for a risk lead to sign off.${d.can_manage ? ' You reported it, so another lead has to.' : ''} You can still change it`}</small>{/if}
          <div class="fchips" role="radiogroup" aria-label="Status">{#each Object.entries(REPORT) as [k, x]}<button type="button" role="radio" aria-checked={status === k} class:on={status === k} style="--c:{x.color}" title={k === 'closed' ? 'Closed, not needed' : undefined} onclick={() => { status = k; errs = {}; }}>{k === 'closed' ? 'Not needed' : x.label}</button>{/each}</div>
          <!-- svelte-ignore a11y_no_static_element_interactions -->
          <div class="say" class:bad={!!errs.comment} onkeydown={(e) => key(e, report, canReport)}>{@render say(status === 'completed' ? 'What was done (optional)' : status === 'affirmed' ? 'Note for the reviewer (optional)' : status === 'blocked' ? 'What is blocking it? (required)' : status === 'closed' ? 'Why is it not needed? (required)' : 'Add a note (optional)')}<div class="act"><span>{#if errs.comment}<em>{errs.comment}</em>{:else if needsComment(status) && !comment.trim()}Say why to continue{:else if canReport}Ctrl+Enter{/if}</span><button class="btn sm primary" disabled={!canReport} onclick={report}>{busy ? 'Saving…' : REPORTED.includes(status) && status !== d.status ? status === 'affirmed' ? 'Affirm and send' : 'Send for sign-off' : status === d.status ? 'Add note' : 'Save'}</button></div></div>
        </div>
      {/if}

      {#if d.can_undo_verify}
        <div class="box"><b class="ask">Closed externally{d.external_checked_by ? ` by ${personName(d.external_checked_by)}` : ''}{d.external_checked_at ? `, ${ago(d.external_checked_at)}` : ''}</b>
          {#if d.external_note}<small class="hint">“{d.external_note}”</small>{/if}
          {#if undoing}<div class="say" class:bad={!!errs.reason}>{@render say('Why is it not verified? (required)', 2, 1000)}<div class="act"><span>{#if errs.reason}<em>{errs.reason}</em>{/if}</span><button class="btn sm" onclick={() => (undoing = false)}>Cancel</button><button class="btn sm primary" disabled={busy || !comment.trim()} onclick={undo}><Icon name="arrowLeft" size={13} />Back to Verify</button></div></div>
          {:else}<div class="act"><span></span><button class="btn sm" onclick={() => (undoing = true)} title="Closed by mistake: it goes back to the Verify queue, with your reason on record">Not verified? Put it back</button></div>{/if}
        </div>
      {/if}
      {#if d.can_chase}
        <div class="chase"><Icon name="bell" size={14} /><span>{d.chased ? `Chased ${d.chased === 1 ? 'once' : `${d.chased} times`}${d.chased_at ? `, last ${ago(d.chased_at)}` : ''}` : 'Not chased yet'}</span>
          <input bind:value={chaseNote} maxlength="1000" placeholder="Note with the chase (optional)" aria-label="Note with the chase" />
          <button class="btn sm" disabled={busy} onclick={chase} title="Email the SWCI lead and tell them in Lego; kept in the history and on the SWCI's scorecard">Chase</button></div>
      {/if}
      {#if d.subject}
        {#if d.subject.description}<p class="desc">{d.subject.description}</p>{/if}
        {#if d.subject.fields.length}<dl>{#each allFields ? d.subject.fields : d.subject.fields.slice(0, FIELDS) as x}<div title="{x.label}: {x.value}"><dt>{x.label}</dt><dd>{x.value}</dd></div>{/each}</dl>
          {#if d.subject.fields.length > FIELDS}<button class="lk more" onclick={() => (allFields = !allFields)}>{allFields ? 'Show fewer' : `All ${d.subject.fields.length} fields`}</button>{/if}{/if}
      {:else}<p class="muted small">This item is no longer on {d.application.swci} (moved, archived or deleted), so its details aren't shown.</p>{/if}

      <section class="talk">
        <h4>Comments<small>{talk.length || ''}</small></h4>
        {#each talk as u, i (i)}
          <div class="cm"><span class="av">{who(u.actor).slice(0, 1).toUpperCase()}</span>
            <div><span><b>{who(u.actor)}</b> <small title={fmtDateTime(u.at)}>{ago(u.at)}</small></span>
              <p>{#each parts(u.comment ?? '') as x}{#if x.startsWith('@') && nameOf(x.slice(1).replace(/[.\-]+$/, ''))}<span class="at" title={x}>@{nameOf(x.slice(1).replace(/[.\-]+$/, ''))}</span>{:else}{x}{/if}{/each}</p></div></div>
        {/each}
        <!-- svelte-ignore a11y_no_static_element_interactions -->
        <div class="say talkbox" class:bad={!!errs.body}>
          <textarea bind:this={talkEl} bind:value={said} rows="1" maxlength="2000" placeholder="Write a comment… type @ to mention someone" aria-label="Comment"
            oninput={typed} onclick={typed} onkeydown={talkKey} onblur={() => setTimeout(() => (q = null), 150)}></textarea>
          {#if hits.length}<ul class="mn" role="listbox" aria-label="People to mention">{#each hits as m, i (m.user_id)}<li role="option" aria-selected={i === hi}><button type="button" class:on={i === hi} onmousedown={(e) => { e.preventDefault(); mention(m.user_id); }}><b>{m.display_name}</b><small>@{m.user_id}</small></button></li>{/each}</ul>{/if}
          <div class="act"><span>{#if errs.body}<em>{errs.body}</em>{:else}They hear about it in Lego{said.trim() ? ' · Ctrl+Enter' : ''}{/if}</span><button class="btn sm primary" disabled={busy || !said.trim()} onclick={post}><Icon name="message" size={13} />Comment</button></div>
        </div>
      </section>
    </div>
    <aside><h4>History<small>{history.length}</small></h4>
      <ol class="hist">{#each allPast ? history : history.slice(0, PAST) as u}<li style="--c:{u.action === 'status' && u.status ? WORK[u.status]?.color : TONE[u.action] ?? '#64748b'}"><i><Icon name={u.action === 'status' && u.status ? RI[u.status] ?? 'refresh' : ICON[u.action] ?? 'edit'} size={11} /></i>
        <div><span><b>{who(u.actor)}</b> {ACT[u.action] ?? u.action}{#if u.action === 'status' && u.status}&nbsp;<b>{WORK[u.status]?.label}</b>{/if}</span> <small title={fmtDateTime(u.at)}>{ago(u.at)}</small>{#if u.comment}<p>{u.comment}</p>{/if}</div></li>{/each}</ol>
      {#if history.length > PAST}<button class="lk more" onclick={() => (allPast = !allPast)}>{allPast ? 'Show fewer' : `${history.length - PAST} earlier`}</button>{/if}</aside>
    </div>
  {/if}
</Modal>

<style>
  .top { display: flex; align-items: flex-start; gap: 6px; } h3 { flex: 1; min-width: 0; margin: 0; font-size: 16.5px; font-weight: 650; letter-spacing: -.015em; line-height: 1.35; overflow-wrap: anywhere; } .lk { flex: none; display: inline-flex; align-items: center; gap: 6px; height: 28px; padding: 0 10px; border: 0; border-radius: 999px; background: none; color: var(--text-3); font: inherit; font-size: 12.5px; font-weight: 600; text-decoration: none; cursor: pointer; } .lk:hover { background: var(--wash); color: var(--text-1); } .more { margin: 4px 0 0 -10px; }
  .meta { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 16px; margin-top: 8px; color: var(--text-3); font-size: var(--text-md); } .meta > span :global(svg) { margin-right: 5px; vertical-align: -2px; } .meta b { color: var(--text-1); font-weight: 620; } .meta :global(svg) { color: var(--text-4); } .meta .late, .meta .late b { color: var(--error); } .meta .pill { display: inline-flex; align-items: center; gap: 7px; height: 24px; padding: 0 11px; border-radius: 999px; background: color-mix(in srgb, var(--c) 13%, transparent); color: color-mix(in srgb, var(--c) 72%, var(--text-1)); font-weight: 640; } .pill i { width: 7px; height: 7px; border-radius: 50%; background: var(--c); } .ext { color: var(--success); font-weight: 600; } .ext.open { color: var(--warning); }
  .steps { display: flex; gap: 5px; margin: 14px 0 16px; padding: 0; list-style: none; } .steps li { flex: 1; min-width: 0; color: var(--text-4); font-size: 11.5px; line-height: 1.3; } .steps i { display: block; height: 5px; margin-bottom: 5px; border-radius: 999px; background: var(--wash); transition: background .25s; } .steps span { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } .steps .past i { background: #1f9d6b; } .steps .past { color: var(--text-3); } .steps .now i { background: var(--mark); } .steps .now span { color: var(--text-1); font-weight: 650; } .stuck .now i { background: #d9480f; } .stuck .now span { color: var(--blocked); }
  .cols { display: grid; grid-template-columns: minmax(0, 1fr) 236px; gap: 22px; } .main { min-width: 0; display: flex; flex-direction: column; gap: 12px; } .main > p { margin: 0; } .note { display: flex; gap: 8px; color: var(--text-2); white-space: pre-wrap; overflow-wrap: anywhere; } .note :global(svg) { flex: none; margin-top: 3px; color: var(--text-4); } .note small { color: var(--text-4); } .desc { white-space: pre-wrap; color: var(--text-2); }
  .box { display: flex; flex-direction: column; gap: 9px; padding: 12px; border-radius: 16px; background: var(--wash-2) !important; } .box.two { display: grid; grid-template-columns: 170px 1fr; gap: 10px; } .wide { grid-column: 1 / -1; } .dtp { display: block; margin-top: 4px; font-weight: 400; } .ask { font-weight: 640; } .hint { color: var(--text-4); font-size: var(--text-sm); } .ask + .hint { margin-top: -6px; } .box .fchips { gap: 5px; } .box .fchips > :global(button) { padding: 0 10px; }
  .say { border-radius: 14px; background: var(--bg-elev); box-shadow: inset 0 0 0 1px var(--chip-line); transition: box-shadow .15s; } .say:focus-within { box-shadow: inset 0 0 0 1.5px var(--mark); } .say.bad { box-shadow: inset 0 0 0 1.5px var(--error); } .say textarea { display: block; width: 100%; min-height: 42px; max-height: 220px; padding: 10px 13px 2px; border: 0 !important; border-radius: 14px; background: none !important; box-shadow: none !important; outline: 0 !important; resize: none; field-sizing: content; } .act { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; } .say .act { padding: 4px 6px 6px 13px; } .act > span { flex: 1; min-width: 0; color: var(--text-4); font-size: var(--text-sm); } .act em { font-style: normal; color: var(--error); }
  dl { display: grid; grid-template-columns: repeat(auto-fill, minmax(118px, 1fr)); gap: 9px 14px; margin: 0; padding: 0 2px; } dt { color: var(--text-4); font-size: 11.5px; line-height: 1.3; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } dd { margin: 0; font-weight: 550; line-height: 1.35; display: -webkit-box; -webkit-line-clamp: 2; line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; overflow-wrap: anywhere; }
  aside { min-width: 0; } h4 { display: flex; gap: 7px; margin: 0 0 9px; font-size: 13px; font-weight: 650; } h4 small { color: var(--text-4); font-weight: 500; font-size: inherit; } .hist { list-style: none; margin: 0; padding: 0; max-height: 360px; overflow: auto; } .hist li { position: relative; display: flex; gap: 9px; padding-bottom: 11px; font-size: var(--text-md); } .hist li:not(:last-child)::before { content: ''; position: absolute; top: 23px; bottom: 1px; left: 9.5px; width: 1px; background: var(--line-soft); } .hist i { flex: none; display: grid; place-items: center; width: 20px; height: 20px; border-radius: 50%; color: color-mix(in srgb, var(--c) 80%, var(--text-1)); background: color-mix(in srgb, var(--c) 15%, transparent); } .hist div { min-width: 0; padding-top: 1px; line-height: 1.4; } .hist b { font-weight: 620; } .hist small { color: var(--text-4); font-size: var(--text-sm); white-space: nowrap; } .hist p { margin: 2px 0 0; color: var(--text-3); white-space: pre-wrap; overflow-wrap: anywhere; }
  @media (max-width: 760px) { .top { flex-wrap: wrap; } h3 { flex-basis: 100%; } .top .lk { margin-left: -10px; } .cols { grid-template-columns: minmax(0, 1fr); gap: 18px; } .steps span { font-size: 10px; } .box.two { grid-template-columns: minmax(0, 1fr); } }
  @media (prefers-reduced-motion: reduce) { .steps i, .say { transition: none; } }
  .talk { display: flex; flex-direction: column; gap: 10px; padding-top: 12px; border-top: 1px solid var(--line-soft); } .talk h4 { margin: 0; }
  .cm { display: flex; gap: 9px; font-size: var(--text-md); } .cm .av { flex: none; display: grid; place-items: center; width: 24px; height: 24px; border-radius: 50%; background: var(--sel); color: var(--sel-fg); font-size: 11px; font-weight: 700; }
  .cm div { min-width: 0; line-height: 1.4; } .cm b { font-weight: 620; } .cm small { color: var(--text-4); font-size: var(--text-sm); } .cm p { margin: 2px 0 0; color: var(--text-2); white-space: pre-wrap; overflow-wrap: anywhere; }
  .at { padding: 0 3px; border-radius: 4px; background: color-mix(in srgb, var(--mark) 12%, transparent); color: var(--mark); font-weight: 600; }
  .talkbox { position: relative; } .mn { position: absolute; left: 8px; bottom: calc(100% - 6px); z-index: 5; min-width: 220px; margin: 0; padding: 4px; list-style: none; border: 1px solid var(--border-1); border-radius: 10px; background: var(--bg-1); box-shadow: 0 8px 24px rgba(0, 0, 0, .14); }
  .mn button { display: flex; align-items: baseline; gap: 8px; width: 100%; padding: 6px 8px; border: 0; border-radius: 7px; background: none; color: var(--text-1); font: inherit; font-size: var(--text-md); text-align: left; cursor: pointer; } .mn button.on, .mn button:hover { background: var(--wash-2); } .mn small { color: var(--text-4); font-size: var(--text-sm); }
  .chase { display: flex; align-items: center; gap: 8px; margin: 0 0 12px; padding: 8px 10px; border-radius: 12px; background: var(--wash-2); color: var(--text-2); font-size: var(--text-md); flex-wrap: wrap; } .chase :global(svg) { color: #a86b00; } .chase input { flex: 1 1 200px; min-width: 0; height: 28px; }
</style>

<script lang="ts">
  import { isRiskMember, reloadMeta, risksOn } from '$lib/session.svelte';
  import { goto } from '$app/navigation';
  import { page } from '$app/state';
  import { api, ApiError } from '$lib/api';
  import Badge from '$lib/components/Badge.svelte';
  import InitiativeForm from '$lib/components/InitiativeForm.svelte';
  import ClearData from '$lib/components/ClearData.svelte';
  import CloneChoice, { cloneBody, type CloneData } from '$lib/components/CloneChoice.svelte';
  import DataGrid from '$lib/components/DataGrid.svelte';
  import DatePicker from '$lib/components/DatePicker.svelte';
  import EmailChoice, { type Mail } from '$lib/components/EmailChoice.svelte';
  import FilterMenu from '$lib/components/FilterMenu.svelte';
  import MailPreview from '$lib/components/MailPreview.svelte';
  import InitiativeData from '$lib/components/InitiativeData.svelte';
  import Icon from '$lib/components/Icon.svelte';
  import Kpi from '$lib/components/Kpi.svelte';
  import Modal from '$lib/components/Modal.svelte';
  import Select from '$lib/components/Select.svelte';
  import { explorerHref } from '$lib/filters';
  import { fmtDate, relDays } from '$lib/format';
  import type { GridColumn } from '$lib/grid';
  import { personName, session, sev, stat } from '$lib/session.svelte';
  import { toast } from '$lib/toast.svelte';
  import type { Initiative, InitiativeLink, InitiativeRisk, Summary } from '$lib/types';

  interface AppRow { id: number; swci: string; name: string; risks: number; open_risks: number }
  interface Overview {
    initiative: Initiative;
    kpis: { total: number; open: number; closed: number; blocked: number; overdue: number; apps: number; progress_pct: number };
    summary: Summary;
    applications: AppRow[];
    risks: (InitiativeRisk & { is_open: boolean; risk_owner?: string | null })[];
  }

  const id = $derived(Number(page.params.id));
  let o = $state<Overview | null>(null);
  let error = $state<string | null>(null);
  let tick = $state(0);
  let busy = $state(false);
  let canDefine = $state(false);
  const canManage = $derived(o?.initiative.can_manage ?? canDefine);
  let riskMembers = $state<{ user_id: string; display_name: string; streams?: number[] }[]>([]);
  let cloneOpen = $state(false);
  let cloneBusy = $state(false);
  let cloneData = $state<CloneData>({ rows: false, due: 'none' });
  let clearOpen = $state(false);
  let cloneErrs = $state<Record<string, string>>({});
  let cloneForm = $state({
    name: '', note: '', priority: '2', target_date: '', color: '#e60000', owners: [] as string[],
    links: [{ label: '', url: '' }] as InitiativeLink[], stream_id: null as number | null,
  });
  const PRIORITY = [
    { value: '1', label: 'Critical' }, { value: '2', label: 'High' },
    { value: '3', label: 'Normal' }, { value: '4', label: 'Low' },
  ];

  $effect(() => {
    void id; void tick;
    o = null; error = null;
    api.get<Overview>(`/api/v1/initiatives/${id}/overview`)
      .then((r) => (o = r))
      .catch((e) => (error = e instanceof ApiError ? e.message : String(e)));
  });
  $effect(() => {
    api.get<{ can_define: boolean }>('/api/v1/schema-templates')
      .then((r) => (canDefine = r.can_define)).catch(() => {});
    api.get<{ items: { user_id: string; display_name: string; streams?: number[] }[] }>('/api/v1/risk-members')
      .then((r) => (riskMembers = r.items)).catch(() => {});
  });

  function linkRows(links?: InitiativeLink[] | null): InitiativeLink[] {
    const rows = (links ?? []).map((l) => ({ label: l.label || '', url: l.url || '' }));
    return rows.length ? rows : [{ label: '', url: '' }];
  }
  function filledLinks(rows: InitiativeLink[]): InitiativeLink[] {
    return rows.map((l) => ({ label: l.label.trim(), url: l.url.trim() })).filter((l) => l.label && l.url);
  }
  function addCloneLink() {
    cloneForm.links = [...cloneForm.links, { label: '', url: '' }];
    queueMicrotask(() => {
      const box = document.querySelector('.link-rows');
      box?.scrollTo({ top: box.scrollHeight, behavior: 'smooth' });
    });
  }
  function removeCloneLink(i: number) {
    cloneForm.links = cloneForm.links.length <= 1 ? [{ label: '', url: '' }] : cloneForm.links.filter((_, idx) => idx !== i);
  }

  function openClone() {
    if (!ini) return;
    cloneForm = {
      name: `${ini.name} (copy)`, note: ini.note || '', priority: String(ini.priority),
      target_date: '', color: ini.color || '#e60000',
      owners: ini.owners?.map((x) => x.user_id) ?? (ini.owner ? [ini.owner] : []),
      links: linkRows(ini.links), stream_id: ini.stream_id ?? null,
    };
    cloneErrs = {}; cloneData = { rows: false, due: 'none' }; email = !!session.me?.mail?.on && session.me.mail.initiative; cloneOpen = true;
  }
  let mailOpen = $state(false);
  let cleared = $state(0);
  let email = $state(false);
  async function doClone() {
    cloneBusy = true; cloneErrs = {};
    try {
      const made = await api.post<Initiative>(`/api/v1/initiatives/${id}/clone`, {
        name: cloneForm.name.trim(), note: cloneForm.note.trim() || null,
        priority: Number(cloneForm.priority), target_date: cloneForm.target_date || null,
        color: cloneForm.color, owners: cloneForm.owners, links: filledLinks(cloneForm.links), ...(session.me?.streams ? { stream_id: cloneForm.stream_id } : {}), ...cloneBody(cloneData), ...(session.me?.mail?.on ? { email } : {}),
      });
      toast(cloneData.rows ? 'Cloned with its rows' : 'Cloned, columns only');
      cloneOpen = false; await reloadMeta();
      goto(`/initiatives/${made.id}`);
    } catch (e) {
      if (e instanceof ApiError) { cloneErrs = e.fieldErrors; if (!Object.keys(cloneErrs).length) toast(e.message, 'error'); }
    } finally { cloneBusy = false; }
  }

  async function markComplete() {
    if (!ini) return;
    busy = true;
    try {
      await api.post(`/api/v1/initiatives/${id}/complete`, { version: ini.version });
      toast('Initiative marked complete');
      tick++;
    } catch (e) {
      toast(e instanceof ApiError ? e.message : String(e), 'error');
    } finally { busy = false; }
  }
  async function reopen() {
    if (!ini) return;
    busy = true;
    try {
      await api.post(`/api/v1/initiatives/${id}/reopen`, { version: ini.version });
      toast('Initiative reopened');
      tick++;
    } catch (e) {
      toast(e instanceof ApiError ? e.message : String(e), 'error');
    } finally { busy = false; }
  }

  // ?tab=risks keeps the linked-risk progress view one click (and a shareable link) away.
  const tab = $derived(page.url.searchParams.get('tab') === 'risks' ? 'risks' : 'data');
  const ini = $derived(o?.initiative);
  const k = $derived(o?.kpis);
  const drill = $derived(explorerHref({ initiative: [String(id)] }));

  const riskCols: GridColumn<Overview['risks'][number]>[] = [
    { key: 'risk_key', label: 'ID', width: 100 },
    { key: 'title', label: 'Title', width: 280 },
    { key: 'severity_code', label: 'Severity', width: 110, text: (r) => sev(r.severity_code)?.label ?? r.severity_code },
    { key: 'status_code', label: 'Status', width: 140, text: (r) => stat(r.status_code)?.label ?? r.status_code },
    { key: 'due_date', label: 'Due', width: 130, text: (r) => r.due_date ?? '' },
    { key: 'remediation_owner', label: 'Remediation', width: 140, text: (r) => personName(r.remediation_owner) },
  ];
  const appCols: GridColumn<AppRow>[] = [
    { key: 'swci', label: 'SWCI', width: 120 },
    { key: 'name', label: 'Application', width: 260 },
    { key: 'open_risks', label: 'Open', width: 80, align: 'right' },
    { key: 'risks', label: 'Total', width: 80, align: 'right' },
  ];

  function targetLabel(d: string | null | undefined) {
    if (!d) return null;
    return new Date(d + 'T00:00:00').toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' });
  }
</script>

<div class="page">
  <a class="small back" href="/initiatives"><Icon name="arrowLeft" size={13} />Initiatives</a>

  {#if error}
    <div class="card empty"><strong>Initiative not available</strong>{error}</div>
  {:else if !o || !ini || !k}
    <div class="skeleton" style="height:32px;width:40%;margin:10px 0 16px"></div>
    <div class="skeleton" style="height:120px;margin-bottom:12px"></div>
    <div class="skeleton" style="height:280px"></div>
  {:else}
    <div class="page-head">
      <div>
        <div class="eyebrow">
          <i class="dot" style="background:{ini.color}"></i>
          <span class="pri p{ini.priority}">{ini.priority_label}</span>
          <span class="st-pill" class:open={ini.status !== 'complete'} class:closed={ini.status === 'complete'}>
            {ini.status === 'complete' ? 'Closed' : 'Open'}
          </span>
          {#if ini.mine}<span class="chip mine">Yours</span>{/if}
          {#if ini.owners?.length}
            <span class="target"><Icon name="user" size={12} />{ini.owners.map((o) => o.display_name || personName(o.user_id) || o.user_id).join(', ')}</span>
          {:else if ini.owner_name || ini.owner}
            <span class="target"><Icon name="user" size={12} />{ini.owner_name || personName(ini.owner) || ini.owner}</span>
          {/if}
          {#if ini.target_date}<span class="target"><Icon name="clock" size={12} />Target {targetLabel(ini.target_date)}</span>{/if}
        </div>
        <h1>{ini.name}</h1>
        {#if ini.note}<p class="note">{ini.note}</p>{/if}
        {#if ini.links?.length}
          <div class="links">
            {#each ini.links as l}
              <a class="lnk" href={l.url} target="_blank" rel="noopener noreferrer" title={l.url}>
                <Icon name="external" size={12} />{l.label}
              </a>
            {/each}
          </div>
        {/if}
      </div>
      <div class="head-actions">
        {#if ini.status !== 'complete' && ini.can_complete}
          <button class="btn primary sm" disabled={busy} onclick={markComplete}><Icon name="check" size={13} />Mark complete</button>
        {:else if ini.status !== 'complete' && ini.complete_blocked_reason}
          <button class="btn sm" disabled title={ini.complete_blocked_reason}>Mark complete</button>
        {/if}
        {#if ini.status === 'complete' && !isRiskMember()}
          <button class="btn sm" disabled={busy} onclick={reopen}>Reopen</button>
        {/if}
        {#if canManage && ini.owners?.length}<button class="btn sm" onclick={() => (mailOpen = true)} title="Preview and send the email to the people assigned"><Icon name="message" size={13} />Email assignees</button>{/if}
        {#if canManage}
          <button class="btn sm" onclick={openClone} title="New initiative with the same columns, with or without the rows"><Icon name="layers" size={13} />Clone</button>
          <button class="btn sm" onclick={() => (clearOpen = true)} title="Delete the rows; columns and settings stay"><Icon name="trash" size={13} />Clear data</button>
        {/if}
        {#if risksOn() || ini.status !== 'complete'}<a class="btn sm" href={risksOn() ? drill : `/explorer?ini=${id}`}>Open in Explorer</a>{/if}
      </div>
    </div>

    {#if risksOn()}<div class="tabs">
      <a href="/initiatives/{id}" class:on={tab === 'data'} data-sveltekit-replacestate data-sveltekit-noscroll>Data</a>
      <a href="/initiatives/{id}?tab=risks" class:on={tab === 'risks'} data-sveltekit-replacestate data-sveltekit-noscroll>Linked risks <span class="muted">{k.total}</span></a>
    </div>{/if}

    {#if tab === 'data' || !risksOn()}
      {#key cleared}<InitiativeData {id} name={ini.name} code={ini.code} />{/key}
    {:else}
    <div class="progress card">
      <div class="prog-copy">
        <strong>{k.progress_pct}% remediated</strong>
        <span class="muted">{k.closed} closed · {k.open} still open{#if k.blocked} · {k.blocked} blocked{/if}</span>
      </div>
      <div class="bar" aria-hidden="true"><span style="width:{k.progress_pct}%"></span></div>
    </div>

    <div class="kpis">
      <Kpi label="Risks" value={k.total} href={drill} />
      <Kpi label="Open" value={k.open} href={explorerHref({ initiative: [String(id)], open: 'true' })} />
      <Kpi label="Blocked" value={k.blocked} tone={k.blocked ? 'warn' : undefined}
        href={explorerHref({ initiative: [String(id)], status: ['BLOCKED'] })} />
      <Kpi label="Overdue" value={k.overdue} tone={k.overdue ? 'danger' : undefined}
        href={explorerHref({ initiative: [String(id)], overdue: 'true' })} />
      <Kpi label="Applications" value={k.apps} />
      <Kpi label="Closed" value={k.closed} tone="ok" />
    </div>

    <div class="status-row">
      {#each o.summary.by_status ?? [] as b}
        <div class="stat-chip" style="--c:{b.color || 'var(--text-4)'}">
          <b>{b.count}</b>
          <span>{b.label}</span>
        </div>
      {/each}
    </div>

    <div class="grid2">
      <div class="card">
        <div class="card-head"><h3>Applications (SWCIs)</h3><span class="muted small">{o.applications.length}</span></div>
        {#if !o.applications.length}
          <div class="empty pad"><p class="muted">No applications yet — attach this initiative on risks that have SWCIs.</p></div>
        {:else}
          <DataGrid rows={o.applications} columns={appCols} rowKey={(a) => a.id}
            onrowopen={(a) => goto(`/applications/${a.id}`)} height="320px" storageKey={`ini-${id}-apps`} exportName={`initiative-${ini.code}-apps`}>
            {#snippet cell(a: AppRow, c: GridColumn<AppRow>)}
              {#if c.key === 'swci'}<span class="mono">{a.swci}</span>
              {:else if c.key === 'name'}{a.name}
              {:else if c.key === 'open_risks'}<b class:od={a.open_risks > 0}>{a.open_risks}</b>
              {:else if c.key === 'risks'}{a.risks}{/if}
            {/snippet}
          </DataGrid>
        {/if}
      </div>

      <div class="card">
        <div class="card-head"><h3>Severity (open mix)</h3></div>
        <div class="sev-list">
          {#each (o.summary.by_severity ?? []).filter((b) => b.count) as b}
            <div class="sev">
              <span class="sw" style="background:{b.color}"></span>
              <span class="l">{b.label}</span>
              <b>{b.count}</b>
            </div>
          {:else}
            <p class="muted pad">No open risks in severity mix.</p>
          {/each}
        </div>
      </div>
    </div>

    <div class="card" style="margin-top:12px">
      <div class="card-head">
        <h3>Risks on this initiative</h3>
        <span class="muted small">{o.risks.length}{#if o.risks.length >= 500}+{/if}</span>
      </div>
      {#if !o.risks.length}
        <div class="empty pad">
          <p class="muted">Tag risks from Edit risk → Focused initiatives.</p>
        </div>
      {:else}
        <DataGrid rows={o.risks} columns={riskCols} rowKey={(r) => r.id}
          onrowopen={(r) => goto(`/risks/${r.id}`)} height="420px" storageKey={`ini-${id}-risks`} exportName={`initiative-${ini.code}-risks`}>
          {#snippet cell(r: Overview['risks'][number], c: GridColumn<Overview['risks'][number]>)}
            {#if c.key === 'risk_key'}<span class="mono">{r.risk_key}</span>
            {:else if c.key === 'title'}<span class="title" class:dim={!r.is_open}>{r.title}</span>
            {:else if c.key === 'severity_code'}<Badge kind="severity" code={r.severity_code} />
            {:else if c.key === 'status_code'}<Badge kind="status" code={r.status_code} />
            {:else if c.key === 'due_date'}
              {#if r.due_date}
                <span class:od={r.is_overdue}>{fmtDate(r.due_date)}{#if r.days_to_due != null} · {relDays(r.days_to_due)}{/if}</span>
              {:else}<span class="muted">—</span>{/if}
            {:else if c.key === 'remediation_owner'}{personName(r.remediation_owner) || '—'}
            {/if}
          {/snippet}
        </DataGrid>
      {/if}
    </div>
    {/if}
  {/if}
</div>

{#if cloneOpen && ini}
  <Modal title="Clone {ini.name}" onclose={() => (cloneOpen = false)} width={900}>
    <InitiativeForm bind:f={cloneForm} errs={cloneErrs} people={riskMembers} added={cloneForm.owners} bind:email draft={() => api.post('/api/v1/initiatives/email/draft', { name: cloneForm.name.trim(),
      note: cloneForm.note.trim() || null, priority: Number(cloneForm.priority), target_date: cloneForm.target_date || null, owners: cloneForm.owners, links: filledLinks(cloneForm.links) }) as Promise<Mail>} top={cloneTop} />
    {#snippet footer()}
      <button class="btn" onclick={() => (cloneOpen = false)}>Cancel</button>
      <button class="btn primary" disabled={cloneBusy || !cloneForm.name.trim()} onclick={doClone}>{cloneBusy ? 'Cloning…' : 'Clone'}</button>
    {/snippet}
  </Modal>
{/if}

{#if clearOpen && ini}<ClearData {id} name={ini.name} onclose={() => (clearOpen = false)} ondone={() => { clearOpen = false; cleared++; tick++; reloadMeta(); }} />{/if}
{#if mailOpen && ini}<MailPreview title="Email assignees · {ini.name}" load={(message) => api.post(`/api/v1/initiatives/${id}/email/preview`, { message: message || undefined })}
  send={(message, to) => api.post(`/api/v1/initiatives/${id}/email/send`, { message: message || undefined, confirm_recipients: to })} onclose={() => (mailOpen = false)} />{/if}

{#snippet cloneTop()}<CloneChoice {id} bind:value={cloneData} />{/snippet}

<style>
  .back { display: inline-flex; align-items: center; gap: 4px; color: var(--text-3); margin-bottom: 10px; }
  .form { display: flex; flex-direction: column; gap: 12px; }
  .hint { margin: 0; font-size: var(--text-sm); color: var(--text-3); }
  .two { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
  .dtp { display: block; margin-top: 6px; font-weight: 400; }
  .mt { margin-top: 6px; }
  .page-head { display: flex; justify-content: space-between; gap: 12px; align-items: flex-start; flex-wrap: wrap; margin-bottom: 14px; }
  .head-actions { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
  .eyebrow { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-bottom: 6px; }
  .dot { width: 8px; height: 8px; border-radius: 50%; }
  .pri {
    font-size: 10px; font-weight: 700; letter-spacing: 0.04em; text-transform: uppercase;
    padding: 2px 6px; border-radius: 999px; background: var(--bg-3); color: var(--text-3);
  }
  .pri.p1 { background: var(--error-soft); color: var(--error); }
  .pri.p2 { background: var(--due-soft); color: var(--due); }
  .target { display: inline-flex; align-items: center; gap: 4px; font-size: var(--text-sm); color: var(--text-3); font-weight: 600; }
  .st-pill {
    font-size: 10px; font-weight: 700; letter-spacing: 0.04em; text-transform: uppercase;
    padding: 3px 8px; border-radius: 999px;
  }
  .st-pill.open { background: color-mix(in srgb, #2563eb 14%, transparent); color: #2563eb; }
  .st-pill.closed { background: var(--success-soft); color: var(--success); }
  .chip.mine {
    background: color-mix(in srgb, var(--accent, var(--accent-strong)) 14%, transparent);
    color: var(--accent-muted); font-weight: 700; border-color: transparent;
  }
  .note { margin: 6px 0 0; color: var(--text-3); font-size: var(--text-md); max-width: 640px; white-space: pre-wrap; }
  .links { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
  .lnk {
    display: inline-flex; align-items: center; gap: 4px; padding: 3px 9px; border-radius: 999px;
    font-size: var(--text-sm); font-weight: 600; color: var(--accent-muted);
    background: color-mix(in srgb, var(--accent) 10%, transparent); text-decoration: none;
  }
  .lnk:hover { text-decoration: underline; }
  .tabs { display: flex; gap: 2px; border-bottom: 1px solid var(--border-1); margin-bottom: 12px; }
  .tabs a { padding: 8px 12px; border-bottom: 2px solid transparent; color: var(--text-3); font-size: var(--text-md); font-weight: 500; text-decoration: none; }
  .tabs a.on { color: var(--text-1); border-bottom-color: var(--accent); }
  .progress { padding: 12px 14px; margin-bottom: 12px; }
  .prog-copy { display: flex; justify-content: space-between; gap: 10px; flex-wrap: wrap; margin-bottom: 8px; font-size: var(--text-sm); }
  .bar { height: 6px; border-radius: 999px; background: var(--bg-3); overflow: hidden; }
  .bar span { display: block; height: 100%; background: var(--success); border-radius: 999px; }
  .kpis { display: grid; grid-template-columns: repeat(auto-fill, minmax(140px, 1fr)); gap: 10px; margin-bottom: 12px; }
  .status-row { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 12px; }
  .stat-chip {
    display: flex; align-items: baseline; gap: 6px; padding: 6px 10px; border-radius: var(--radius-sm);
    border: 1px solid var(--border-1); background: var(--bg-1); font-size: var(--text-sm);
  }
  .stat-chip b { color: var(--c); font-variant-numeric: tabular-nums; }
  .stat-chip span { color: var(--text-3); }
  .grid2 { display: grid; grid-template-columns: 1.4fr 1fr; gap: 12px; align-items: start; }
  .card-head { display: flex; justify-content: space-between; align-items: center; padding: 12px 14px 0; }
  .card-head h3 { margin: 0; font-size: var(--text-base); }
  .pad { padding: 16px; }
  .sev-list { padding: 10px 14px 14px; display: flex; flex-direction: column; gap: 6px; }
  .sev { display: flex; align-items: center; gap: 8px; font-size: var(--text-md); }
  .sev .sw { width: 8px; height: 8px; border-radius: 50%; flex: none; }
  .sev .l { flex: 1; color: var(--text-2); }
  .title.dim { color: var(--text-4); }
  .od { color: var(--error); }
  @media (max-width: 900px) { .grid2 { grid-template-columns: 1fr; } }
</style>

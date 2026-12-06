<script lang="ts">
  // Report templates: preview on screen, email preview, send now, or schedule.
  import { api, ApiError } from '$lib/api';
  import DataGrid from '$lib/components/DataGrid.svelte';
  import Icon from '$lib/components/Icon.svelte';
  import Modal from '$lib/components/Modal.svelte';
  import FilterMenu from '$lib/components/FilterMenu.svelte';
  import { NO_CREW, crewsInStreams, type CrewChoice } from '$lib/crews.svelte';
  import ReportFlow, { type FlowStart } from '$lib/components/ReportFlow.svelte';
  import { cadenceLabel, nextRuns, runAt, whenText } from '$lib/schedule';
  import type { GridColumn } from '$lib/grid';
  import { isCrew, session } from '$lib/session.svelte';
  import { askConfirm } from '$lib/confirm.svelte';
  import { toast } from '$lib/toast.svelte';
  import { fmtDateTime } from '$lib/format';

  interface Template {
    id: number; template_key: string; name: string; description: string | null;
    definition: {
      kind?: string; filters?: Record<string, unknown>; subject?: string; intro?: string;
      columns?: { key: string; label: string }[];
    };
    sort_order: number; active: boolean; system: boolean; version: number;
  }
  interface EmailGroup { group_key: string; name: string; active: boolean; member_count: number }
  interface Digest {
    as_of: string; open: number; overdue: number;
    kpis: { label: string; value: number }[];
    by_severity: { key?: string; label?: string; count: number }[];
    top_apps: { id?: number; swci?: string; name?: string; open: number; overdue: number }[];
    upcoming: { id?: number; risk_key?: string; title?: string; severity_code?: string; due_date?: string; days_to_due?: number }[];
  }
  interface Preview {
    template: Template; kind?: string; total: number; shown: number;
    columns: { key: string; label: string }[];
    rows: Record<string, unknown>[];
    digest?: Digest;
    email: { subject: string; text: string; html: string };
    recipients?: string[]; recipient_count?: number;
    crew_options?: string[]; crew_choices?: CrewChoice[]; crews?: string[]; stream_options?: { value: string; label: string }[]; pick_stream?: boolean;
  }
  interface Schedule {
    id: number; template_id: number; template_key?: string; template_name?: string;
    name: string; cadence: string; weekday: number | null; hour_local: number;
    email_groups: string[]; audiences?: string[]; crews?: string[]; streams?: string[]; days?: number[]; hours?: number[]; skip_empty?: boolean; enabled: boolean;
    last_run_at: string | null; last_status: string | null; version: number;
  }
  interface Run {
    id: number; template_key: string; template_name: string; schedule_id: number | null;
    triggered_by: string; kind: string; recipient_count: number; row_count: number;
    status: string; detail: string | null; ran_at: string;
  }

  const canReport = $derived(!!session.me?.can_report);
  let templates = $state<Template[] | null>(null);
  let groups = $state<EmailGroup[]>([]);
  let schedules = $state<Schedule[]>([]);
  let runs = $state<Run[]>([]);
  let error = $state<string | null>(null);
  let selected = $state<Template | null>(null);
  let preview = $state<Preview | null>(null);
  let view = $state<'table' | 'email'>('table');
  // Work reports: only some crews' or streams' rows (on screen, and carried into Send / Schedule).
  let crewSel = $state<string[]>([]);
  let streamSel = $state<string[]>([]);
  const isWork = $derived(selected?.definition?.kind === 'work');
  // Admins choose a stream, then its crews; everyone else just the crews of their own streams.
  const pickStream = $derived(!!preview?.pick_stream);
  const streamOpts = $derived(preview?.stream_options ?? []);
  const showCrews = $derived(!pickStream || streamSel.length > 0 || streamOpts.length === 1);
  const crewOpts = $derived(crewsInStreams(preview?.crew_choices ?? [], streamSel, (id) => streamOpts.find((o) => o.value === id)?.label ?? id));
  function pickStreams(v: string[]) {
    streamSel = v;
    const ok = new Set(crewsInStreams(preview?.crew_choices ?? [], v, (x) => x).map((o) => o.value));
    crewSel = !v.length && streamOpts.length > 1 ? [] : crewSel.filter((c) => ok.has(c));
    openTemplate(selected!);
  }
  const rowQ = $derived.by(() => { const q = new URLSearchParams(); if (crewSel.length) q.set('crews', crewSel.join(',')); if (streamSel.length) q.set('streams', streamSel.join(',')); return q.size ? '?' + q : ''; });
  let busy = $state(false);

  let flow = $state<FlowStart | null>(null);

  async function load() {
    try {
      const t = await api.get<{ items: Template[] }>('/api/v1/reports/templates');
      templates = t.items; error = null;
      if (!selected && templates.length) openTemplate(templates[0]);
      if (canReport) {
        const [g, s, r] = await Promise.all([
          api.get<{ items: EmailGroup[] }>('/api/v1/admin/email-groups'),
          api.get<{ items: Schedule[] }>('/api/v1/reports/schedules'),
          api.get<{ items: Run[] }>('/api/v1/reports/runs'),
        ]);
        groups = g.items.filter((x) => x.active);
        schedules = s.items;
        runs = r.items;
      }
    } catch (e) {
      error = e instanceof ApiError ? e.message : String(e);
    }
  }
  $effect(() => { if (!isCrew()) load(); });

  let seq = 0;
  async function openTemplate(t: Template) {
    const fresh = selected?.id !== t.id;
    if (fresh) { crewSel = []; streamSel = []; preview = null; view = t.definition?.kind === 'digest' ? 'email' : 'table'; }
    selected = t;
    busy = true;
    const mine = ++seq;
    try {
      const p = await api.get<Preview>(`/api/v1/reports/templates/${t.id}/preview${t.definition?.kind === 'work' ? rowQ : ''}`);
      if (mine !== seq) return;
      preview = p;
      if (fresh && p.kind === 'digest') view = 'email';
    } catch (e) {
      if (mine === seq) toast(e instanceof ApiError ? e.message : String(e), 'error');
    } finally { if (mine === seq) busy = false; }
  }

  // Send or schedule: the guided flow, starting from what is on screen.
  function startFlow(mode: 'now' | 'schedule', t?: Template) {
    const id = (t || selected)?.id ?? templates?.[0]?.id ?? 0;
    const same = id === selected?.id && isWork;
    flow = { mode, template_id: id, crews: same ? [...crewSel] : [], streams: same ? [...streamSel] : [], audiences: [], email_groups: [],
      cadence: 'weekly', weekday: 0, hour_local: 8, enabled: true };
  }
  function editSchedule(s: Schedule, copy = false) {
    flow = { mode: 'schedule', ...(copy ? { name: `${s.name} (copy)` } : { id: s.id, version: s.version, name: s.name }), enabled: s.enabled, template_id: s.template_id,
      crews: [...(s.crews || [])], streams: [...(s.streams || [])], audiences: [...(s.audiences || [])], email_groups: [...(s.email_groups || [])],
      cadence: s.cadence, weekday: s.weekday, hour_local: s.hour_local, days: [...(s.days || [])], hours: [...(s.hours || [])], skip_empty: s.skip_empty ?? true };
  }
  const AUD: Record<string, string> = { crew_leads: 'Crew leads', risk_leads: 'Risk leads', stream_leads: 'Stream leads', risk_team: 'Risk team', swci_leads: 'SWCI leads' };
  const lastRun = $derived(runs.find((r) => r.template_name === selected?.name) ?? null);
  async function removeSchedule(s: Schedule) {
    if (!await askConfirm({
      title: `Delete schedule “${s.name}”`,
      message: 'Stop and remove this report schedule?',
      tone: 'danger',
      confirmLabel: 'Delete schedule',
    })) return;
    try {
      await api.del(`/api/v1/reports/schedules/${s.id}`);
      toast('Schedule deleted');
      await load();
    } catch (e) {
      toast(e instanceof ApiError ? e.message : String(e), 'error');
    }
  }

  async function toggleScheduleEnabled(s: Schedule) {
    try {
      await api.patch(`/api/v1/reports/schedules/${s.id}`, {
        version: s.version, enabled: !s.enabled,
      });
      toast(s.enabled ? 'Schedule paused' : 'Schedule enabled');
      await load();
    } catch (e) {
      toast(e instanceof ApiError ? e.message : String(e), 'error');
    }
  }

  const runCols: GridColumn<Run>[] = [
    { key: 'ran_at', label: 'When', width: 160, text: (r) => fmtDateTime(r.ran_at) },
    { key: 'template_name', label: 'Template', width: 180 },
    { key: 'kind', label: 'Kind', width: 80 },
    { key: 'status', label: 'Status', width: 90 },
    { key: 'row_count', label: 'Rows', width: 70 },
    { key: 'recipient_count', label: 'To', width: 60 },
    { key: 'triggered_by', label: 'By', width: 140 },
    { key: 'detail', label: 'Detail', width: 220, text: (r) => r.detail || '' },
  ];

  const filterSummary = $derived.by(() => {
    if ((selected?.definition?.kind || preview?.kind) === 'digest') return 'Portfolio snapshot · same scope as Control Tower';
    const f = selected?.definition?.filters || preview?.template?.definition?.filters;
    if (!f) return '';
    return Object.entries(f).map(([k, v]) => `${k}=${Array.isArray(v) ? v.join('|') : v}`).join(' · ');
  });
  const ticon = (t: Template) => { const k = `${t.template_key ?? ''} ${t.name}`.toLowerCase(); return /overdue/.test(k) ? 'alert' : /due|soon|week/.test(k) ? 'clock' : /block/.test(k) ? 'x' : /sign/.test(k) ? 'edit' : /verif/.test(k) ? 'eye' : /finish|done|complete/.test(k) ? 'check' : /prioriti/.test(k) ? 'flag' : /swci|status/.test(k) ? 'grid' : 'layers'; };
  const isDigest = $derived(preview?.kind === 'digest' || selected?.definition?.kind === 'digest');
</script>

<div class="page dense">
  {#if isCrew()}
    <div class="card empty"><strong>Reports aren’t in the Crew view</strong>Crews follow their own SWCIs. Reports, including sending and schedules, stay with risk leads and the Risk team.</div>
  {:else}
  <div class="page-head">
    <div>
      <h1>Reports</h1>
      <div class="sub">Preview a report, then send it or schedule it: to crew leads, risk leads, stream leads, SWCI leads or email groups, each person only their own rows.</div>
    </div>
  </div>

  {#if error}
    <div class="card empty"><strong>Couldn’t load reports</strong>{error}</div>
  {:else if !templates}
    <div class="card empty">Loading templates…</div>
  {:else}
    <div class="layout">
      <div class="card templates">
        <div class="card-head"><h3>Templates</h3></div>
        <ul class="tmpl-list">
          {#each templates as t}
            <li>
              <button class:on={selected?.id === t.id} onclick={() => openTemplate(t)}><span class="ti"><Icon name={ticon(t)} size={14} /></span><span><strong>{t.name}</strong>{#if t.description}<small>{t.description}</small>{/if}</span></button>
            </li>
          {/each}
        </ul>
      </div>

      <div class="main">
        {#if !selected}
          <div class="card empty"><strong>Select a template</strong>Preview rows on screen, then check the email before sending.</div>
        {:else}
          <div class="card">
            <div class="card-head">
              <div>
                <h3>{selected.name}</h3>
                {#if filterSummary}<div class="muted small">{filterSummary}</div>{/if}
              </div>
              <div class="row">
                <button class="btn sm" class:primary={view === 'table'} onclick={() => (view = 'table')} disabled={!preview}>
                  <Icon name="list" size={13} />{isDigest ? 'Snapshot' : 'Data'}
                </button>
                <button class="btn sm" class:primary={view === 'email'} onclick={() => preview && (view = 'email')} disabled={!preview}>
                  <Icon name="message" size={13} />Email
                </button>
                {#if isWork && pickStream && (streamOpts.length > 1 || streamSel.length)}<FilterMenu label="Stream" selected={streamSel} options={streamOpts} onchange={pickStreams} />{/if}
                {#if isWork && showCrews && (crewOpts.length > 1 || crewSel.length)}<FilterMenu label="Crew" selected={crewSel} options={crewOpts} onchange={(v) => { crewSel = v; openTemplate(selected!); }} />{/if}
                <button class="btn sm" class:spin={busy} onclick={() => openTemplate(selected!)} aria-busy={busy}>
                  <Icon name="refresh" size={13} />Refresh
                </button>
              </div>
            </div>

            {#if !preview}
              <div class="pad muted">{busy ? 'Building preview…' : 'No preview yet.'}</div>
            {:else}
              <div class="body-wrap" class:stale={busy}>
              <div class="kpis">
                {#if isDigest && preview.digest}
                  <div><span class="muted">Open</span><b>{preview.digest.open}</b></div>
                  <div><span class="muted">Overdue</span><b>{preview.digest.overdue}</b></div>
                  <div><span class="muted">As of</span><b class="asof">{preview.digest.as_of}</b></div>
                {:else}
                  <div><span class="muted">In scope</span><b>{preview.total}</b></div>
                  <div><span class="muted">Shown</span><b>{preview.shown}</b></div>
                {/if}
                {#if preview.recipient_count != null}
                  <div><span class="muted">Recipients</span><b>{preview.recipient_count}</b></div>
                {/if}
              </div>

              {#if view === 'table' && isDigest && preview.digest}
                <div class="digest-view">
                  <div class="digest-kpis">
                    {#each preview.digest.kpis as k}
                      <div class="digest-kpi"><span>{k.label}</span><b>{k.value}</b></div>
                    {/each}
                  </div>
                  <div class="digest-grid">
                    <div>
                      <h4>Open by severity</h4>
                      <table>
                        <thead><tr><th>Severity</th><th>Open</th></tr></thead>
                        <tbody>
                          {#each preview.digest.by_severity as s}
                            <tr><td>{s.label || s.key}</td><td>{s.count}</td></tr>
                          {:else}
                            <tr><td colspan="2" class="muted">None</td></tr>
                          {/each}
                        </tbody>
                      </table>
                    </div>
                    <div>
                      <h4>Top applications</h4>
                      <table>
                        <thead><tr><th>App</th><th>Open</th><th>Overdue</th></tr></thead>
                        <tbody>
                          {#each preview.digest.top_apps.slice(0, 8) as a}
                            <tr>
                              <td>{#if a.id}<a href={`/applications/${a.id}`}>{a.swci} · {a.name}</a>{:else}{a.swci} · {a.name}{/if}</td>
                              <td>{a.open}</td><td>{a.overdue}</td>
                            </tr>
                          {:else}
                            <tr><td colspan="3" class="muted">None</td></tr>
                          {/each}
                        </tbody>
                      </table>
                    </div>
                  </div>
                  <div>
                    <h4>Upcoming deadlines</h4>
                    <table>
                      <thead><tr><th>Risk</th><th>Title</th><th>Severity</th><th>Due</th></tr></thead>
                      <tbody>
                        {#each preview.digest.upcoming.slice(0, 8) as u}
                          <tr>
                            <td>{#if u.id}<a href={`/risks/${u.id}`}>{u.risk_key}</a>{:else}{u.risk_key}{/if}</td>
                            <td>{u.title}</td>
                            <td>{u.severity_code}</td>
                            <td>{u.due_date}</td>
                          </tr>
                        {:else}
                          <tr><td colspan="4" class="muted">None</td></tr>
                        {/each}
                      </tbody>
                    </table>
                  </div>
                </div>
              {:else if view === 'table'}
                <div class="table-wrap">
                  <table>
                    <thead>
                      <tr>{#each preview.columns as c}<th>{c.label}</th>{/each}</tr>
                    </thead>
                    <tbody>
                      {#each preview.rows as r}
                        <tr>
                          {#each preview.columns as c}
                            <td>
                              {#if c.key === 'risk_key' && r._href}
                                <a href={String(r._href)}>{r[c.key] ?? '—'}</a>
                              {:else if c.key === 'swci' && r._path}<a href={String(r._path)}>{r[c.key]}</a>
                              {:else}{r[c.key] ?? '—'}{/if}
                            </td>
                          {/each}
                        </tr>
                      {:else}
                        <tr><td colspan={preview.columns.length} class="muted">Nothing matches.</td></tr>
                      {/each}
                    </tbody>
                  </table>
                </div>
              {:else}
                <div class="email-preview">
                  <div class="meta">
                    <div class="subject"><span class="muted">Subject</span><strong>{preview.email.subject}</strong></div>
                    {#if preview.recipients?.length}
                      <div class="subject"><span class="muted">To</span><span>{preview.recipients.join(', ')}</span></div>
                    {/if}
                  </div>
                  <div class="frame-wrap">
                    <iframe
                      class="html-frame"
                      title="Email HTML preview"
                      sandbox=""
                      srcdoc={preview.email.html}
                    ></iframe>
                  </div>
                  <details class="plain">
                    <summary>Plain-text fallback</summary>
                    <pre class="body">{preview.email.text}</pre>
                  </details>
                </div>
              {/if}
              </div>
            {/if}
          </div>

          {#if canReport}
            <div class="card send">
              <span class="si"><Icon name="send" size={15} /></span>
              <div class="sx2"><b>Deliver this report</b><small>{isWork ? 'To crew leads, risk leads, stream leads, SWCI leads or email groups. Each person gets only their own rows.' : 'To email groups, now or on a schedule.'}{#if lastRun} Last: {lastRun.status === 'dry_run' ? 'dry run' : lastRun.status} {fmtDateTime(lastRun.ran_at)}, {lastRun.recipient_count} {lastRun.recipient_count === 1 ? 'email' : 'emails'}.{/if}</small></div>
              <button class="btn sm" onclick={() => startFlow('now')}><Icon name="send" size={13} />Send now…</button>
              <button class="btn sm primary" onclick={() => startFlow('schedule')}><Icon name="clock" size={13} />Schedule…</button>
            </div>
          {/if}
        {/if}
      </div>
    </div>

    {#if canReport}
      <div class="card sched-section" style="margin-top:12px">
        <div class="card-head">
          <div>
            <h3>Schedules{#if schedules.length}<em>{schedules.length}</em>{/if}</h3>
            <div class="muted small">Sent automatically at the hour you choose.</div>
          </div>
          <button class="btn sm primary" onclick={() => startFlow('schedule')}><Icon name="plus" size={13} />New schedule</button>
        </div>
        {#if !schedules.length}
          <div class="sched-empty">
            <Icon name="clock" size={22} />
            <div>
              <strong>No schedules yet</strong>
              <p>Pick a template, choose recipients, then schedule daily, weekly, or monthly delivery.</p>
            </div>
            <button class="btn sm" onclick={() => startFlow('schedule')}>Create schedule</button>
          </div>
        {:else}
          <div class="sl">
            {#each schedules as s (s.id)}{@const next = nextRuns(s, 1)[0]}{@const tm = templates?.find((x) => x.id === s.template_id)}
              <div class="sc" class:off={!s.enabled}>
                <button class="sm2" onclick={() => editSchedule(s)}>
                  <span class="si"><Icon name={tm ? ticon(tm) : 'layers'} size={14} /></span>
                  <span class="sx"><b>{s.name}</b><small>{whenText(s)} · {[...(s.audiences || []).map((a) => AUD[a] ?? a), ...(s.email_groups || []).map((k) => groups.find((g) => g.group_key === k)?.name || k)].join(', ') || 'Nobody'}{#if s.crews?.length} · only {s.crews.map((c) => (c === NO_CREW ? 'no crew' : c)).join(', ')}{/if}{#if s.streams?.length} · {s.streams.length === 1 ? '1 stream' : `${s.streams.length} streams`}{/if}</small></span>
                  <span class="cd">{cadenceLabel(s.cadence)}</span>
                  <span class="sn">{#if s.enabled && next}<small>Next</small><b>{runAt(next)}</b>{:else}<small>&nbsp;</small><b>Paused</b>{/if}</span>
                  <span class="sn">{#if s.last_run_at}<small>Last</small><b class:bad={s.last_status === 'failed'}>{s.last_status === 'failed' ? 'Failed' : s.last_status === 'dry_run' ? 'Dry run' : s.last_status === 'sent' ? 'Sent' : s.last_status === 'skipped' ? 'Skipped, nothing to report' : s.last_status ?? ''} {fmtDateTime(s.last_run_at)}</b>{:else}<small>Last</small><b class="nv">Never run</b>{/if}</span>
                </button>
                <label class="tg" title={s.enabled ? 'Pause' : 'Switch on'}><input type="checkbox" role="switch" checked={s.enabled} onchange={() => toggleScheduleEnabled(s)} aria-label="{s.name} active" /><i></i></label>
                <button class="sd" onclick={() => editSchedule(s, true)} aria-label="Duplicate {s.name}" title="Duplicate: the same report to other people, or at other times"><Icon name="copy" size={13} /></button>
                <button class="sd" onclick={() => removeSchedule(s)} aria-label="Delete {s.name}" title="Delete"><Icon name="trash" size={13} /></button>
              </div>
            {/each}
          </div>
        {/if}
      </div>

      <div class="card" style="margin-top:12px">
        <div class="card-head"><h3>Recent runs</h3></div>
        <DataGrid rows={runs} columns={runCols} rowKey={(r) => r.id} mode="client" sort="-ran_at"
          exportName="lego-report-runs" storageKey="report-runs" height="240px">
          {#snippet empty()}<strong>No runs yet</strong>Send a report, or wait for a schedule.{/snippet}
        </DataGrid>
      </div>
    {/if}
  {/if}
  {/if}
</div>

{#if flow && !isCrew()}
  <ReportFlow start={flow} templates={templates ?? []} {groups} icon={(id) => { const x = templates?.find((y) => y.id === id); return x ? ticon(x) : 'layers'; }} onclose={() => (flow = null)} ondone={() => { flow = null; load(); }} />
{/if}

<style>
  .layout { display: grid; grid-template-columns: 300px minmax(0, 1fr); gap: 12px; align-items: start; }
  .tmpl-list { list-style: none; margin: 0; padding: 6px; display: flex; flex-direction: column; gap: 2px; }
  .tmpl-list button { display: flex; align-items: center; gap: 13px; width: 100%; padding: 10px 12px 10px 10px; border: 0; border-radius: 15px; background: none; color: var(--text-1); font: inherit; text-align: left; cursor: pointer; transition: background .12s; }
  .tmpl-list button:hover { background: var(--row-hover); } .tmpl-list button.on { background: var(--sel-row); } .tmpl-list button > span:last-child { min-width: 0; line-height: 1.4; } .tmpl-list strong { display: block; font-weight: 630; } .tmpl-list small { display: block; color: var(--text-4); font-size: var(--text-sm); } .ti { flex: none; display: grid; place-items: center; width: 38px; height: 38px; border-radius: 12px; background: var(--wash); color: var(--text-3); transition: background .14s, color .14s; } .on .ti { background: var(--accent-strong); color: #fff; }
  .main { display: flex; flex-direction: column; gap: 12px; min-width: 0; }
  .row { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
  .kpis { display: flex; flex-wrap: wrap; gap: 8px; padding: 4px 18px 14px; } .kpis div { display: flex; flex-direction: column; gap: 1px; min-width: 96px; padding: 10px 15px; border-radius: 15px; background: var(--wash-2); } .kpis span { font-size: var(--text-sm); } .kpis b { font-family: var(--font-display); font-size: 22px; font-weight: 640; letter-spacing: -.02em; line-height: 1.2; } .kpis b.asof { font-size: var(--text-md); }
  .digest-view { padding: 12px 14px 16px; display: flex; flex-direction: column; gap: 16px; }
  .digest-kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(110px, 1fr)); gap: 8px; }
  .digest-kpi {
    padding: 10px 12px; border: 1px solid var(--border-1); border-radius: var(--radius-sm); background: var(--bg-2);
    display: flex; flex-direction: column; gap: 2px;
  }
  .digest-kpi span { font-size: var(--text-xs); color: var(--text-4); font-weight: 600; text-transform: uppercase; letter-spacing: 0.03em; }
  .digest-kpi b { font-size: var(--text-lg); color: var(--text-1); }
  .digest-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
  .digest-view h4 { margin: 0 0 8px; font-size: var(--text-sm); color: var(--text-2); }
  .pad { padding: 12px 14px; }
  .table-wrap { overflow: auto; max-height: min(52vh, 520px); }
  table { width: 100%; border-collapse: collapse; font-size: var(--text-sm); }
  th, td { text-align: left; padding: 6px 10px; border-bottom: 1px solid var(--border-1); white-space: nowrap; }
  th { color: var(--text-3); font-weight: 600; position: sticky; top: 0; background: var(--bg-1); }
  .email-preview { padding: 0 0 12px; display: flex; flex-direction: column; gap: 0; }
  .meta { padding: 12px 14px; display: flex; flex-direction: column; gap: 8px; border-bottom: 1px solid var(--border-1); }
  .subject { display: flex; flex-direction: column; gap: 2px; }
  .frame-wrap {
    margin: 12px 14px; border: 1px solid var(--border-1); border-radius: var(--radius-sm);
    background: #eef1f4; overflow: hidden;
  }
  .html-frame {
    display: block; width: 100%; height: min(58vh, 560px); border: 0; background: #eef1f4;
  }
  .plain { margin: 0 14px 4px; font-size: var(--text-xs); color: var(--text-3); }
  .plain summary { cursor: pointer; user-select: none; }
  .body {
    margin: 8px 0 0; padding: 12px; background: var(--bg-2); border: 1px solid var(--border-1);
    border-radius: var(--radius-sm); white-space: pre-wrap; font-family: var(--font-mono);
    font-size: var(--text-xs); max-height: 200px; overflow: auto;
  }
  .muted { color: var(--text-4); }
  .small { font-size: var(--text-xs); }

  .sched-section .card-head { padding-bottom: 8px; align-items: flex-start; }
  .sched-empty {
    display: flex; align-items: center; gap: 14px; margin: 8px 14px 16px; padding: 18px 16px;
    border-radius: 18px; background: var(--wash-2); color: var(--text-3);
  }
  .sched-empty :global(svg) { flex: none; color: var(--text-4); }
  .sched-empty strong { display: block; color: var(--text-1); margin-bottom: 2px; }
  .sched-empty p { margin: 0; font-size: var(--text-sm); }
  .sched-empty .btn { margin-left: auto; }

  .sl { display: flex; flex-direction: column; gap: 4px; padding: 4px 12px 14px; } .sc { display: flex; align-items: center; gap: 8px; padding-right: 12px; border-radius: 18px; transition: background .14s; } .sc:hover { background: var(--wash-2); } .sc.off .sm2 { opacity: .55; } .sm2 { flex: 1; min-width: 0; display: flex; align-items: center; gap: 14px; padding: 8px 10px; border: 0; background: none; color: var(--text-1); font: inherit; text-align: left; cursor: pointer; } .si { flex: none; display: grid; place-items: center; width: 34px; height: 34px; border-radius: 11px; background: var(--wash); color: var(--text-2); } .sx { flex: 1; min-width: 0; display: flex; flex-direction: column; line-height: 1.4; } .sx b { font-weight: 640; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } .sx small { color: var(--text-3); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } .cd { flex: none; padding: 4px 12px; border-radius: 999px; background: var(--wash); color: var(--text-2); font-weight: 600; font-size: var(--text-md); } .sn { flex: none; width: 196px; display: flex; flex-direction: column; line-height: 1.35; } .sn small { color: var(--text-4); font-size: 11px; } .sn b { font-weight: 600; } .sn .bad { color: var(--error); } .sn .nv { color: var(--text-4); font-weight: 500; }
  .tg { position: relative; flex: none; width: 38px; height: 22px; } .tg input { position: absolute; inset: 0; width: 100% !important; height: 100% !important; margin: 0; opacity: 0; cursor: pointer; } .tg i { position: absolute; inset: 0; border-radius: 999px; background: var(--border-3); pointer-events: none; transition: background .2s; } .tg i::after { content: ''; position: absolute; top: 3px; left: 3px; width: 16px; height: 16px; border-radius: 50%; background: #fff; transition: transform .22s cubic-bezier(.3, 1.4, .5, 1); } .tg input:checked + i { background: #1f9d6b; } .tg input:checked + i::after { transform: translateX(16px); } .tg input:focus-visible + i { outline: 2px solid var(--focus); outline-offset: 2px; } .sd { flex: none; display: grid; place-items: center; width: 34px; height: 34px; padding: 0; border: 0; border-radius: 50%; background: none; color: var(--text-4); cursor: pointer; } .sd:hover { background: var(--error-soft); color: var(--error); }
  .send { display: flex; align-items: center; gap: 14px; padding: 14px 16px; }
  .send .si { flex: none; display: grid; place-items: center; width: 38px; height: 38px; border-radius: 12px; color: var(--accent); background: color-mix(in srgb, var(--accent) 12%, transparent); }
  .sx2 { flex: 1; min-width: 0; display: flex; flex-direction: column; line-height: 1.4; } .sx2 b { font-weight: 640; } .sx2 small { color: var(--text-3); }
  /* compact */
  .layout { grid-template-columns: 260px minmax(0, 1fr); gap: 10px; } .main { gap: 10px; }
  .tmpl-list { padding: 4px; gap: 1px; }
  .tmpl-list button { gap: 9px; padding: 6px 8px 6px 6px; border-radius: 10px; }
  .tmpl-list button > span:last-child { line-height: 1.3; }
  .tmpl-list strong { font-size: var(--text-md); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .tmpl-list small { font-size: 11.5px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .ti { width: 28px; height: 28px; border-radius: 8px; }
  .kpis { gap: 5px; padding: 0 14px 10px; }
  .kpis div { flex-direction: row-reverse; align-items: baseline; gap: 5px; min-width: 0; height: 24px; padding: 0 10px; border-radius: 999px; line-height: 24px; box-shadow: inset 0 0 0 1px var(--border-1); }
  .kpis b { font-family: inherit; font-size: 12.5px; font-weight: 700; letter-spacing: 0; line-height: 24px; font-variant-numeric: tabular-nums; } .kpis b.asof { font-size: 12px; }
  .kpis span { font-size: 11.5px; color: var(--text-3); }
  .digest-view { padding: 8px 14px 12px; gap: 12px; }
  .digest-kpis { grid-template-columns: repeat(auto-fit, minmax(96px, 1fr)); gap: 5px; }
  .digest-kpi { padding: 6px 9px; gap: 0; border-radius: 9px; } .digest-kpi span { font-size: 10px; } .digest-kpi b { font-size: var(--text-md); font-variant-numeric: tabular-nums; }
  th, td { padding: 4px 10px; } th { height: 28px; } td { height: 28px; }
  .send { gap: 10px; padding: 8px 12px; }
  .send .si { width: 30px; height: 30px; border-radius: 9px; }
  .sx2 { line-height: 1.3; } .sx2 small { font-size: 11.5px; }
  .sched-empty { gap: 10px; margin: 4px 12px 12px; padding: 10px 12px; border-radius: 12px; }
  .sl { gap: 2px; padding: 2px 8px 10px; }
  .sc { gap: 4px; padding-right: 6px; border-radius: 10px; }
  .sm2 { gap: 10px; padding: 5px 8px; }
  .si { width: 28px; height: 28px; border-radius: 8px; }
  .sx { line-height: 1.3; } .sx small { font-size: 11.5px; }
  .cd { padding: 1px 9px; font-size: 11.5px; }
  .sn { width: 168px; line-height: 1.25; } .sn small { font-size: 10.5px; } .sn b { font-size: 12px; }
  .tg { width: 32px; height: 18px; } .tg i::after { top: 2px; left: 2px; width: 14px; height: 14px; } .tg input:checked + i::after { transform: translateX(14px); }
  .sd { width: 28px; height: 28px; border-radius: 8px; }
  /* schedules: modern cards */
  .sl { gap: 5px; padding: 2px 10px 12px; }
  .sc { padding-right: 8px; border-radius: 12px; background: var(--bg-elev); box-shadow: inset 0 0 0 1px var(--border-1); transition: box-shadow .15s, transform .15s, background .15s; }
  .sc:hover { background: var(--bg-elev); box-shadow: inset 0 0 0 1px var(--border-2), 0 6px 18px -10px rgba(14, 18, 32, .28); transform: translateY(-1px); }
  .sc.off { background: var(--wash-2); box-shadow: none; outline: 1px dashed var(--border-2); outline-offset: -1px; }
  .sched-section h3 em { padding: 0 7px; border-radius: 999px; background: var(--wash); color: var(--text-3); font-style: normal; font-size: 11px; font-weight: 650; line-height: 18px; font-variant-numeric: tabular-nums; }
  .sc .si { background: color-mix(in srgb, var(--mark) 12%, transparent); color: var(--mark); }
  .sc.off .si { background: var(--wash); color: var(--text-4); }
  .cd { background: color-mix(in srgb, var(--mark) 10%, transparent); color: var(--mark); font-weight: 650; letter-spacing: .01em; }
  .sn { padding-left: 12px; border-left: 1px solid var(--border-1); }
  .sn small { text-transform: uppercase; letter-spacing: .05em; font-weight: 650; font-size: 9.5px; }
  .tg input:checked + i { background: var(--mark); }
  .sd { color: var(--text-4); } .sd:hover { background: var(--wash); color: var(--text-1); }
  .sd:last-child:hover { background: var(--error-soft); color: var(--error); }
  .sched-section .card-head h3 { display: flex; align-items: center; gap: 8px; }
  .sched-empty { background: linear-gradient(120deg, color-mix(in srgb, var(--mark) 8%, var(--bg-elev)), var(--bg-elev)); box-shadow: inset 0 0 0 1px var(--border-1); }
  .sched-empty :global(svg) { color: var(--mark); }
  .send { background: linear-gradient(120deg, color-mix(in srgb, var(--accent) 6%, var(--bg-elev)), var(--bg-elev) 60%); }
  /* refetch without repaint */
  .body-wrap { transition: opacity .18s ease; }
  .body-wrap.stale { opacity: .55; pointer-events: none; }
  .spin :global(svg) { animation: spin .8s linear infinite; }
  @keyframes spin { to { transform: rotate(360deg); } }
  @media (max-width: 640px) { .send { flex-wrap: wrap; } .sx2 { flex-basis: calc(100% - 60px); } }
  @media (max-width: 960px) {
    .layout { grid-template-columns: 1fr; }
    .sm2 { flex-wrap: wrap; gap: 8px 14px; } .sx { flex-basis: calc(100% - 64px); } .sn { width: auto; }
    .sched-empty { flex-wrap: wrap; }
    .sched-empty .btn { margin-left: 0; }
    .digest-grid { grid-template-columns: 1fr; }
  }
</style>

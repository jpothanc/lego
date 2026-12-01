<script lang="ts">
  // Report templates: preview on screen, email preview, send now, or schedule.
  import { api, ApiError } from '$lib/api';
  import DataGrid from '$lib/components/DataGrid.svelte';
  import Icon from '$lib/components/Icon.svelte';
  import Modal from '$lib/components/Modal.svelte';
  import ScheduleForm, { type ScheduleDraft } from '$lib/components/ScheduleForm.svelte';
  import { cadenceLabel, hhmm, nextRuns, runDay, whenText } from '$lib/schedule';
  import type { GridColumn } from '$lib/grid';
  import { can } from '$lib/session.svelte';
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
  }
  interface Schedule {
    id: number; template_id: number; template_key?: string; template_name?: string;
    name: string; cadence: string; weekday: number | null; hour_local: number;
    email_groups: string[]; enabled: boolean;
    last_run_at: string | null; last_status: string | null; version: number;
  }
  interface Run {
    id: number; template_key: string; template_name: string; schedule_id: number | null;
    triggered_by: string; kind: string; recipient_count: number; row_count: number;
    status: string; detail: string | null; ran_at: string;
  }

  const isAdmin = $derived(can('admin.meta'));
  let templates = $state<Template[] | null>(null);
  let groups = $state<EmailGroup[]>([]);
  let schedules = $state<Schedule[]>([]);
  let runs = $state<Run[]>([]);
  let error = $state<string | null>(null);
  let selected = $state<Template | null>(null);
  let preview = $state<Preview | null>(null);
  let view = $state<'table' | 'email'>('table');
  let pickGroups = $state<string[]>([]);
  let busy = $state(false);
  let sendResult = $state<string | null>(null);

  let schedForm = $state<ScheduleDraft | null>(null);

  async function load() {
    try {
      const t = await api.get<{ items: Template[] }>('/api/v1/reports/templates');
      templates = t.items; error = null;
      if (!selected && templates.length) openTemplate(templates[0]);
      if (isAdmin) {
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
  $effect(() => { load(); });

  async function openTemplate(t: Template) {
    selected = t; preview = null; sendResult = null;
    view = t.definition?.kind === 'digest' ? 'email' : 'table';
    busy = true;
    try {
      preview = await api.get<Preview>(`/api/v1/reports/templates/${t.id}/preview`);
      if (preview.kind === 'digest') view = 'email';
    } catch (e) {
      toast(e instanceof ApiError ? e.message : String(e), 'error');
    } finally { busy = false; }
  }

  async function refreshEmailPreview() {
    if (!selected) return;
    busy = true;
    try {
      preview = await api.post<Preview>(`/api/v1/reports/templates/${selected.id}/email-preview`, {
        email_groups: pickGroups,
      });
      view = 'email';
    } catch (e) {
      toast(e instanceof ApiError ? e.message : String(e), 'error');
    } finally { busy = false; }
  }

  async function sendNow(dry: boolean) {
    if (!selected) return;
    if (!pickGroups.length) { toast('Pick at least one email group', 'error'); return; }
    busy = true; sendResult = null;
    try {
      const r = await api.post<Record<string, unknown>>(`/api/v1/reports/templates/${selected.id}/send`, {
        email_groups: pickGroups, dry_run: dry,
      });
      sendResult = JSON.stringify(r, null, 2);
      toast(dry ? 'Dry run logged' : `Sent to ${r.recipient_count} recipient(s)`);
      if (isAdmin) await load();
    } catch (e) {
      toast(e instanceof ApiError ? e.message : String(e), 'error');
    } finally { busy = false; }
  }

  function toggleGroup(key: string) {
    pickGroups = pickGroups.includes(key) ? pickGroups.filter((k) => k !== key) : [...pickGroups, key];
  }

  function startSchedule(fromTemplate?: Template) {
    schedForm = { template_id: (fromTemplate || selected)?.id ?? templates?.[0]?.id ?? 0, name: '', cadence: 'weekly', weekday: 0, hour_local: 8, email_groups: [...pickGroups], enabled: true };
  }
  function editSchedule(s: Schedule) {
    schedForm = {
      id: s.id, version: s.version, template_id: s.template_id, name: s.name,
      cadence: s.cadence, weekday: s.weekday, hour_local: s.hour_local,
      email_groups: [...(s.email_groups || [])], enabled: s.enabled,
    };
  }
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

<div class="page">
  <div class="page-head">
    <div>
      <h1>Reports</h1>
      <div class="sub">Pick a template to preview the list and email. Admins can send now or schedule delivery via email groups.</div>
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
              <button class:on={selected?.id === t.id} onclick={() => openTemplate(t)}><span class="ti"><Icon name={ticon(t)} size={17} /></span><span><strong>{t.name}</strong>{#if t.description}<small>{t.description}</small>{/if}</span></button>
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
                <button class="btn sm" class:primary={view === 'table'} onclick={() => (view = 'table')} disabled={busy || !preview}>
                  <Icon name="list" size={13} />{isDigest ? 'Snapshot' : 'Data'}
                </button>
                <button class="btn sm" class:primary={view === 'email'} onclick={() => preview && (view = 'email')} disabled={busy || !preview}>
                  <Icon name="message" size={13} />Email
                </button>
                <button class="btn sm" onclick={() => openTemplate(selected!)} disabled={busy}>
                  <Icon name="refresh" size={13} />Refresh
                </button>
              </div>
            </div>

            {#if !preview}
              <div class="pad muted">{busy ? 'Building preview…' : 'No preview yet.'}</div>
            {:else}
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
                        <tr><td colspan={preview.columns.length} class="muted">No matching risks.</td></tr>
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
            {/if}
          </div>

          {#if isAdmin}
            <div class="card send">
              <div class="card-head"><h3>Send or schedule</h3></div>
              <div class="pad form">
                <div class="grp">{#each groups as g}{@const on = pickGroups.includes(g.group_key)}<button type="button" aria-pressed={on} class:on onclick={() => toggleGroup(g.group_key)}><span><Icon name={on ? 'check' : 'inbox'} size={13} /></span>{g.name}<small>{g.member_count}</small></button>
                  {:else}<span class="muted">No active groups. Create them under Administration → Email groups.</span>{/each}</div>
                <div class="row">
                  <button class="btn sm" disabled={busy} onclick={refreshEmailPreview}>
                    <Icon name="message" size={13} />Email preview
                  </button>
                  <button class="btn sm" disabled={busy} onclick={() => sendNow(true)}>Dry run</button>
                  <button class="btn sm primary" disabled={busy} onclick={() => sendNow(false)}>
                    <Icon name="check" size={13} />Send now
                  </button>
                  <button class="btn sm" disabled={busy} onclick={() => startSchedule()}>
                    <Icon name="clock" size={13} />Schedule this
                  </button>
                </div>
                {#if sendResult}
                  <pre class="run">{sendResult}</pre>
                {/if}
              </div>
            </div>
          {/if}
        {/if}
      </div>
    </div>

    {#if isAdmin}
      <div class="card sched-section" style="margin-top:12px">
        <div class="card-head">
          <div>
            <h3>Schedules</h3>
            <div class="muted small">Sent automatically at the hour you choose.</div>
          </div>
          <button class="btn sm primary" onclick={() => startSchedule()}><Icon name="plus" size={13} />New schedule</button>
        </div>
        {#if !schedules.length}
          <div class="sched-empty">
            <Icon name="clock" size={22} />
            <div>
              <strong>No schedules yet</strong>
              <p>Pick a template, choose recipients, then schedule daily, weekly, or monthly delivery.</p>
            </div>
            <button class="btn sm" onclick={() => startSchedule()}>Create schedule</button>
          </div>
        {:else}
          <div class="sl">
            {#each schedules as s (s.id)}{@const next = nextRuns(s, 1)[0]}{@const tm = templates?.find((x) => x.id === s.template_id)}
              <div class="sc" class:off={!s.enabled}>
                <button class="sm2" onclick={() => editSchedule(s)}>
                  <span class="si"><Icon name={tm ? ticon(tm) : 'layers'} size={16} /></span>
                  <span class="sx"><b>{s.name}</b><small>{whenText(s)} · {(s.email_groups || []).map((k) => groups.find((g) => g.group_key === k)?.name || k).join(', ') || 'No groups'}</small></span>
                  <span class="cd">{cadenceLabel(s.cadence)}</span>
                  <span class="sn">{#if s.enabled && next}<small>Next</small><b>{runDay(next)}, {hhmm(s.hour_local)}</b>{:else}<small>&nbsp;</small><b>Paused</b>{/if}</span>
                  <span class="sn">{#if s.last_run_at}<small>Last</small><b class:bad={s.last_status === 'failed'}>{s.last_status === 'failed' ? 'Failed' : s.last_status === 'dry_run' ? 'Dry run' : s.last_status === 'sent' ? 'Sent' : s.last_status ?? ''} {fmtDateTime(s.last_run_at)}</b>{:else}<small>Last</small><b class="nv">Never run</b>{/if}</span>
                </button>
                <label class="tg" title={s.enabled ? 'Pause' : 'Switch on'}><input type="checkbox" role="switch" checked={s.enabled} onchange={() => toggleScheduleEnabled(s)} aria-label="{s.name} active" /><i></i></label>
                <button class="sd" onclick={() => removeSchedule(s)} aria-label="Delete {s.name}" title="Delete"><Icon name="trash" size={15} /></button>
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
</div>

{#if schedForm}
  <ScheduleForm start={schedForm} templates={templates ?? []} {groups} icon={(id) => { const x = templates?.find((y) => y.id === id); return x ? ticon(x) : 'layers'; }} onclose={() => (schedForm = null)} ondone={() => { schedForm = null; load(); }} />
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
  .run { margin: 0; padding: 10px; background: var(--bg-2); border: 1px solid var(--border-1); border-radius: var(--radius-sm); font-size: var(--text-xs); max-height: 160px; overflow: auto; }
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
  .grp { display: flex; flex-wrap: wrap; gap: 8px; max-height: 148px; margin-bottom: 14px; overflow: auto; } .grp button { display: inline-flex; align-items: center; gap: 9px; padding: 5px 14px 5px 5px; border: 0; border-radius: 999px; background: var(--wash-2); color: var(--text-2); font: inherit; font-weight: 600; cursor: pointer; transition: background .14s, color .14s; } .grp button > span { display: grid; place-items: center; width: 28px; height: 28px; border-radius: 50%; background: var(--wash); } .grp small { color: var(--text-4); font-weight: 600; } .grp .on { background: var(--sel); color: var(--sel-fg); } .grp .on > span { background: color-mix(in srgb, var(--sel-fg) 18%, transparent); } .grp .on small { color: color-mix(in srgb, var(--sel-fg) 84%, transparent); }
  @media (max-width: 960px) {
    .layout { grid-template-columns: 1fr; }
    .sm2 { flex-wrap: wrap; gap: 8px 14px; } .sx { flex-basis: calc(100% - 64px); } .sn { width: auto; }
    .sched-empty { flex-wrap: wrap; }
    .sched-empty .btn { margin-left: 0; }
    .digest-grid { grid-template-columns: 1fr; }
  }
</style>

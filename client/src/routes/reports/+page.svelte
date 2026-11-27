<script lang="ts">
  // Report templates: preview on screen, email preview, send now, or schedule.
  import { api, ApiError } from '$lib/api';
  import DataGrid from '$lib/components/DataGrid.svelte';
  import Icon from '$lib/components/Icon.svelte';
  import Modal from '$lib/components/Modal.svelte';
  import Select from '$lib/components/Select.svelte';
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
  const WEEKDAYS = [
    { value: 0, short: 'Mon', label: 'Monday' }, { value: 1, short: 'Tue', label: 'Tuesday' },
    { value: 2, short: 'Wed', label: 'Wednesday' }, { value: 3, short: 'Thu', label: 'Thursday' },
    { value: 4, short: 'Fri', label: 'Friday' }, { value: 5, short: 'Sat', label: 'Saturday' },
    { value: 6, short: 'Sun', label: 'Sunday' },
  ];
  const HOURS = Array.from({ length: 24 }, (_, i) => ({
    value: String(i),
    label: `${String(i).padStart(2, '0')}:00`,
  }));

  function cadenceLabel(c: string): string {
    if (c === 'weekly') return 'Weekly';
    if (c === 'monthly') return 'Monthly';
    return 'Daily';
  }

  function dayOrdinal(n: number): string {
    const v = Math.abs(n) % 100;
    const suf = v >= 11 && v <= 13 ? 'th' : ({ 1: 'st', 2: 'nd', 3: 'rd' } as Record<number, string>)[v % 10] || 'th';
    return `${n}${suf}`;
  }

  function scheduleWhen(s: { cadence: string; weekday: number | null; hour_local: number }): string {
    const time = `${String(s.hour_local).padStart(2, '0')}:00`;
    if (s.cadence === 'weekly') {
      const day = WEEKDAYS.find((d) => d.value === s.weekday)?.label ?? '—';
      return `${day} · ${time}`;
    }
    if (s.cadence === 'monthly') {
      const d = s.weekday ?? 1;
      return `${dayOrdinal(d)} · ${time}`;
    }
    return `Every day · ${time}`;
  }

  function scheduleSummary(f: NonNullable<typeof schedForm>): string {
    const tmpl = (templates || []).find((t) => t.id === f.template_id)?.name ?? 'report';
    const when = scheduleWhen(f);
    const n = f.email_groups.length;
    const to = n ? `${n} group${n === 1 ? '' : 's'}` : 'no groups';
    return `${cadenceLabel(f.cadence)} · ${when} · ${tmpl} → ${to}`;
  }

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

  let schedForm = $state<null | {
    id?: number; version?: number; template_id: number; name: string;
    cadence: string; weekday: number | null; hour_local: number;
    email_groups: string[]; enabled: boolean;
  }>(null);
  let errs = $state<Record<string, string>>({});

  async function load() {
    try {
      const t = await api.get<{ items: Template[] }>('/api/v1/reports/templates');
      templates = t.items; error = null;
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
    errs = {};
    const t = fromTemplate || selected;
    schedForm = {
      template_id: t?.id ?? templates?.[0]?.id ?? 0,
      name: t ? `${t.name} (scheduled)` : '',
      cadence: 'weekly', weekday: 0, hour_local: 8,
      email_groups: [...pickGroups], enabled: true,
    };
  }
  function editSchedule(s: Schedule) {
    errs = {};
    schedForm = {
      id: s.id, version: s.version, template_id: s.template_id, name: s.name,
      cadence: s.cadence, weekday: s.weekday, hour_local: s.hour_local,
      email_groups: [...(s.email_groups || [])], enabled: s.enabled,
    };
  }
  async function saveSchedule() {
    if (!schedForm) return;
    busy = true; errs = {};
    try {
      const body = {
        template_id: schedForm.template_id, name: schedForm.name,
        cadence: schedForm.cadence,
        weekday: schedForm.cadence === 'daily' ? null : schedForm.weekday,
        hour_local: schedForm.hour_local, email_groups: schedForm.email_groups, enabled: schedForm.enabled,
      };
      if (schedForm.id) {
        await api.patch(`/api/v1/reports/schedules/${schedForm.id}`, { ...body, version: schedForm.version });
        toast('Schedule saved');
      } else {
        await api.post('/api/v1/reports/schedules', body);
        toast('Schedule created');
      }
      schedForm = null;
      await load();
    } catch (e) {
      if (e instanceof ApiError) {
        errs = e.fieldErrors;
        if (!Object.keys(errs).length) toast(e.message, 'error');
      } else toast(String(e), 'error');
    } finally { busy = false; }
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

  function toggleIn(list: string[] | undefined, v: string): string[] {
    const cur = list || [];
    return cur.includes(v) ? cur.filter((x) => x !== v) : [...cur, v];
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
  const isDigest = $derived(preview?.kind === 'digest' || selected?.definition?.kind === 'digest');
</script>

<div class="page">
  <div class="page-head">
    <div>
      <h1>Reports</h1>
      <div class="sub">Pick a template to preview the risk list and email. Admins can send now or schedule delivery via email groups.</div>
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
              <button class:on={selected?.id === t.id} onclick={() => openTemplate(t)}>
                <strong>{t.name}</strong>
                <span class="muted">{t.description || t.template_key}</span>
              </button>
            </li>
          {/each}
        </ul>
        {#if isAdmin}
          <p class="hint cron">Linux cron: <code>python manage.py reports</code> hourly (or daily).</p>
        {/if}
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
                <fieldset>
                  <legend>Email groups</legend>
                  {#if groups.length}
                    {#each groups as g}
                      <label class="chk">
                        <input type="checkbox" checked={pickGroups.includes(g.group_key)} onchange={() => toggleGroup(g.group_key)} />
                        {g.name}<span class="muted"> · {g.member_count}</span>
                      </label>
                    {/each}
                  {:else}
                    <span class="muted">No active groups — create them under Administration → Email groups.</span>
                  {/if}
                </fieldset>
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
            <div class="muted small">Automatic delivery when cron hits the matching local hour.</div>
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
          <div class="sched-list">
            {#each schedules as s}
              <article class="sched-card" class:off={!s.enabled}>
                <button class="sched-main" onclick={() => editSchedule(s)}>
                  <div class="sched-top">
                    <span class="cadence-pill" class:weekly={s.cadence === 'weekly'} class:monthly={s.cadence === 'monthly'}>
                      {cadenceLabel(s.cadence)}
                    </span>
                    <span class="sched-when">{scheduleWhen(s)}</span>
                    {#if !s.enabled}<span class="paused">Paused</span>{/if}
                  </div>
                  <strong class="sched-name">{s.name}</strong>
                  <div class="sched-meta">
                    <span>{s.template_name || 'Template'}</span>
                    <span class="dot">·</span>
                    <span>{(s.email_groups || []).length
                      ? (s.email_groups || []).map((k) => groups.find((g) => g.group_key === k)?.name || k).join(', ')
                      : 'No groups'}</span>
                  </div>
                  <div class="sched-last">
                    {#if s.last_run_at}
                      Last run {fmtDateTime(s.last_run_at)}
                      {#if s.last_status}<span class="status" class:ok={s.last_status === 'sent' || s.last_status === 'dry_run'} class:bad={s.last_status === 'failed'}>{s.last_status}</span>{/if}
                    {:else}
                      Never run
                    {/if}
                  </div>
                </button>
                <div class="sched-actions">
                  <button class="btn ghost sm" title={s.enabled ? 'Pause' : 'Enable'} onclick={() => toggleScheduleEnabled(s)}>
                    {s.enabled ? 'Pause' : 'Enable'}
                  </button>
                  <button class="btn ghost sm" onclick={() => editSchedule(s)}><Icon name="edit" size={13} /></button>
                  <button class="btn ghost sm danger" onclick={() => removeSchedule(s)}><Icon name="trash" size={13} /></button>
                </div>
              </article>
            {/each}
          </div>
        {/if}
      </div>

      <div class="card" style="margin-top:12px">
        <div class="card-head"><h3>Recent runs</h3></div>
        <DataGrid rows={runs} columns={runCols} rowKey={(r) => r.id} mode="client" sort="-ran_at"
          exportName="lego-report-runs" storageKey="report-runs" height="240px">
          {#snippet empty()}<strong>No runs yet</strong>Send a report or wait for cron.{/snippet}
        </DataGrid>
      </div>
    {/if}
  {/if}
</div>

{#if schedForm}
  <Modal title={schedForm.id ? 'Edit schedule' : 'Schedule delivery'} onclose={() => (schedForm = null)} width={560}>
    <div class="sched-form">
      <div class="live-summary">
        <Icon name="clock" size={16} />
        <span>{scheduleSummary(schedForm)}</span>
      </div>

      <label class="field" class:invalid={!!errs.name}>Name
        <input bind:value={schedForm.name} placeholder="e.g. Monday overdue digest" />
        {#if errs.name}<span class="err">{errs.name}</span>{/if}
      </label>

      <label class="field" class:invalid={!!errs.template_id}>Report template
        <Select value={String(schedForm.template_id)}
          onchange={(v) => { if (schedForm && v) schedForm.template_id = Number(v); }}
          options={(templates || []).map((t) => ({ value: String(t.id), label: t.name }))} />
        {#if errs.template_id}<span class="err">{errs.template_id}</span>{/if}
      </label>

      <div class="block">
        <div class="block-label">Frequency</div>
        <div class="seg three" role="group" aria-label="Frequency">
          <button type="button" class:on={schedForm.cadence === 'daily'}
            onclick={() => { if (schedForm) { schedForm.cadence = 'daily'; schedForm.weekday = null; } }}>Daily</button>
          <button type="button" class:on={schedForm.cadence === 'weekly'}
            onclick={() => { if (schedForm) { schedForm.cadence = 'weekly'; if (schedForm.weekday == null || schedForm.weekday > 6) schedForm.weekday = 0; } }}>Weekly</button>
          <button type="button" class:on={schedForm.cadence === 'monthly'}
            onclick={() => { if (schedForm) { schedForm.cadence = 'monthly'; if (schedForm.weekday == null || schedForm.weekday < 1) schedForm.weekday = 1; } }}>Monthly</button>
        </div>
      </div>

      {#if schedForm.cadence === 'weekly'}
        <div class="block" class:bad={!!errs.weekday}>
          <div class="block-label">Day of week</div>
          <div class="days" role="group" aria-label="Weekday">
            {#each WEEKDAYS as d}
              <button type="button" class:on={schedForm.weekday === d.value} title={d.label}
                onclick={() => { if (schedForm) schedForm.weekday = d.value; }}>{d.short}</button>
            {/each}
          </div>
          {#if errs.weekday}<span class="err">{errs.weekday}</span>{/if}
        </div>
      {:else if schedForm.cadence === 'monthly'}
        <div class="block" class:bad={!!errs.weekday}>
          <div class="block-label">Day of month</div>
          <div class="month-days" role="group" aria-label="Day of month">
            {#each Array.from({ length: 31 }, (_, i) => i + 1) as d}
              <button type="button" class:on={schedForm.weekday === d}
                onclick={() => { if (schedForm) schedForm.weekday = d; }}>{d}</button>
            {/each}
          </div>
          <p class="muted small">If the month is shorter (e.g. 31st in February), it runs on the last day.</p>
          {#if errs.weekday}<span class="err">{errs.weekday}</span>{/if}
        </div>
      {/if}

      <div class="block">
        <div class="block-label">Local time</div>
        <div class="time-row">
          <Select value={String(schedForm.hour_local)}
            onchange={(v) => { if (schedForm && v != null) schedForm.hour_local = Number(v); }}
            options={HOURS} />
          <span class="muted small">Server local hour — cron should call <code>manage.py reports</code> at least hourly.</span>
        </div>
      </div>

      <div class="block" class:bad={!!errs.email_groups}>
        <div class="block-label">Send to</div>
        {#if groups.length}
          <div class="group-picks">
            {#each groups as g}
              <button type="button" class="group-chip" class:on={schedForm.email_groups.includes(g.group_key)}
                onclick={() => { if (schedForm) schedForm.email_groups = toggleIn(schedForm.email_groups, g.group_key); }}>
                <span>{g.name}</span>
                <em>{g.member_count}</em>
              </button>
            {/each}
          </div>
        {:else}
          <p class="muted small">No active email groups — create some under Administration → Email groups.</p>
        {/if}
        {#if errs.email_groups}<span class="err">{errs.email_groups}</span>{/if}
      </div>

      <label class="switch">
        <input type="checkbox" bind:checked={schedForm.enabled} />
        <span class="track" aria-hidden="true"></span>
        <span class="switch-text">
          <strong>{schedForm.enabled ? 'Active' : 'Paused'}</strong>
          <span class="muted">{schedForm.enabled ? 'Will run when the schedule matches.' : 'Kept on file but skipped by cron.'}</span>
        </span>
      </label>
    </div>
    {#snippet footer()}
      <button class="btn" onclick={() => (schedForm = null)}>Cancel</button>
      <button class="btn primary" disabled={busy} onclick={saveSchedule}>
        {schedForm.id ? 'Save schedule' : 'Create schedule'}
      </button>
    {/snippet}
  </Modal>
{/if}

<style>
  .layout { display: grid; grid-template-columns: 260px 1fr; gap: 12px; align-items: start; }
  .tmpl-list { list-style: none; margin: 0; padding: 6px; display: flex; flex-direction: column; gap: 2px; }
  .tmpl-list button {
    width: 100%; text-align: left; display: flex; flex-direction: column; gap: 2px;
    padding: 10px 12px; border: 0; border-radius: var(--radius-sm); background: transparent;
    color: var(--text-1); cursor: pointer; font: inherit;
  }
  .tmpl-list button:hover { background: var(--bg-2); }
  .tmpl-list button.on { background: var(--bg-3); }
  .tmpl-list strong { font-size: var(--text-sm); }
  .tmpl-list .muted { font-size: var(--text-xs); color: var(--text-4); }
  .hint { margin: 8px 12px 12px; font-size: var(--text-xs); color: var(--text-4); }
  .hint code { font-family: var(--font-mono); }
  .main { display: flex; flex-direction: column; gap: 12px; min-width: 0; }
  .row { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
  .kpis { display: flex; gap: 18px; padding: 8px 14px; border-bottom: 1px solid var(--border-1); }
  .kpis div { display: flex; flex-direction: column; gap: 2px; }
  .kpis b { font-size: var(--text-lg); }
  .kpis b.asof { font-size: var(--text-sm); font-weight: 600; }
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
  .chk { display: flex; flex-direction: row; align-items: center; gap: 8px; font-weight: 500; color: var(--text-2); font-size: var(--text-sm); }
  fieldset { border: 1px solid var(--border-1); border-radius: var(--radius-sm); padding: 8px 10px; margin: 0; display: flex; flex-wrap: wrap; gap: 8px 14px; }
  fieldset legend { padding: 0 4px; font-size: var(--text-sm); color: var(--text-3); font-weight: 600; }
  .err { color: var(--error); font-weight: 500; font-size: var(--text-xs); }
  .run { margin: 0; padding: 10px; background: var(--bg-2); border: 1px solid var(--border-1); border-radius: var(--radius-sm); font-size: var(--text-xs); max-height: 160px; overflow: auto; }
  .muted { color: var(--text-4); }
  .small { font-size: var(--text-xs); }

  .sched-section .card-head { padding-bottom: 8px; align-items: flex-start; }
  .sched-empty {
    display: flex; align-items: center; gap: 14px; margin: 8px 14px 16px; padding: 18px 16px;
    border: 1px dashed var(--border-2); border-radius: var(--radius-md); color: var(--text-3);
  }
  .sched-empty :global(svg) { flex: none; color: var(--text-4); }
  .sched-empty strong { display: block; color: var(--text-1); margin-bottom: 2px; }
  .sched-empty p { margin: 0; font-size: var(--text-sm); }
  .sched-empty .btn { margin-left: auto; }

  .sched-list { display: flex; flex-direction: column; gap: 8px; padding: 4px 14px 16px; }
  .sched-card {
    display: grid; grid-template-columns: 1fr auto; gap: 8px; align-items: stretch;
    border: 1px solid var(--border-1); border-radius: var(--radius-md); background: var(--bg-1);
    transition: border-color 0.12s, background 0.12s;
  }
  .sched-card:hover { border-color: var(--border-2); background: var(--bg-2); }
  .sched-card.off { opacity: 0.72; }
  .sched-main {
    text-align: left; border: 0; background: transparent; padding: 14px 16px; cursor: pointer;
    color: inherit; font: inherit; display: flex; flex-direction: column; gap: 6px; min-width: 0;
  }
  .sched-top { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .cadence-pill {
    display: inline-flex; align-items: center; height: 20px; padding: 0 8px; border-radius: 999px;
    font-size: var(--text-xs); font-weight: 600; letter-spacing: 0.02em;
    background: var(--bg-3); color: var(--text-2); border: 1px solid var(--border-1);
  }
  .cadence-pill.weekly { background: var(--accent-soft); color: var(--accent-muted); border-color: transparent; }
  .cadence-pill.monthly { background: color-mix(in srgb, #2563eb 12%, transparent); color: #2563eb; border-color: transparent; }
  :global(:root[data-theme='dark']) .cadence-pill.monthly { color: #93c5fd; }
  .sched-when { font-size: var(--text-sm); font-weight: 600; color: var(--text-1); font-variant-numeric: tabular-nums; }
  .paused {
    font-size: var(--text-xs); font-weight: 600; color: var(--text-4);
    padding: 1px 7px; border-radius: 999px; border: 1px solid var(--border-1);
  }
  .sched-name { font-size: var(--text-md); font-weight: 600; color: var(--text-1); }
  .sched-meta { font-size: var(--text-sm); color: var(--text-3); display: flex; flex-wrap: wrap; gap: 4px; min-width: 0; }
  .sched-meta .dot { color: var(--text-4); }
  .sched-last { font-size: var(--text-xs); color: var(--text-4); display: flex; align-items: center; gap: 6px; }
  .status {
    text-transform: uppercase; letter-spacing: 0.03em; font-weight: 700; font-size: 10px;
    padding: 1px 6px; border-radius: 999px; background: var(--bg-3); color: var(--text-3);
  }
  .status.ok { background: var(--success-soft); color: var(--success); }
  .status.bad { background: var(--error-soft); color: var(--error); }
  .sched-actions { display: flex; align-items: center; gap: 2px; padding: 8px 10px; border-left: 1px solid var(--border-1); }

  .sched-form { display: flex; flex-direction: column; gap: 16px; padding: 4px 0 8px; }
  .live-summary {
    display: flex; align-items: flex-start; gap: 10px; padding: 12px 14px;
    background: var(--bg-2); border: 1px solid var(--border-1); border-radius: var(--radius-md);
    font-size: var(--text-sm); color: var(--text-2); line-height: 1.4;
  }
  .live-summary :global(svg) { flex: none; margin-top: 1px; color: var(--accent); }
  .sched-form .field { display: flex; flex-direction: column; gap: 5px; }
  .block { display: flex; flex-direction: column; gap: 8px; }
  .block.bad .block-label { color: var(--error); }
  .block-label { font-size: var(--text-sm); font-weight: 600; color: var(--text-3); }
  .seg {
    display: grid; grid-template-columns: 1fr 1fr; gap: 0; padding: 3px;
    background: var(--bg-2); border: 1px solid var(--border-1); border-radius: var(--radius-md);
  }
  .seg.three { grid-template-columns: 1fr 1fr 1fr; }
  .seg button {
    height: 34px; border: 0; border-radius: calc(var(--radius-md) - 2px); background: transparent;
    color: var(--text-3); font: inherit; font-size: var(--text-sm); font-weight: 600; cursor: pointer;
  }
  .seg button:hover { color: var(--text-1); }
  .seg button.on { background: var(--bg-1); color: var(--text-1); box-shadow: var(--shadow-sm); }
  .days { display: grid; grid-template-columns: repeat(7, 1fr); gap: 6px; }
  .days button {
    height: 36px; border: 1px solid var(--border-1); border-radius: var(--radius-sm);
    background: var(--bg-1); color: var(--text-3); font: inherit; font-size: var(--text-sm);
    font-weight: 600; cursor: pointer;
  }
  .days button:hover { border-color: var(--border-3); color: var(--text-1); }
  .days button.on { background: var(--accent-strong); border-color: var(--accent-strong); color: #fff; }
  .month-days { display: grid; grid-template-columns: repeat(7, 1fr); gap: 6px; }
  .month-days button {
    height: 32px; border: 1px solid var(--border-1); border-radius: var(--radius-sm);
    background: var(--bg-1); color: var(--text-3); font: inherit; font-size: var(--text-sm);
    font-weight: 600; cursor: pointer; font-variant-numeric: tabular-nums;
  }
  .month-days button:hover { border-color: var(--border-3); color: var(--text-1); }
  .month-days button.on { background: var(--accent-strong); border-color: var(--accent-strong); color: #fff; }
  .time-row { display: grid; grid-template-columns: 140px 1fr; gap: 12px; align-items: center; }
  .time-row code { font-family: var(--font-mono); font-size: var(--text-xs); }
  .group-picks { display: flex; flex-wrap: wrap; gap: 8px; }
  .group-chip {
    display: inline-flex; align-items: center; gap: 8px; height: 32px; padding: 0 12px 0 12px;
    border: 1px solid var(--border-2); border-radius: 999px; background: var(--bg-1);
    color: var(--text-2); font: inherit; font-size: var(--text-sm); font-weight: 500; cursor: pointer;
  }
  .group-chip em { font-style: normal; font-size: var(--text-xs); color: var(--text-4); font-variant-numeric: tabular-nums; }
  .group-chip:hover { border-color: var(--border-3); color: var(--text-1); }
  .group-chip.on { background: var(--accent-soft); border-color: transparent; color: var(--accent-muted); }
  .group-chip.on em { color: var(--accent-muted); }
  .switch {
    display: grid; grid-template-columns: 40px 1fr; gap: 12px; align-items: center;
    padding: 12px 14px; border: 1px solid var(--border-1); border-radius: var(--radius-md); cursor: pointer;
  }
  .switch input { position: absolute; opacity: 0; pointer-events: none; }
  .track {
    width: 40px; height: 22px; border-radius: 999px; background: var(--bg-3); border: 1px solid var(--border-2);
    position: relative; transition: background 0.15s, border-color 0.15s;
  }
  .track::after {
    content: ''; position: absolute; top: 2px; left: 2px; width: 16px; height: 16px; border-radius: 50%;
    background: #fff; box-shadow: var(--shadow-sm); transition: transform 0.15s;
  }
  .switch:has(input:checked) .track { background: var(--accent-strong); border-color: var(--accent-strong); }
  .switch:has(input:checked) .track::after { transform: translateX(18px); }
  .switch-text { display: flex; flex-direction: column; gap: 1px; min-width: 0; }
  .switch-text strong { font-size: var(--text-sm); color: var(--text-1); }

  @media (max-width: 960px) {
    .layout { grid-template-columns: 1fr; }
    .time-row { grid-template-columns: 1fr; }
    .sched-card { grid-template-columns: 1fr; }
    .sched-actions { border-left: 0; border-top: 1px solid var(--border-1); justify-content: flex-end; }
    .sched-empty { flex-wrap: wrap; }
    .sched-empty .btn { margin-left: 0; }
    .digest-grid { grid-template-columns: 1fr; }
  }
</style>

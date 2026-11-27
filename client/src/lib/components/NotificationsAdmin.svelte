<script lang="ts">
  // Channels + reminder/escalation rules — all stored in the database.
  import { api, ApiError } from '$lib/api';
  import DataGrid from './DataGrid.svelte';
  import Icon from './Icon.svelte';
  import Modal from './Modal.svelte';
  import Select from './Select.svelte';
  import type { GridColumn } from '$lib/grid';
  import { session } from '$lib/session.svelte';
  import { askConfirm } from '$lib/confirm.svelte';
  import { toast } from '$lib/toast.svelte';
  import { fmtDateTime } from '$lib/format';

  interface Settings {
    enabled: boolean; base_url: string; email_enabled: boolean;
    sendmail_path: string; from_address: string;
    teams_enabled: boolean; teams_webhook_set: boolean; version: number;
  }
  interface Rule {
    id: number; rule_key: string; name: string; kind: string; days: number | null;
    min_days_overdue: number | null; channels: string[]; recipients: string[]; also_notify: string[];
    email_groups: string[];
    severities: string[]; categories: string[]; cooldown_days: number; sort_order: number;
    active: boolean; version: number;
  }
  interface EmailGroup { group_key: string; name: string; active: boolean; member_count: number }
  interface Delivery {
    id: number; rule_key: string; risk_id: number; risk_key: string | null; title: string | null;
    recipient: string; channel: string; sent_at: string; status: string; detail: string | null;
  }

  let settings = $state<Settings | null>(null);
  let rules = $state<Rule[] | null>(null);
  let emailGroups = $state<EmailGroup[]>([]);
  let deliveries = $state<Delivery[]>([]);
  let error = $state<string | null>(null);
  let busy = $state(false);
  let runResult = $state<string | null>(null);
  let webhookUrl = $state('');
  let clearWebhook = $state(false);

  const meta = $derived(session.meta!);
  const ROLE_OPTS = [
    { value: 'remediation_owner', label: 'Remediation owner' },
    { value: 'risk_owner', label: 'Risk owner' },
    { value: 'application_owner', label: 'Application owner' },
  ];
  const CHANNEL_OPTS = [
    { value: 'email', label: 'Email' },
    { value: 'teams', label: 'Streams' },
  ];

  async function load() {
    try {
      const [s, r, d, g] = await Promise.all([
        api.get<Settings>('/api/v1/admin/notifications/settings'),
        api.get<{ items: Rule[] }>('/api/v1/admin/notifications/rules'),
        api.get<{ items: Delivery[] }>('/api/v1/admin/notifications/deliveries'),
        api.get<{ items: EmailGroup[] }>('/api/v1/admin/email-groups'),
      ]);
      settings = s; rules = r.items; deliveries = d.items;
      emailGroups = g.items.filter((x) => x.active); error = null;
      webhookUrl = ''; clearWebhook = false;
    } catch (e) {
      error = e instanceof ApiError ? e.message : String(e);
    }
  }
  $effect(() => { load(); });

  async function saveSettings() {
    if (!settings) return;
    busy = true;
    try {
      const body: Record<string, unknown> = {
        version: settings.version,
        enabled: settings.enabled,
        base_url: settings.base_url,
        email_enabled: settings.email_enabled,
        sendmail_path: settings.sendmail_path,
        from_address: settings.from_address,
        teams_enabled: settings.teams_enabled,
      };
      if (clearWebhook) body.teams_webhook_url = '';
      else if (webhookUrl) body.teams_webhook_url = webhookUrl;
      settings = await api.patch<Settings>('/api/v1/admin/notifications/settings', body);
      webhookUrl = ''; clearWebhook = false;
      toast('Notification settings saved');
    } catch (e) {
      toast(e instanceof ApiError ? e.message : String(e), 'error');
    } finally { busy = false; }
  }

  async function runNow(dry: boolean) {
    busy = true; runResult = null;
    try {
      const r = await api.post<Record<string, unknown>>('/api/v1/admin/notifications/run', {
        dry_run: dry, force: !dry,
      });
      runResult = JSON.stringify(r, null, 2);
      toast(dry ? 'Dry run complete' : 'Notify run complete');
      await load();
    } catch (e) {
      toast(e instanceof ApiError ? e.message : String(e), 'error');
    } finally { busy = false; }
  }

  let edit = $state<Partial<Rule> & { alsoText?: string } | null>(null);
  let errs = $state<Record<string, string>>({});
  function startNew() {
    errs = {};
    edit = {
      rule_key: '', name: '', kind: 'due_within', days: 7, min_days_overdue: null,
      channels: ['email'], recipients: ['remediation_owner', 'risk_owner'], also_notify: [],
      email_groups: [], severities: [], categories: [], cooldown_days: 3, sort_order: 100, active: true, alsoText: '',
    };
  }
  function startEdit(r: Rule) {
    errs = {};
    edit = { ...r, email_groups: r.email_groups ?? [], alsoText: (r.also_notify || []).join('\n') };
  }
  async function saveRule() {
    if (!edit) return;
    busy = true; errs = {};
    const also = (edit.alsoText || '').split(/[\n,;]+/).map((x) => x.trim()).filter(Boolean);
    const body: Record<string, unknown> = {
      name: edit.name, kind: edit.kind, days: edit.kind === 'due_within' ? edit.days : null,
      min_days_overdue: edit.kind === 'overdue' ? (edit.min_days_overdue ?? null) : null,
      channels: edit.channels, recipients: edit.recipients, also_notify: also,
      email_groups: edit.email_groups ?? [],
      severities: edit.severities, categories: edit.categories,
      cooldown_days: edit.cooldown_days, sort_order: edit.sort_order, active: edit.active,
    };
    try {
      if (edit.id) {
        await api.patch(`/api/v1/admin/notifications/rules/${edit.id}`, { ...body, version: edit.version });
        toast('Rule saved');
      } else {
        await api.post('/api/v1/admin/notifications/rules', { ...body, rule_key: edit.rule_key });
        toast('Rule created');
      }
      edit = null;
      await load();
    } catch (e) {
      if (e instanceof ApiError) {
        errs = e.fieldErrors;
        if (!Object.keys(errs).length) toast(e.message, 'error');
      } else toast(String(e), 'error');
    } finally { busy = false; }
  }
  async function removeRule(r: Rule) {
    if (!await askConfirm({
      title: `Delete rule “${r.name}”`,
      message: 'Remove this notification rule?',
      tone: 'danger',
      confirmLabel: 'Delete rule',
    })) return;
    try {
      await api.del(`/api/v1/admin/notifications/rules/${r.id}`);
      toast('Rule deleted');
      await load();
    } catch (e) { toast((e as Error).message, 'error'); }
  }

  function toggleIn(list: string[] | undefined, value: string): string[] {
    const cur = list ?? [];
    return cur.includes(value) ? cur.filter((x) => x !== value) : [...cur, value];
  }

  const ruleCols: GridColumn<Rule>[] = [
    { key: 'name', label: 'Rule', width: 220 },
    { key: 'kind', label: 'When', width: 200, text: (r) =>
      r.kind === 'due_within' ? `Due within ${r.days}d` : (r.min_days_overdue ? `Overdue ≥ ${r.min_days_overdue}d` : 'Overdue') },
    { key: 'channels', label: 'Channels', width: 120, text: (r) => r.channels.join(', ') },
    { key: 'recipients', label: 'Recipients', width: 240, text: (r) =>
      [...r.recipients.map((x) => x.replace(/_/g, ' ')), ...(r.email_groups?.length ? [`groups: ${r.email_groups.join(', ')}`] : [])].join(', ') },
    { key: 'cooldown_days', label: 'Cooldown', width: 90, text: (r) => `${r.cooldown_days}d` },
    { key: 'active', label: 'Active', width: 80, text: (r) => (r.active ? 'Yes' : 'No') },
    { key: 'actions', label: '', width: 140, sortable: false, filterable: false, text: () => '' },
  ];
  const delCols: GridColumn<Delivery>[] = [
    { key: 'sent_at', label: 'When', width: 150, text: (d) => fmtDateTime(d.sent_at) },
    { key: 'rule_key', label: 'Rule', width: 160 },
    { key: 'risk_key', label: 'Risk', width: 110 },
    { key: 'channel', label: 'Channel', width: 80 },
    { key: 'recipient', label: 'Recipient', width: 200 },
    { key: 'status', label: 'Status', width: 90 },
    { key: 'detail', label: 'Detail', width: 260, text: (d) => d.detail ?? '' },
  ];
</script>

{#if error}
  <div class="card empty"><strong>Couldn't load notifications</strong>{error}</div>
{:else if !settings || !rules}
  <div class="card" style="padding:14px">{#each Array(4) as _}<div class="skeleton" style="height:28px;margin-bottom:8px"></div>{/each}</div>
{:else}
  <div class="grid">
    <div class="card">
      <div class="card-head">
        <h3>Channels</h3>
        <div class="row">
          <button class="btn sm" disabled={busy} onclick={() => runNow(true)}>Dry run</button>
          <button class="btn sm primary" disabled={busy || !settings.enabled} onclick={() => runNow(false)} title="Sends for real">Run now</button>
          <button class="btn sm primary" disabled={busy} onclick={saveSettings}>Save</button>
        </div>
      </div>
      <div class="form">
        <label class="chk"><input type="checkbox" bind:checked={settings.enabled} /> Enable scheduled notifications</label>
        <p class="hint">Linux cron should call <code>python manage.py notify</code> daily. Email goes through the host <code>sendmail</code> binary (Postfix / Exim) — no SMTP settings.</p>
        <label>Public UI base URL (deep links)
          <input bind:value={settings.base_url} placeholder="https://lego.example.com" />
        </label>

        <h4>Email (sendmail)</h4>
        <label class="chk"><input type="checkbox" bind:checked={settings.email_enabled} /> Send email via local sendmail</label>
        <div class="two">
          <label>From address<input bind:value={settings.from_address} placeholder="lego@example.com" /></label>
          <label>sendmail path<input bind:value={settings.sendmail_path} placeholder="/usr/sbin/sendmail" /></label>
        </div>

        <h4>Microsoft Teams</h4>
        <label class="chk"><input type="checkbox" bind:checked={settings.teams_enabled} /> Post to Teams webhook</label>
        <label>Incoming webhook URL {#if settings.teams_webhook_set}<span class="muted">(set — paste a new URL to replace)</span>{/if}
          <input type="password" bind:value={webhookUrl} placeholder={settings.teams_webhook_set ? '••••••••' : 'https://…'} autocomplete="off" />
        </label>
        {#if settings.teams_webhook_set}
          <label class="chk"><input type="checkbox" bind:checked={clearWebhook} /> Clear stored webhook</label>
        {/if}
      </div>
      {#if runResult}
        <pre class="run">{runResult}</pre>
      {/if}
    </div>

    <div class="card">
      <div class="card-head">
        <h3>Rules</h3>
        <button class="btn sm primary" onclick={startNew}><Icon name="plus" size={13} />New rule</button>
      </div>
      <DataGrid rows={rules} columns={ruleCols} rowKey={(r) => r.id} onrowopen={startEdit}
        exportName="lego-notify-rules" storageKey="admin-notify-rules" height="320px"
        rowClass={(r) => (r.active ? '' : 'inactive')}>
        {#snippet cell(r: Rule, c: GridColumn<Rule>)}
          {#if c.key === 'actions'}
            <button class="btn ghost sm" onclick={(e) => { e.stopPropagation(); startEdit(r); }}>Edit</button>
            <button class="btn ghost sm" onclick={(e) => { e.stopPropagation(); removeRule(r); }}>Delete</button>
          {:else}{(c.text ? c.text(r) : (r as any)[c.key]) ?? ''}{/if}
        {/snippet}
      </DataGrid>
    </div>
  </div>

  <div class="card" style="margin-top:12px">
    <div class="card-head"><h3>Recent deliveries</h3></div>
    <DataGrid rows={deliveries} columns={delCols} rowKey={(d) => d.id} mode="client" sort="-sent_at"
      exportName="lego-notify-deliveries" storageKey="admin-notify-del" height="280px">
      {#snippet empty()}<strong>No deliveries yet</strong>Run a dry run or wait for cron.{/snippet}
    </DataGrid>
  </div>
{/if}

{#if edit}
  <Modal title={edit.id ? `Edit · ${edit.name}` : 'New notification rule'} onclose={() => (edit = null)} width={560}>
    <div class="form">
      {#if !edit.id}
        <label class:invalid={!!errs.rule_key}>Key
          <input bind:value={edit.rule_key} placeholder="due_soon_14" />
          {#if errs.rule_key}<span class="err">{errs.rule_key}</span>{/if}
        </label>
      {/if}
      <label class:invalid={!!errs.name}>Name
        <input bind:value={edit.name} />
        {#if errs.name}<span class="err">{errs.name}</span>{/if}
      </label>
      <label>When
        <Select value={edit.kind ?? null} onchange={(v) => (edit && (edit.kind = v || 'due_within'))}
          options={[{ value: 'due_within', label: 'Due within N days' }, { value: 'overdue', label: 'Overdue' }]} />
      </label>
      {#if edit.kind === 'due_within'}
        <label class:invalid={!!errs.days}>Days
          <input type="number" min="0" bind:value={edit.days} />
          {#if errs.days}<span class="err">{errs.days}</span>{/if}
        </label>
      {:else}
        <label class:invalid={!!errs.min_days_overdue}>Min days overdue (blank = any overdue)
          <input type="number" min="0" value={edit.min_days_overdue ?? ''}
            oninput={(e) => { const v = (e.target as HTMLInputElement).value; if (edit) edit.min_days_overdue = v === '' ? null : Number(v); }} />
          {#if errs.min_days_overdue}<span class="err">{errs.min_days_overdue}</span>{/if}
        </label>
      {/if}
      <fieldset class:invalid={!!errs.channels}>
        <legend>Channels</legend>
        {#each CHANNEL_OPTS as o}
          <label class="chk"><input type="checkbox" checked={edit.channels?.includes(o.value)}
            onchange={() => edit && (edit.channels = toggleIn(edit.channels, o.value))} />{o.label}</label>
        {/each}
        {#if errs.channels}<span class="err">{errs.channels}</span>{/if}
      </fieldset>
      <fieldset class:invalid={!!errs.recipients}>
        <legend>Recipients (owners on the risk)</legend>
        {#each ROLE_OPTS as o}
          <label class="chk"><input type="checkbox" checked={edit.recipients?.includes(o.value)}
            onchange={() => edit && (edit.recipients = toggleIn(edit.recipients, o.value))} />{o.label}</label>
        {/each}
        {#if errs.recipients}<span class="err">{errs.recipients}</span>{/if}
      </fieldset>
      <fieldset>
        <legend>Email groups</legend>
        {#if emailGroups.length}
          {#each emailGroups as g}
            <label class="chk"><input type="checkbox" checked={edit.email_groups?.includes(g.group_key)}
              onchange={() => edit && (edit.email_groups = toggleIn(edit.email_groups, g.group_key))} />
              {g.name}<span class="muted"> · {g.member_count}</span></label>
          {/each}
        {:else}
          <span class="muted">No active groups — create some under Email groups.</span>
        {/if}
      </fieldset>
      <label>Also notify (emails or user ids, one per line)
        <textarea rows="3" bind:value={edit.alsoText}></textarea>
      </label>
      <fieldset>
        <legend>Severities (optional — empty = all)</legend>
        {#each meta.severities as s}
          <label class="chk"><input type="checkbox" checked={edit.severities?.includes(s.code)}
            onchange={() => edit && (edit.severities = toggleIn(edit.severities, s.code))} />{s.label}</label>
        {/each}
      </fieldset>
      <fieldset>
        <legend>Categories (optional — empty = all)</legend>
        {#each meta.categories as c}
          <label class="chk"><input type="checkbox" checked={edit.categories?.includes(c.code)}
            onchange={() => edit && (edit.categories = toggleIn(edit.categories, c.code))} />{c.label}</label>
        {/each}
      </fieldset>
      <div class="two">
        <label>Cooldown days<input type="number" min="0" bind:value={edit.cooldown_days} /></label>
        <label class="chk mid"><input type="checkbox" bind:checked={edit.active} /> Active</label>
      </div>
    </div>
    {#snippet footer()}
      <button class="btn" onclick={() => (edit = null)}>Cancel</button>
      <button class="btn primary" disabled={busy} onclick={saveRule}>Save</button>
    {/snippet}
  </Modal>
{/if}

<style>
  .grid { display: grid; grid-template-columns: 1.1fr 1fr; gap: 12px; align-items: start; }
  .form { display: flex; flex-direction: column; gap: 10px; padding: 12px 14px 16px; }
  .form label { display: flex; flex-direction: column; gap: 4px; font-size: var(--text-sm); color: var(--text-3); font-weight: 600; }
  .form input, .form textarea { font: inherit; font-weight: 400; color: var(--text-1); }
  .chk { flex-direction: row !important; align-items: center; gap: 8px !important; font-weight: 500 !important; color: var(--text-2) !important; }
  .chk.mid { margin-top: 18px; }
  .two { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
  h4 { margin: 8px 0 0; font-size: var(--text-md); color: var(--text-1); }
  .hint { margin: 0; font-size: var(--text-sm); color: var(--text-4); font-weight: 400; }
  .hint code { font-family: var(--font-mono); font-size: var(--text-xs); }
  .row { display: flex; gap: 6px; }
  .run { margin: 0 14px 14px; padding: 10px; background: var(--bg-2); border: 1px solid var(--border-1); border-radius: var(--radius-sm); font-size: var(--text-xs); max-height: 180px; overflow: auto; }
  fieldset { border: 1px solid var(--border-1); border-radius: var(--radius-sm); padding: 8px 10px; margin: 0; display: flex; flex-wrap: wrap; gap: 8px 14px; }
  fieldset legend { padding: 0 4px; font-size: var(--text-sm); color: var(--text-3); font-weight: 600; }
  fieldset.invalid, label.invalid input { border-color: var(--error); }
  .err { color: var(--error); font-weight: 500; font-size: var(--text-xs); }
  .muted { font-weight: 400; color: var(--text-4); }
  @media (max-width: 1100px) { .grid { grid-template-columns: 1fr; } .two { grid-template-columns: 1fr; } }
</style>

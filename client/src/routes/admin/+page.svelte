<script lang="ts">
  import { glide } from '$lib/glide';
  import { risksOn } from '$lib/session.svelte';
  // Administration — everything here is data: changes apply to every screen
  // on the next request, with no schema change or redeploy.
  import { page } from '$app/state';
  import { goto } from '$app/navigation';
  import { api, ApiError } from '$lib/api';
  import Badge from '$lib/components/Badge.svelte';
  import Icon from '$lib/components/Icon.svelte';
  import Modal from '$lib/components/Modal.svelte';
  import Select from '$lib/components/Select.svelte';
  import ValueListsAdmin from '$lib/components/ValueListsAdmin.svelte';
  import UsersAdmin from '$lib/components/UsersAdmin.svelte';
  import SwciContacts from '$lib/components/SwciContacts.svelte';
  import TeamsAdmin from '$lib/components/TeamsAdmin.svelte';
  import ArchiveAdmin from '$lib/components/ArchiveAdmin.svelte';
  import AuditLog from '$lib/components/AuditLog.svelte';
  import NotificationsAdmin from '$lib/components/NotificationsAdmin.svelte';
  import EmailGroupsAdmin from '$lib/components/EmailGroupsAdmin.svelte';
  import DataGrid from '$lib/components/DataGrid.svelte';
  import SettingsAdmin from '$lib/components/SettingsAdmin.svelte';
  import EmailAdmin from '$lib/components/EmailAdmin.svelte';
  import type { GridColumn } from '$lib/grid';
  import type { Transition } from '$lib/types';
  import { can, reloadMeta, session } from '$lib/session.svelte';
  import { toast } from '$lib/toast.svelte';
  import type { DataType, FieldDef } from '$lib/types';

  const TABS = $derived([
    ...(!risksOn() && (can('application.write') || session.me?.leads_stream) ? [['swcis', 'SWCIs']] : []),
    ...(can('admin.meta') ? [['lists', 'Value lists'], ...(risksOn() ? [['fields', 'Custom fields'], ['lifecycle', 'Lifecycle']] : []),
      ['email', 'Email'], ['email-groups', 'Email groups'], ...(risksOn() ? [['notifications', 'Risk notifications']] : [])] : []),
    ...(!risksOn() ? [] : can('application.write') ? [['swcis', 'SWCIs']] : []),
    ...(can('admin.users') ? [['users', 'Users & access'], ['teams', 'Streams']] : session.me?.leads_stream && !risksOn() ? [['mystreams', 'My streams']] : []),
    ...(can('admin.archive') && risksOn() ? [['archive', 'Archive']] : []),
    ...(can('admin.audit') ? [['audit', 'Audit log']] : []),
    ...(can('admin.meta') ? [['settings', 'Settings']] : [])
  ] as [string, string][]);
  const TICON: Record<string, string> = { swcis: 'apps', lists: 'list', fields: 'columns', lifecycle: 'refresh', email: 'mail', 'email-groups': 'inbox', notifications: 'bell', users: 'user', teams: 'team', mystreams: 'team', archive: 'history', audit: 'shield', settings: 'settings' };
  const tab = $derived(page.url.searchParams.get('tab') || TABS[0]?.[0] || 'lists');
  const meta = $derived(session.meta!);
  const TYPES: DataType[] = ['text', 'number', 'date', 'boolean', 'dropdown', 'multiselect', 'url', 'user'];
  const TYPE_LABELS: Record<DataType, string> = { text: 'Text', number: 'Number', date: 'Date', boolean: 'Yes / No',
    dropdown: 'Dropdown (one)', multiselect: 'Multi-select', url: 'Link (URL)', user: 'User' };

  async function run(fn: () => Promise<unknown>, ok: string): Promise<boolean> {
    try { await fn(); await reloadMeta(); toast(ok); return true; }
    catch (e) {
      if (e instanceof ApiError) { errs = e.fieldErrors; toast(Object.keys(errs).length ? 'Please fix the highlighted fields' : e.message, 'error'); }
      else toast(String(e), 'error');
      return false;
    }
  }
  let errs = $state<Record<string, string>>({});

  // ── custom fields ────────────────────────────────────────────────────
  let fieldEdit = $state<Partial<FieldDef> & { optionsText?: string } | null>(null);
  function newField() {
    errs = {};
    fieldEdit = { entity: 'risk', key: '', label: '', data_type: 'text', required: false, searchable: false, filterable: false,
      show_in_grid: false, active: true, categories: [], optionsText: '', validation: {}, help_text: '' };
  }
  function editField(f: FieldDef) {
    errs = {};
    fieldEdit = { ...f, categories: f.categories ?? [], validation: { ...f.validation },
      optionsText: f.options.map((o) => (o.label && o.label !== o.value ? `${o.value} | ${o.label}` : o.value)).join('\n') };
  }
  async function saveField() {
    const f = fieldEdit!;
    const options = (f.optionsText || '').split('\n').map((l) => l.trim()).filter(Boolean)
      .map((l) => { const [v, ...rest] = l.split('|'); return { value: v.trim(), label: (rest.join('|').trim() || v.trim()) }; });
    const v = Object.fromEntries(Object.entries(f.validation || {}).filter(([, x]) => x !== '' && x !== null && x !== undefined));
    const body: Record<string, any> = {
      label: f.label, help_text: f.help_text || null, required: f.required, searchable: f.searchable, filterable: f.filterable,
      show_in_grid: f.show_in_grid, active: f.active, categories: f.categories?.length ? f.categories : null, validation: v,
      sort_order: f.sort_order ?? 0
    };
    if (f.data_type === 'dropdown' || f.data_type === 'multiselect') body.options = options;
    const ok = f.id
      ? await run(() => api.patch(`/api/v1/admin/fields/${f.id}`, { ...body, version: f.version }), `Saved “${f.label}”`)
      : await run(() => api.post('/api/v1/admin/fields', { ...body, entity: f.entity, key: f.key, data_type: f.data_type }), `Field “${f.label}” created`);
    if (ok) fieldEdit = null;
  }
  function keyFromLabel() {
    if (fieldEdit && !fieldEdit.id && fieldEdit.label && !fieldEdit.key)
      fieldEdit.key = fieldEdit.label.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '').replace(/^(\d)/, 'f_$1').slice(0, 60);
  }

  // ── transitions ──────────────────────────────────────────────────────
  let nt = $state<{ from_status: string | null; to_status: string | null; label: string; permission: string | null; requires_reason: boolean; requires_evidence: boolean; requires_approval: boolean; requires_expiry: boolean }>(
    { from_status: null, to_status: null, label: '', permission: null, requires_reason: false, requires_evidence: false, requires_approval: false, requires_expiry: false });
  async function addTransition() {
    const b = { ...nt, permission: nt.permission || null, label: nt.label || null };
    if (await run(() => api.post('/api/v1/admin/transitions', b), 'Transition added'))
      nt = { from_status: null, to_status: null, label: '', permission: null, requires_reason: false, requires_evidence: false, requires_approval: false, requires_expiry: false };
  }
  const statusLabel = (c: string) => meta.statuses.find((s) => s.code === c)?.label ?? c;
  const fieldCols: GridColumn<FieldDef>[] = [
    { key: 'label', label: 'Field', width: 220 },
    { key: 'key', label: 'Key', width: 150 },
    { key: 'entity', label: 'Applies to', width: 110 },
    { key: 'data_type', label: 'Type', width: 150, text: (f) => TYPE_LABELS[f.data_type] + (f.options.length ? ` · ${f.options.length} options` : '') },
    { key: 'categories', label: 'Categories', width: 160, text: (f) => f.categories?.join(', ') || 'all' },
    { key: 'flags', label: 'Flags', width: 260, sortable: false,
      text: (f) => [f.required && 'required', f.filterable && 'filter', f.searchable && 'search', f.show_in_grid && 'grid', !f.active && 'inactive'].filter(Boolean).join(', ') },
    { key: 'edit', label: '', width: 80, sortable: false, filterable: false, text: () => '' }
  ];
  const trCols: GridColumn<Transition>[] = [
    { key: 'from_status', label: 'From', width: 170, text: (t) => statusLabel(t.from_status) },
    { key: 'to_status', label: 'To', width: 170, text: (t) => statusLabel(t.to_status) },
    { key: 'label', label: 'Action', width: 200, text: (t) => t.label ?? '' },
    { key: 'requires', label: 'Requires', width: 220, sortable: false,
      text: (t) => [t.requires_reason && 'reason', t.requires_evidence && 'evidence', t.requires_approval && 'four-eyes approval', t.requires_expiry && 'end date', t.permission].filter(Boolean).join(' · ') },
    { key: 'del', label: '', width: 60, sortable: false, filterable: false, text: () => '' }
  ];
</script>

<div class="page">
  <div class="page-head">
    <div><h1>Administration</h1><div class="sub">{risksOn() ? 'Configure what a risk is. Changes' : 'SWCIs, people and settings. Changes'} apply immediately everywhere, and are audited.</div></div>
  </div>

  {#if !TABS.length}
    <div class="card empty"><strong>Administrators only</strong>You need the admin role to change configuration.</div>
  {:else}
    <div class="tabs" use:glide>
      {#each TABS as [k, l]}<button class:on={tab === k} onclick={() => goto(k === 'mystreams' ? '/streams' : '/admin?tab=' + k, { replaceState: true, noScroll: true })}><Icon name={TICON[k] ?? 'settings'} size={15} />{l}</button>{/each}
    </div>

    {#if tab === 'swcis' && (can('application.write') || session.me?.leads_stream)}
      <SwciContacts />

    {:else if tab === 'audit' && can('admin.audit')}
      <AuditLog />

    {:else if tab === 'archive' && can('admin.archive')}
      <ArchiveAdmin />

    {:else if tab === 'teams' && can('admin.users')}
      <TeamsAdmin />

    {:else if tab === 'users' && can('admin.users')}
      <UsersAdmin />

    {:else if tab === 'lists' && can('admin.meta')}
      <ValueListsAdmin />

    {:else if tab === 'settings' && can('admin.meta')}
  <SettingsAdmin />
{:else if tab === 'email' && can('admin.meta')}
      <EmailAdmin />

    {:else if tab === 'email-groups' && can('admin.meta')}
      <EmailGroupsAdmin />

    {:else if tab === 'notifications' && can('admin.meta')}
      <NotificationsAdmin />

    {:else if tab === 'fields'}
      <div class="card">
        <div class="card-head"><h3>Custom fields</h3><button class="btn sm primary" onclick={newField}><Icon name="plus" size={13} />New field</button></div>
        <div class="tight">
          <DataGrid rows={meta.fields} columns={fieldCols} rowKey={(f) => f.id} onrowopen={editField} exportName="lego-custom-fields"
            storageKey="admin-fields" height="calc(100vh - 290px)" rowClass={(f) => (f.active ? '' : 'inactive')}>
            {#snippet empty()}<strong>No custom fields yet</strong>Add one to capture extra details without a schema change.{/snippet}
            {#snippet cell(f: FieldDef, c: GridColumn<FieldDef>)}
              {#if c.key === 'label'}<b>{f.label}</b>{#if f.help_text} <span class="muted small">· {f.help_text}</span>{/if}
              {:else if c.key === 'key'}<span class="mono muted">{f.key}</span>
              {:else if c.key === 'data_type'}<span class="chip">{TYPE_LABELS[f.data_type]}</span>{#if f.options.length}<span class="muted small"> · {f.options.length} options</span>{/if}
              {:else if c.key === 'flags'}
                <span class="flags">
                  {#if f.required}<span class="chip warn">required</span>{/if}
                  {#if f.filterable}<span class="chip accent">filter</span>{/if}
                  {#if f.searchable}<span class="chip accent">search</span>{/if}
                  {#if f.show_in_grid}<span class="chip">grid</span>{/if}
                  {#if !f.active}<span class="chip">inactive</span>{/if}
                </span>
              {:else if c.key === 'edit'}<button class="btn ghost sm" onclick={() => editField(f)}><Icon name="edit" size={13} />Edit</button>
              {:else}{f.entity === 'risk' && c.key === 'entity' ? 'Risks' : c.key === 'entity' ? 'Applications' : f.categories?.join(', ') || 'all'}{/if}
            {/snippet}
          </DataGrid>
        </div>
      </div>

    {:else if tab === 'lifecycle'}
      <div class="card">
        <div class="card-head"><h3>Allowed transitions</h3>
          <span class="muted small">Statuses themselves (names, colours, order, open/closed) are managed in <a href="/admin?tab=lists">Value lists → Statuses</a>.</span></div>
        <div class="tight">
          <DataGrid rows={meta.transitions} columns={trCols} rowKey={(t) => t.id} exportName="lego-transitions" storageKey="admin-transitions" height="360px">
            {#snippet cell(t: Transition, c: GridColumn<Transition>)}
              {#if c.key === 'from_status'}<Badge kind="status" code={t.from_status} />
              {:else if c.key === 'to_status'}<Badge kind="status" code={t.to_status} />
              {:else if c.key === 'del'}<button class="btn ghost sm danger" aria-label="Remove transition" onclick={() => run(() => api.del(`/api/v1/admin/transitions/${t.id}`), 'Transition removed')}><Icon name="trash" size={13} /></button>
              {:else if c.key === 'requires'}{[t.requires_reason && 'reason', t.requires_evidence && 'evidence', t.requires_approval && 'four-eyes approval', t.requires_expiry && 'end date', t.permission].filter(Boolean).join(' · ') || '—'}
              {:else}{t.label ?? '—'}{/if}
            {/snippet}
          </DataGrid>
        </div>
        <div class="card-body">
            <div class="newtr">
              <div class="w150"><Select size="sm" bind:value={nt.from_status} placeholder="From…" label="From status"
                options={meta.statuses.map((s) => ({ value: s.code, label: s.label, color: s.color }))} /></div>
              <div class="w150"><Select size="sm" bind:value={nt.to_status} placeholder="To…" label="To status"
                options={meta.statuses.map((s) => ({ value: s.code, label: s.label, color: s.color }))} /></div>
              <input bind:value={nt.label} placeholder="Button label" />
              <div class="w180"><Select size="sm" bind:value={nt.permission} placeholder="No extra permission" clearable label="Extra permission"
                options={meta.permissions.map((p) => ({ value: p, label: p }))} /></div>
              <label class="row small"><input type="checkbox" bind:checked={nt.requires_reason} />reason</label>
              <label class="row small"><input type="checkbox" bind:checked={nt.requires_evidence} />evidence</label>
              <label class="row small" title="A second person who holds the permission must approve"><input type="checkbox" bind:checked={nt.requires_approval} />approval</label>
              <label class="row small" title="Ask for an end date; the risk comes back for review when it passes"><input type="checkbox" bind:checked={nt.requires_expiry} />end date</label>
              <button class="btn sm primary" disabled={!nt.from_status || !nt.to_status} onclick={addTransition}>Add</button>
            </div>
        </div>
      </div>
    {/if}
  {/if}
</div>

{#if fieldEdit}
  {@const f = fieldEdit}
  <Modal title={f.id ? `Edit field · ${f.label}` : 'New custom field'} onclose={() => (fieldEdit = null)} width={640}>
    <div class="form">
      <label class="field">Label <span class="req">*</span><input bind:value={f.label} onblur={keyFromLabel} class:invalid={!!errs.label} />
        {#if errs.label}<span class="field-error">{errs.label}</span>{/if}</label>
      <label class="field">Key <span class="req">*</span><input bind:value={f.key} disabled={!!f.id} class="mono" class:invalid={!!errs.key} />
        {#if errs.key}<span class="field-error">{errs.key}</span>{:else}<span class="hint">Stable identifier; cannot change later</span>{/if}</label>
      <div class="field">Applies to<div class="mt"><Select value={f.entity ?? 'risk'} disabled={!!f.id} onchange={(v) => (f.entity = v as any)}
        options={[{ value: 'risk', label: 'Risks' }, { value: 'application', label: 'Applications' }]} /></div></div>
      <div class="field">Type<div class="mt"><Select value={f.data_type ?? 'text'} disabled={!!f.id} onchange={(v) => (f.data_type = v as DataType)}
        options={TYPES.map((t) => ({ value: t, label: TYPE_LABELS[t] }))} /></div>
        {#if f.id}<span class="hint">Type can't change once created</span>{/if}</div>
      <label class="field span">Help text<input bind:value={f.help_text} placeholder="Shown under the input" /></label>
      {#if f.data_type === 'dropdown' || f.data_type === 'multiselect'}
        <label class="field span">Options — one per line, optionally <code>value | Label</code>{#if f.id} · colours and order: <a href="/admin?tab=lists">Value lists</a>{/if}
          <textarea bind:value={f.optionsText} rows="5" class="mono" class:invalid={!!errs.options}></textarea>
          {#if errs.options}<span class="field-error">{errs.options}</span>{/if}</label>
      {/if}
      {#if f.data_type === 'number'}
        <label class="field">Minimum<input type="number" bind:value={f.validation!.min} /></label>
        <label class="field">Maximum<input type="number" bind:value={f.validation!.max} /></label>
      {/if}
      {#if f.data_type === 'text'}
        <label class="field">Max length<input type="number" bind:value={f.validation!.max_length} /></label>
        <label class="field">Pattern (regex)<input bind:value={f.validation!.regex} class="mono" class:invalid={!!errs['validation.regex']} />
          {#if errs['validation.regex']}<span class="field-error">{errs['validation.regex']}</span>{/if}</label>
      {/if}
      {#if f.entity === 'risk'}
        <div class="field span">Only for categories <span class="hint">(none selected = all)</span>
          <div class="cats">{#each meta.categories as c}
            <button type="button" class="chip" class:accent={f.categories?.includes(c.code)}
              onclick={() => (f.categories = f.categories?.includes(c.code) ? f.categories.filter((x) => x !== c.code) : [...(f.categories ?? []), c.code])}>{c.label}</button>
          {/each}</div></div>
      {/if}
      <div class="span flagset">
        <label><input type="checkbox" bind:checked={f.required} />Required</label>
        <label><input type="checkbox" bind:checked={f.filterable} />Filterable</label>
        <label><input type="checkbox" bind:checked={f.searchable} />Searchable</label>
        <label><input type="checkbox" bind:checked={f.show_in_grid} />Default grid column</label>
        <label><input type="checkbox" bind:checked={f.active} />Active</label>
      </div>
    </div>
    {#snippet footer()}
      <button class="btn" onclick={() => (fieldEdit = null)}>Cancel</button>
      <button class="btn primary" onclick={saveField}>{f.id ? 'Save' : 'Create field'}</button>
    {/snippet}
  </Modal>
{/if}



<style>
  .tabs { display: flex; gap: 2px; margin-bottom: 12px; border-bottom: 1px solid var(--border-1); }
  .tabs button { padding: 8px 14px; border: 0; border-bottom: 2px solid transparent; background: none; color: var(--text-3); font: inherit; font-weight: 500; cursor: pointer; }
  .tabs button.on { color: var(--text-1); border-bottom-color: var(--accent); }
  .tight { padding-top: 6px; }
  .flags { display: flex; gap: 4px; flex-wrap: wrap; }
  .newtr { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
  :global(tr.inactive td) { opacity: 0.55; }
  .newtr input { height: 26px; padding: 0 6px; }
  .w150 { width: 150px; }
  .w180 { width: 180px; }
  .mt { margin-top: 4px; }
  .form { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
  .span { grid-column: span 2; }
  .hint { font-weight: 400; color: var(--text-4); }
  .cats { display: flex; flex-wrap: wrap; gap: 5px; margin-top: 4px; }
  .cats .chip { cursor: pointer; font: inherit; font-size: var(--text-sm); }
  .flagset { display: flex; flex-wrap: wrap; gap: 16px; font-size: var(--text-md); }
  .flagset label { display: flex; align-items: center; gap: 6px; }
</style>

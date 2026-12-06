<script lang="ts">
  import DatePicker from './DatePicker.svelte';
  // The data under one initiative: its own columns, the rows, add / edit /
  // bulk paste, and schema setup (from scratch, a template, or pasted data).
  import { api, ApiError } from '$lib/api';
  import DataGrid from './DataGrid.svelte';
  import EditCell, { type EditKind } from './EditCell.svelte';
  import FieldInput from './FieldInput.svelte';
  import Icon from './Icon.svelte';
  import Modal from './Modal.svelte';
  import PasteWizard from './PasteWizard.svelte';
  import ResyncWizard from './ResyncWizard.svelte';
  import SchemaEditor from './SchemaEditor.svelte';
  import Select from './Select.svelte';
  import FilterMenu from './FilterMenu.svelte';
  import { crewFilterOptions, crewFits } from '$lib/crews.svelte';
  import { askConfirm } from '$lib/confirm.svelte';
  import WorkItemDialog from './WorkItemDialog.svelte';
  import { STAGE, STAGES } from '$lib/explorer';
  import { ago, fmtDate, fmtDateTime, fmtValue, humanize } from '$lib/format';
  import type { GridColumn } from '$lib/grid';
  import { drafts, draft, errorsByRow, keyList, payload, HAND_OPTIONS, toFieldDef, type Draft, type Item, type Items, type Schema, type Template } from '$lib/schema';
  import { can, myTeams, personName, risksOn, session, teamOf, teamOptions, userOptions } from '$lib/session.svelte';
  import { toast } from '$lib/toast.svelte';
  import type { Application, AuditEvent, Page } from '$lib/types';

  let { id, name, code }: { id: number; name: string; code: string } = $props();
  const base = $derived(`/api/v1/initiatives/${id}`);

  let schema = $state<Schema | null>(null);
  let data = $state<Items | null>(null);
  let templates = $state<Template[]>([]);
  let error = $state<string | null>(null);
  let seq = 0;
  async function load() {
    const n = ++seq;
    try {
      const [s, i, t] = await Promise.all([api.get<Schema>(base + '/schema'), api.get<Items>(base + '/items'),
        api.get<{ items: Template[] }>('/api/v1/schema-templates')]);
      if (n !== seq) return;
      schema = s; data = i; templates = t.items; error = null;
    } catch (e) { if (n === seq) error = e instanceof ApiError ? e.message : String(e); }
  }
  $effect(() => { void id; schema = null; data = null; selected = []; load(); });

  const active = $derived((schema?.columns ?? []).filter((c) => c.active));
  const isAdmin = $derived(can('risk.read_all'));
  const inMine = (i: Item) => isAdmin || (i.stream_id !== null && myTeams.ids.includes(i.stream_id));
  const say = (e: unknown) => toast(e instanceof ApiError ? Object.values(e.fieldErrors)[0] ?? e.message : String(e), 'error', 6000);

  // ── grid ─────────────────────────────────────────────────────────────
  const WIDTH: Record<string, number> = { number: 100, date: 120, boolean: 90, dropdown: 140, text: 180 };
  const cols = $derived<GridColumn<Item>[]>([
    ...(data?.can_edit ? [{ key: 'edit', label: '', width: 46, sortable: false, filterable: false, text: () => '' }] : []),
    { key: 'application', label: 'SWCI', width: 110, value: (r) => r.application?.swci ?? '', text: (r) => r.application?.swci ?? '' },
    { key: 'status', label: 'Status', width: 152, value: (r) => r.stage, text: (r) => STAGE[r.stage].label, editable: (r) => !!data?.can_edit && !r.work_open },
    ...active.map((c): GridColumn<Item> => ({
      key: 'a.' + c.key, label: c.label, width: WIDTH[c.type] ?? 170, align: c.type === 'number' ? 'right' : undefined,
      value: (r) => r.attributes[c.key!], editable: () => !!data?.can_edit && c.type !== 'multiselect',
    })),
    { key: 'owner', label: 'Owner', width: 140, text: (r) => personName(r.owner), value: (r) => personName(r.owner), editable: () => !!data?.can_edit },
    { key: 'due_date', label: 'Due', width: 115, editable: () => !!data?.can_edit },
    { key: 'stream', label: 'Stream', width: 130, value: (r) => teamOf(r.stream_id)?.name ?? '', text: (r) => teamOf(r.stream_id)?.name ?? '' },
    { key: 'crew', label: 'Crew', width: 110, value: (r) => r.application?.crew ?? '', text: (r) => r.application?.crew ?? '' },
    ...(risksOn() ? [{ key: 'risk', label: 'Risk', width: 100, value: (r: Item) => r.risk?.risk_key ?? '', text: (r: Item) => r.risk?.risk_key ?? '' }] : []),
  ]);
  let selected = $state<(string | number)[]>([]);
  // Crew filter: the rows of the chosen crews' SWCIs ("No crew" for SWCIs in none, and rows without a SWCI).
  let crewSel = $state<string[]>([]);
  const crewOpts = $derived(crewFilterOptions([...new Map((data?.items ?? []).map((r) => [r.application?.id ?? 0, r.application?.crew])).values()]));
  const shown = $derived((data?.items ?? []).filter((r) => crewFits(crewSel, r.application?.crew)));
  $effect(() => { void crewSel; selected = []; });
  let editing = $state<{ id: number; key: string } | null>(null);
  function editorFor(r: Item, key: string): { kind: EditKind; value: any; options?: any[] } {
    if (key === 'status') return { kind: 'select', value: r.stage === 'done' ? 'done' : 'todo', options: HAND_OPTIONS };
    if (key === 'owner') return { kind: 'select', value: r.owner ?? '', options: [{ value: '', label: '— no owner —' }, ...userOptions(r.owner)] };
    if (key === 'due_date') return { kind: 'date', value: r.due_date ?? '' };
    const c = active.find((x) => 'a.' + x.key === key)!;
    const v = r.attributes[c.key!];
    if (c.type === 'dropdown') return { kind: 'select', value: v ?? '', options: [{ value: '', label: '— none —' }, ...c.options.map((o) => ({ value: o, label: o }))] };
    if (c.type === 'boolean') return { kind: 'bool', value: !!v };
    return { kind: c.type === 'number' || c.type === 'date' ? c.type : 'text', value: v ?? '' };
  }
  async function saveCell(r: Item, key: string, value: any) {
    editing = null;
    const body: Record<string, any> = { version: r.version };
    if (key.startsWith('a.')) body.attributes = { [key.slice(2)]: value }; else body[key] = value;
    await patch(r, body);
  }
  async function patch(r: Item, body: Record<string, any>): Promise<boolean> {
    try {
      const u = await api.patch<Item & { gone?: boolean }>(`${base}/items/${r.id}`, body);
      if (u.gone) toast('Saved. The row now belongs to someone else, so it left your view.', 'ok', 4500);
      await load();
      return true;
    } catch (e) { if (e instanceof ApiError && e.status === 409) load(); throw e; }
  }
  const cellSave = (r: Item, key: string, v: any) => { saveCell(r, key, v).catch(say); };

  async function bulk(body: Record<string, unknown>, msg: (n: number) => string) {
    try {
      const r = await api.post<{ changed: number }>(base + '/items/bulk', { ids: selected, ...body });
      toast(msg(r.changed), 'ok', 3000); selected = []; await load();
    } catch (e) { say(e); }
  }
  async function removeRows(ids: (string | number)[]) {
    if (!await askConfirm({ title: `Delete ${ids.length} row${ids.length === 1 ? '' : 's'}`, message: `Permanently delete ${ids.length === 1 ? 'this row' : 'these rows'} from ${name}?`,
      detail: 'The values stay in the audit log, but the rows cannot be restored.', tone: 'danger', confirmLabel: 'Delete' })) return;
    selected = ids;
    await bulk({ delete: true }, (n) => `${n} row${n === 1 ? '' : 's'} deleted`);
  }

  // ── add / edit one row ───────────────────────────────────────────────
  let form = $state<null | { row: Item | null; attrs: Record<string, any>; status: string; owner: string | null; due: string; app: string | null; stream: string | null; risk: string }>(null);
  let errs = $state<Record<string, string>>({});
  let busy = $state(false);
  let another = $state(false);
  let apps = $state<Application[]>([]);
  function openForm(r: Item | null) {
    errs = {};
    form = { row: r, attrs: r ? { ...r.attributes } : {}, status: r?.stage === 'done' ? 'done' : 'todo', owner: r?.owner ?? null, due: r?.due_date ?? '',
      app: r?.application ? String(r.application.id) : null, stream: null, risk: r?.risk?.risk_key ?? '' };
    if (!apps.length) api.get<Page<Application>>('/api/v1/applications?page_size=500&sort=swci').then((x) => (apps = x.items)).catch(() => {});
  }
  const myStream = (s?: number | null) => isAdmin || (!!s && myTeams.ids.includes(s));
  const appOpts = $derived.by(() => {
    const o = apps.filter((a) => myStream(a.stream_id)).map((a) => ({ value: String(a.id), label: a.swci, hint: a.name }));
    const cur = form?.row?.application;
    return cur && !o.some((x) => x.value === String(cur.id)) ? [{ value: String(cur.id), label: cur.swci, hint: cur.name }, ...o] : o;
  });
  const streamOpts = $derived(teamOptions().filter((o) => myStream(Number(o.value))));
  const appStream = $derived(form?.app ? apps.find((a) => String(a.id) === form!.app)?.stream_id ?? null : null);
  async function saveForm() {
    if (!form) return;
    busy = true; errs = {};
    const attrs = Object.fromEntries(active.map((c) => [c.key!, form!.attrs[c.key!] ?? null]));
    const body: Record<string, any> = { attributes: attrs, ...(!form.row || (!form.row.work_open && form.status !== (form.row.stage === 'done' ? 'done' : 'todo')) ? { status: form.status } : {}), owner: form.owner, due_date: form.due || null };
    const r = form.row, appId = form.app ? Number(form.app) : null;
    // Only send what changed: values the user can't see (a hidden linked risk) must not be wiped.
    if (!r || appId !== (r.application?.id ?? null)) body.application_id = appId;
    if (form.stream) body.stream_id = Number(form.stream);
    if (form.risk.trim().toUpperCase() !== (r?.risk?.risk_key ?? '')) body.risk_key = form.risk.trim();
    if (r) body.attributes = Object.fromEntries(Object.entries(attrs).filter(([k, v]) => JSON.stringify(v) !== JSON.stringify(r.attributes[k] ?? null)));
    try {
      if (r) { await patch(r, { ...body, version: r.version }); toast('Row saved', 'ok', 2000); form = null; }
      else {
        await api.post(base + '/items', body);
        toast('Row added', 'ok', 2000);
        if (another) form = { ...form, attrs: {}, risk: '' }; else form = null;
        await load();
      }
    } catch (e) {
      if (e instanceof ApiError) { errs = e.fieldErrors; if (!Object.keys(errs).length) toast(e.message, 'error', 6000); } else say(e);
    } finally { busy = false; }
  }
  function rowMenu(r: Item) {
    const m: { label: string; act: () => void; sep?: boolean; danger?: boolean }[] = [
      { label: data?.can_edit ? 'Edit row' : 'Open row', act: () => openForm(r) },
      { label: 'Show history', act: () => showHistory(r) },
    ];
    if (data?.can_edit) {
      const me = session.me?.user_id;
      if (me && r.owner !== me) m.push({ label: 'Assign to me', act: () => cellSave(r, 'owner', me) });
      if (r.work_id) m.push({ label: 'Open the work', act: () => (workId = r.work_id) });
      if (!r.work_open) HAND_OPTIONS.filter((s) => s.value !== (r.stage === 'done' ? 'done' : 'todo')).forEach((s, i) => m.push({ label: `Mark ${s.label.toLowerCase()}`, sep: i === 0, act: () => cellSave(r, 'status', s.value) }));
      if (inMine(r)) m.push({ label: 'Delete row…', sep: true, danger: true, act: () => removeRows([r.id]) });
    }
    return m;
  }

  // ── history ──────────────────────────────────────────────────────────
  const ACTION: Record<string, string> = {
    created: 'created the row', updated: 'updated the row', deleted: 'deleted the row',
  };
  let hist = $state<{ row: Item; items: AuditEvent[] | null; error: string | null } | null>(null);
  async function showHistory(r: Item) {
    hist = { row: r, items: null, error: null };
    try {
      const res = await api.get<{ items: AuditEvent[] }>(`${base}/items/${r.id}/history`);
      if (hist?.row.id === r.id) hist = { row: r, items: res.items, error: null };
    } catch (e) {
      if (hist?.row.id === r.id) hist = { row: r, items: null, error: e instanceof ApiError ? e.message : String(e) };
    }
  }
  function showSelectedHistory() {
    if (selected.length !== 1 || !data) return;
    const r = data.items.find((i) => i.id === selected[0]);
    if (r) showHistory(r);
  }
  function fieldLabel(f: string): string {
    if (f === 'application_id') return 'SWCI';
    if (f === 'risk_id') return 'Risk';
    if (f === 'due_date') return 'Due date';
    if (f === 'stream_id') return 'Stream';
    if (f === 'key_value') return 'Key';
    if (f === 'external_status') return 'External status';
    const col = active.find((c) => c.key === f);
    return col?.label ?? humanize(f);
  }
  function showVal(field: string, v: any): string {
    if (v === null || v === undefined || v === '') return '—';
    if (field === 'status') return STAGE[v as keyof typeof STAGE]?.label ?? fmtValue(v);
    if (field === 'owner' || field === 'updated_by' || field === 'created_by' || field === 'external_checked_by') return personName(v) || fmtValue(v);
    if (field === 'due_date' || field === 'external_checked_at') return typeof v === 'string' ? (fmtDate(v.slice(0, 10)) || fmtValue(v)) : fmtValue(v);
    if (field === 'stream_id') return teamOf(Number(v))?.name ?? fmtValue(v);
    if (typeof v === 'boolean') return v ? 'Yes' : 'No';
    if (Array.isArray(v)) return v.join(', ');
    if (typeof v === 'object') return JSON.stringify(v);
    return fmtValue(v);
  }
  function rowTitle(r: Item): string {
    const parts = keyList(schema?.key_column).map((k) => r.attributes[k]).filter((v) => v !== null && v !== undefined && v !== '');
    const key = parts.length ? parts.join(' · ') : null;
    const swci = r.application?.swci;
    if (key && swci) return `${key} · ${swci}`;
    return key || swci || `Row ${r.id}`;
  }

  // ── schema ───────────────────────────────────────────────────────────
  let sf = $state<null | { rows: Draft[]; template: string | null; saveAs: string }>(null);
  let colErrs = $state<Record<number, string>>({});
  let tplName = $state<string | null>(null);
  let paste = $state(false);
  let resync = $state(false);
  function openSchema() { colErrs = {}; sf = { rows: schema?.columns.length ? drafts(schema.columns, schema.key_column) : [draft()], template: null, saveAs: '' }; }
  function applyTemplate(tid: string | null) {
    const t = templates.find((x) => String(x.id) === tid);
    if (!t || !sf) return;
    // Copies: existing columns stay, template columns with a new name are added.
    const have = new Set(sf.rows.filter((r) => r.active).map((r) => r.label.trim().toLowerCase()));
    const add = drafts(t.columns, sf.rows.some((r) => r.isKey) ? null : t.key_column).filter((c) => !have.has(c.label.toLowerCase()));
    for (const a of add) a.key = undefined;
    sf.rows = [...sf.rows.filter((r) => r.key || r.label.trim()), ...add];
    sf.template = t.name;
  }
  function startFrom(tid: string | null) { openSchema(); applyTemplate(tid); }
  async function saveSchema() {
    if (!sf || !schema) return;
    busy = true; colErrs = {};
    const p = payload(sf.rows);
    try {
      await api.put(base + '/schema', { columns: p.columns, key_column: p.key_column, version: schema.version, template_name: sf.template ?? undefined });
      toast('Columns saved', 'ok', 2200); sf = null; await load();
    } catch (e) {
      if (e instanceof ApiError && Object.keys(e.fieldErrors).length) colErrs = errorsByRow(e.fieldErrors, p.uids); else say(e);
    } finally { busy = false; }
  }
  async function saveTemplate() {
    if (!tplName?.trim()) return;
    try {
      await api.post('/api/v1/schema-templates', { name: tplName.trim(), from_initiative: id });
      toast(`Template “${tplName.trim()}” saved`, 'ok', 3000, { href: '/initiatives/templates', text: 'Templates' }); tplName = null; load();
    } catch (e) { say(e); }
  }
  let workId = $state<number | null>(null);
  const pct = $derived(data?.items.length ? Math.round(((data.stages.done ?? 0) / data.items.length) * 100) : 0);
</script>

{#if error}
  <div class="card empty"><strong>Couldn't load the data</strong>{error}<br /><br /><button class="btn sm" onclick={load}>Retry</button></div>
{:else if !schema || !data}
  <div class="skeleton" style="height:300px"></div>
{:else if !active.length && !schema.columns.length}
  <div class="card empty start">
    <strong>This initiative has no data columns yet</strong>
    {#if schema.can_define}
      <p class="muted">Decide what you want to track for each row — servers, findings, applications…</p>
      <div class="row wrap">
        <button class="btn primary" onclick={() => (paste = true)}><Icon name="upload" size={14} />Paste from Excel</button>
        <button class="btn" onclick={openSchema}><Icon name="columns" size={14} />Define columns</button>
        {#if templates.length}<div class="tsel"><Select value={null} placeholder="Start from a template…" label="Template" onchange={startFrom}
          options={templates.map((t) => ({ value: String(t.id), label: t.name, hint: `${t.columns.length} columns` }))} /></div>{/if}
      </div>
      <p class="muted small">Pasting works out the columns and types for you.</p>
    {:else}<p class="muted">An admin, stream lead or risk lead can set them up.</p>{/if}
  </div>
{:else}
  <div class="card">
    <div class="head row wrap">
      <div class="prog" title="{pct}% done">
        {#each STAGES.filter((s) => data!.stages[s.value]) as s}<i style="background:{s.color};flex:{data.stages[s.value]}"></i>{/each}
      </div>
      <b>{pct}% done</b>
      <span class="muted small">{STAGES.filter((s) => data!.stages[s.value]).map((s) => `${data!.stages[s.value]} ${s.label.toLowerCase()}`).join(' · ')}</span>
      {#if data.overdue}<span class="chip danger">{data.overdue} overdue</span>{/if}
      <span class="spacer"></span>
      {#if crewOpts.length > 1 || crewSel.length}<FilterMenu label="Crew" bind:selected={crewSel} options={crewOpts} />{#if crewSel.length}<span class="muted small">{shown.length} of {data.items.length} rows</span>{/if}{/if}
      {#if schema.can_define}
        <button class="btn sm" onclick={() => (tplName = name)}><Icon name="save" size={13} />Save as template</button>
        <button class="btn sm" onclick={openSchema}><Icon name="columns" size={13} />Columns</button>
      {/if}
      {#if data.can_edit && active.length}
        <button class="btn sm" onclick={() => (paste = true)}><Icon name="upload" size={13} />Paste / upload</button>
        {#if data.can_resync}<button class="btn sm" onclick={() => (resync = true)} title="Bring in a fresh extract from the source system: new rows, closed and reopened ones, and the SWCI work kept in line"><Icon name="refresh" size={13} />Resync</button>{/if}
        <button class="btn sm primary" onclick={() => openForm(null)}><Icon name="plus" size={13} />Add row</button>
      {/if}
    </div>
    {#if selected.length}
      <div class="bulk row wrap">
        <b>{selected.length} selected</b>
        {#if selected.length === 1}
          {#if data.can_edit}<button class="btn sm primary" onclick={() => { const r = data!.items.find((x) => x.id === selected[0]); if (r) openForm(r); }}><Icon name="edit" size={13} />Edit</button>{/if}
          <button class="btn sm" onclick={showSelectedHistory}><Icon name="history" size={13} />Show history</button>
        {/if}
        {#if data.can_edit}
          <div class="bs"><Select size="sm" value={null} placeholder="Set status…" label="Set status" options={HAND_OPTIONS} onchange={(v) => { if (v) bulk({ set: { status: v } }, (n) => `${n} updated`); }} /></div>
          <div class="bs"><Select size="sm" value={null} placeholder="Set owner…" label="Set owner" options={userOptions()} onchange={(v) => { if (v) bulk({ set: { owner: v } }, (n) => `${n} updated`); }} /></div>
          <button class="btn sm danger" onclick={() => removeRows([...selected])}><Icon name="trash" size={13} />Delete</button>
        {/if}
        <button class="btn ghost sm" onclick={() => (selected = [])}>Clear</button>
      </div>
    {/if}
    {#if data.truncated}<div class="bulk small">Showing the first {data.items.length.toLocaleString()} of {data.total.toLocaleString()} rows.</div>{/if}
    <DataGrid rows={shown} columns={cols} rowKey={(r) => r.id} selectable bind:selected height="calc(100vh - 330px)"
      onrowopen={openForm} onedit={(r, c) => (editing = { id: r.id, key: c.key })} {rowMenu} exportName={`initiative-${code}`} storageKey={`ini-${id}-rows2`} title={name}>
      {#snippet empty()}<strong>No rows {data?.total ? 'match' : 'yet'}</strong>{#if data?.can_edit && !data?.total}Add one, or paste a block from Excel. You see rows in your streams and rows you own.{/if}{/snippet}
      {#snippet cell(r: Item, c: GridColumn<Item>)}
        {#if editing?.id === r.id && editing.key === c.key}
          {@const ed = editorFor(r, c.key)}
          <EditCell kind={ed.kind} value={ed.value} options={ed.options} onsave={(v) => cellSave(r, c.key, v)} oncancel={() => (editing = null)} />
        {:else if c.key === 'status'}{#if r.work_id}<button class="st lk" style="--c:{STAGE[r.stage].color}" onclick={() => (workId = r.work_id)}><i></i>{STAGE[r.stage].label}</button>{:else}<span class="st" style="--c:{STAGE[r.stage].color}"><i></i>{STAGE[r.stage].label}</span>{/if}{#if r.external_status}<span class="ext" class:open={r.external_status === 'open'} class:closed={r.external_status === 'closed'}>{r.external_status}</span>{/if}
        {:else if c.key === 'edit'}<button class="pen" onclick={() => openForm(r)} aria-label="Edit row" title="Edit row"><Icon name="edit" size={14} /></button>
        {:else if c.key === 'due_date'}{#if r.due_date}<span class:late={r.is_overdue}>{fmtDate(r.due_date)}</span>{/if}
        {:else if c.key === 'application'}{#if r.application}<a class="mono" href="{risksOn() ? '/applications' : '/work'}/{r.application.id}" title={r.application.name}>{r.application.swci}</a>{/if}
        {:else if c.key === 'stream'}{teamOf(r.stream_id)?.name ?? ''}
        {:else if c.key === 'risk'}{#if r.risk}<a class="mono" href="/risks/{r.risk.id}">{r.risk.risk_key}</a>{/if}
        {:else if c.key === 'owner'}{personName(r.owner)}
        {:else}
          {@const v = r.attributes[c.key.slice(2)]}
          {@const t = active.find((x) => 'a.' + x.key === c.key)?.type}
          {#if v === undefined || v === null}<span></span>
          {:else if t === 'date'}{fmtDate(v)}
          {:else if t === 'boolean'}{v ? 'Yes' : 'No'}
          {:else if t === 'url' && /^https?:\/\//.test(String(v))}<a href={v} target="_blank" rel="noreferrer">{v}</a>
          {:else if Array.isArray(v)}{v.join(', ')}
          {:else if t === 'user'}{personName(v)}
          {:else}{v}{/if}
        {/if}
      {/snippet}
    </DataGrid>
    {#if data.can_edit && data.items.length}<p class="tip">Double-click a cell to change just that value, or use the pencil to edit the whole row.</p>{/if}
  </div>
{/if}

{#if workId !== null}<WorkItemDialog id={workId} onclose={() => (workId = null)} onchanged={load} />{/if}

{#if hist}
  <Modal title="History · {rowTitle(hist.row)}" onclose={() => (hist = null)} width={620}>
    {#if hist.error}
      <div class="card empty"><strong>Couldn’t load history</strong>{hist.error}</div>
    {:else if !hist.items}
      <div class="skeleton" style="height:120px"></div>
    {:else}
      <ol class="timeline">
        {#each hist.items as h (h.id)}
          <li>
            <div class="who"><b>{personName(h.actor) || h.actor}</b> {ACTION[h.action] ?? h.action}
              <span class="muted" title={fmtDateTime(h.at)}>· {ago(h.at)}</span></div>
            {#if h.action !== 'created' || h.changes.some((c) => c.field !== 'initiative')}
              {#each h.changes.filter((c) => c.field !== 'initiative') as c}
                <div class="chg"><span class="f">{fieldLabel(c.field)}</span>
                  {#if c.old !== null && c.old !== undefined}<span class="old">{showVal(c.field, c.old)}</span> →{/if}
                  <span class="new">{showVal(c.field, c.new)}</span></div>
              {/each}
            {/if}
            {#if h.reason}<div class="reason">“{h.reason}”</div>{/if}
          </li>
        {:else}
          <li class="muted">No history for this row yet.</li>
        {/each}
      </ol>
    {/if}
    {#snippet footer()}
      <button class="btn" onclick={() => (hist = null)}>Close</button>
    {/snippet}
  </Modal>
{/if}

{#if resync && schema}
  <ResyncWizard {base} {schema} {name} onclose={() => (resync = false)} ondone={() => { resync = false; load(); }} />
{/if}

{#if paste && schema}
  <PasteWizard {base} {schema} {name} canDefine={!!schema.can_define} onclose={() => (paste = false)} ondone={() => { paste = false; load(); }} />
{/if}

{#if form}
  <Modal title={form.row ? 'Edit row' : 'Add row'} onclose={() => (form = null)} width={860}>
    <div class="form">
      <div class="field"><span>SWCI <span class="req">*</span></span><div class="mt"><Select bind:value={form.app} options={appOpts} placeholder="Choose a SWCI…" label="SWCI" invalid={!!errs.application_id} /></div>
        {#if errs.application_id}<span class="field-error">{errs.application_id}</span>{/if}</div>
      {#each active as c (c.key)}<FieldInput def={toFieldDef(c)} bind:value={form.attrs[c.key!]} error={errs['attributes.' + c.key]} />{/each}
      {#if form.row?.work_open}<div class="field">Status<div class="mt"><span class="st" style="--c:{STAGE[form.row.stage].color}"><i></i>{STAGE[form.row.stage].label}</span></div><span class="hint">From the SWCI lead's update</span></div>
      {:else}<div class="field">Status<div class="mt"><Select bind:value={form.status as any} options={HAND_OPTIONS} invalid={!!errs.status} /></div></div>{/if}
      <div class="field">Owner<div class="mt"><Select bind:value={form.owner} options={userOptions(form.owner)} clearable placeholder="No owner" invalid={!!errs.owner} /></div>
        {#if errs.owner}<span class="field-error">{errs.owner}</span>{/if}</div>
      <div class="field">Due date<div class="mt"><DatePicker bind:value={form.due} label="Due date" invalid={!!errs.due_date} /></div></div>
      {#if form.app && apps.length && !appStream && streamOpts.length}
        <div class="field">Stream<div class="mt"><Select bind:value={form.stream} options={streamOpts} clearable
          placeholder={form.row ? teamOf(form.row.stream_id)?.name ?? 'None' : streamOpts.length === 1 && !isAdmin ? streamOpts[0].label : 'Choose who sees this row'} invalid={!!errs.stream_id} /></div>
          {#if errs.stream_id}<span class="field-error">{errs.stream_id}</span>{:else}<span class="hint">Decides who sees the row when its SWCI has no stream</span>{/if}</div>
      {/if}
      {#if risksOn()}<label class="field">Linked risk<input bind:value={form.risk} placeholder="RSK-00054" class:invalid={!!errs.risk_key} />
        {#if errs.risk_key}<span class="field-error">{errs.risk_key}</span>{/if}</label>{/if}
    </div>
    {#snippet footer()}
      {#if !form!.row}<label class="row small" style="margin-right:auto"><input type="checkbox" bind:checked={another} /> Add another after this</label>
      {:else if data?.can_edit && inMine(form!.row)}<button class="btn danger" style="margin-right:auto" onclick={() => { const r = form!.row!; form = null; removeRows([r.id]); }}>Delete</button>{/if}
      <button class="btn" onclick={() => (form = null)}>{data?.can_edit ? 'Cancel' : 'Close'}</button>
      {#if data?.can_edit}<button class="btn primary" disabled={busy || !form!.app} title={form!.app ? '' : 'Choose a SWCI first'} onclick={saveForm}>{busy ? 'Saving…' : form!.row ? 'Save' : 'Add row'}</button>{/if}
    {/snippet}
  </Modal>
{/if}

{#if sf && schema}
  <Modal title="Columns of {name}" onclose={() => (sf = null)} width={1000}>
    {#if templates.length}
      <div class="row wrap" style="margin-bottom:10px"><span class="small muted">Add the columns of</span>
        <div class="tsel"><Select size="sm" value={null} placeholder="a template…" label="Template" onchange={applyTemplate}
          options={templates.map((t) => ({ value: String(t.id), label: t.name, hint: `${t.columns.length} columns` }))} /></div></div>
    {/if}
    <SchemaEditor bind:rows={sf.rows} errors={colErrs} keepHidden />
    <p class="muted small">Every row also has a SWCI (required), Status, Owner{risksOn() ? ', Due date and Linked risk' : ' and Due date'}, so you don't need columns for those.
      {#if data?.total}Changing a type is checked against existing rows first; nothing is lost.{/if}</p>
    {#snippet footer()}
      <button class="btn" onclick={() => (sf = null)}>Cancel</button>
      <button class="btn primary" disabled={busy || !sf!.rows.some((r) => r.label.trim())} onclick={saveSchema}>{busy ? 'Saving…' : 'Save columns'}</button>
    {/snippet}
  </Modal>
{/if}

{#if tplName !== null}
  <Modal title="Save columns as a template" onclose={() => (tplName = null)} width={420}>
    <label class="field">Template name<input bind:value={tplName} maxlength="160" /></label>
    <p class="muted small">Saves the columns only, not the rows. New initiatives get their own copy, so changing the template later never affects this one.</p>
    {#snippet footer()}
      <button class="btn" onclick={() => (tplName = null)}>Cancel</button>
      <button class="btn primary" disabled={!tplName?.trim()} onclick={saveTemplate}>Save template</button>
    {/snippet}
  </Modal>
{/if}

<style>
  .pen { display: grid; place-items: center; width: 26px; height: 26px; padding: 0; border: 0; border-radius: 50%; background: none; color: var(--text-4); cursor: pointer; } .pen:hover { background: var(--sel); color: var(--sel-fg); }
  .tip { margin: 0; padding: 4px 18px 12px; color: var(--text-4); font-size: var(--text-md); }
  .ext { margin-left: 6px; font-size: var(--text-sm); font-weight: 600; padding: 1px 6px; border-radius: var(--radius-sm); border: 1px solid var(--border-2); text-transform: capitalize; }
  .ext.open { color: #b45309; border-color: #d97706; }
  .ext.closed { color: #0f766e; border-color: #0d9488; }
  .lk { border: 0; background: none; padding: 0; font: inherit; color: inherit; cursor: pointer; }
  .wrap { flex-wrap: wrap; }
  .start { display: flex; flex-direction: column; align-items: center; gap: 8px; padding: 44px 16px; }
  .start p { margin: 0; }
  .start .row { justify-content: center; gap: 8px; margin: 6px 0; }
  .tsel { width: 230px; text-align: left; }
  .head { padding: 10px 14px; gap: 8px; }
  .prog { display: flex; width: 140px; height: 8px; border-radius: 4px; overflow: hidden; background: var(--bg-3); gap: 1px; }
  .bulk { padding: 6px 14px; gap: 8px; background: var(--row-selected); }
  .bs { width: 150px; }
  .st { display: inline-flex; align-items: center; gap: 6px; }
  .st i { width: 8px; height: 8px; border-radius: 50%; background: var(--c); }
  .late { color: var(--error); font-weight: 600; }
  .form { display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 18px 22px; align-items: start; }
  .mt { margin-top: 4px; }
  .hint { font-weight: 400; color: var(--text-4); }
  .timeline { list-style: none; margin: 0; padding: 2px 0 0; max-height: min(60vh, 520px); overflow: auto; } .timeline li { position: relative; padding: 0 0 18px 30px; } .timeline li::before { content: ''; position: absolute; left: 4px; top: 5px; width: 11px; height: 11px; border-radius: 50%; background: #4f6bed; box-shadow: 0 0 0 4px color-mix(in srgb, #4f6bed 16%, transparent); } .timeline li:not(:last-child)::after { content: ''; position: absolute; left: 9px; top: 24px; bottom: 0; width: 2px; border-radius: 2px; background: var(--line-soft); }
  .chg { display: inline-flex; flex-wrap: wrap; gap: 4px 7px; align-items: baseline; margin: 6px 6px 0 0; padding: 5px 11px; border-radius: 11px; background: var(--wash-2); color: var(--text-2); } .chg .f { color: var(--text-4); } .chg .old { text-decoration: line-through; color: var(--text-4); } .chg .new { color: var(--text-1); font-weight: 600; }
  .reason { margin-top: 6px; color: var(--text-2); }
  @media (max-width: 700px) { .form { grid-template-columns: 1fr; } }
</style>

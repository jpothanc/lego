<script lang="ts">
  import { natural } from '$lib/grid';
  import { glide } from '$lib/glide';
  import DatePicker from '$lib/components/DatePicker.svelte';
  // Explorer: every item of every initiative. Filter, then act on the selection.
  // Filters live in the address, so a view can be bookmarked or sent to someone.
  import { page } from '$app/state';
  import { goto } from '$app/navigation';
  import { api, ApiError } from '$lib/api';
  import DataGrid from '$lib/components/DataGrid.svelte';
  import PrioritiseDialog, { type PrioItem } from '$lib/components/PrioritiseDialog.svelte';
  import FilterMenu from '$lib/components/FilterMenu.svelte';
  import Icon from '$lib/components/Icon.svelte';
  import AlertDialog from '$lib/components/AlertDialog.svelte';
  import Modal from '$lib/components/Modal.svelte';
  import SearchBox from '$lib/components/SearchBox.svelte';
  import Select from '$lib/components/Select.svelte';
  import WorkItemDialog from '$lib/components/WorkItemDialog.svelte';
  import VerifyDialog from '$lib/components/VerifyDialog.svelte';
  import { askConfirm } from '$lib/confirm.svelte';
  import { crewFilterOptions, crewFits } from '$lib/crews.svelte';
  import { join, lastRows, rowsOf, STAGE, STAGES, type Row, type Rows } from '$lib/explorer';
  import { ago, fmtDate } from '$lib/format';
  import type { GridColumn } from '$lib/grid';
  import { refreshInbox } from '$lib/inbox.svelte';
  import type { Schema, SchemaColumn } from '$lib/schema';
  import { personName, session, teamOf } from '$lib/session.svelte';
  import { toast } from '$lib/toast.svelte';
  import { isoIn, leadOptions } from '$lib/work';

  // Open items first; the finished ones follow. What this tab saw last is there at once and then checked.
  let openRows = $state.raw<Rows | null>(lastRows('open'));
  let doneRows = $state.raw<Rows | null>(lastRows('done'));
  const d = $derived(openRows ? join(openRows, doneRows) : null);
  let error = $state('');
  let seq = 0;
  async function load() {
    const n = ++seq;
    try {
      const r = await rowsOf('open'); if (n !== seq) return; openRows = r; error = '';
      // Not in the way of the next screen, should this one only be passed through.
      if (!doneRows) await new Promise((ok) => setTimeout(ok, f.stage === 'done' || !f.stage ? 250 : 1500));
      if (n !== seq) return;
      const x = await rowsOf('done'); if (n === seq) doneRows = x;
    } catch (e) { if (n === seq) error = (e as Error).message; }
  }
  $effect(() => { if (session.me) load(); return () => { seq++; }; });
  const reload = async () => { await load(); refreshInbox(); };

  // ── filters ──────────────────────────────────────────────────────────
  const sp = $derived(page.url.searchParams);
  const list = (k: string) => (sp.get(k) ?? '').split(',').filter(Boolean);
  const f = $derived({ ini: list('ini'), swci: list('swci'), owner: list('owner'), stream: list('stream'), crew: list('crew'), stage: sp.get('stage') ?? '', due: sp.get('due') ?? '', q: sp.get('q') ?? '' });
  function set(k: string, v: string[] | string) {
    const p = new URLSearchParams(sp), s = Array.isArray(v) ? v.join(',') : v;
    if (s) p.set(k, s); else p.delete(k);
    goto('/explorer' + (p.size ? '?' + p : ''), { replaceState: true, keepFocus: true, noScroll: true });
  }
  let q = $state('');
  $effect(() => { q = f.q; });
  let qt: ReturnType<typeof setTimeout>;
  function typed() { clearTimeout(qt); qt = setTimeout(() => set('q', q.trim()), 200); }
  const any = $derived(!!(f.ini.length || f.swci.length || f.owner.length || f.stream.length || f.crew.length || f.stage || f.due || f.q));
  const DUE = [{ value: '7', label: 'Next 7 days' }, { value: '14', label: 'Next 2 weeks' }, { value: '21', label: 'Next 3 weeks' }, { value: '30', label: 'Next 30 days' }];

  const opt = (pairs: [string, string][]) => [...new Map(pairs)].map(([value, label]) => ({ value, label })).sort((a, b) => natural(a.label, b.label));
  const all = $derived(d?.items ?? []);
  const iniOpts = $derived(opt(all.map((r) => [String(r.initiative.id), r.initiative.name])));
  const swciOpts = $derived(opt(all.map((r) => [String(r.application.id), `${r.application.swci} ${r.application.name}`])));
  const leadOpts = $derived(opt(all.filter((r) => r.lead).map((r) => [r.lead!, name(r.lead)])));
  const streamOpts = $derived(opt(all.filter((r) => r.stream_id !== null).map((r) => [String(r.stream_id), teamOf(r.stream_id)?.name ?? '?'])));
  const crewOpts = $derived(crewFilterOptions([...new Map(all.map((r) => [r.application.id, r.application.crew])).values()]));
  const names = $derived(new Map(Object.values(d?.leads ?? {}).flat().map((l) => [l.user_id, l.display_name])));
  function name(u: string | null) { return u ? names.get(u) ?? personName(u) : ''; }
  // Everything but the status, so each status button can show its own count.
  const base = $derived.by(() => {
    const words = f.q.toLowerCase().split(/\s+/).filter(Boolean), today = isoIn(0), end = f.due ? isoIn(Number(f.due)) : '';
    return all.filter((r) => (!f.ini.length || f.ini.includes(String(r.initiative.id))) && (!f.swci.length || f.swci.includes(String(r.application.id)))
      && (!f.owner.length || f.owner.includes(r.lead ?? '') || f.owner.includes(d!.leads[r.application.id]?.find((l) => l.is_default)?.user_id ?? ''))
      && (!f.stream.length || f.stream.includes(String(r.stream_id))) && crewFits(f.crew, r.application.crew)
      && (!end || (!!r.due_date && r.due_date >= today && r.due_date <= end))
      && (!words.length || (() => { const t = `${r.application.swci} ${r.application.name} ${r.application.crew ?? ''} ${r.initiative.name} ${r.item} ${r.detail} ${name(r.lead)} ${r.last_comment ?? ''} ${Object.values(r.attributes).join(' ')}`.toLowerCase(); return words.every((w) => t.includes(w)); })()));
  });
  const fits = (r: Row, s: string) => !s || (s === 'overdue' ? r.overdue : r.stage === s);
  // Usually one status; a link can ask for several ("not done" = not prioritised or not started).
  const stages = $derived(f.stage.split(','));
  const rows = $derived(base.filter((r) => stages.some((s) => fits(r, s))));
  const count = (s: string) => base.reduce((n, r) => n + (fits(r, s) ? 1 : 0), 0);
  const CHIPS = [{ value: '', label: 'All' }, ...STAGES, { value: 'overdue', label: 'Overdue' }];

  // ── columns: the common ones, plus the initiative's own when one is chosen ──
  let extra = $state<SchemaColumn[]>([]);
  const one = $derived(f.ini.length === 1 ? f.ini[0] : '');
  $effect(() => {
    const i = one; extra = [];
    if (i) api.get<Schema>(`/api/v1/initiatives/${i}/schema`).then((s) => { if (i === one) extra = s.columns.filter((c) => c.active); }).catch(() => {});
  });
  const show = (v: any, t: string) => (v === undefined || v === null ? '' : t === 'boolean' ? (v ? 'Yes' : 'No') : t === 'date' ? fmtDate(v) : t === 'user' ? personName(v) : Array.isArray(v) ? v.join(', ') : String(v));
  const cols = $derived<GridColumn<Row>[]>([
    { key: 'swci', label: 'SWCI', width: 110, value: (r) => r.application.swci, text: (r) => r.application.swci },
    { key: 'item', label: 'Item', width: 170 },
    { key: 'stage', label: 'Status', width: 152, value: (r) => STAGES.findIndex((s) => s.value === r.stage), text: (r) => STAGE[r.stage].label },
    ...(one ? extra.slice(1).map((c): GridColumn<Row> => ({ key: 'a.' + c.key, label: c.label, width: c.type === 'number' ? 100 : 140, align: c.type === 'number' ? 'right' : undefined, value: (r) => r.attributes[c.key!], text: (r) => show(r.attributes[c.key!], c.type) }))
      : [{ key: 'detail', label: 'Details', width: 210 }, { key: 'initiative', label: 'Initiative', width: 200, value: (r: Row) => r.initiative.name, text: (r: Row) => r.initiative.name }]),
    { key: 'lead', label: 'Lead', width: 130, value: (r) => name(r.lead), text: (r) => name(r.lead) },
    { key: 'crew', label: 'Crew', width: 110, value: (r) => r.application.crew ?? '', text: (r) => r.application.crew ?? '' },
    { key: 'due_date', label: 'Due', width: 115 },
    { key: 'rank', label: 'Priority', width: 85, align: 'right' },
    { key: 'last_comment', label: 'Latest note', width: 230 },
    { key: 'updated_at', label: 'Updated', width: 110, text: (r) => r.updated_at.slice(0, 16).replace('T', ' ') },
  ]);

  // ── actions on the selection ─────────────────────────────────────────
  let selected = $state<(string | number)[]>([]);
  // Only what is on screen counts: a filter change must never act on rows nobody can see.
  const sel = $derived.by(() => { const s = new Set(selected); return rows.filter((r) => s.has(r.id)); });
  const canPrio = $derived(sel.filter((r) => r.can_manage && r.stage === 'unprioritised'));
  const canEdit = $derived(sel.filter((r) => r.can_manage && ['not_started', 'in_progress', 'blocked'].includes(r.stage)));
  const canSign = $derived(sel.filter((r) => r.can_sign));
  const canVerify = $derived(sel.filter((r) => r.can_verify));
  const canComplete = $derived(sel.filter((r) => r.can_complete));
  const byApp = (rs: Row[]) => [...rs.reduce((m, r) => m.set(r.application.id, [...(m.get(r.application.id) ?? []), r]), new Map<number, Row[]>())];
  let busy = $state(false);
  let errs = $state<Record<string, string>>({});
  const why = (e: unknown) => (e instanceof ApiError ? Object.values(e.fieldErrors)[0] ?? e.message : String(e));
  async function each<T>(xs: T[], label: (x: T) => string, fn: (x: T) => Promise<unknown>, done: (n: number) => string) {
    busy = true;
    let n = 0; const bad: string[] = [];
    for (const x of xs) { try { await fn(x); n++; } catch (e) { bad.push(`${label(x)}: ${why(e)}`); } }
    busy = false;
    toast((n ? done(n) : 'Nothing changed') + (bad.length ? ` · ${bad.length} not: ${bad[0]}` : ''), bad.length ? 'error' : 'ok', bad.length ? 9000 : 3000);
    selected = []; await reload();
  }

  let prio = $state<PrioItem[] | null>(null);
  function openPrio(rs: Row[]) {
    prio = rs.map((r) => ({ app: r.application, kind: 'item', ref_id: r.id, title: r.item, sub: [r.initiative.name, r.detail].filter(Boolean).join(' · '), color: r.initiative.color, due: r.due_date }));
  }
  let edit = $state<null | { rows: Row[]; due: string; lead: string | null }>(null);
  const editApp = $derived(edit && byApp(edit.rows).length === 1 ? edit.rows[0].application.id : null);
  async function saveEdit() {
    const e = edit!; edit = null;
    await each(e.rows, (r) => r.item, (r) => api.patch(`/api/v1/work/items/${r.work_id}`, { version: r.work_version, ...(e.due ? { due_date: e.due } : {}), ...(e.lead ? { assignee: e.lead } : {}) }),
      (n) => `${n} item${n === 1 ? '' : 's'} changed`);
  }
  // Alert the leads of the SWCIs of these rows (open work only): in Lego, and by email if chosen.
  const alertOk = (r: Row) => r.can_manage && ['not_started', 'in_progress', 'blocked'].includes(r.stage);
  let alerting = $state<{ apps: { id: number; swci: string }[]; items: number[] } | null>(null);
  const alertFor = (rs: Row[]) => { const xs = rs.filter(alertOk); alerting = { apps: byApp(xs).map(([id, ys]) => ({ id, swci: ys[0].application.swci })), items: xs.map((r) => r.work_id!) }; };
  async function signOff() {
    const rs = canSign;
    if (!await askConfirm({ title: 'Accept for verify', message: `Accept ${rs.length} item${rs.length === 1 ? '' : 's'} into Verify?`, detail: rs.slice(0, 8).map((r) => `${r.application.swci} ${r.item}`).join(', ') + (rs.length > 8 ? '…' : ''), tone: 'warn', confirmLabel: 'Accept' })) return;
    await each(rs, (r) => r.item, (r) => api.post(`/api/v1/work/items/${r.work_id}/sign-off`, { version: r.work_version, accept: true }), (n) => `${n} accepted for verify`);
  }
  // External check: closed there means done, in one step; still open goes back to the SWCI lead with a reason.
  let verifyAsk = $state<null | 'open' | 'closed'>(null);
  async function setExternal(note: string) {
    const st = verifyAsk, rs = canVerify;
    if (!st) return;
    await each(rs, (r) => r.item, (r) => api.post(`/api/v1/work/items/${r.work_id}/external`, { version: r.work_version, status: st, note: note || undefined }),
      (n) => st === 'closed' ? `${n} closed externally: done` : `${n} sent back (still open externally)`);
    verifyAsk = null;
  }
  async function markComplete() {
    const rs = canComplete;
    if (!await askConfirm({ title: 'Mark complete', message: `Mark ${rs.length} item${rs.length === 1 ? '' : 's'} complete?`, detail: 'Only items already confirmed external closed.', tone: 'warn', confirmLabel: 'Mark complete' })) return;
    await each(rs, (r) => r.item, (r) => api.post(`/api/v1/work/items/${r.work_id}/complete`, { version: r.work_version }), (n) => `${n} marked complete`);
  }

  // ── open one ─────────────────────────────────────────────────────────
  let workId = $state<number | null>(null);
  let info = $state<Row | null>(null);
  let infoCols = $state<SchemaColumn[]>([]);
  function open(r: Row) {
    if (r.work_id) { workId = r.work_id; return; }
    info = r; infoCols = [];
    api.get<Schema>(`/api/v1/initiatives/${r.initiative.id}/schema`).then((s) => (infoCols = s.columns.filter((c) => c.active))).catch(() => {});
  }
  function rowMenu(r: Row) {
    const xs = (selected.includes(r.id) ? sel : [r]).filter(alertOk);
    const n = byApp(xs).length;
    return [{ label: 'Open', act: () => open(r) },
      ...(r.can_manage && r.stage === 'unprioritised' ? [{ label: 'Prioritise…', act: () => openPrio([r]) }] : []),
      ...(r.can_manage ? [{ label: n > 1 ? `Send alert to ${n} SWCIs…` : `Send alert to ${r.application.swci}…`, icon: 'bell', disabled: !n, hint: n ? undefined : 'Not open work', act: () => alertFor(xs) }] : []),
      { label: `Open ${r.application.swci}`, act: () => { goto('/work/' + r.application.id); } }, { label: 'Open initiative', act: () => { goto('/initiatives/' + r.initiative.id); } }];
  }
</script>

<div class="page dense">
  <div class="page-head"><div><h1>Explorer</h1><div class="sub">Every item across all initiatives. Select rows to prioritise them, change the date, alert the lead or sign off.</div></div></div>

  {#if error && !d}<div class="card empty"><strong>Couldn't load the items</strong>{error}<br /><br /><button class="btn sm" onclick={load}>Retry</button></div>
  {:else if !d}<div class="skeleton" style="height:340px"></div>
  {:else}
    <div class="bar">
      <div class="find"><SearchBox bind:value={q} placeholder="Find an item, SWCI, lead, value…" ariaLabel="Find" oninput={typed} /></div>
      <FilterMenu label="Initiative" selected={f.ini} options={iniOpts} onchange={(v) => set('ini', v)} />
      <FilterMenu label="SWCI" selected={f.swci} options={swciOpts} onchange={(v) => set('swci', v)} />
      {#if crewOpts.length > 1 || f.crew.length}<FilterMenu label="Crew" selected={f.crew} options={crewOpts} onchange={(v) => set('crew', v)} />{/if}
      <FilterMenu label="Lead" selected={f.owner} options={leadOpts} onchange={(v) => set('owner', v)} />
      {#if streamOpts.length > 1}<FilterMenu label="Stream" selected={f.stream} options={streamOpts} onchange={(v) => set('stream', v)} />{/if}
      <div class="due"><Select size="sm" value={f.due || null} clearable placeholder="Any due date" label="Due" options={DUE} onchange={(v) => set('due', v ?? '')} /></div>
      {#if any}<button class="btn ghost sm" onclick={() => goto('/explorer', { replaceState: true })}>Clear</button>{/if}
    </div>
    <div class="seg" use:glide role="group" aria-label="Status">
      {#each CHIPS as c (c.value)}
        {@const color = c.value === 'overdue' ? 'var(--error)' : c.value ? STAGE[c.value]?.color : null}
        <button type="button" class:on={stages.includes(c.value)} class:toned={!!color && stages.includes(c.value)}
          style={color ? `--c:${color}` : undefined}
          aria-pressed={stages.includes(c.value)} onclick={() => set('stage', c.value)}>
          {#if color}<i class="dot"></i>{/if}{c.label} <b>{count(c.value)}</b>
        </button>
      {/each}
    </div>
    {#if d.truncated}<p class="muted small">Showing the first {d.items.length.toLocaleString()} items.</p>{/if}
    <div class="card">
      <DataGrid {rows} columns={cols} rowKey={(r) => r.id} selectable={d.can_manage_any} bind:selected onrowopen={open} {rowMenu}
        rowClass={(r) => (r.mine ? 'mine' : '')} storageKey="explorer" exportName="lego-items" title="Explorer" height="calc(100vh - 300px)">
        {#snippet toolbar()}
          {#if sel.length}
            {#if canPrio.length}<button class="btn sm primary" disabled={busy} onclick={() => openPrio(canPrio)}>Prioritise {canPrio.length}</button>{/if}
            {#if canSign.length}<button class="btn sm primary" disabled={busy} onclick={signOff}><Icon name="check" size={13} />Accept {canSign.length}</button>{/if}
            {#if canVerify.length}<button class="btn sm" disabled={busy} onclick={() => (verifyAsk = 'open')}>Still open · {canVerify.length}</button>
              <button class="btn sm primary" disabled={busy} onclick={() => (verifyAsk = 'closed')}><Icon name="check" size={13} />Close externally · {canVerify.length}</button>{/if}
            {#if canComplete.length}<button class="btn sm primary" disabled={busy} onclick={markComplete}><Icon name="check" size={13} />Mark complete {canComplete.length}</button>{/if}
            {#if canEdit.length}<button class="btn sm" disabled={busy} onclick={() => (edit = { rows: canEdit, due: '', lead: null })}><Icon name="edit" size={13} />Date or lead · {canEdit.length}</button>
              <button class="btn sm primary" disabled={busy} onclick={() => alertFor(canEdit)}><Icon name="bell" size={13} />Send alert</button>{/if}
            {#if !canPrio.length && !canSign.length && !canVerify.length && !canComplete.length && !canEdit.length}<span class="muted small">{sel.length} selected · nothing to do on these</span>{/if}
          {/if}
        {/snippet}
        {#snippet empty()}<strong>No items</strong>{any ? 'Nothing matches these filters.' : 'Add rows under Initiatives.'}{/snippet}
        {#snippet cell(r: Row, c: GridColumn<Row>)}
          {#if c.key === 'swci'}<a class="mono" href="/work/{r.application.id}" title={r.application.name}>{r.application.swci}</a>
          {:else if c.key === 'item'}<button class="link" onclick={() => open(r)} title={r.item}>{r.item}</button>
          {:else if c.key === 'initiative'}<a class="ini" href="/initiatives/{r.initiative.id}"><i style="background:{r.initiative.color}"></i>{r.initiative.name}{#if r.mine}<span class="yours">Yours</span>{/if}</a>
          {:else if c.key === 'lead'}{#if r.lead}{name(r.lead)}{:else}<span class="chip warn">no lead</span>{/if}
          {:else if c.key === 'stage'}<span class="st" style="--c:{STAGE[r.stage].color}"><i style="background:{STAGE[r.stage].color}"></i>{STAGE[r.stage].label}</span>
          {:else if c.key === 'due_date'}<span class:late={r.overdue}>{r.due_date ? fmtDate(r.due_date) : ''}</span>
          {:else if c.key === 'updated_at'}<span class="muted">{ago(r.updated_at)}</span>
          {:else}{c.text ? c.text(r) : (r as any)[c.key] ?? ''}{/if}
        {/snippet}
      </DataGrid>
    </div>
  {/if}
</div>

{#if prio && d}<PrioritiseDialog items={prio} leads={d.leads} onclose={() => (prio = null)} ondone={() => { selected = []; reload(); }} />{/if}

{#if edit}
  <Modal title="Change {edit.rows.length} item{edit.rows.length === 1 ? '' : 's'}" onclose={() => (edit = null)} width={420}>
    <div class="form"><label class="field">New date<span class="dtp"><DatePicker bind:value={edit.due} min={isoIn(0)} label="New date" /></span></label>
      {#if editApp !== null}<div class="field">Lead<div class="mt"><Select bind:value={edit.lead} clearable options={leadOptions(d!.leads[editApp] ?? [])} placeholder="Don't change" label="Lead" /></div></div>
      {:else}<p class="muted small">To change the lead, select items of one SWCI.</p>{/if}</div>
    {#snippet footer()}<button class="btn" onclick={() => (edit = null)}>Cancel</button><button class="btn primary" disabled={!edit!.due && !edit!.lead} onclick={saveEdit}>Save</button>{/snippet}
  </Modal>
{/if}

{#if alerting}<AlertDialog apps={alerting.apps} items={alerting.items} onclose={() => (alerting = null)} ondone={() => { alerting = null; selected = []; }} />{/if}

{#if info}
  <Modal title="{info.application.swci} · {info.initiative.name}" onclose={() => (info = null)} width={520}>
    <h3 class="t">{info.item}</h3>
    <p class="row small"><span class="st"><i style="background:{STAGE[info.stage].color}"></i>{STAGE[info.stage].label}</span>{#if info.due_date}<span class:late={info.overdue}>Due {fmtDate(info.due_date)}</span>{/if}<span>Lead {name(info.lead) || 'none'}</span></p>
    <dl>{#each infoCols as c}{@const v = show(info.attributes[c.key!], c.type)}{#if v}<dt>{c.label}</dt><dd>{v}</dd>{/if}{/each}</dl>
    {#snippet footer()}<a class="btn" style="margin-right:auto" href="/initiatives/{info!.initiative.id}">Open initiative</a><button class="btn" onclick={() => (info = null)}>Close</button>
      {#if info!.can_manage && info!.stage === 'unprioritised'}<button class="btn primary" onclick={() => { const r = info!; info = null; openPrio([r]); }}>Prioritise</button>{/if}{/snippet}
  </Modal>
{/if}

{#if verifyAsk}<VerifyDialog mode={verifyAsk} {busy} items={canVerify.map((r) => ({ swci: r.application.swci, label: r.item }))} onconfirm={setExternal} onclose={() => (verifyAsk = null)} />{/if}
{#if workId !== null}<WorkItemDialog id={workId} onclose={() => (workId = null)} onchanged={reload} />{/if}

<style>
  .dtp { display: block; margin-top: 6px; font-weight: 400; }
  .bar { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; margin-bottom: 8px; }
  .find { width: 280px; max-width: 100%; } .due { width: 150px; }
  .seg { margin-bottom: 10px; }
  .link { border: 0; background: none; padding: 0; font: inherit; font-weight: 600; color: var(--text-1); cursor: pointer; max-width: 100%; overflow: hidden; text-overflow: ellipsis; } .link:hover { color: var(--accent); }
  .st, .ini { display: inline-flex; align-items: center; gap: 6px; color: inherit; } .st i, .ini i { width: 8px; height: 8px; border-radius: 50%; flex: none; }
  .yours {
    font-size: 10px; font-weight: 700; letter-spacing: 0.03em; text-transform: uppercase;
    padding: 1px 5px; border-radius: 999px;
    background: color-mix(in srgb, var(--accent) 16%, transparent); color: var(--accent-muted);
  }
  :global(.dg tr.mine) { background: color-mix(in srgb, var(--accent) 6%, transparent); }
  .late { color: var(--error); font-weight: 600; }
  .form { display: flex; flex-direction: column; gap: 12px; } .mt { margin-top: 4px; }
  .on { background: var(--accent-soft); color: var(--accent); }
  .t { margin: 0 0 6px; } dl { display: grid; grid-template-columns: 150px 1fr; gap: 4px 12px; margin: 10px 0 0; font-size: var(--text-md); } dt { color: var(--text-3); } dd { margin: 0; overflow-wrap: anywhere; }
</style>

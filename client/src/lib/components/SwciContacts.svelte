<script lang="ts">
  // SWCI register: ID, name, lead, delegate, last updated. Used under
  // Administration → SWCIs and, for risk leads, under Priorities.
  import { api, ApiError } from '$lib/api';
  import DataGrid from './DataGrid.svelte';
  import Icon from './Icon.svelte';
  import Modal from './Modal.svelte';
  import Select from './Select.svelte';
  import { askConfirm } from '$lib/confirm.svelte';
  import { ago, fmtDateTime } from '$lib/format';
  import type { GridColumn } from '$lib/grid';
  import { can, loadPeople, personName, reloadMeta, teamOf, teamOptions, userOptions } from '$lib/session.svelte';
  import { toast } from '$lib/toast.svelte';
  import type { Contact } from '$lib/work';
  import { giveAccess, picked } from '$lib/access.svelte';
  import { crewFilterOptions, crewFits, crewOptions, loadCrews } from '$lib/crews.svelte';
  import FilterMenu from './FilterMenu.svelte';

  // filter: the page's own (Priorities' stream and crew); without one, a Crew filter of its own.
  let { filter }: { filter?: (c: Contact) => boolean } = $props();

  let d = $state.raw<{ items: Contact[]; groups: { id: number; name: string }[]; can_manage_any: boolean; can_write: boolean } | null>(null);
  let error = $state('');
  let selected = $state<(string | number)[]>([]);
  async function load() {
    try { const [x] = await Promise.all([api.get<typeof d>('/api/v1/work/contacts'), loadCrews()]); d = x; error = ''; } catch (e) { error = (e as Error).message; }
  }
  $effect(() => { load(); });
  let crewSel = $state<string[]>([]);
  const crewOpts = $derived(filter ? [] : crewFilterOptions((d?.items ?? []).map((c) => c.crew)));
  const rows = $derived((d?.items ?? []).filter((c) => (filter ? filter(c) : crewFits(crewSel, c.crew))));
  const lead = (c: Contact) => c.leads.find((l) => l.is_default) ?? null;
  const dels = (c: Contact) => c.leads.filter((l) => !l.is_default);
  const edit = (c: Contact) => c.can_manage || !!d?.can_write;

  const mayGive = (c: Contact) => can('admin.users') || c.can_manage;
  const give = (l: Contact[]) => giveAccess({ kind: 'swci', places: l.filter(mayGive).map((c) => ({ id: c.id, name: c.swci, sub: c.name })), ondone: load });
  const cols: GridColumn<Contact>[] = [
    { key: 'swci', label: 'SWCI ID', width: 120 }, { key: 'name', label: 'SWCI name', width: 230 },
    { key: 'lead', label: 'SWCI lead', width: 170, value: (c) => lead(c)?.display_name ?? '', text: (c) => lead(c)?.display_name ?? '' },
    { key: 'delegate', label: 'Delegate', width: 170, value: (c) => dels(c).map((l) => l.display_name).join(', '), text: (c) => dels(c).map((l) => l.display_name).join(', ') },
    { key: 'updated_at', label: 'Last updated', width: 190, text: (c) => `${c.updated_at.slice(0, 16).replace('T', ' ')} ${personName(c.updated_by)}` },
    { key: 'stream', label: 'Stream', width: 140, value: (c) => teamOf(c.stream_id)?.name ?? '', text: (c) => teamOf(c.stream_id)?.name ?? '' },
    { key: 'crew', label: 'Crew', width: 120 },
    { key: 'email_group', label: 'Email group', width: 140, value: (c) => c.email_group?.name ?? '', text: (c) => c.email_group?.name ?? '' },
  ];

  // ── add / edit one ───────────────────────────────────────────────────
  let f = $state<null | { c: Contact | null; swci: string; name: string; lead: string | null; dels: string[]; stream: string | null; crew: string | null; group: string | null }>(null);
  let errs = $state<Record<string, string>>({});
  let busy = $state(false);
  let more = $state(false);
  let another = $state(false);
  let pick = $state<string | null>(null);
  function open(c: Contact | null) {
    if (c && !edit(c)) return;
    errs = {}; person = null; more = false;
    f = { c, swci: c?.swci ?? '', name: c?.name ?? '', lead: c ? lead(c)?.user_id ?? null : null, dels: c ? dels(c).map((l) => l.user_id) : [],
      stream: c?.stream_id ? String(c.stream_id) : null, crew: c?.crew ?? null, group: c?.email_group ? String(c.email_group.id) : null };
  }
  const low = (o: { value: string; label: string; hint?: string }) => ({ ...o, value: o.value.toLowerCase() });
  const opts = $derived(userOptions().map(low));
  const withCurrent = (v: string | null) => (v && !opts.some((o) => o.value === v) ? [...opts, { value: v, label: personName(v), hint: 'not active' }] : opts);
  async function save() {
    if (!f) return;
    busy = true; errs = {};
    const c = f.c, all: Record<string, unknown> = { swci: f.swci.trim(), name: f.name.trim(), stream_id: f.stream ? Number(f.stream) : null, crew: f.crew ?? '', email_group_id: f.group ? Number(f.group) : null };
    const was: Record<string, unknown> = c ? { swci: c.swci, name: c.name, stream_id: c.stream_id, crew: c.crew ?? '', email_group_id: c.email_group?.id ?? null } : {};
    const body: Record<string, unknown> = { lead: f.lead, delegates: f.dels };
    for (const k of Object.keys(all)) if (!c ? all[k] !== null && all[k] !== '' : all[k] !== was[k]) body[k] = all[k];
    if (!c) { body.swci = all.swci; body.name = all.name; }
    try {
      if (c) await api.patch(`/api/v1/work/swcis/${c.id}`, { ...body, version: c.version });
      else await api.post('/api/v1/work/swcis', body);
      toast(c ? 'Saved' : `${all.swci} added`, 'ok', 2200);
      if (!c && another) { const keep = f; open(null); f = { ...f!, stream: keep.stream, crew: keep.crew, group: keep.group }; } else f = null;
      await load(); reloadMeta();
    } catch (e) {
      if (e instanceof ApiError) { errs = e.fieldErrors; if (errs.stream_id || errs.crew || errs.email_group_id) more = true; if (!Object.keys(errs).length) { toast(e.message, 'error', 6000); if (e.status === 409) load(); } }
    } finally { busy = false; }
  }
  async function remove(c: Contact) {
    if (!await askConfirm({ title: `Delete ${c.swci}`, message: `Permanently delete ${c.swci} ${c.name}?`, detail: 'Only possible when it has no risks, initiative rows or priorities.', tone: 'danger', confirmLabel: 'Delete' })) return;
    try { await api.del(`/api/v1/work/swcis/${c.id}`); toast(`${c.swci} deleted`, 'ok', 2500); f = null; load(); } catch (e) { toast((e as Error).message, 'error', 7000); }
  }

  // A new person, without leaving the form (admins).
  let person = $state<null | { for: 'lead' | 'delegate'; id: string; name: string; email: string; err: string }>(null);
  async function addPerson() {
    if (!person || !f) return;
    busy = true; person.err = '';
    const id = person.id.trim().toLowerCase();
    try {
      await api.post('/api/v1/admin/users', { user_id: id, display_name: person.name.trim(), email: person.email.trim() || null, role: 'swci_lead' });
      await loadPeople();
      if (person.for === 'lead') f.lead = id; else f.dels = [...f.dels, id];
      toast(`${person.name.trim()} added as a SWCI lead user`, 'ok', 2500); person = null;
    } catch (e) { person!.err = e instanceof ApiError ? Object.values(e.fieldErrors)[0] ?? e.message : String(e); } finally { busy = false; }
  }

  // ── change several ───────────────────────────────────────────────────
  // A crew is part of a stream: another stream, and the crew no longer applies.
  $effect(() => { if (f?.crew && !crewOptions(f.stream ? Number(f.stream) : null).some((o) => o.value === f!.crew)) f.crew = null; });
  const fCrews = $derived(f ? crewOptions(f.stream ? Number(f.stream) : null) : []);

  let m = $state<null | { items: Contact[]; lead: string | null; del: string | null; crew: string | null; group: string | null }>(null);
  const mOne = $derived(m && new Set(m.items.map((c) => c.stream_id)).size === 1 ? m.items[0].stream_id : null);
  const mc = $derived(crewOptions(mOne));
  async function saveMany() {
    if (!m) return;
    busy = true;
    let ok = 0; const bad: string[] = [];
    for (const c of m.items) {
      const body: Record<string, unknown> = { version: c.version };
      if (m.lead) { body.lead = m.lead; body.delegates = (m.del ? [m.del] : dels(c).map((l) => l.user_id)).filter((x) => x !== m!.lead); }
      else if (m.del) body.delegates = [m.del].filter((x) => x !== lead(c)?.user_id);
      if (m.crew) body.crew = m.crew;
      if (m.group) body.email_group_id = Number(m.group);
      try { await api.patch(`/api/v1/work/swcis/${c.id}`, body); ok++; } catch (e) { bad.push(`${c.swci}: ${e instanceof ApiError ? Object.values(e.fieldErrors)[0] ?? e.message : e}`); }
    }
    toast(`${ok} SWCI${ok === 1 ? '' : 's'} updated${bad.length ? ` · ${bad.length} not: ${bad[0]}` : ''}`, bad.length ? 'error' : 'ok', bad.length ? 8000 : 2500);
    m = null; selected = []; busy = false; load(); reloadMeta();
  }

  // ── paste a list ─────────────────────────────────────────────────────
  interface Pasted { rows: { row: number; swci: string; name: string; lead: string; delegate: string; action: string; errors: string[] }[]; summary: Record<string, number>; new_people: string[]; committed: boolean }
  let paste = $state<null | { text: string; make: boolean; r: Pasted | null; err: string }>(null);
  async function runPaste(commit: boolean) {
    if (!paste) return;
    busy = true; paste.err = '';
    try {
      const r = await api.post<Pasted>('/api/v1/work/swcis/paste', { text: paste.text, create_people: paste.make, commit });
      if (commit) { toast(`${r.summary.create} added · ${r.summary.update} updated${r.summary.error ? ` · ${r.summary.error} skipped` : ''}`, 'ok', 4000); paste = null; loadPeople(); load(); }
      else paste.r = r;
    } catch (e) { paste!.err = e instanceof ApiError ? Object.values(e.fieldErrors)[0] ?? e.message : String(e); } finally { busy = false; }
  }
  const ACT: Record<string, string> = { create: 'Add', update: 'Update', unchanged: 'Same', error: 'Error' };
</script>

{#if error}<div class="card empty"><strong>Couldn't load SWCIs</strong>{error}</div>
{:else if !d}<div class="skeleton" style="height:300px"></div>
{:else}
  <div class="card">
    <DataGrid {rows} columns={cols} rowKey={(c) => c.id} selectable={d.can_manage_any || d.can_write} bind:selected storageKey="swci-register" exportName="lego-swcis"
      height="calc(100vh - 300px)" onrowopen={open}
      rowMenu={(c) => [...(mayGive(c) ? [{ label: 'Give access…', hint: selected.includes(c.id) && selected.length > 1 ? `${selected.length} SWCIs` : '', act: () => give(picked(c, d?.items ?? [], selected, (x) => x.id)) }] : []), ...(edit(c) ? [{ label: 'Edit', hint: 'Enter', act: () => open(c), sep: true }] : [])]}>
      {#snippet toolbar()}
        {#if d?.can_write}<button class="btn sm primary" onclick={() => open(null)}><Icon name="plus" size={13} />New SWCI</button>
          <button class="btn sm" onclick={() => (paste = { text: '', make: false, r: null, err: '' })}><Icon name="upload" size={13} />Paste a list</button>{/if}
        {#if selected.length}{@const l = d!.items.filter((c) => selected.includes(c.id) && mayGive(c))}{#if l.length}<button class="btn sm" onclick={() => give(l)}><Icon name="user" size={13} />Give access{l.length > 1 ? ` to ${l.length}` : ''}</button>{/if}{/if}
        {#if selected.length}<button class="btn sm" onclick={() => (m = { items: d!.items.filter((c) => selected.includes(c.id) && edit(c)), lead: null, del: null, crew: null, group: null })}><Icon name="edit" size={13} />Change {selected.length}</button>{/if}
        {#if crewOpts.length > 1 || crewSel.length}<FilterMenu label="Crew" bind:selected={crewSel} options={crewOpts} />{/if}
        {#if rows.some((c) => !lead(c))}<span class="chip warn">{rows.filter((c) => !lead(c)).length} without a lead</span>{/if}
      {/snippet}
      {#snippet empty()}<strong>No SWCIs</strong>Add one, or paste your list from Excel.{/snippet}
      {#snippet cell(c: Contact, k: GridColumn<Contact>)}
        {#if k.key === 'swci'}<button class="link mono" onclick={() => open(c)} disabled={!edit(c)}>{c.swci}</button>
        {:else if k.key === 'lead'}{@const l = lead(c)}{#if l}<span class:amber={!l.active || !l.has_email} title={!l.active ? 'Deactivated' : !l.has_email ? 'No email address' : l.user_id}>{l.display_name}</span>{:else}<span class="chip warn">no lead</span>{/if}
        {:else if k.key === 'delegate'}{#each dels(c) as l, i}{i ? ', ' : ''}<span class:amber={!l.active || !l.has_email} title={!l.active ? 'Deactivated' : !l.has_email ? 'No email address' : l.user_id}>{l.display_name}</span>{/each}
        {:else if k.key === 'updated_at'}<span title={fmtDateTime(c.updated_at)}>{ago(c.updated_at)}</span> <span class="muted small">{personName(c.updated_by)}</span>
        {:else if k.key === 'email_group'}{c.email_group?.name ?? ''}
        {:else if k.key === 'stream'}{teamOf(c.stream_id)?.name ?? ''}
        {:else}{(c as any)[k.key] ?? ''}{/if}
      {/snippet}
    </DataGrid>
  </div>
  <p class="muted small">Right-click a SWCI to give someone access, double-click to edit it. The lead is preselected when the risk team prioritises; the delegate can cover. People in amber have no email address or are deactivated.</p>
{/if}

{#snippet newPerson(who: 'lead' | 'delegate')}
  {#if person?.for === who}
    <div class="np"><div class="two"><input bind:value={person.id} placeholder="Login *" class="mono" /><input bind:value={person.name} placeholder="Full name *" /></div>
      <input bind:value={person.email} type="email" placeholder="Email" />
      {#if person.err}<span class="field-error">{person.err}</span>{/if}
      <div class="row"><span class="muted small">They'll only see their assigned work.</span><span class="spacer"></span><button class="btn ghost sm" onclick={() => (person = null)}>Cancel</button>
        <button class="btn sm" disabled={busy || !person.id.trim() || !person.name.trim()} onclick={addPerson}>Add person</button></div></div>
  {:else if can('admin.users')}<button class="lk" onclick={() => (person = { for: who, id: '', name: '', email: '', err: '' })}>New person…</button>{/if}
{/snippet}

{#if f}
  <Modal title={f.c ? `Edit ${f.c.swci}` : 'New SWCI'} onclose={() => (f = null)} width={760}>
    <div class="form duo">
      <label class="field">SWCI ID <span class="req">*</span><input bind:value={f.swci} disabled={!d!.can_write} class="mono" maxlength="60" placeholder="SWCI-1019" class:invalid={!!errs.swci} />{#if errs.swci}<span class="field-error">{errs.swci}</span>{/if}</label>
      <label class="field">SWCI name <span class="req">*</span><input bind:value={f.name} disabled={!d!.can_write} maxlength="200" class:invalid={!!errs.name} />{#if errs.name}<span class="field-error">{errs.name}</span>{/if}</label>
      <div class="field">SWCI lead<div class="mt"><Select bind:value={f.lead} options={withCurrent(f.lead)} clearable placeholder="Choose a person…" label="SWCI lead" invalid={!!errs.lead} /></div>
        {#if errs.lead}<span class="field-error">{errs.lead}</span>{/if}{@render newPerson('lead')}</div>
      <div class="field">Delegate
        {#each f.dels as u (u)}<div class="dl">{personName(u)}<span class="spacer"></span><button class="btn ghost sm" aria-label="Remove {personName(u)}" onclick={() => (f!.dels = f!.dels.filter((x) => x !== u))}><Icon name="x" size={12} /></button></div>{/each}
        <div class="mt"><Select value={pick} options={opts.filter((o) => o.value !== f!.lead && !f!.dels.includes(o.value))} placeholder={f.dels.length ? 'Add another delegate…' : 'Choose a person…'} label="Delegate" invalid={!!errs.delegates}
          onchange={(v) => { if (v) f!.dels = [...f!.dels, v]; pick = null; }} /></div>
        {#if errs.delegates}<span class="field-error">{errs.delegates}</span>{/if}{@render newPerson('delegate')}</div>
      <button class="lk" onclick={() => (more = !more)}><Icon name={more ? 'chevronDown' : 'chevronRight'} size={12} /> Stream, crew and email group</button>
      {#if more}
        <div class="field">Stream<div class="mt"><Select bind:value={f.stream} options={teamOptions(f.c?.stream_id)} clearable disabled={!d!.can_write} placeholder="No stream: only admins can prioritise it" label="Stream" /></div>{#if errs.stream_id}<span class="field-error">{errs.stream_id}</span>{/if}</div>
        <div class="field">Crew<div class="mt"><Select bind:value={f.crew} options={fCrews} clearable disabled={!f.stream || !fCrews.length} placeholder={!f.stream ? 'Put it in a stream first' : fCrews.length ? 'No crew' : 'This stream has no crews yet'} label="Crew" /></div>{#if errs.crew || errs.crew_id}<span class="field-error">{errs.crew || errs.crew_id}</span>{/if}</div>
        <div class="field">Email group<div class="mt"><Select bind:value={f.group} options={d!.groups.map((g) => ({ value: String(g.id), label: g.name }))} clearable placeholder="None" label="Email group" /></div>{#if errs.email_group_id}<span class="field-error">{errs.email_group_id}</span>{/if}</div>
      {/if}
      {#if f.c}<p class="muted small">Last updated {fmtDateTime(f.c.updated_at)} by {personName(f.c.updated_by)}</p>{/if}
    </div>
    {#snippet footer()}
      {#if f!.c && can('admin.meta') && d!.can_write}<button class="btn danger" style="margin-right:auto" onclick={() => remove(f!.c!)}>Delete</button>
      {:else if !f!.c}<label class="row small" style="margin-right:auto"><input type="checkbox" bind:checked={another} /> Add another after this</label>{/if}
      <button class="btn" onclick={() => (f = null)}>Cancel</button>
      <button class="btn primary" disabled={busy || !f!.swci.trim() || !f!.name.trim()} onclick={save}>{busy ? 'Saving…' : 'Save'}</button>
    {/snippet}
  </Modal>
{/if}

{#if m}
  <Modal title="Change {m.items.length} SWCIs" onclose={() => (m = null)} width={460}>
    <div class="form">
      <div class="field">SWCI lead<div class="mt"><Select bind:value={m.lead} options={opts} clearable placeholder="Don't change" label="SWCI lead" /></div></div>
      <div class="field">Delegate<div class="mt"><Select bind:value={m.del} options={opts.filter((o) => o.value !== m!.lead)} clearable placeholder="Don't change" label="Delegate" /></div></div>
      <div class="field">Crew<div class="mt"><Select bind:value={m.crew} options={mc} clearable disabled={!mc.length} placeholder={mOne === null ? 'Choose SWCIs of one stream to set a crew' : mc.length ? "Don't change" : 'Their stream has no crews yet'} label="Crew" /></div></div>
      <div class="field">Email group<div class="mt"><Select bind:value={m.group} options={d!.groups.map((g) => ({ value: String(g.id), label: g.name }))} clearable placeholder="Don't change" label="Email group" /></div></div>
    </div>
    {#snippet footer()}<button class="btn" onclick={() => (m = null)}>Cancel</button><button class="btn primary" disabled={busy || !(m!.lead || m!.del || m!.crew || m!.group)} onclick={saveMany}>{busy ? 'Saving…' : 'Save'}</button>{/snippet}
  </Modal>
{/if}

{#if paste}
  <Modal title="Paste SWCIs" onclose={() => (paste = null)} width={760}>
    {#if !paste.r}
      <p class="muted small">Copy from Excel: <b>SWCI ID, SWCI name, lead, delegate</b>. With a header row the columns can be in any order. People can be a login, name or email. An existing SWCI ID is updated, and empty cells never overwrite.</p>
      <textarea class="pt mono" bind:value={paste.text} rows="10" placeholder={'SWCI ID\tSWCI name\tLead\tDelegate\nSWCI-2001\tTrade Capture\tj.doe\tm.smith'}></textarea>
      {#if can('admin.users')}<label class="row small" style="margin-top:6px"><input type="checkbox" bind:checked={paste.make} /> Create people who aren't in Lego yet, as SWCI leads (the cell must be their login or email)</label>{/if}
    {:else}
      <div class="row" style="gap:6px;margin-bottom:8px"><span class="chip ok">{paste.r.summary.create} new</span><span class="chip accent">{paste.r.summary.update} updates</span><span class="chip">{paste.r.summary.unchanged} unchanged</span>{#if paste.r.summary.error}<span class="chip danger">{paste.r.summary.error} with errors, skipped</span>{/if}</div>
      {#if paste.r.new_people.length}<p class="small">New SWCI lead users: <b>{paste.r.new_people.join(', ')}</b></p>{/if}
      <div class="scroll"><table><thead><tr><th></th><th>SWCI ID</th><th>Name</th><th>Lead</th><th>Delegate</th></tr></thead><tbody>
        {#each paste.r.rows.slice(0, 300) as r}<tr class:bad={r.action === 'error'}><td>{ACT[r.action]}</td><td class="mono">{r.swci}</td><td>{r.name}</td><td>{r.lead}</td><td>{r.delegate}</td></tr>
          {#if r.errors.length}<tr class="bad"><td></td><td colspan="4" class="field-error">{r.errors.join(' · ')}</td></tr>{/if}{/each}</tbody></table></div>
    {/if}
    {#if paste.err}<div class="field-error">{paste.err}</div>{/if}
    {#snippet footer()}
      {#if paste!.r}<button class="btn" style="margin-right:auto" onclick={() => (paste!.r = null)}>Back</button>{/if}
      <button class="btn" onclick={() => (paste = null)}>Cancel</button>
      {#if paste!.r}{@const n = paste!.r.summary.create + paste!.r.summary.update}<button class="btn primary" disabled={busy || !n} onclick={() => runPaste(true)}>{busy ? 'Saving…' : `Save ${n}`}</button>
      {:else}<button class="btn primary" disabled={busy || !paste!.text.trim()} onclick={() => runPaste(false)}>Preview</button>{/if}
    {/snippet}
  </Modal>
{/if}

<style>
  .form { display: flex; flex-direction: column; gap: 16px; } .duo { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 18px 22px; align-items: start; } .duo > :global(p), .duo > .lk { grid-column: 1 / -1; } @media (max-width: 640px) { .duo { grid-template-columns: minmax(0, 1fr); } }
  .mt { margin-top: 4px; }
  .link { border: 0; background: none; padding: 0; font: inherit; font-family: var(--font-mono, monospace); font-size: var(--text-id); font-weight: 600; color: var(--accent); cursor: pointer; }
  .link:disabled { color: inherit; cursor: default; }
  .lk { align-self: flex-start; border: 0; background: none; padding: 2px 0; color: var(--accent); font: inherit; font-size: var(--text-sm); cursor: pointer; display: inline-flex; gap: 4px; align-items: center; }
  .dl { display: flex; align-items: center; padding: 2px 4px 2px 8px; margin-top: 4px; background: var(--bg-3); border-radius: var(--radius-sm); font-weight: 400; }
  .np { display: flex; flex-direction: column; gap: 6px; margin-top: 6px; padding: 8px; border: 1px solid var(--border-1); border-radius: var(--radius-sm); font-weight: 400; }
  .two { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; }
  .amber { color: #b45309; }
  .pt { width: 100%; white-space: pre; overflow: auto; font-size: var(--text-sm); }
  .scroll { max-height: 46vh; overflow: auto; border: 1px solid var(--border-1); border-radius: var(--radius-sm); }
  table { width: 100%; border-collapse: collapse; font-size: var(--text-sm); }
  th { text-align: left; padding: 6px 8px; position: sticky; top: 0; background: var(--bg-2); }
  td { padding: 5px 8px; border-top: 1px solid var(--border-1); }
  .bad td { background: var(--error-soft); }
</style>

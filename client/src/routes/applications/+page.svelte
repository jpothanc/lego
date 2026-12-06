<script lang="ts">
  import { goto } from '$app/navigation';
  import { page } from '$app/state';
  import { api, ApiError } from '$lib/api';
  import DataGrid from '$lib/components/DataGrid.svelte';
  import FieldInput from '$lib/components/FieldInput.svelte';
  import Icon from '$lib/components/Icon.svelte';
  import Modal from '$lib/components/Modal.svelte';
  import Select from '$lib/components/Select.svelte';
  import type { GridColumn } from '$lib/grid';
  import { appFields, can, listLabel, listOptions, personName, reloadMeta, searchPeople, teamOf, teamOptions, userOptions, valueList } from '$lib/session.svelte';
  import { toast } from '$lib/toast.svelte';
  import type { Application } from '$lib/types';
  import { crewFilterOptions, crewFits, crewOptions, loadCrews } from '$lib/crews.svelte';
  import FilterMenu from '$lib/components/FilterMenu.svelte';

  // The registry is small (hundreds), so the grid loads it once and does
  // search / sort / column filters instantly in the browser.
  let items = $state<Application[] | null>(null);
  let error = $state<string | null>(null);
  let tick = $state(0);

  $effect(() => {
    void tick;
    api.get<{ items: Application[] }>('/api/v1/applications?page_size=500&sort=swci')
      .then((r) => { items = r.items; error = null; })
      .catch((e) => (error = e instanceof ApiError ? e.message : String(e)));
  });

  // ?stream=<id>|none narrows the registry (links from stream pages / admin).
  const streamF = $derived(page.url.searchParams.get('stream'));
  // ?crew=<name>,- narrows it to crews ("-" = no crew), within the stream when one is chosen.
  const crewSel = $derived((page.url.searchParams.get('crew') ?? '').split(',').filter(Boolean));
  const inStream = $derived((items ?? []).filter((a) => !streamF || (streamF === 'none' ? !a.stream_id : String(a.stream_id) === streamF)));
  const crewOpts = $derived(crewFilterOptions(inStream.map((a) => a.crew)));
  const shown = $derived(inStream.filter((a) => crewFits(crewSel, a.crew)));
  function go(stream: string | null, crew: string[]) {
    const p = new URLSearchParams();
    if (stream) p.set('stream', stream);
    if (crew.length) p.set('crew', crew.join(','));
    goto('/applications' + (p.size ? '?' + p : ''), { replaceState: true, keepFocus: true, noScroll: true });
  }
  const setStream = (v: string | null) => go(v, []);

  const cols: GridColumn<Application>[] = [
    { key: 'swci', label: 'SWCI', width: 120 },
    { key: 'name', label: 'Name', width: 220 },
    { key: 'stream', label: 'Stream', width: 150, value: (a) => teamOf(a.stream_id)?.name ?? '', text: (a) => teamOf(a.stream_id)?.name ?? '' },
    { key: 'owner', label: 'Owner', width: 140, text: (a) => personName(a.owner) },
    { key: 'crew', label: 'Crew', width: 120 },
    { key: 'engineering_team', label: 'Engineering team', width: 150 },
    { key: 'business_area', label: 'Business area', width: 140 },
    { key: 'region', label: 'Region', width: 100 },
    { key: 'criticality', label: 'Tier', width: 140, text: (a) => listLabel('criticality', a.criticality) },
    { key: 'lifecycle', label: 'Lifecycle', width: 110, text: (a) => listLabel('app_lifecycle', a.lifecycle) },
    { key: 'open_risks', label: 'Open', width: 80, align: 'right' },
    { key: 'high_risks', label: 'High+', width: 80, align: 'right' },
    { key: 'overdue_risks', label: 'Overdue', width: 90, align: 'right' },
    { key: 'profile', label: 'Profile', width: 150, sortable: false, filterable: false, value: (a) => a.open_risks, text: () => '' }
  ];
  const color = (key: string, v: string | null) => valueList(key)?.items.find((i) => i.value === v)?.color;

  // ── register ─────────────────────────────────────────────────────────
  let open = $state(false);
  let f = $state<Record<string, any>>({});
  let attrs = $state<Record<string, any>>({});
  let errs = $state<Record<string, string>>({});
  let busy = $state(false);
  function startNew() { f = { criticality: 'tier2', lifecycle: 'active' }; attrs = {}; errs = {}; open = true; loadCrews().catch(() => {}); }
  const fCrews = $derived(crewOptions(f.stream_id ? Number(f.stream_id) : null));
  $effect(() => { if (f.crew && !fCrews.some((o) => o.value === f.crew)) f.crew = null; });
  async function create() {
    busy = true; errs = {};
    try {
      const attributes = Object.fromEntries(Object.entries(attrs).filter(([, v]) => v !== '' && v !== null && v !== undefined));
      const a = await api.post<Application>('/api/v1/applications', { ...f, stream_id: f.stream_id ? Number(f.stream_id) : null, attributes });
      toast(`${a.swci} registered`); open = false; goto(`/applications/${a.id}`);
    } catch (e) {
      if (e instanceof ApiError) { errs = e.fieldErrors; if (!Object.keys(errs).length) toast(e.message, 'error'); }
    } finally { busy = false; }
  }
  // ── assign to stream (bulk) ─────────────────────────────────────────
  let assign = $state<null | { stream: string | null; ids: number[]; q: string; move: 'unassigned' | 'all' | 'none' }>(null);
  let assignBusy = $state(false);
  function startAssign() {
    assign = { stream: streamF && streamF !== 'none' ? streamF : null, q: '', move: 'unassigned',
      ids: streamF === 'none' ? shown.map((a) => a.id) : [] };
  }
  const assignList = $derived(assign ? (items ?? []).filter((a) => !assign!.q.trim()
    || `${a.swci} ${a.name} ${a.business_area ?? ''}`.toLowerCase().includes(assign!.q.trim().toLowerCase())) : []);
  function toggle(id: number) { if (assign) assign.ids = assign.ids.includes(id) ? assign.ids.filter((x) => x !== id) : [...assign.ids, id]; }
  async function doAssign() {
    if (!assign || !assign.ids.length) return;
    assignBusy = true;
    try {
      const r = await api.post<{ applications: number; risks_moved: number }>('/api/v1/applications/stream', {
        application_ids: assign.ids, stream_id: assign.stream ? Number(assign.stream) : null, move_risks: assign.move });
      const where = assign.stream ? `moved to ${teamOf(Number(assign.stream))?.name}` : 'taken out of their stream';
      const moved = r.risks_moved ? ` · ${r.risks_moved} risk${r.risks_moved === 1 ? '' : 's'} moved with them` : '';
      toast(`${r.applications} application${r.applications === 1 ? '' : 's'} ${where}${moved}`, 'ok', 4500);
      assign = null; tick++; reloadMeta();
    } catch (e) { toast((e as Error).message, 'error', 5000); } finally { assignBusy = false; }
  }

  const LIST_FIELDS: [string, string, string][] = [
    ['criticality', 'criticality', 'Criticality'], ['lifecycle', 'app_lifecycle', 'Lifecycle'],
    ['region', 'region', 'Region'], ['business_area', 'business_area', 'Business area'], ['engineering_team', 'engineering_team', 'Engineering team']
  ];
</script>

<div class="page dense">
  <div class="page-head">
    <div><h1>Applications</h1><div class="sub">{items ? `${shown.length}${streamF || crewSel.length ? ' of ' + items.length : ''} software components (SWCIs)` : ' '}</div></div>
    <div class="row">
      <div class="sf"><Select size="sm" value={streamF} clearable placeholder="All streams" label="Stream"
        options={[...teamOptions(), { value: 'none', label: 'No stream' }]} onchange={setStream} /></div>
      {#if crewOpts.length > 1 || crewSel.length}<FilterMenu label="Crew" selected={crewSel} options={crewOpts} onchange={(v) => go(streamF, v)} />{/if}
      {#if can('application.write')}
        <button class="btn sm" onclick={startAssign} title="Put applications in a stream; their risks can move with them"><Icon name="team" size={14} />Assign to stream</button>
        <button class="btn primary sm" onclick={startNew}><Icon name="plus" size={14} />Register application</button>
      {/if}
    </div>
  </div>

  <div class="card">
    {#if error}<div class="empty"><strong>Couldn't load applications</strong>{error}</div>
    {:else if !items}<div style="padding:14px">{#each Array(8) as _}<div class="skeleton" style="height:26px;margin-bottom:6px"></div>{/each}</div>
    {:else}
      <DataGrid rows={shown} columns={cols} rowKey={(a) => a.id} onrowopen={(a) => goto(`/applications/${a.id}`)}
        exportName="lego-applications" storageKey="applications" height="calc(100vh - 230px)">
        {#snippet empty()}<strong>No applications yet</strong>Register the first SWCI to start tracking risks against it.{/snippet}
        {#snippet cell(a: Application, c: GridColumn<Application>)}
          {#if c.key === 'swci'}<a class="mono swci" href="/applications/{a.id}">{a.swci}</a>
          {:else if c.key === 'name'}<a class="name" href="/applications/{a.id}">{a.name}</a>
          {:else if c.key === 'criticality' || c.key === 'lifecycle'}
            {@const lk = c.key === 'criticality' ? 'criticality' : 'app_lifecycle'}
            {#if a[c.key]}<span class="pill" style="--c:{color(lk, a[c.key]) ?? '#9ca3af'}">{listLabel(lk, a[c.key])}</span>{/if}
          {:else if c.key === 'open_risks'}<b class="num">{a.open_risks}</b>
          {:else if c.key === 'high_risks'}<span class="num" class:hot={(a.high_risks ?? 0) > 0}>{a.high_risks}</span>
          {:else if c.key === 'overdue_risks'}<span class="num" class:late={(a.overdue_risks ?? 0) > 0}>{a.overdue_risks}</span>
          {:else if c.key === 'profile'}
            {#if a.open_risks}
              <div class="bar" title="{a.overdue_risks} overdue / {a.high_risks} high+ / {a.open_risks} open">
                <span class="b-over" style="width:{(100 * (a.overdue_risks ?? 0)) / (a.open_risks || 1)}%"></span>
                <span class="b-high" style="width:{(100 * Math.max(0, (a.high_risks ?? 0) - (a.overdue_risks ?? 0))) / (a.open_risks || 1)}%"></span>
              </div>
            {:else}<span class="chip ok">clear</span>{/if}
          {:else if c.key === 'owner'}<span title={a.owner ?? ''}>{personName(a.owner)}</span>
          {:else if c.key === 'stream'}{#if teamOf(a.stream_id)}<a class="spill" href="/streams/{a.stream_id}" style="--c:{teamOf(a.stream_id)?.color ?? '#9ca3af'}">{teamOf(a.stream_id)?.name}</a>{:else}<span class="muted">—</span>{/if}
          {:else}{(a as any)[c.key] ?? ''}{/if}
        {/snippet}
      </DataGrid>
    {/if}
  </div>
</div>

{#if open}
  <Modal title="Register application" onclose={() => (open = false)} width={620}>
    <div class="form">
      <label class="field">SWCI <span class="req">*</span><input bind:value={f.swci} placeholder="SWCI-2001" class:invalid={!!errs.swci} />
        {#if errs.swci}<span class="field-error">{errs.swci}</span>{/if}</label>
      <label class="field">Name <span class="req">*</span><input bind:value={f.name} class:invalid={!!errs.name} />
        {#if errs.name}<span class="field-error">{errs.name}</span>{/if}</label>
      <div class="field">Application owner<div class="mt"><Select bind:value={f.owner} options={userOptions(f.owner)} remoteSearch={searchPeople} allowCustom clearable placeholder="Choose a person…" /></div></div>
      <div class="field">Stream<div class="mt"><Select bind:value={f.stream_id} options={teamOptions()} clearable placeholder="No stream" invalid={!!errs.stream_id} /></div>
        {#if errs.stream_id}<span class="field-error">{errs.stream_id}</span>{:else}<span class="hint">Risks on this application go to its stream</span>{/if}</div>
      <div class="field">Crew<div class="mt"><Select bind:value={f.crew} options={fCrews} clearable disabled={!f.stream_id || !fCrews.length} invalid={!!errs.crew}
        placeholder={!f.stream_id ? 'Choose a stream first' : fCrews.length ? 'No crew' : 'This stream has no crews yet'} /></div>
        {#if errs.crew}<span class="field-error">{errs.crew}</span>{/if}</div>
      {#each LIST_FIELDS as [col, lk, label]}
        {@const l = valueList(lk)}
        <div class="field">{label}
          <div class="mt"><Select bind:value={f[col]} options={listOptions(lk, f[col])} allowCustom={!l?.strict}
            clearable={col !== 'lifecycle'} invalid={!!errs[col]} placeholder={l?.strict ? 'Choose…' : 'Choose or type…'} /></div>
          {#if errs[col]}<span class="field-error">{errs[col]}</span>{/if}
        </div>
      {/each}
      <label class="field span">Description<textarea bind:value={f.description} rows="2"></textarea></label>
      {#each appFields() as d (d.key)}<FieldInput def={d} bind:value={attrs[d.key]} error={errs['attributes.' + d.key]} />{/each}
    </div>
    {#snippet footer()}
      <button class="btn" onclick={() => (open = false)}>Cancel</button>
      <button class="btn primary" disabled={busy} onclick={create}>{busy ? 'Saving…' : 'Register'}</button>
    {/snippet}
  </Modal>
{/if}

{#if assign}
  <Modal title="Assign applications to a stream" onclose={() => (assign = null)} width={640}>
    <div class="as">
      <div class="field">Stream
        <div class="mt"><Select bind:value={assign.stream} options={teamOptions()} clearable placeholder="No stream (take them out)" /></div></div>
      <div class="field">Applications <span class="muted small">· {assign.ids.length} selected</span>
        <div class="row mt">
          <input bind:value={assign.q} placeholder="Filter by SWCI, name, business area…" style="flex:1" />
          <button class="btn sm ghost" onclick={() => (assign!.ids = [...new Set([...assign!.ids, ...assignList.map((a) => a.id)])])}>Select shown</button>
          <button class="btn sm ghost" onclick={() => (assign!.ids = [])}>Clear</button>
        </div>
        <div class="alist">
          {#each assignList as a (a.id)}
            <label class="ai"><input type="checkbox" checked={assign.ids.includes(a.id)} onchange={() => toggle(a.id)} />
              <b class="mono">{a.swci}</b><span class="nm">{a.name}</span>
              <span class="muted small">{teamOf(a.stream_id)?.name ?? 'no stream'}</span></label>
          {:else}<div class="muted small" style="padding:10px">No match.</div>{/each}
        </div>
      </div>
      {#if assign.stream}
        <div class="field">Their risks
          <div class="radios">
            <label><input type="radio" bind:group={assign.move} value="unassigned" /> Move risks that have no stream yet <span class="muted small">(recommended)</span></label>
            <label><input type="radio" bind:group={assign.move} value="all" /> Move all their risks, even from other streams</label>
            <label><input type="radio" bind:group={assign.move} value="none" /> Leave risks where they are — only new risks follow</label>
          </div>
        </div>
      {/if}
    </div>
    {#snippet footer()}
      <button class="btn" onclick={() => (assign = null)}>Cancel</button>
      <button class="btn primary" disabled={assignBusy || !assign!.ids.length} onclick={doAssign}>
        {assignBusy ? 'Saving…' : `${assign!.stream ? 'Assign' : 'Take'} ${assign!.ids.length} application${assign!.ids.length === 1 ? '' : 's'}${assign!.stream ? '' : ' out of their stream'}`}</button>
    {/snippet}
  </Modal>
{/if}

<style>
  .sf { width: 190px; }
  .spill { display: inline-flex; align-items: center; height: 20px; padding: 0 8px; border-radius: 999px; font-size: var(--text-sm); font-weight: 600; text-decoration: none;
    color: color-mix(in srgb, var(--c) 75%, var(--text-1)); background: color-mix(in srgb, var(--c) 12%, transparent); }
  .hint { font-weight: 400; color: var(--text-4); font-size: var(--text-sm); }
  .as { display: flex; flex-direction: column; gap: 12px; }
  .alist { margin-top: 6px; max-height: 280px; overflow: auto; border: 1px solid var(--border-1); border-radius: var(--radius-sm); }
  .ai { display: flex; align-items: center; gap: 8px; padding: 6px 10px; border-bottom: 1px solid var(--border-1); cursor: pointer; font-size: var(--text-md); }
  .ai:hover { background: var(--row-hover); }
  .ai .nm { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .radios { display: flex; flex-direction: column; gap: 6px; margin-top: 6px; font-size: var(--text-md); font-weight: 400; }
  .swci { font-weight: 600; color: var(--text-1); }
  .name { color: var(--text-1); }
  a.swci:hover, a.name:hover { color: var(--accent); }
  .pill { display: inline-flex; align-items: center; height: 20px; padding: 0 8px; border-radius: 999px; font-size: var(--text-sm); font-weight: 600;
    color: color-mix(in srgb, var(--c) 72%, var(--text-1)); background: color-mix(in srgb, var(--c) 12%, transparent); }
  .late { color: var(--error); font-weight: 600; }
  .hot { color: var(--warning); }
  .bar { display: flex; height: 6px; border-radius: 3px; background: var(--accent-soft); overflow: hidden; margin-top: 2px; }
  .b-over { background: var(--error); }
  .b-high { background: var(--warning); }
  .form { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
  .span { grid-column: span 2; }
  .mt { margin-top: 4px; }
  .empty { padding: 36px 16px; text-align: center; color: var(--text-3); }
  @media (max-width: 720px) { .form { grid-template-columns: 1fr; } .span { grid-column: auto; } }
</style>

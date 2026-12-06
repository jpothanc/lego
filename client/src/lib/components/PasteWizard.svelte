<script lang="ts">
  // Paste cells (or drop an Excel/CSV file) → match columns → preview → import.
  // With no schema yet, the columns are proposed from the data and created first.
  import { api, ApiError } from '$lib/api';
  import Icon from './Icon.svelte';
  import Modal from './Modal.svelte';
  import Select from './Select.svelte';
  import { TYPES, typeLabel, type ColType, type Schema, type SchemaColumn } from '$lib/schema';
  import { can, myTeams, teamOptions } from '$lib/session.svelte';
  import { toast } from '$lib/toast.svelte';

  let { base, schema, canDefine, name = '', onclose, ondone }:
    { base: string; schema: Schema; canDefine: boolean; name?: string; onclose: () => void; ondone: () => void } = $props();

  type Proposed = SchemaColumn & { source: number; unique?: boolean };
  interface Tab { name: string; rows: number; columns: number; matched: string[]; score: number; header_row: number; hidden: boolean; headers?: string[] }
  interface Read { headers: string[]; rows: string[][]; mapping: string[]; proposed: Proposed[]; proposed_key: string | null; schema: Schema; targets: { key: string; label: string; required: boolean }[];
    sheets?: Tab[]; sheet?: string; suggested?: string; wanted?: number }
  interface Result { summary: Record<string, number>; results: { row: number; action: string; errors: string[] }[]; missing_required: string[]; new_choices?: Record<string, string[]> }

  let step = $state<'paste' | 'tab' | 'columns' | 'preview'>('paste');
  let text = $state('');
  let file = $state<File | null>(null);
  let hasHeader = $state(true);
  let d = $state<Read | null>(null);
  let mapping = $state<string[]>([]);
  // First load into an initiative without columns: one line per column of the sheet. use: '' = a column of the
  // initiative, or one of Lego's own fields. take: brought in at all.
  type Use = '' | 'application' | 'status' | 'owner' | 'due_date';
  interface Pick { source: number; header: string; label: string; type: ColType; options: string[]; take: boolean; key: boolean; use: Use; unique: boolean; sample: string[] }
  let picks = $state<Pick[]>([]);
  let pickErr = $state<Record<number, string>>({});
  let saveTpl = $state(false);
  let tplName = $state('');
  const USES: { value: Use; label: string }[] = [{ value: '', label: 'A column' }, { value: 'application', label: 'The SWCI' },
    { value: 'status', label: 'Status' }, { value: 'owner', label: 'Owner' }, { value: 'due_date', label: 'Due date' }];
  let existing = $state('update');
  let stream = $state<string | null>(null);
  let res = $state<Result | null>(null);
  let busy = $state(false);
  let err = $state('');
  let onlyErrors = $state(false);
  const fresh = $derived(!schema.columns.some((c) => c.active));
  const addable = $derived(canDefine && !fresh ? (d?.proposed ?? []) : []);
  // Admins choose freely; others only among their own streams.
  const streams = $derived(teamOptions().filter((o) => can('risk.read_all') || myTeams.ids.includes(Number(o.value))));

  const fail = (e: unknown) => { err = e instanceof ApiError ? Object.values(e.fieldErrors)[0] ?? e.message : String(e); };

  // A workbook with more than one table: ask which tab, with Lego's best match chosen. sheet: a tab already decided.
  let asked = $state(false);
  let choice = $state<string | null>(null);
  async function read(sheet?: string) {
    busy = true; err = '';
    try {
      if (file) {
        const f = new FormData(); f.append('file', file); f.append('has_header', String(hasHeader));
        if (sheet) f.append('sheet', sheet);
        d = await api.upload<Read>(base + '/items/upload', f);
      } else d = await api.post<Read>(base + '/items/paste', { text, has_header: hasHeader });
      mapping = [...d.mapping];
      asked = asked && !!sheet;
      if (!sheet && tables.length > 1) { asked = true; choice = d.suggested ?? d.sheet ?? null; step = 'tab'; return; }
      await advance();
    } catch (e) { fail(e); } finally { busy = false; }
  }
  async function advance() {
    if (!d) return;
    if (fresh) {
      const prop = new Map(d.proposed.map((p) => [p.source, p]));
      picks = d.headers.map((h, i) => {
        const p = prop.get(i);
        const sample = [...new Set(d!.rows.map((r) => (r[i] ?? '').trim()).filter(Boolean))].slice(0, 3);
        return { source: i, header: h, label: p?.label ?? h, type: (p?.type ?? 'text') as ColType, options: p?.options ?? [], take: !!h.trim(),
          key: !!p && p.label === d!.proposed_key, use: (mapping[i] || '') as Use, unique: !!p?.unique, sample };
      });
      pickErr = {}; saveTpl = false; tplName = name ? `${name}` : '';
      step = 'columns';
    } else { step = 'preview'; await preview(); }
  }
  async function useTab() {
    if (!d || !choice) return;
    allCols = false;
    if (choice === d.sheet) { busy = true; try { await advance(); } finally { busy = false; } }
    else await read(choice);
  }
  const tables = $derived((d?.sheets ?? []).filter((t) => t.rows > 0 && t.columns >= 2));
  const notTables = $derived((d?.sheets ?? []).filter((t) => !(t.rows > 0 && t.columns >= 2)).map((t) => t.name));
  const nz = (x: string) => x.toLowerCase().replace(/[^a-z0-9]/g, '');
  const isMatch = (t: Tab, h: string) => t.matched.some((m) => { const a = nz(m), b = nz(h); return a === b || (a.length >= 4 && b.length >= 4 && (a.includes(b) || b.includes(a))); });

  const own = $derived(picks.filter((p) => p.take && !p.use));
  const swciPick = $derived(picks.find((p) => p.take && p.use === 'application'));
  const allTaken = $derived(picks.every((p) => p.take || !p.header.trim()));
  const keyLabels = $derived(own.filter((p) => p.key).map((p) => p.label));
  function setUse(p: Pick, u: Use) {
    // Each of Lego's own fields comes from one column only.
    if (u) for (const q of picks) if (q !== p && q.use === u) q.use = '';
    p.use = u; if (u) { p.key = false; p.take = true; }
    picks = [...picks];
  }
  function setType(p: Pick, t: ColType) {
    p.type = t;
    if ((t === 'dropdown' || t === 'multiselect') && !p.options.length) {
      const vals = d!.rows.flatMap((r) => (t === 'multiselect' ? (r[p.source] ?? '').split(/[,;|\n]/) : [r[p.source] ?? ''])).map((x) => x.trim()).filter(Boolean);
      p.options = [...new Map(vals.map((v) => [v.toLowerCase(), v])).values()].slice(0, 200);
    }
    if (t === 'boolean' || t === 'multiselect') p.key = false;
    picks = [...picks];
  }
  function takeAllCols(on: boolean) { for (const p of picks) if (p.header.trim() && !(p.use === 'application')) p.take = on; picks = [...picks]; }
  const iid = $derived(Number(base.split('/').pop()));

  async function saveColumns() {
    if (!d || !swciPick) return;
    busy = true; err = ''; pickErr = {};
    const send = own;
    try {
      const s = await api.put<Schema>(base + '/schema', { version: d.schema.version, key_column: keyLabels.length ? keyLabels : null,
        columns: send.map((p) => ({ label: p.label.trim() || p.header, type: p.type, options: p.options, required: false })) });
      // New columns come back in the order sent, so pair them up by position.
      mapping = picks.map((p) => (!p.take ? '' : p.use ? p.use : 'attr.' + s.columns[send.indexOf(p)].key));
      adopt(s);
      if (saveTpl && tplName.trim()) {
        try { await api.post('/api/v1/schema-templates', { from_initiative: iid, name: tplName.trim() }); toast(`Saved as the template “${tplName.trim()}”`, 'ok'); }
        catch (e) { toast('The columns are set up, but the template wasn’t saved: ' + (e instanceof ApiError ? e.message : String(e)), 'error', 7000); }
      }
      step = 'preview';
      await preview();
    } catch (e) {
      if (e instanceof ApiError && Object.keys(e.fieldErrors).length) {
        for (const [f, m] of Object.entries(e.fieldErrors)) { const hit = /^columns\.(\d+)\./.exec(f); if (hit && send[Number(hit[1])]) pickErr[send[Number(hit[1])].source] = m; }
        err = Object.values(e.fieldErrors)[0];
      } else fail(e);
    } finally { busy = false; }
  }
  function adopt(s: Schema) {
    d!.schema = s;
    d!.targets = [...s.columns.filter((c) => c.active).map((c) => ({ key: 'attr.' + c.key, label: c.label, required: c.required })),
      ...d!.targets.filter((t) => !t.key.startsWith('attr.'))];
  }
  /** Add the pasted columns the schema doesn't have yet. */
  async function addColumns() {
    if (!d) return;
    busy = true; err = '';
    try {
      const before = d.schema.columns, extra = addable.filter((p) => !mapping[p.source]);
      const s = await api.put<Schema>(base + '/schema', { version: d.schema.version, key_column: d.schema.key_column,
        columns: [...before, ...extra.map((c) => ({ label: c.label, type: c.type, options: c.options }))] });
      extra.forEach((c, i) => (mapping[c.source] = 'attr.' + s.columns[before.length + i].key));
      d.proposed = []; adopt(s);
      await preview();
    } catch (e) { fail(e); } finally { busy = false; }
  }

  const body = () => ({ rows: d!.rows, mapping, existing, stream_id: stream ? Number(stream) : null, schema_version: d!.schema.version });
  let seq = 0;
  async function preview() {
    const n = ++seq;
    res = null; err = '';
    try { const r = await api.post<Result>(base + '/items/preview', body()); if (n === seq) res = r; }
    catch (e) { if (n === seq) fail(e); }
  }
  let importing = $state(false);
  async function run() {
    busy = importing = true; err = '';
    try {
      const r = await api.post<Result>(base + '/items/import', body());
      const s = r.summary;
      toast(`${s.create} added · ${s.update} updated${s.unchanged + s.skip ? ` · ${s.unchanged + s.skip} unchanged` : ''}${s.error ? ` · ${s.error} skipped with errors` : ''}`, s.error ? 'error' : 'ok', 6000);
      ondone();
    } catch (e) { fail(e); } finally { busy = importing = false; }
  }
  function close() { if (step !== 'paste' && d && d.schema.version !== schema.version) ondone(); else onclose(); }
  // A dropped or chosen file is read at once: straight to the preview.
  function pick(e: Event) { file = (e.target as HTMLInputElement).files?.[0] ?? null; if (file) read(); }
  function drop(e: DragEvent) { e.preventDefault(); file = e.dataTransfer?.files?.[0] ?? null; if (file) read(); }
  const ignored = $derived(d ? d.headers.filter((h, i) => h.trim() && !mapping[i]) : []);
  // A workbook with several tabs: Lego picked the one with most of this initiative's columns; any other can be chosen.
  const tabs = $derived(d?.sheets && d.sheets.length > 1 ? d.sheets : []);
  const tabHint = (t: Tab) => [d?.wanted ? `${t.matched.length} of ${d.wanted} columns` : `${t.columns} columns`, `${t.rows.toLocaleString()} rows`,
    t.name === d?.suggested ? 'best match' : '', t.hidden ? 'hidden' : ''].filter(Boolean).join(' · ');
  const tab = $derived(tabs.find((t) => t.name === d?.sheet));
  let allCols = $state(false);
  async function takeAll() { allCols = true; await addColumns(); }

  let over = $state(false);
  let pasting = $state(false);      // dropping a file is the way; pasting cells only when asked for
  const good = $derived(res ? res.summary.create + res.summary.update : 0);
  const list = $derived((res?.results ?? []).filter((r) => !onlyErrors || r.action === 'error').slice(0, 200));
  const ACTION: Record<string, string> = { create: 'Add', update: 'Update', unchanged: 'Same', skip: 'Skip', error: 'Error' };
</script>

{#snippet tabBar()}
  {#if tabs.length && d}
    <div class="tabpick">
      <span class="lb">From tab</span>
      <div class="tsel"><Select size="sm" value={d.sheet ?? null} label="Tab to import" options={tabs.map((t) => ({ value: t.name, label: t.name, hint: tabHint(t) }))}
        onchange={(v) => { if (v && v !== d?.sheet) { allCols = false; read(v); } }} /></div>
      <span class="muted small">{#if tab}{tab.name === d.suggested && d.wanted ? `Lego picked it: ${tab.matched.length} of this initiative's ${d.wanted} columns are on it.` : tab.name === d.suggested ? 'Lego picked the tab with the most data.' : 'Chosen by you.'}{#if tab.name !== d.suggested && d.suggested}{' '}<button type="button" class="link" disabled={busy} onclick={() => { allCols = false; read(d!.suggested); }}>Use {d.suggested} (best match)</button>.{/if} Headers on row {tab.header_row} · {tabs.length} tabs in the file.{/if}</span>
    </div>
  {/if}
{/snippet}

<Modal title={step === 'paste' ? 'Add rows in bulk' : step === 'tab' ? 'Which tab?' : step === 'columns' ? 'Choose the columns' : 'Preview'} onclose={close} width={step === 'paste' ? (pasting ? 820 : 640) : 1000}>
  {@const flow = [['paste', 'Drop the file'], ...(asked ? [['tab', 'Choose the tab']] : []), ...(fresh || step === 'columns' ? [['columns', 'Choose the columns']] : []), ['preview', 'Preview and import']]}
  {@const at = flow.findIndex(([k]) => k === step)}
  <ol class="wz">{#each flow as [k, label], i}<li class:now={i === at} class:past={i < at}><i>{i + 1}</i>{label}</li>{/each}</ol>
  {#if step === 'paste'}
    <p class="muted small">{pasting ? 'Copy a block from Excel, headers included, and paste it here.' : 'Drop the Excel or CSV file; Lego finds the table, even on one of several tabs.'} It needs a <b>SWCI</b> column. Up to 5,000 rows.
      {#if fresh}{canDefine ? 'The columns and their types will be proposed from your data.' : 'This initiative has no columns yet — ask an admin or a lead to set them up.'}{/if}</p>
    {#if !pasting}
      <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
      <label class="dz big" class:got={!!file} class:over ondragover={(e) => { e.preventDefault(); over = true; }} ondragleave={() => (over = false)} ondrop={(e) => { over = false; drop(e); }}><input type="file" accept=".xlsx,.xlsm,.csv,.tsv,.txt" onchange={pick} /><i><Icon name={file ? 'check' : 'upload'} size={24} /></i><b>{file ? file.name : 'Drop the Excel file here'}</b><small>{file ? (busy ? 'Reading…' : 'Click to choose another') : 'or click to choose an Excel or CSV file'}</small></label>
    {:else}
      <label class="pz"><span><Icon name="copy" size={17} />Paste cells</span><!-- svelte-ignore a11y_autofocus --><textarea class="pt mono" bind:value={text} rows="10" placeholder={'SWCI\tHostname\tOS\tOwner\tDue date\nSWCI-1001\tsrv01\tRHEL7\tJane Doe\t31/03/2027'} aria-label="Paste cells" autofocus></textarea></label>
    {/if}
    <div class="row wrap opts">
      {#if pasting}<label class="row small"><input type="checkbox" bind:checked={hasHeader} /> First row is headers</label>{/if}
      <span class="spacer"></span>
      {#if pasting}<button type="button" class="link small" onclick={() => { pasting = false; text = ''; }}><Icon name="upload" size={12} /> Drop a file instead</button>
      {:else}<button type="button" class="link small" onclick={() => { pasting = true; file = null; err = ''; }}><Icon name="copy" size={12} /> Paste cells instead</button>{/if}
    </div>
  {:else if step === 'tab' && d}
    <p class="muted small"><b>{file?.name}</b> has {tables.length} tabs with a table. Which one holds the rows for this initiative?
      {#if d.suggested && d.wanted}Lego suggests <b>{d.suggested}</b>: it has the most of this initiative's {d.wanted} columns.{:else if d.suggested}Lego suggests <b>{d.suggested}</b>, the tab with the most data.{/if}</p>
    <div class="picks" role="radiogroup" aria-label="Tab to import">
      {#each tables as t (t.name)}
        <label class="pick" class:on={choice === t.name}>
          <input type="radio" name="tab" value={t.name} bind:group={choice} />
          <span class="pn"><b>{t.name}</b>{#if t.name === d.suggested}<span class="best">Best match</span>{/if}{#if t.hidden}<span class="hid">hidden</span>{/if}</span>
          <span class="pm">{d.wanted ? `${t.matched.length} of ${d.wanted} columns match` : `${t.columns} columns`} · {t.rows.toLocaleString()} row{t.rows === 1 ? '' : 's'} · headers on row {t.header_row}</span>
          <span class="ph">{#each (t.headers ?? []).slice(0, 14) as h}<i class:m={isMatch(t, h)}>{h}</i>{/each}{#if (t.headers ?? []).length > 14}<i class="more">+{(t.headers ?? []).length - 14} more</i>{/if}</span>
        </label>
      {/each}
    </div>
    {#if notTables.length}<p class="muted small">Not tables, so not offered: {notTables.join(', ')}.</p>{/if}
  {:else if step === 'columns' && d}
    {@render tabBar()}
    <p class="muted small">{d.rows.length.toLocaleString()} row{d.rows.length === 1 ? '' : 's'} and {picks.filter((p) => p.header.trim()).length} columns{d.sheet ? ` on ${d.sheet}` : ''}. This initiative has no columns yet: take them as they are, or choose the ones you need. You can change them later.</p>
    <div class="note small take">
      <span>Take</span>
      <div class="seg" role="group" aria-label="Which columns to take">
        <button type="button" class:on={allTaken} onclick={() => takeAllCols(true)}>Every column, as it is</button>
        <button type="button" class:on={!allTaken} onclick={() => { if (allTaken) takeAllCols(false); }}>Choose the columns</button>
      </div>
      <span class="muted">{own.length} column{own.length === 1 ? '' : 's'} of the initiative{#if picks.some((p) => p.take && p.use)}, plus {picks.filter((p) => p.take && p.use).map((p) => USES.find((u) => u.value === p.use)?.label.replace('The ', '')).join(', ')} into Lego's own fields{/if}</span>
    </div>
    {#if !swciPick}<div class="note small warn"><Icon name="alert" size={13} /><span>Every row needs a SWCI. Under <b>Use as</b>, choose the column that holds it.</span></div>{/if}
    <div class="cscroll">
      <table class="cpick">
        <thead><tr><th class="ck"><input type="checkbox" checked={allTaken} onchange={(e) => takeAllCols((e.target as HTMLInputElement).checked)} aria-label="Take every column" /></th>
          <th>Column in the sheet</th><th>Use as</th><th>Name in Lego</th><th>Type</th><th title="Lego matches rows by it: dropping a later extract updates them instead of adding copies">Identifies a row</th><th>Examples</th></tr></thead>
        <tbody>
          {#each picks.filter((p) => p.header.trim()) as p (p.source)}
            <tr class:off={!p.take} class:bad={!!pickErr[p.source]}>
              <td class="ck"><input type="checkbox" bind:checked={p.take} disabled={p.use === 'application'} aria-label="Take {p.header}" /></td>
              <td class="hd" title={p.header}>{p.header}</td>
              <td class="us"><Select size="sm" value={p.use} label="Use {p.header} as" options={USES} onchange={(v) => setUse(p, (v ?? '') as Use)} /></td>
              <td>{#if !p.use}<input class="nm" bind:value={p.label} disabled={!p.take} aria-label="Name in Lego for {p.header}" />{:else}<span class="muted">Lego's own field</span>{/if}</td>
              <td class="ty">{#if !p.use}<Select size="sm" value={p.type} label="Type of {p.header}" options={TYPES.map((t) => ({ value: t.value, label: t.label }))} onchange={(v) => v && setType(p, v as ColType)} />{/if}</td>
              <td class="ky">{#if !p.use && p.type !== 'boolean' && p.type !== 'multiselect'}<label class="kl"><input type="checkbox" bind:checked={p.key} disabled={!p.take} />{#if p.unique}<span class="uq" title="Every row has a different value">unique</span>{/if}</label>{/if}</td>
              <td class="ex" title={p.sample.join(' · ')}>{p.sample.join(' · ')}</td>
            </tr>
            {#if pickErr[p.source]}<tr class="er"><td></td><td colspan="6">{pickErr[p.source]}</td></tr>{/if}
          {/each}
        </tbody>
      </table>
    </div>
    {#if !keyLabels.length}<p class="muted small"><Icon name="info" size={12} /> No column identifies a row yet. Tick one (Lego suggests a unique one) so a later extract updates rows instead of adding copies; Resync can also find one then.</p>
    {:else}<p class="muted small">Rows are identified by <b>{keyLabels.join(' + ')}</b>.</p>{/if}
    {#if canDefine}
      <div class="tpl row wrap"><label class="row small"><input type="checkbox" bind:checked={saveTpl} /> Also save these columns as a template</label>
        {#if saveTpl}<input class="tn" bind:value={tplName} placeholder="Template name" aria-label="Template name" />{/if}</div>
    {/if}
  {:else if d}
    {@render tabBar()}
    <div class="row wrap bar">
      {#if res}
        <span class="chip ok">{res.summary.create} new</span><span class="chip accent">{res.summary.update} updates</span>
        {#if res.summary.unchanged + res.summary.skip}<span class="chip">{res.summary.unchanged + res.summary.skip} unchanged</span>{/if}
        {#if res.summary.error}<button class="chip danger" class:on={onlyErrors} onclick={() => (onlyErrors = !onlyErrors)}>{res.summary.error} with errors {onlyErrors ? '(show all)' : '(show only these)'}</button>{/if}
      {:else if !err}<span class="muted small">Checking rows…</span>{/if}
      <span class="spacer"></span>
      {#if d.schema.key_column}
        <div class="sel"><Select size="sm" bind:value={existing as any} label="Rows that already exist" onchange={preview}
          options={[{ value: 'update', label: 'Update existing rows' }, { value: 'skip', label: 'Skip existing rows' }]} /></div>
      {/if}
      {#if streams.length > 1}
        <div class="sel"><Select size="sm" bind:value={stream} clearable placeholder="Stream if the SWCI has none" label="Stream" options={streams} onchange={preview} /></div>
      {/if}
    </div>
    {#if ignored.length || allCols}
      <div class="note small take">
        {#if addable.some((p) => !mapping[p.source]) || allCols}
          <span>Take</span>
          <div class="seg" role="group" aria-label="Which columns to take">
            <button type="button" class:on={!allCols} disabled={busy || allCols} onclick={() => {}}>Only this initiative's columns</button>
            <button type="button" class:on={allCols} disabled={busy || allCols} onclick={takeAll} title="Adds {addable.filter((p) => !mapping[p.source]).map((p) => `${p.label} (${typeLabel(p.type)})`).join(', ')} to this initiative's columns">Every column, as it is</button>
          </div>
          <span class="muted">{allCols ? 'Added as columns of this initiative, so every value comes in.' : `Left out: ${ignored.join(', ')}`}</span>
        {:else}<Icon name="info" size={13} /><span>Only this initiative's columns are taken. Left out: <b>{ignored.join(', ')}</b>.</span>{/if}
      </div>
    {/if}
    {#if res?.new_choices && Object.keys(res.new_choices).length}<div class="note small"><Icon name="plus" size={13} /><span>New choices, added to the column when you import: {Object.entries(res.new_choices).map(([c, v]) => `${c}: ${v.slice(0, 8).join(', ')}${v.length > 8 ? ` +${v.length - 8} more` : ''}`).join(' · ')}</span></div>{/if}
    {#if res?.missing_required.length}<div class="note small">Required but not in your data: <b>{res.missing_required.join(', ')}</b>. New rows will be rejected without it.</div>{/if}
    <div class="scroll">
      <table>
        <thead><tr><th>#</th><th></th>
          {#each d.headers as h, i}
            <th><div class="h" title={h}>{h}</div>
              <Select size="sm" value={mapping[i] || null} clearable placeholder="Ignore" label="Where {h} goes"
                options={d.targets.filter((x) => x.key === mapping[i] || !mapping.includes(x.key)).map((x) => ({ value: x.key, label: x.label + (x.required ? ' *' : '') }))}
                onchange={(v) => { mapping[i] = v ?? ''; preview(); }} /></th>
          {/each}</tr></thead>
        <tbody>
          {#if res}
            {#each list as r (r.row)}
              <tr class:bad={r.action === 'error'}><td class="muted">{r.row}</td><td><span class="act a-{r.action}">{ACTION[r.action]}</span></td>
                {#each d.headers as _, i}<td class:dim={!mapping[i]}>{d.rows[r.row - 1][i]}</td>{/each}</tr>
              {#if r.errors.length}<tr class="er"><td></td><td colspan={d.headers.length + 1}>{r.errors.join(' · ')}</td></tr>{/if}
            {/each}
          {/if}
        </tbody>
      </table>
    </div>
    {#if res && res.results.length > 200 && !onlyErrors}<p class="muted small">Showing the first 200 of {res.results.length.toLocaleString()} rows; all of them were checked.</p>{/if}
    <p class="muted small">Blank cells never overwrite existing values. Dates are read day first (31/03/2027).</p>
  {/if}
  {#if err}<div class="field-error">{err}</div>{/if}
  {#snippet footer()}
    {#if step !== 'paste'}<button class="btn" style="margin-right:auto" disabled={busy || (fresh && step === 'preview')} onclick={() => { step = asked && step !== 'tab' ? 'tab' : 'paste'; if (step === 'paste') asked = false; err = ''; res = null; }}>Back</button>{/if}
    <button class="btn" onclick={close}>Cancel</button>
    {#if step === 'paste' && pasting}<button class="btn primary" disabled={busy || (!text.trim() && !file) || (fresh && !canDefine)} onclick={() => read()}>{busy ? 'Reading…' : 'Next'}</button>
    {:else if step === 'paste'}{:else if step === 'tab'}<button class="btn primary" disabled={busy || !choice} onclick={useTab}>{busy ? 'Reading…' : 'Use this tab'}</button>
    {:else if step === 'columns'}<button class="btn primary" disabled={busy || !swciPick || !own.length || (saveTpl && !tplName.trim())} onclick={saveColumns} title={!swciPick ? 'Choose the SWCI column first' : ''}>{busy ? 'Saving…' : `Set up ${own.length} column${own.length === 1 ? '' : 's'} and preview`}</button>
    {:else}<button class="btn primary" disabled={busy || !res || !good} onclick={run}>{importing ? 'Importing…' : busy ? 'Reading…' : `Import ${good.toLocaleString()} row${good === 1 ? '' : 's'}`}</button>{/if}
  {/snippet}
</Modal>

<style>
  .pt { width: 100%; white-space: pre; overflow: auto; font-size: var(--text-sm); }
  .wrap { flex-wrap: wrap; }
  .wz { display: flex; flex-wrap: wrap; gap: 6px 22px; margin: 0 0 14px; padding: 0; list-style: none; color: var(--text-4); font-weight: 600; } .wz li { display: inline-flex; align-items: center; gap: 8px; } .wz i { display: grid; place-items: center; width: 24px; height: 24px; border-radius: 50%; background: var(--wash); font-style: normal; font-size: 11.5px; font-weight: 700; } .wz .now { color: var(--text-1); } .wz .now i { background: var(--mark); color: var(--mark-fg); } .wz .past i { background: #1f9d6b; color: #fff; }
  .dz.big { margin-top: 0; min-height: 230px; } .src { display: grid; grid-template-columns: minmax(0, 1.7fr) minmax(0, 1fr); gap: 14px; } .pz { display: flex; flex-direction: column; gap: 8px; } .pz.off { opacity: .45; } .pz > span { display: inline-flex; align-items: center; gap: 8px; font-weight: 620; } .pz textarea { border-radius: 16px; flex: 1; } .dz { position: relative; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 3px; margin-top: 30px; padding: 20px; border: 2px dashed var(--border-2); border-radius: 18px; text-align: center; cursor: pointer; transition: background .15s, border-color .15s; } .dz:hover, .dz.over { background: var(--wash-2); border-color: var(--border-3); } .dz input { position: absolute; inset: 0; opacity: 0; cursor: pointer; } .dz i { display: grid; place-items: center; width: 52px; height: 52px; margin-bottom: 9px; border-radius: 17px; background: var(--wash); color: var(--text-2); } .dz.got i { background: var(--success-soft); color: var(--success); } .dz b { overflow-wrap: anywhere; } .dz small { color: var(--text-4); } @media (max-width: 640px) { .src { grid-template-columns: minmax(0, 1fr); } .dz { margin-top: 0; } }
  .opts { margin-top: 8px; gap: 8px; }
  .tabpick { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 10px; margin-bottom: 10px; }
  .tabpick .lb { color: var(--text-3); font-size: var(--text-sm); }
  .tsel { width: 320px; }
  .warn { background: color-mix(in srgb, #d97706 12%, transparent); color: #92400e; }
  .cscroll { overflow: auto; max-height: 44vh; border: 1px solid var(--border-1); border-radius: var(--radius-sm); margin-bottom: 8px; }
  .cpick { width: 100%; border-collapse: collapse; font-size: var(--text-sm); }
  .cpick th { position: sticky; top: 0; z-index: 1; background: var(--bg-2); text-align: left; padding: 6px 8px; font-weight: 600; white-space: nowrap; }
  .cpick td { padding: 4px 8px; border-top: 1px solid var(--border-1); vertical-align: middle; }
  .cpick tr.off td:not(.ck) { opacity: .45; }
  .cpick tr.bad td { background: var(--error-soft); }
  .cpick .ck { width: 30px; } .cpick .hd { font-weight: 600; max-width: 180px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .cpick .us { width: 140px; } .cpick .ty { width: 150px; } .cpick .ky { width: 110px; }
  .cpick .ex { color: var(--text-3); max-width: 240px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .nm { width: 100%; min-width: 120px; height: 28px; }
  .kl { display: inline-flex; align-items: center; gap: 6px; }
  .uq { padding: 0 6px; border-radius: 999px; background: var(--sel); color: var(--sel-fg); font-size: 10.5px; font-weight: 650; }
  .tpl { gap: 10px; align-items: center; } .tn { width: 260px; height: 30px; }
  .picks { display: grid; gap: 8px; margin: 4px 0 10px; }
  .pick { display: grid; grid-template-columns: auto minmax(0, 1fr); column-gap: 11px; row-gap: 3px; align-items: center; padding: 11px 14px; border-radius: 14px; box-shadow: inset 0 0 0 1px var(--border-1); cursor: pointer; }
  .pick:hover { background: var(--wash-2); }
  .pick.on { background: var(--sel); box-shadow: inset 0 0 0 1.5px color-mix(in srgb, var(--sel-fg) 55%, transparent); }
  .pick input { grid-row: span 3; margin: 0; accent-color: var(--sel-fg); }
  .pn { display: flex; align-items: center; gap: 8px; } .pn b { font-weight: 650; }
  .best { padding: 1px 8px; border-radius: 999px; background: color-mix(in srgb, #1f9d6b 14%, transparent); color: #157a52; font-size: 11px; font-weight: 650; }
  .hid { padding: 1px 7px; border-radius: 999px; background: var(--wash); color: var(--text-3); font-size: 11px; }
  .pm { color: var(--text-3); font-size: var(--text-sm); }
  .ph { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 3px; }
  .ph i { font-style: normal; padding: 1px 7px; border-radius: 6px; background: var(--wash-2); color: var(--text-3); font-size: 11.5px; }
  .ph i.m { background: var(--sel); color: var(--sel-fg); font-weight: 600; }
  .ph i.more { background: none; }
  .link { display: inline-flex; align-items: center; gap: 5px; border: 0; background: none; padding: 0; color: var(--accent); font: inherit; cursor: pointer; }
  .take .seg { display: inline-flex; padding: 3px; } .take .seg button { height: 26px; padding: 0 11px; font-size: var(--text-sm); }
  .bar { gap: 6px; margin-bottom: 8px; }
  .bar .chip { font: inherit; font-size: var(--text-sm); }
  button.chip { cursor: pointer; border: 0; }
  .sel { width: 190px; }
  .note { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; padding: 7px 10px; margin-bottom: 8px; border-radius: var(--radius-sm); background: var(--bg-3); }
  .scroll { overflow: auto; max-height: 46vh; border: 1px solid var(--border-1); border-radius: var(--radius-sm); }
  table { border-collapse: collapse; font-size: var(--text-sm); }
  th { position: sticky; top: 0; background: var(--bg-2); text-align: left; padding: 6px 8px; min-width: 60px; z-index: 1; }
  th:nth-child(n + 3) { min-width: 140px; }
  .h { max-width: 180px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; margin-bottom: 4px; }
  td { padding: 5px 8px; border-top: 1px solid var(--border-1); white-space: nowrap; max-width: 220px; overflow: hidden; text-overflow: ellipsis; }
  td.dim { color: var(--text-4); }
  tr.bad td { background: var(--error-soft); }
  .er td { border-top: 0; background: var(--error-soft); color: var(--error); max-width: none; white-space: normal; padding-top: 0; }
  .act { font-weight: 600; color: var(--text-3); }
  .a-create { color: var(--success); } .a-update { color: var(--accent); } .a-error { color: var(--error); }
</style>

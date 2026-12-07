<script lang="ts">
  // Resync an initiative with a fresh extract from its source system: load it, say what identifies a row and which
  // column is the source's status, see what each row would do (new, closed, reopened, changed, missing), then apply.
  import { api, ApiError } from '$lib/api';
  import { askConfirm } from '$lib/confirm.svelte';
  import { STAGE } from '$lib/explorer';
  import { ago, fmtDateTime } from '$lib/format';
  import type { GridColumn } from '$lib/grid';
  import { keyList, type Schema } from '$lib/schema';
  import { can, myTeams, personName, teamOptions } from '$lib/session.svelte';
  import { toast } from '$lib/toast.svelte';
  import DataGrid from './DataGrid.svelte';
  import FilterMenu from './FilterMenu.svelte';
  import Icon from './Icon.svelte';
  import Modal from './Modal.svelte';
  import Select from './Select.svelte';
  import ResyncSettings from './ResyncSettings.svelte';

  let { base, schema, name, onclose, ondone }: { base: string; schema: Schema; name: string; onclose: () => void; ondone: () => void } = $props();

  type Kind = 'new' | 'closed' | 'reopened' | 'changed' | 'unchanged' | 'recent' | 'missing' | 'error';
  type Outcome = 'open' | 'closed' | 'ignore';
  interface Tab { name: string; rows: number; columns: number; matched: string[]; score: number; header_row: number; hidden: boolean }
  interface Read { headers: string[]; rows: string[][]; mapping: string[]; schema: Schema; targets: { key: string; label: string; required: boolean }[];
    proposed?: { label: string; type: string; options: string[]; source: number }[];
    sheets?: Tab[]; sheet?: string; suggested?: string; wanted?: number }
  interface Change { field: string; label: string; old: any; new: any }
  interface Entry { row: number | null; kind: Kind; key: string; item_id: number | null; swci: string | null; stage: string | null; source_status: string | null; changes: Change[]; work: 'finish' | 'withdraw' | 'send_back' | null; errors: string[] }
  interface Result {
    summary: Record<Kind | 'total', number>; effects: { finish: number; withdraw: number; send_back: number }; results: Entry[];
    status_values: { value: string; count: number; closed: boolean; outcome: Outcome; known: boolean }[];
    guard?: { moving: number; missing: number; of: number; message: string } | null; settings?: { words?: Record<string, string>; missing?: 'keep' | 'close' }; has_status: boolean; key_columns: string[]; key_label: string; key_changed: boolean; key_picked?: boolean; new_choices?: Record<string, string[]>;
    last: { at: string; by: string; counts: Record<string, number> } | null; mapping: string[];
  }

  const KIND: Record<Kind, { label: string; one: string; tip: string; tone: string }> = {
    new: { label: 'New', one: 'New', tip: 'In the extract, not in Lego yet: added', tone: 'ok' },
    closed: { label: 'Closed by source', one: 'Closed by source', tip: 'The source shows it closed: the row is done and open SWCI work is finished or taken back', tone: 'ok' },
    reopened: { label: 'Reopened by source', one: 'Reopened', tip: 'The source still shows it open although Lego has it done or reported: it goes back to work', tone: 'warn' },
    changed: { label: 'Changed', one: 'Changed', tip: 'Other values differ: updated', tone: 'accent' },
    unchanged: { label: 'Unchanged', one: 'Unchanged', tip: 'Already the same as the source', tone: '' },
    recent: { label: 'Newer in Lego', one: 'Newer in Lego', tip: 'Lego moved on after the extract was taken (a SWCI report, or done by hand): the source can’t know yet, so it is left as it is', tone: '' },
    missing: { label: 'Not in extract', one: 'Not in extract', tip: 'In Lego but not in the extract', tone: 'warn' },
    error: { label: 'Errors', one: 'Error', tip: "Can't be used; the other rows still can", tone: 'danger' },
  };
  const ORDER: Kind[] = ['new', 'closed', 'reopened', 'changed', 'recent', 'missing', 'unchanged', 'error'];
  const OUTCOME: Record<Outcome, { label: string; icon: string; next: Outcome }> = {
    open: { label: 'still open', icon: 'clock', next: 'closed' }, closed: { label: 'closed', icon: 'check', next: 'ignore' }, ignore: { label: 'leave as is', icon: 'x', next: 'open' } };
  const WORK: Record<string, string> = { finish: 'External check done', withdraw: 'Taken back from SWCI leads', send_back: 'Sent back to SWCI lead' };
  const TARGET_SOURCE = 'source_status';

  let step = $state<'load' | 'compare'>('load');
  let text = $state('');
  let file = $state<File | null>(null);
  let hasHeader = $state(true);
  let d = $state<Read | null>(null);
  let mapping = $state<string[]>([]);
  let keys = $state<string[]>(keyList(schema.key_column));
  let words = $state<Record<string, Outcome> | null>(null);   // null: what Lego remembers or guesses
  let missing = $state<'keep' | 'close'>(((schema as any).resync?.missing ?? 'keep') as 'keep' | 'close');
  let extractDate = $state('');                                // when the extract was taken: newer work in Lego is left alone
  let settingsOpen = $state(false);
  const isoDay = (t: number) => { const x = new Date(t); return `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, '0')}-${String(x.getDate()).padStart(2, '0')}`; };
  let stream = $state<string | null>(null);
  let res = $state<Result | null>(null);
  let show = $state<Kind | null>(null);
  let busy = $state(false);
  let applying = $state(false);
  let checking = $state(false);
  let err = $state('');
  let over = $state(false);
  let pasting = $state(false);      // dropping a file is the way; pasting cells only when asked for

  const keyable = $derived((d?.schema ?? schema).columns.filter((c) => c.active && c.type !== 'multiselect' && c.type !== 'boolean'));
  const keyOpts = $derived(keyable.map((c) => ({ value: c.key!, label: c.label })));
  const streams = $derived(teamOptions().filter((o) => can('risk.read_all') || myTeams.ids.includes(Number(o.value))));
  const statusCol = $derived(mapping.findIndex((m) => m === TARGET_SOURCE));
  const targets = $derived(d ? [
    ...d.targets.filter((t) => t.key !== 'status'),
    { key: TARGET_SOURCE, label: 'Status in the source', required: false },
  ] : []);
  const fail = (e: unknown) => { err = e instanceof ApiError ? Object.values(e.fieldErrors)[0] ?? e.message : String(e); };

  async function read(sheet?: string) {
    busy = true; err = '';
    try {
      if (file) {
        const f = new FormData(); f.append('file', file); f.append('has_header', String(hasHeader));
        if (sheet) f.append('sheet', sheet);
        d = await api.upload<Read>(base + '/items/upload', f);
      } else d = await api.post<Read>(base + '/items/paste', { text, has_header: hasHeader });
      // A status column in an extract is the source's status, not Lego's.
      mapping = d.mapping.map((m) => (m === 'status' ? TARGET_SOURCE : m));
      if (!mapping.includes(TARGET_SOURCE)) {
        const i = d.headers.findIndex((h, j) => !mapping[j] && /^(status|state|source ?status|ext(ernal)? ?status|progress)$/i.test(h.trim()));
        if (i >= 0) mapping[i] = TARGET_SOURCE;
      }
      words = null;
      auto = true;
      extractDate = isoDay(file?.lastModified ?? Date.now());     // the file's own date: usually when it was exported
      step = 'compare';
      await preview();
    } catch (e) { fail(e); } finally { busy = false; }
  }

  // Headers only until you choose the columns yourself: then "No status column" stays no status column.
  let auto = true;
  const body = () => ({ rows: d!.rows, headers: d!.headers, auto, mapping, key_columns: keys, status_words: words, missing, extract_date: extractDate || null,
    stream_id: stream ? Number(stream) : null, schema_version: d!.schema.version });
  let seq = 0;
  async function preview() {
    if (!d) return;
    const n = ++seq;
    checking = true; err = '';
    try {
      const r = await api.post<Result>(base + '/resync/preview', body());
      if (n !== seq) return;
      res = r;
      if (auto) mapping = [...r.mapping];          // what Lego took the columns to be, e.g. a Status column of unknown words
      if (!keys.length && r.key_columns.length) keys = [...r.key_columns];     // Lego found the column that identifies rows
      if (words === null) words = Object.fromEntries(r.status_values.map((v) => [v.value, v.outcome]));
      if (show && !r.summary[show]) show = null;
    } catch (e) { if (n === seq) { res = null; fail(e); } } finally { if (n === seq) checking = false; }
  }
  // Click a word to move it on: still open → closed → leave as is → still open.
  const meaning = (v: { value: string; outcome: Outcome }) => (words?.[v.value] ?? v.outcome) as Outcome;
  function flip(v: { value: string; outcome: Outcome }) { words = { ...(words ?? {}), [v.value]: OUTCOME[meaning(v)].next }; preview(); }
  const learned = $derived(!!res?.settings?.words && Object.keys(res.settings.words).length > 0);

  const writes = $derived(res ? res.summary.new + res.summary.closed + res.summary.reopened + res.summary.changed + (missing === 'close' ? res.results.filter((e) => e.kind === 'missing' && (e.changes.length || e.work)).length : 0) : 0);
  async function apply() {
    if (!res) return;
    const e = res.effects, work = e.finish + e.withdraw + e.send_back;
    const lines = [
      res.summary.new && `${res.summary.new} new row${res.summary.new === 1 ? '' : 's'} added`,
      res.summary.closed && `${res.summary.closed} row${res.summary.closed === 1 ? '' : 's'} marked done`,
      res.summary.reopened && `${res.summary.reopened} row${res.summary.reopened === 1 ? '' : 's'} reopened`,
      res.summary.changed && `${res.summary.changed} row${res.summary.changed === 1 ? '' : 's'} updated`,
      e.withdraw && `${e.withdraw} prioritised item${e.withdraw === 1 ? '' : 's'} taken back from the SWCI leads`,
      e.send_back && `${e.send_back} report${e.send_back === 1 ? '' : 's'} sent back to the SWCI leads`,
      e.finish && `${e.finish} item${e.finish === 1 ? '' : 's'} waiting for the external check closed`,
      res.key_changed && `${name} will identify rows by ${res.key_label} from now on`,
    ].filter(Boolean);
    const big = !!res.guard;
    if (work || res.key_changed || big) {
      const ok = await askConfirm({ title: big ? 'This is a big change' : 'Apply the resync?', message: (big ? res.guard!.message + ' ' : '') + lines.join('. ') + '.',
        detail: work ? 'The SWCI leads concerned are told in Lego. Everything is kept in the history.' : undefined, confirmLabel: 'Apply',
        ...(big ? { tone: 'danger' as const, requireText: name } : {}) });
      if (!ok) return;
    }
    busy = applying = true; err = '';
    try {
      const r = await api.post<Result>(base + '/resync/apply', { ...body(), confirm_big: big });
      const s = r.summary;
      toast(`Resynced: ${[s.new && `${s.new} new`, s.closed && `${s.closed} closed`, s.reopened && `${s.reopened} reopened`, s.changed && `${s.changed} updated`].filter(Boolean).join(' · ') || 'nothing to change'}${s.error ? ` · ${s.error} row${s.error === 1 ? '' : 's'} with errors left out` : ''}`, s.error ? 'error' : 'ok', 7000);
      ondone();
    } catch (e) { fail(e); } finally { busy = applying = false; }
  }
  function close() { if (step === 'compare' && d && d.schema.version !== schema.version) ondone(); else onclose(); }
  // A dropped or chosen file is compared at once.
  function pick(e: Event) { file = (e.target as HTMLInputElement).files?.[0] ?? null; if (file) read(); }
  function drop(e: DragEvent) { e.preventDefault(); file = e.dataTransfer?.files?.[0] ?? null; if (file) read(); }
  const ignored = $derived(d ? d.headers.filter((h, i) => h.trim() && !mapping[i]) : []);
  // Columns the extract has and the initiative doesn't (not its status column): offered as new columns.
  const newCols = $derived((d?.proposed ?? []).filter((p) => !mapping[p.source]));
  async function addNew() {
    if (!d) return;
    busy = true; err = '';
    try {
      const before = d.schema.columns, extra = newCols;
      const s = await api.put<Schema>(base + '/schema', { version: d.schema.version, key_column: d.schema.key_column,
        columns: [...before, ...extra.map((c) => ({ label: c.label, type: c.type, options: c.options }))] });
      extra.forEach((c, i) => (mapping[c.source] = 'attr.' + s.columns[before.length + i].key));
      d.schema = s; d.proposed = [];
      auto = false;
      toast(`${extra.length} column${extra.length === 1 ? '' : 's'} added to ${name}`, 'ok');
      await preview();
    } catch (e) { fail(e); } finally { busy = false; }
  }
  const tabs = $derived(d?.sheets && d.sheets.length > 1 ? d.sheets : []);
  const tabHint = (t: Tab) => [d?.wanted ? `${t.matched.length} of ${d.wanted} columns` : `${t.columns} columns`, `${t.rows.toLocaleString()} rows`,
    t.name === d?.suggested ? 'best match' : '', t.hidden ? 'hidden' : ''].filter(Boolean).join(' · ');

  // ── the comparison ───────────────────────────────────────────────────
  const fmt = (v: any) => v === null || v === undefined || v === '' ? '—' : Array.isArray(v) ? v.join(', ') : typeof v === 'boolean' ? (v ? 'Yes' : 'No') : String(v);
  const stLabel = (v: any) => ({ todo: 'Not prioritised', in_progress: 'In progress', blocked: 'Blocked', done: 'Done' } as Record<string, string>)[v] ?? fmt(v);
  const changeText = (e: Entry) => e.changes.map((c) => c.field === 'status' ? `Status ${stLabel(c.old)} → ${stLabel(c.new)}` : `${c.label} ${fmt(c.old)} → ${fmt(c.new)}`).join(' · ');
  const shown = $derived((res?.results ?? []).filter((e) => !show || e.kind === show));
  const columns: GridColumn<Entry>[] = [
    { key: 'kind', label: 'Outcome', width: 150, value: (e) => ORDER.indexOf(e.kind), text: (e) => KIND[e.kind].one },
    { key: 'key', label: 'Identifies', width: 190, value: (e) => e.key, text: (e) => e.key },
    { key: 'swci', label: 'SWCI', width: 100, value: (e) => e.swci ?? '', text: (e) => e.swci ?? '' },
    { key: 'stage', label: 'In Lego now', width: 130, value: (e) => e.stage ?? '', text: (e) => (e.stage ? STAGE[e.stage as keyof typeof STAGE]?.label ?? e.stage : '') },
    { key: 'source_status', label: 'Source status', width: 120, value: (e) => e.source_status ?? '', text: (e) => e.source_status ?? '' },
    { key: 'work', label: 'SWCI work', width: 190, value: (e) => e.work ?? '', text: (e) => (e.work ? WORK[e.work] : '') },
    { key: 'changes', label: 'What changes', width: 340, value: (e) => changeText(e) || e.errors.join(' · '), text: (e) => changeText(e) || e.errors.join(' · ') },
    { key: 'row', label: 'Line', width: 70, align: 'right', value: (e) => e.row ?? 0, text: (e) => (e.row ? String(e.row) : '') },
  ];
</script>

<Modal title="Resync with the source" onclose={close} width={step === 'load' ? (pasting ? 820 : 640) : 1180} feature="Initiative resync">
  <ol class="wz">{#each [['load', 'Drop the extract'], ['compare', 'Compare and apply']] as [k, label], i}<li class:now={k === step} class:past={k === 'load' && step === 'compare'}><i>{i + 1}</i>{label}</li>{/each}</ol>

  {#if step === 'load'}
    <p class="muted small">Drop the latest extract from the source system. Lego matches each row to the rows of
      <b>{name}</b>{#if keys.length}{' '}by <b>{keys.map((k) => schema.columns.find((c) => c.key === k)?.label ?? k).join(' + ')}</b>{/if},
      then shows what's new, what the source has closed or still has open, and what changed. Nothing changes until you apply.</p>
    {#if !pasting}
      <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
      <label class="dz big" class:got={!!file} class:over ondragover={(e) => { e.preventDefault(); over = true; }} ondragleave={() => (over = false)} ondrop={(e) => { over = false; drop(e); }}><input type="file" accept=".xlsx,.xlsm,.csv,.tsv,.txt" onchange={pick} /><i><Icon name={file ? 'check' : 'upload'} size={24} /></i><b>{file ? file.name : 'Drop the latest extract here'}</b><small>{file ? (busy ? 'Reading…' : 'Click to choose another') : 'or click to choose an Excel or CSV file'}</small></label>
    {:else}
      <label class="pz"><span><Icon name="copy" size={17} />Paste cells</span><!-- svelte-ignore a11y_autofocus --><textarea class="pt mono" bind:value={text} rows="10" placeholder={'Hostname\tSWCI\tStatus\nsrv01\tSWCI-1001\tOpen\nsrv02\tSWCI-1001\tClosed'} aria-label="Paste cells" autofocus></textarea></label>
    {/if}
    <div class="row wrap opts">
      {#if pasting}<label class="row small"><input type="checkbox" bind:checked={hasHeader} /> First row is headers</label>{/if}
      <span class="spacer"></span>
      {#if pasting}<button type="button" class="link small" onclick={() => { pasting = false; text = ''; }}><Icon name="upload" size={12} /> Drop a file instead</button>
      {:else}<button type="button" class="link small" onclick={() => { pasting = true; file = null; err = ''; }}><Icon name="copy" size={12} /> Paste cells instead</button>{/if}
    </div>
  {:else if d}
    <div class="cfg">
      {#if tabs.length}<div class="f"><span class="lb">From tab</span>
        <div class="sel"><Select size="sm" value={d.sheet ?? null} label="Tab to compare" options={tabs.map((t) => ({ value: t.name, label: t.name, hint: tabHint(t) }))}
          onchange={(v) => { if (v && v !== d?.sheet) read(v); }} /></div></div>{/if}
      <div class="f"><span class="lb">Identify rows by</span>
        <FilterMenu label="Columns" options={keyOpts} bind:selected={keys} onchange={preview} />
        {#if res?.key_picked}<span class="tag" title="Every row of the extract has a different value here, and so do the rows already in Lego. Change it if it isn't what identifies a row. Kept on the initiative when you apply.">found by Lego</span>
        {:else if res?.key_changed}<span class="tag" title="Saved on the initiative when you apply; later resyncs and pastes use it">new for this initiative</span>{/if}</div>
      <div class="f"><span class="lb">Status in the source</span>
        <div class="sel"><Select size="sm" value={statusCol >= 0 ? String(statusCol) : null} clearable placeholder="No status column" label="Status in the source"
          options={d.headers.map((h, i) => ({ value: String(i), label: h }))}
          onchange={(v) => { auto = false; mapping = mapping.map((m) => (m === TARGET_SOURCE ? '' : m)); if (v !== null) mapping[Number(v)] = TARGET_SOURCE; words = null; preview(); }} /></div></div>
      <div class="f"><span class="lb" title="Lego leaves alone what moved on in Lego after this day (a SWCI report, a row done by hand): the source can't know it yet">Extract taken on</span>
        <input class="dt" type="date" bind:value={extractDate} onchange={preview} aria-label="Extract taken on" /></div>
      <div class="f"><span class="lb">Rows not in the extract</span>
        <div class="sel"><Select size="sm" bind:value={missing as any} label="Rows not in the extract" onchange={preview}
          options={[{ value: 'keep', label: 'Keep them as they are' }, { value: 'close', label: 'Close them, like the source did' }]} /></div></div>
      {#if streams.length > 1}<div class="f"><span class="lb">Stream for new rows</span>
        <div class="sel"><Select size="sm" bind:value={stream} clearable placeholder="The SWCI's stream" label="Stream" options={streams} onchange={preview} /></div></div>{/if}
      <span class="spacer"></span>
      <button type="button" class="btn ghost sm" onclick={() => (settingsOpen = true)} title="What Lego remembers about this source: status words, column owners, renamed headers, blank cells"><Icon name="settings" size={13} />Settings</button>
    </div>
    {#if res?.guard}<div class="note small big"><Icon name="alert" size={13} /><span><b>Big change.</b> {res.guard.message} You'll be asked to confirm.</span></div>{/if}

    {#if newCols.length}
      <p class="note small"><Icon name="plus" size={13} /><span>New in this extract: <b>{newCols.map((c) => c.label).join(', ')}</b>.
        {schema.can_define ? 'Add them to bring their values in, or leave them out.' : 'Left out; a lead can add them as columns.'}</span>
        {#if schema.can_define}<button class="btn sm" disabled={busy || checking} onclick={addNew}>{newCols.length === 1 ? 'Add as a column' : 'Add as columns'}</button>{/if}</p>
    {/if}
    {#if res?.new_choices && Object.keys(res.new_choices).length}<div class="note small"><Icon name="plus" size={13} /><span>New choices, added to the column when you apply: {Object.entries(res.new_choices).map(([c, v]) => `${c}: ${v.slice(0, 8).join(', ')}${v.length > 8 ? ` +${v.length - 8} more` : ''}`).join(' · ')}</span></div>{/if}
    {#if res?.has_status && res.status_values.length}
      <div class="vals"><span class="lb" title="Click a value to change what it means: still open → closed → leave as is">Source values</span>
        {#each res.status_values as v}{@const m = meaning(v)}<button type="button" class="val o-{m}" onclick={() => flip(v)} title="Means {OUTCOME[m].label}. Click for {OUTCOME[OUTCOME[m].next].label}.{v.known ? ' Remembered from earlier resyncs.' : learned ? ' New: not seen in earlier extracts.' : ''}">
          <Icon name={OUTCOME[m].icon} size={12} />{v.value}<small>{v.count.toLocaleString()}</small>{#if learned && !v.known}<span class="nw">new</span>{/if}</button>{/each}
        <span class="muted small">{learned ? 'Remembered from earlier resyncs; new words are marked.' : 'Lego remembers your choices when you apply.'}</span>
      </div>
    {:else if res && !res.has_status}
      <p class="note small"><Icon name="info" size={13} />Without a status column only new rows and changed values come through. Choose <b>Status in the source</b> to close and reopen rows too.</p>
    {/if}

    <details class="map">
      <summary>Columns <span class="muted">· {mapping.filter(Boolean).length} of {d.headers.length} matched{#if ignored.length} · left out: {ignored.join(', ')}{/if}{#if keys.some((k) => !mapping.includes('attr.' + k))} · <b class="warn">match {keys.filter((k) => !mapping.includes('attr.' + k)).map((k) => keyOpts.find((o) => o.value === k)?.label ?? k).join(', ')}</b>{/if}</span></summary>
      <div class="mgrid">
        {#each d.headers as h, i}
          <div class="m"><span class="mh" title={h}>{h}</span>
            <Select size="sm" value={mapping[i] || null} clearable placeholder="Ignore" label="Where {h} goes"
              options={targets.filter((x) => x.key === mapping[i] || !mapping.includes(x.key)).map((x) => ({ value: x.key, label: x.label }))}
              onchange={(v) => { auto = false; mapping[i] = v ?? ''; if (v === TARGET_SOURCE || mapping[i] === '') words = null; preview(); }} /></div>
        {/each}
      </div>
    </details>

    <div class="dense">
      <div class="stats">
        {#each ORDER as k}
          {#if res && (res.summary[k] || k === 'new' || k === 'closed' || k === 'reopened')}
            <button type="button" class="stat card k-{KIND[k].tone}" class:on={show === k} title={KIND[k].tip} onclick={() => (show = show === k ? null : k)}><span>{KIND[k].label}</span><b>{res.summary[k].toLocaleString()}</b></button>
          {/if}
        {/each}
        {#if !res}<div class="stat card"><span>{checking ? 'Comparing…' : 'Nothing to compare yet'}</span><b>–</b></div>{/if}
      </div>
    </div>
    {#if res && res.effects.finish + res.effects.withdraw + res.effects.send_back}
      <p class="eff small"><Icon name="team" size={13} />SWCI work:
        {[res.effects.withdraw && `${res.effects.withdraw} taken back (closed in the source)`, res.effects.send_back && `${res.effects.send_back} sent back (still open in the source)`, res.effects.finish && `${res.effects.finish} external check done`].filter(Boolean).join(' · ')}. The SWCI leads are told.</p>
    {/if}

    {#if res}
      <DataGrid rows={shown} {columns} rowKey={(e) => `${e.kind}-${e.row ?? 'm' + e.item_id}`} height="min(46vh, 460px)" exportName="resync-{name}" countLabel="rows" storageKey="resync-grid">
        {#snippet cell(e: Entry, c: GridColumn<Entry>)}
          {#if c.key === 'kind'}<span class="kd k-{KIND[e.kind].tone}"><i></i>{KIND[e.kind].one}</span>
          {:else if c.key === 'stage'}{#if e.stage}{@const s = STAGE[e.stage as keyof typeof STAGE]}<span class="st" style="--c:{s?.color}"><i></i>{s?.label ?? e.stage}</span>{/if}
          {:else if c.key === 'work'}{#if e.work}<span class="wk w-{e.work}">{WORK[e.work]}</span>{/if}
          {:else if c.key === 'changes'}{#if e.errors.length}<span class="er">{e.errors.join(' · ')}</span>{:else}<span title={changeText(e)}>{changeText(e)}</span>{/if}
          {:else if c.key === 'key'}<span class="mono">{e.key}</span>
          {:else if c.key === 'swci'}<span class="mono">{e.swci ?? ''}</span>
          {:else if c.key === 'row'}<span class="muted">{e.row ?? ''}</span>
          {:else}{c.text?.(e)}{/if}
        {/snippet}
        {#snippet empty()}<strong>{show ? 'None of these' : 'The extract is empty'}</strong>{/snippet}
      </DataGrid>
    {/if}
    <p class="muted small foot">Blank cells keep what Lego has. Dates are read day first.
      {#if res?.last}Last resynced {ago(res.last.at)} by {personName(res.last.by) || res.last.by} <span title={fmtDateTime(res.last.at)}>({fmtDateTime(res.last.at)})</span>.{/if}</p>
  {/if}
  {#if err}<div class="field-error">{err}</div>{/if}

  {#snippet footer()}
    {#if step === 'compare'}<button class="btn" style="margin-right:auto" disabled={busy} onclick={() => { step = 'load'; err = ''; res = null; show = null; }}>Back</button>{/if}
    <button class="btn" onclick={close}>Cancel</button>
    {#if step === 'load' && pasting}<button class="btn primary" disabled={busy || (!text.trim() && !file)} onclick={() => read()}>{busy ? 'Reading…' : 'Compare'}</button>
    {:else if step === 'load'}{:else}<button class="btn primary" disabled={busy || checking || !res || (!writes && !res.key_changed)} onclick={apply}>{applying ? 'Applying…' : checking ? 'Comparing…' : writes ? `Apply ${writes.toLocaleString()} change${writes === 1 ? '' : 's'}` : 'Apply'}</button>{/if}
  {/snippet}
</Modal>

{#if settingsOpen}<ResyncSettings {base} {name} onclose={() => (settingsOpen = false)} onsaved={() => { words = null; if (d) preview(); }} />{/if}

<style>
  .wz { display: flex; flex-wrap: wrap; gap: 6px 22px; margin: 0 0 14px; padding: 0; list-style: none; color: var(--text-4); font-weight: 600; } .wz li { display: inline-flex; align-items: center; gap: 8px; } .wz i { display: grid; place-items: center; width: 24px; height: 24px; border-radius: 50%; background: var(--wash); font-style: normal; font-size: 11.5px; font-weight: 700; } .wz .now { color: var(--text-1); } .wz .now i { background: var(--mark); color: var(--mark-fg); } .wz .past i { background: #1f9d6b; color: #fff; }
  .pt { width: 100%; white-space: pre; overflow: auto; font-size: var(--text-sm); }
  .dz.big { margin-top: 0; min-height: 230px; } .src { display: grid; grid-template-columns: minmax(0, 1.7fr) minmax(0, 1fr); gap: 14px; } .pz { display: flex; flex-direction: column; gap: 8px; } .pz.off { opacity: .45; } .pz > span { display: inline-flex; align-items: center; gap: 8px; font-weight: 620; } .pz textarea { border-radius: 16px; flex: 1; } .dz { position: relative; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 3px; margin-top: 30px; padding: 20px; border: 2px dashed var(--border-2); border-radius: 18px; text-align: center; cursor: pointer; transition: background .15s, border-color .15s; } .dz:hover, .dz.over { background: var(--wash-2); border-color: var(--border-3); } .dz input { position: absolute; inset: 0; opacity: 0; cursor: pointer; } .dz i { display: grid; place-items: center; width: 52px; height: 52px; margin-bottom: 9px; border-radius: 17px; background: var(--wash); color: var(--text-2); } .dz.got i { background: var(--success-soft); color: var(--success); } .dz b { overflow-wrap: anywhere; } .dz small { color: var(--text-4); } @media (max-width: 640px) { .src { grid-template-columns: minmax(0, 1fr); } .dz { margin-top: 0; } }
  .opts { margin-top: 8px; gap: 8px; } .wrap { flex-wrap: wrap; }
  .cfg { display: flex; flex-wrap: wrap; gap: 10px 22px; align-items: center; margin-bottom: 10px; }
  .f { display: inline-flex; align-items: center; gap: 8px; min-width: 0; }
  .lb { color: var(--text-3); font-size: var(--text-sm); white-space: nowrap; }
  .sel { width: 210px; }
  .tag { padding: 1px 8px; border-radius: 999px; background: var(--sel); color: var(--sel-fg); font-size: 11px; font-weight: 600; white-space: nowrap; }
  .vals { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; margin-bottom: 10px; }
  .val { display: inline-flex; align-items: center; gap: 5px; height: 26px; padding: 0 10px; border: 0; border-radius: 999px; background: var(--wash-2); color: var(--text-2); font: inherit; font-size: var(--text-sm); cursor: pointer; box-shadow: inset 0 0 0 1px var(--line-card); }
  .val:hover { background: var(--wash); }
  .val.o-closed { background: color-mix(in srgb, #1f9d6b 13%, transparent); color: #157a52; box-shadow: none; }
  .val.o-ignore { background: var(--wash); color: var(--text-3); box-shadow: none; text-decoration: line-through; text-decoration-color: color-mix(in srgb, var(--text-3) 50%, transparent); }
  .nw { padding: 0 6px; border-radius: 999px; background: color-mix(in srgb, #d97706 16%, transparent); color: #92400e; font-size: 10px; font-weight: 700; text-decoration: none; }
  .big { background: color-mix(in srgb, #d97706 12%, transparent); color: #92400e; }
  .dt { height: 30px; width: 150px; }
  .val small { color: var(--text-4); font-variant-numeric: tabular-nums; }
  .note { display: flex; gap: 7px; align-items: center; padding: 7px 10px; margin: 0 0 10px; border-radius: var(--radius-sm); background: var(--bg-3); }
  .map { margin-bottom: 10px; border: 1px solid var(--border-1); border-radius: var(--radius-sm); }
  .map summary { padding: 7px 11px; cursor: pointer; font-weight: 600; font-size: var(--text-sm); }
  .map .warn { color: var(--error); font-weight: 600; }
  .mgrid { display: grid; grid-template-columns: repeat(auto-fill, minmax(250px, 1fr)); gap: 6px 14px; padding: 4px 11px 11px; }
  .m { display: grid; grid-template-columns: minmax(0, 100px) minmax(0, 1fr); gap: 8px; align-items: center; }
  .mh { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: var(--text-sm); color: var(--text-2); font-weight: 600; }
  .stat.k-danger b { color: var(--error); } .stat.k-warn b { color: #b45309; } .stat.k-ok b { color: #157a52; }
  .eff { display: flex; gap: 7px; align-items: center; margin: -2px 0 10px; color: var(--text-2); }
  .kd { display: inline-flex; align-items: center; gap: 7px; font-weight: 600; } .kd i { width: 8px; height: 8px; border-radius: 50%; background: var(--text-4); }
  .kd.k-ok i { background: #1f9d6b; } .kd.k-warn i { background: #d97706; } .kd.k-accent i { background: var(--accent); } .kd.k-danger { color: var(--error); } .kd.k-danger i { background: var(--error); }
  .st { display: inline-flex; align-items: center; gap: 6px; } .st i { width: 7px; height: 7px; border-radius: 50%; background: var(--c); }
  .wk { font-size: var(--text-sm); font-weight: 600; } .w-withdraw { color: #b45309; } .w-send_back { color: var(--accent); } .w-finish { color: #157a52; }
  .er { color: var(--error); }
  .foot { margin-top: 8px; }
  .link { display: inline-flex; align-items: center; gap: 5px; border: 0; background: none; padding: 0; color: var(--accent); font: inherit; cursor: pointer; }
</style>

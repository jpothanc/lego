<script lang="ts">
  // One place to manage every dropdown's values: risk categories, severities,
  // statuses, tags, application lists (criticality, lifecycle, region, …),
  // custom lists, and the options of custom dropdown fields.
  // Fast entry: type and press Enter to add; "Paste many" adds a column of
  // values copied from Excel; reorder with the arrows; edit labels in place.
  import { api, ApiError } from '$lib/api';
  import Icon from './Icon.svelte';
  import Modal from './Modal.svelte';
  import Fullscreen from './Fullscreen.svelte';
  import SearchBox from './SearchBox.svelte';
  import { reloadMeta, session } from '$lib/session.svelte';
  import { askConfirm } from '$lib/confirm.svelte';
  import { toast } from '$lib/toast.svelte';
  import type { FieldDef } from '$lib/types';

  type Kind = 'lookup' | 'tag' | 'list' | 'field';
  interface Src {
    id: string; group: string; label: string; desc: string; kind: Kind;
    lookupKind?: 'categories' | 'severities' | 'statuses'; listKey?: string; field?: FieldDef;
    hasColor: boolean; reorder: boolean; codeEditable: boolean; extras?: 'severity' | 'status'; count: number;
    system?: boolean; strict?: boolean;
  }
  interface Row { id: string | number; value: string; label: string; color: string | null; active: boolean; raw: any }

  const meta = $derived(session.meta!);
  const sources = $derived.by<Src[]>(() => {
    const out: Src[] = [
      { id: 'lk:categories', group: 'Risks', label: 'Categories', desc: 'What kind of risk it is. Used for filters, dashboards and to scope custom fields.', kind: 'lookup', lookupKind: 'categories', hasColor: false, reorder: true, codeEditable: false, count: meta.categories.length },
      { id: 'lk:severities', group: 'Risks', label: 'Severities', desc: 'Order = severity (top is most severe). SLA days set the default due date.', kind: 'lookup', lookupKind: 'severities', hasColor: true, reorder: true, codeEditable: false, extras: 'severity', count: meta.severities.length },
      { id: 'lk:statuses', group: 'Risks', label: 'Statuses', desc: 'Lifecycle states. Allowed moves between them are set on the Lifecycle tab.', kind: 'lookup', lookupKind: 'statuses', hasColor: true, reorder: true, codeEditable: false, extras: 'status', count: meta.statuses.length },
      { id: 'tags', group: 'Risks', label: 'Tags', desc: 'Free labels; a risk can carry several. Shown alphabetically.', kind: 'tag', hasColor: true, reorder: false, codeEditable: false, count: meta.tags.length }
    ];
    for (const l of Object.values(meta.lists ?? {})) {
      out.push({ id: 'list:' + l.key, group: l.system ? 'Applications' : 'Custom lists', label: l.label,
        desc: (l.description ?? '') + (l.strict ? ' Values must come from this list.' : ' Suggestions — people can still type a new value.'),
        kind: 'list', listKey: l.key, hasColor: true, reorder: true, codeEditable: true, count: l.items.length, system: l.system, strict: l.strict });
    }
    for (const f of meta.fields.filter((x) => (x.data_type === 'dropdown' || x.data_type === 'multiselect'))) {
      out.push({ id: 'field:' + f.id, group: 'Custom field options', label: f.label + (f.entity === 'application' ? ' (application)' : ''),
        desc: `Options of the “${f.label}” ${f.data_type} field.`, kind: 'field', field: f, hasColor: true, reorder: true, codeEditable: false, count: f.options.length });
    }
    return out;
  });
  const groups = $derived([...new Set(sources.map((s) => s.group))]);
  let currentId = $state('lk:categories');
  const src = $derived(sources.find((s) => s.id === currentId) ?? sources[0]);

  const rows = $derived.by<Row[]>(() => {
    if (!src) return [];
    switch (src.kind) {
      case 'lookup': {
        const list = src.lookupKind === 'categories' ? meta.categories : src.lookupKind === 'severities' ? meta.severities : meta.statuses;
        return list.map((r: any) => ({ id: r.code, value: r.code, label: r.label, color: r.color ?? null, active: r.active, raw: r }));
      }
      case 'tag': return meta.tags.map((t) => ({ id: t.id, value: t.code, label: t.label, color: t.color, active: t.active, raw: t }));
      case 'list': return (meta.lists[src.listKey!]?.items ?? []).map((i) => ({ id: i.id, value: i.value, label: i.label, color: i.color, active: i.active, raw: i }));
      case 'field': return src.field!.options.map((o, i) => ({ id: i, value: o.value, label: o.label || o.value, color: o.color ?? null, active: true, raw: o }));
    }
  });
  let q = $state('');
  const shown = $derived(q.trim() ? rows.filter((r) => (r.value + ' ' + r.label).toLowerCase().includes(q.trim().toLowerCase())) : rows);

  // ── operations (each reloads metadata so every screen sees the change) ──
  let busy = $state(false);
  async function run(fn: () => Promise<unknown>, ok?: string): Promise<boolean> {
    busy = true;
    try { await fn(); await reloadMeta(); if (ok) toast(ok, 'ok', 1800); return true; }
    catch (e) { toast(e instanceof ApiError ? (Object.values(e.fieldErrors)[0] ?? e.message) : String(e), 'error', 5000); await reloadMeta(); return false; }
    finally { busy = false; }
  }
  const fieldOpts = (rs: { value: string; label: string; color: string | null }[]) =>
    rs.map((r) => ({ value: r.value, label: r.label, ...(r.color ? { color: r.color } : {}) }));
  function patchField(next: { value: string; label: string; color: string | null }[]) {
    const f = src.field!;
    return api.patch(`/api/v1/admin/fields/${f.id}`, { options: fieldOpts(next), version: f.version });
  }
  const slug = (s: string) => s.trim().replace(/[^A-Za-z0-9]+/g, '_').replace(/^_+|_+$/g, '').toUpperCase().slice(0, 40);

  function addOne(value: string, label: string, color: string | null): Promise<unknown> {
    value = value.trim(); label = label.trim() || value;
    switch (src.kind) {
      case 'lookup': {
        const code = slug(value || label);
        const body: Record<string, any> = { code, label };
        if (src.hasColor && color) body.color = color;
        if (src.lookupKind === 'severities') body.rank = Math.min(0, ...meta.severities.map((x) => x.rank)) - 1;
        else body.sort_order = (rows.length + 1) * 10;
        return api.post(`/api/v1/admin/lookups/${src.lookupKind}`, body);
      }
      case 'tag': return api.post('/api/v1/admin/tags', { label: label || value, ...(color ? { color } : {}) });
      case 'list': return api.post(`/api/v1/admin/lists/${src.listKey}/items`, { value: value || label, label, ...(color ? { color } : {}) });
      case 'field': return patchField([...rows, { id: -1, value: value || label, label, color, active: true, raw: null }]);
    }
  }
  let nv = $state(''); let nl = $state(''); let nc = $state('#9ca3af');
  let addInput = $state<HTMLInputElement | null>(null);
  async function add() {
    if (!(nv.trim() || nl.trim())) return;
    const label = nl.trim() || nv.trim();
    if (await run(() => addOne(nv, nl, src.hasColor ? nc : null), `Added “${label}”`)) { nv = ''; nl = ''; addInput?.focus(); }
  }
  function update(r: Row, patch: Record<string, any>) {
    switch (src.kind) {
      case 'lookup': return run(() => api.patch(`/api/v1/admin/lookups/${src.lookupKind}/${r.value}`, patch));
      case 'tag': return run(() => api.patch(`/api/v1/admin/tags/${r.id}`, patch));
      case 'list': return run(() => api.patch(`/api/v1/admin/lists/${src.listKey}/items/${r.id}`, patch));
      case 'field': return run(() => patchField(rows.map((x) => (x.id === r.id ? { ...x, ...patch } : x))));
    }
  }
  async function remove(r: Row) {
    if (!await askConfirm({
      title: `Delete “${r.label}”`,
      message: 'Remove this value from the list?',
      detail: 'Values already in use can only be deactivated.',
      tone: 'danger',
      confirmLabel: 'Delete value',
    })) return;
    switch (src.kind) {
      case 'lookup': return run(() => api.del(`/api/v1/admin/lookups/${src.lookupKind}/${r.value}`), 'Deleted');
      case 'tag': return run(() => api.del(`/api/v1/admin/tags/${r.id}`), 'Deleted');
      case 'list': return run(() => api.del(`/api/v1/admin/lists/${src.listKey}/items/${r.id}`), 'Deleted');
      case 'field': return run(() => patchField(rows.filter((x) => x.id !== r.id)), 'Deleted');
    }
  }
  function move(r: Row, d: number) {
    const i = rows.findIndex((x) => x.id === r.id), j = i + d;
    if (j < 0 || j >= rows.length) return;
    const next = [...rows]; [next[i], next[j]] = [next[j], next[i]];
    switch (src.kind) {
      case 'lookup': return run(() => api.post(`/api/v1/admin/lookups/${src.lookupKind}/reorder`, { codes: next.map((x) => x.value) }));
      case 'list': return run(() => api.post(`/api/v1/admin/lists/${src.listKey}/reorder`, { ids: next.map((x) => x.id) }));
      case 'field': return run(() => patchField(next));
    }
  }
  function saveLabel(r: Row, e: Event) {
    const v = (e.target as HTMLInputElement).value.trim();
    if (v && v !== r.label) update(r, { label: v });
    else (e.target as HTMLInputElement).value = r.label;
  }
  async function saveValue(r: Row, e: Event) {
    const input = e.target as HTMLInputElement;
    const v = input.value.trim();
    if (v && v !== r.value) {
      const ok = await askConfirm({
        title: 'Rename value',
        message: `Rename “${r.value}” to “${v}”?`,
        detail: 'Applications and risks already using this value are updated too.',
        tone: 'warn',
        confirmLabel: 'Rename',
      });
      if (ok) update(r, { value: v });
      else input.value = r.value;
    } else input.value = r.value;
  }
  function blurOnEnter(e: KeyboardEvent) {
    if (e.key === 'Enter') (e.target as HTMLInputElement).blur();
    if (e.key === 'Escape') { (e.target as HTMLInputElement).blur(); }
  }

  // ── paste many ───────────────────────────────────────────────────────
  let pasteOpen = $state(false);
  let pasteText = $state('');
  async function pasteMany() {
    const lines = pasteText.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
    const existing = new Set(rows.map((r) => r.value.toLowerCase()));
    let added = 0, skipped = 0;
    busy = true;
    try {
      if (src.kind === 'field') {
        const extra = lines.map((l) => { const [v, ...rest] = l.split(/\t|\|/); return { value: v.trim(), label: (rest.join(' ').trim() || v.trim()), color: null }; })
          .filter((o) => { const ok = o.value && !existing.has(o.value.toLowerCase()); if (ok) existing.add(o.value.toLowerCase()); else skipped++; return ok; });
        await patchField([...rows, ...extra.map((o, i) => ({ ...o, id: -1 - i, active: true, raw: null }))]);
        added = extra.length;
      } else {
        for (const l of lines) {
          const [v, ...rest] = l.split(/\t|\|/);
          const value = v.trim(), label = rest.join(' ').trim() || value;
          const key = (src.kind === 'lookup' ? slug(value) : value).toLowerCase();
          if (!value || existing.has(key)) { skipped++; continue; }
          try { await addOne(value, label, null); existing.add(key); added++; } catch { skipped++; }
        }
      }
    } finally { await reloadMeta(); busy = false; }
    toast(`Added ${added}${skipped ? `, skipped ${skipped} duplicates/invalid` : ''}`, added ? 'ok' : 'info');
    pasteOpen = false; pasteText = '';
  }

  // ── list settings / new list ─────────────────────────────────────────
  let newListOpen = $state(false);
  let nlKey = $state(''); let nlLabel = $state(''); let nlStrict = $state(true);
  async function createList() {
    if (await run(() => api.post('/api/v1/admin/lists', { key: nlKey, label: nlLabel, strict: nlStrict }), `List “${nlLabel}” created`)) {
      currentId = 'list:' + nlKey; newListOpen = false; nlKey = ''; nlLabel = '';
    }
  }
  async function deleteList() {
    if (!await askConfirm({
      title: `Delete list “${src.label}”`,
      message: 'Delete this list and all its values?',
      tone: 'danger',
      confirmLabel: 'Delete list',
      requireText: src.label,
    })) return;
    if (await run(() => api.del(`/api/v1/admin/lists/${src.listKey}`), 'List deleted')) currentId = 'lk:categories';
  }
</script>

<div class="vl">
  <aside class="nav card">
    {#each groups as g}
      <div class="g">{g}</div>
      {#each sources.filter((s) => s.group === g) as s (s.id)}
        <button class:on={s.id === currentId} onclick={() => { currentId = s.id; q = ''; }}>
          <span>{s.label}</span><b>{s.count}</b></button>
      {/each}
    {/each}
    <button class="newlist" onclick={() => (newListOpen = true)}><Icon name="plus" size={13} />New list</button>
  </aside>

  {#if src}
    <Fullscreen title={'Value list · ' + src.label}>
    {#snippet children(full, toggle)}
    <section class="card main" class:infull={full}>
      <header>
        <div>
          <h2>{src.label}</h2>
          <p class="muted small">{src.desc}</p>
        </div>
        <div class="row">
          {#if src.kind === 'list'}
            <label class="switch small" title="Strict lists reject values that are not on the list">
              <input type="checkbox" checked={src.strict} onchange={(e) => run(() => api.patch(`/api/v1/admin/lists/${src.listKey}`, { strict: (e.target as HTMLInputElement).checked }), 'Saved')} />
              <span class="track"></span>Strict</label>
            {#if !src.system}<button class="btn ghost sm danger" onclick={deleteList}><Icon name="trash" size={13} />Delete list</button>{/if}
          {/if}
          <button class="btn sm" onclick={() => (pasteOpen = true)}><Icon name="layers" size={13} />Paste many</button>
          {#if !full}<button class="btn ghost sm" onclick={toggle} title="Full screen (Esc to exit)" aria-label="Full screen"><Icon name="maximize" size={14} /></button>{/if}
        </div>
      </header>

      <div class="addrow" class:busy>
        {#if src.hasColor}<label class="sw" style="background:{nc}" title="Colour"><input type="color" bind:value={nc} /></label>{/if}
        {#if src.kind !== 'tag'}
          <input bind:this={addInput} class="mono v" bind:value={nv} placeholder={src.kind === 'lookup' ? 'CODE' : 'value'}
            onkeydown={(e) => e.key === 'Enter' && add()} aria-label="New value" />
        {/if}
        <input class="l" bind:value={nl} placeholder={src.kind === 'tag' ? 'New tag label — Enter to add' : 'Label (optional) — Enter to add'}
          onkeydown={(e) => e.key === 'Enter' && add()} aria-label="New label" />
        <button class="btn primary sm" disabled={busy || !(nv.trim() || nl.trim())} onclick={add}><Icon name="plus" size={13} />Add</button>
        <span class="spacer"></span>
        <SearchBox bind:value={q} placeholder="Filter values…" ariaLabel="Filter values" size="sm" />
      </div>

      <div class="tbl">
        <table>
          <thead>
            <tr>
              {#if src.reorder}<th class="ord">Order</th>{/if}
              {#if src.hasColor}<th class="c">Colour</th>{/if}
              <th class="val">{src.kind === 'lookup' || src.kind === 'tag' ? 'Code' : 'Value'}</th>
              <th>Label</th>
              {#if src.extras === 'severity'}<th class="ex">SLA days</th>{/if}
              {#if src.extras === 'status'}<th class="ex2">Counts as</th>{/if}
              {#if src.kind !== 'field'}<th class="act">Active</th>{/if}
              <th class="del"></th>
            </tr>
          </thead>
          <tbody>
            {#each shown as r, i (r.id)}
              <tr class:inactive={!r.active}>
                {#if src.reorder}
                  <td class="ord"><button class="mv" disabled={busy || !!q || i === 0} onclick={() => move(r, -1)} aria-label="Move up"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4"><path d="m6 15 6-6 6 6" /></svg></button>
                    <button class="mv" disabled={busy || !!q || i === shown.length - 1} onclick={() => move(r, 1)} aria-label="Move down"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4"><path d="m6 9 6 6 6-6" /></svg></button></td>
                {/if}
                {#if src.hasColor}
                  <td class="c"><label class="sw" style="background:{r.color ?? 'transparent'}" title="Change colour">
                    <input type="color" value={r.color ?? '#9ca3af'} onchange={(e) => update(r, { color: (e.target as HTMLInputElement).value })} /></label></td>
                {/if}
                <td class="val">
                  {#if src.codeEditable}<input class="cell mono" value={r.value} onblur={(e) => saveValue(r, e)} onkeydown={blurOnEnter} aria-label="Value" />
                  {:else}<span class="mono code">{r.value}</span>{/if}
                </td>
                <td><input class="cell" value={r.label} onblur={(e) => saveLabel(r, e)} onkeydown={blurOnEnter} aria-label="Label" /></td>
                {#if src.extras === 'severity'}
                  <td class="ex"><input class="cell num" type="number" min="1" value={r.raw.sla_days ?? ''} aria-label="SLA days"
                    onchange={(e) => update(r, { sla_days: Number((e.target as HTMLInputElement).value) || null })} /></td>
                {/if}
                {#if src.extras === 'status'}
                  <td class="ex2">
                    {#each [['is_open', 'Open work'], ['is_closed', 'Closed'], ['is_initial', 'Initial']] as [k, l]}
                      <button class="flag" class:on={r.raw[k]} onclick={() => update(r, { [k]: !r.raw[k] })}>{l}</button>
                    {/each}
                  </td>
                {/if}
                {#if src.kind !== 'field'}
                  <td class="act"><label class="switch"><input type="checkbox" checked={r.active} onchange={() => update(r, { active: !r.active })} /><span class="track"></span></label></td>
                {/if}
                <td class="del"><button class="xb" onclick={() => remove(r)} aria-label="Delete {r.label}"><Icon name="trash" size={15} /></button></td>
              </tr>
            {:else}
              <tr><td colspan="8" class="none">{q ? 'No values match.' : 'No values yet — add the first one above.'}</td></tr>
            {/each}
          </tbody>
        </table>
      </div>
    </section>
    {/snippet}
    </Fullscreen>
  {/if}
</div>

{#if pasteOpen}
  <Modal title={`Paste values into ${src.label}`} onclose={() => (pasteOpen = false)} width={520}>
    <p class="muted small">One value per line — copy a column straight from Excel. Use <code>value | Label</code> or two columns (value, label) to set labels. Duplicates are skipped.</p>
    <textarea bind:value={pasteText} rows="10" class="mono" placeholder={'EMEA\nAPAC\nAMER | Americas'}></textarea>
    {#snippet footer()}
      <span class="muted small" style="margin-right:auto">{pasteText.split(/\r?\n/).filter((l) => l.trim()).length} lines</span>
      <button class="btn" onclick={() => (pasteOpen = false)}>Cancel</button>
      <button class="btn primary" disabled={busy || !pasteText.trim()} onclick={pasteMany}>{busy ? 'Adding…' : 'Add values'}</button>
    {/snippet}
  </Modal>
{/if}

{#if newListOpen}
  <Modal title="New value list" onclose={() => (newListOpen = false)} width={440}>
    <div class="form">
      <label class="field">Name<input bind:value={nlLabel} placeholder="e.g. Vendor"
        oninput={() => (nlKey = nlLabel.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '').replace(/^(\d)/, 'l_$1'))} /></label>
      <label class="field">Key<input class="mono" bind:value={nlKey} /></label>
      <label class="row small"><input type="checkbox" bind:checked={nlStrict} />Strict — only values from the list are accepted</label>
    </div>
    {#snippet footer()}
      <button class="btn" onclick={() => (newListOpen = false)}>Cancel</button>
      <button class="btn primary" disabled={!nlKey || !nlLabel.trim()} onclick={createList}>Create list</button>
    {/snippet}
  </Modal>
{/if}

<style>
  .vl { display: grid; grid-template-columns: 240px minmax(0, 1fr); gap: 12px; align-items: start; }
  .nav { padding: 10px; position: sticky; top: calc(var(--header-h) + 12px); max-height: calc(100vh - 140px); overflow: auto; }
  .g { padding: 12px 10px 5px; font-size: var(--text-sm); font-weight: 600; color: var(--text-4); } .nav button { display: flex; justify-content: space-between; align-items: center; width: 100%; padding: 9px 11px; border: 0; border-radius: 12px; background: none; color: var(--text-2); font: inherit; font-weight: 550; cursor: pointer; text-align: left; transition: background .12s; } .nav button:hover { background: var(--row-hover); color: var(--text-1); } .nav button.on { background: var(--wash); color: var(--text-1); font-weight: 650; } .nav b { font-size: var(--text-sm); color: var(--text-4); font-weight: 600; font-variant-numeric: tabular-nums; }
  .newlist { margin-top: 8px; color: var(--accent) !important; justify-content: flex-start !important; gap: 6px; }
  .main header { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; padding: 20px 20px 14px; flex-wrap: wrap; }
  .main header p { margin: 3px 0 0; max-width: 620px; }
  .addrow { display: flex; align-items: center; gap: 8px; margin: 0 16px 12px; padding: 8px; border-radius: 17px; background: var(--wash-2); flex-wrap: wrap; }
  .addrow.busy { opacity: 0.7; }
  .addrow .v { width: 150px; }
  .addrow .l { flex: 1 1 220px; }
  .addrow :global(.sb) { flex: 0 0 auto; width: 180px; min-width: 140px; height: 28px; }
  .tbl { max-height: calc(100vh - 330px); overflow: auto; }
  .infull .tbl { max-height: calc(100vh - 230px); }
  table { width: 100%; border-collapse: separate; border-spacing: 0; font-size: var(--text-md); }
  th { position: sticky; top: 0; z-index: 1; text-align: left; padding: 8px 10px; background: var(--bg-1); border-bottom: 1px solid var(--border-2); color: var(--text-3); font-size: var(--text-sm); font-weight: 600; text-transform: uppercase; letter-spacing: 0.03em; }
  td { padding: 7px 10px; border-bottom: 1px solid var(--line-soft); vertical-align: middle; } td:first-child, th:first-child { padding-left: 20px; } tbody tr:last-child td { border-bottom: 0; }
  tr:hover td { background: var(--row-hover); }
  tr.inactive td { opacity: 0.5; }
  .ord { width: 64px; white-space: nowrap; }
  .c { width: 64px; }
  .val { width: 200px; }
  .ex { width: 110px; }
  .ex2 { width: 260px; }
  .act { width: 70px; }
  .del { width: 44px; text-align: right; }
  .mv { display: inline-grid; place-items: center; width: 26px; height: 26px; padding: 0; border: 0; border-radius: 9px; background: none; color: var(--text-4); cursor: pointer; } .mv:hover:not(:disabled) { color: var(--text-1); background: var(--wash); }
  .mv:disabled { opacity: 0.25; cursor: default; }
  .cell { width: 100%; height: 28px; border-color: transparent; background: transparent; padding: 3px 7px; }
  .cell:hover { border-color: var(--border-2); background: var(--bg-1); }
  .cell:focus { border-color: var(--accent); background: var(--bg-1); box-shadow: 0 0 0 2px var(--accent-glow); }
  .code { color: var(--text-2); font-size: var(--text-sm); padding-left: 7px; }
  .sw { position: relative; display: inline-block; width: 22px; height: 22px; border-radius: 50%; border: 2px solid var(--bg-1); box-shadow: 0 0 0 1px var(--border-3); cursor: pointer; flex: none; }
  .sw input { position: absolute; inset: 0; opacity: 0; cursor: pointer; width: 100%; height: 100%; padding: 0; border: 0; }
  .flag { height: 22px; padding: 0 8px; margin-right: 4px; border-radius: 999px; border: 1px solid var(--border-2); background: none; color: var(--text-3); font: inherit; font-size: var(--text-sm); cursor: pointer; }
  .flag.on { background: var(--sel); color: var(--sel-fg); border-color: var(--sel); }
  .switch { position: relative; display: inline-flex; align-items: center; gap: 8px; cursor: pointer; }
  .switch input { position: absolute; opacity: 0; width: 0; height: 0; }
  .track { width: 32px; height: 18px; border-radius: 999px; background: var(--border-3); position: relative; transition: background 0.15s; flex: none; }
  .track::after { content: ''; position: absolute; left: 2px; top: 2px; width: 14px; height: 14px; border-radius: 50%; background: #fff; transition: transform 0.15s; box-shadow: var(--shadow-sm); }
  .switch input:checked + .track { background: var(--accent-strong); }
  .switch input:checked + .track::after { transform: translateX(14px); }
  .switch input:focus-visible + .track { box-shadow: 0 0 0 3px var(--accent-glow); }
  .xb { display: grid; place-items: center; width: 32px; height: 32px; padding: 0; border: 0; border-radius: 50%; background: none; color: var(--text-4); cursor: pointer; } .xb:hover { background: var(--error-soft); color: var(--error); }
  .none { text-align: center; color: var(--text-4); padding: 24px !important; }
  textarea { width: 100%; }
  .form { display: flex; flex-direction: column; gap: 12px; }
  @media (max-width: 900px) { .vl { grid-template-columns: 1fr; } .nav { position: static; max-height: none; } }
</style>

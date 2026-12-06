<script lang="ts">
  // Verify: what SWCI leads finished and a lead signed off, waiting for the Risk team to check the external
  // system. Pick any number: Close externally (done), or Still open (back to the SWCI lead with a reason).
  import { api } from '$lib/api';
  import DataGrid from './DataGrid.svelte';
  import Icon from './Icon.svelte';
  import VerifyDialog from './VerifyDialog.svelte';
  import Modal from './Modal.svelte';
  import type { MenuItem } from '$lib/menu.svelte';
  import { onLive } from '$lib/live.svelte';
  import WorkItemDialog from './WorkItemDialog.svelte';
  import { ago, fmtDate } from '$lib/format';
  import type { GridColumn } from '$lib/grid';
  import { personName, teamOf } from '$lib/session.svelte';
  import { toast } from '$lib/toast.svelte';
  import WorkFilters from './WorkFilters.svelte';
  import { WORK, workFits, type WorkItem } from '$lib/work';

  let { filter = () => true, onchanged }: { filter?: (w: WorkItem) => boolean; onchanged?: () => void } = $props();

  let all = $state.raw<WorkItem[] | null>(null);
  // Closed externally lately (done): so a check made is easy to find again, with who closed it, when and their note.
  let closed = $state.raw<WorkItem[] | null>(null);
  let view = $state<'waiting' | 'closed'>('waiting');
  let error = $state('');
  async function load() {
    try {
      const [a, b] = await Promise.all([api.get<{ items: WorkItem[] }>('/api/v1/work/items?only=attention&done=false'), api.get<{ items: WorkItem[] }>('/api/v1/work/items')]);
      all = a.items.filter((w) => w.state === 'open' && w.status === 'verify');
      closed = b.items.filter((w) => w.state === 'done' && w.external_status === 'closed')
        .sort((x, y) => (y.external_checked_at ?? '').localeCompare(x.external_checked_at ?? ''));
      error = '';
    } catch (e) { error = (e as Error).message; }
  }
  $effect(() => { load(); });
  // Anything changes (a SWCI lead reports, someone verifies): reload at once.
  $effect(() => onLive(() => { if (ask === null && undoAsk === null && openId === null) load(); }));

  const base = $derived((all ?? []).filter(filter));
  const doneBase = $derived((closed ?? []).filter(filter));
  let swcis = $state<string[]>([]);
  let inis = $state<string[]>([]);
  const rows = $derived(base.filter((w) => workFits(w, swcis, inis)));
  const doneRows = $derived(doneBase.filter((w) => workFits(w, swcis, inis)));
  let sel = $state<(string | number)[]>([]);
  const chosen = $derived(rows.filter((w) => sel.includes(w.id) && w.can_verify));
  let ask = $state<null | 'closed' | 'open'>(null);
  let busy = $state(false);
  let openId = $state<number | null>(null);

  async function run(note: string) {
    if (!ask) return;
    busy = true;
    const mode = ask;
    try {
      const r = await api.post<{ done: number[]; failed: { id: number; error: string }[] }>('/api/v1/work/verify',
        { items: chosen.map((w) => ({ id: w.id, version: w.version })), status: mode, note: note || undefined });
      if (r.done.length) toast(mode === 'closed' ? `${r.done.length} closed externally: done` : `${r.done.length} sent back to SWCI leads`);
      if (r.failed.length) {
        const name = (id: number) => { const w = rows.find((x) => x.id === id); return w ? `${w.application.swci} ${w.label}` : `#${id}`; };
        toast(`${r.failed.length} not changed: ${r.failed.slice(0, 3).map((f) => `${name(f.id)} (${f.error})`).join('; ')}`, 'error', 9000);
      }
      ask = null; sel = [];
      await load(); onchanged?.();
    } catch (e) { toast((e as Error).message, 'error', 6000); }
    finally { busy = false; }
  }

  const cols: GridColumn<WorkItem>[] = [
    { key: 'swci', label: 'SWCI', width: 110, value: (w) => w.application.swci, text: (w) => w.application.swci },
    { key: 'label', label: 'Item', width: 120 }, { key: 'title', label: 'Title', width: 260 },
    { key: 'status_by', label: 'Reported by', width: 140, value: (w) => personName(w.status_by), text: (w) => personName(w.status_by) },
    { key: 'last_comment', label: 'What they said', width: 240 },
    { key: 'reported_status', label: 'They reported', width: 130, value: (w) => w.reported_status ?? '', text: (w) => WORK[w.reported_status ?? '']?.label ?? '' },
    { key: 'status_at', label: 'Waiting since', width: 120, value: (w) => w.status_at ?? '', text: (w) => (w.status_at ? ago(w.status_at) : '') },
    { key: 'due_date', label: 'Due', width: 105 },
    { key: 'crew', label: 'Crew', width: 110, value: (w) => w.application.crew ?? '', text: (w) => w.application.crew ?? '' },
    { key: 'stream', label: 'Stream', width: 130, value: (w) => teamOf(w.stream_id)?.name ?? '', text: (w) => teamOf(w.stream_id)?.name ?? '' },
  ];
  const closedCols: GridColumn<WorkItem>[] = [
    { key: 'swci', label: 'SWCI', width: 110, value: (w) => w.application.swci, text: (w) => w.application.swci },
    { key: 'label', label: 'Item', width: 120 }, { key: 'title', label: 'Title', width: 240 },
    { key: 'external_checked_at', label: 'Closed', width: 120, value: (w) => w.external_checked_at ?? '', text: (w) => (w.external_checked_at ? ago(w.external_checked_at) : '') },
    { key: 'external_checked_by', label: 'Closed by', width: 140, value: (w) => personName(w.external_checked_by ?? null), text: (w) => personName(w.external_checked_by ?? null) },
    { key: 'external_note', label: 'Ticket or note', width: 220, value: (w) => w.external_note ?? '', text: (w) => w.external_note ?? '' },
    { key: 'status_by', label: 'Reported by', width: 140, value: (w) => personName(w.status_by), text: (w) => personName(w.status_by) },
    { key: 'status', label: 'They reported', width: 130, value: (w) => w.status, text: (w) => WORK[w.status]?.label ?? '' },
    { key: 'crew', label: 'Crew', width: 110, value: (w) => w.application.crew ?? '', text: (w) => w.application.crew ?? '' },
    { key: 'stream', label: 'Stream', width: 130, value: (w) => teamOf(w.stream_id)?.name ?? '', text: (w) => teamOf(w.stream_id)?.name ?? '' },
  ];
  // Closed by mistake: back to the Verify queue, one or many, with a reason on record.
  let undoSel = $state<(string | number)[]>([]);
  const undoable = $derived(doneRows.filter((w) => undoSel.includes(w.id) && w.can_undo_verify));
  let undoAsk = $state<null | { reason: string; busy: boolean }>(null);
  // Right-click: the row, or every ticked row when it is one of them.
  function waitingMenu(w: WorkItem): MenuItem[] {
    const many = sel.includes(w.id) && sel.length > 1;
    const xs = (many ? rows.filter((x) => sel.includes(x.id)) : [w]).filter((x) => x.can_verify);
    return [
      { head: true, label: many ? `${sel.length} selected` : `${w.application.swci} · ${w.label}` },
      ...(!many ? [{ label: 'Open', icon: 'external', hint: 'Enter', act: () => (openId = w.id) }] : []),
      { label: xs.length > 1 ? `Close ${xs.length} externally…` : 'Close externally…', icon: 'check', disabled: !xs.length, act: () => { sel = xs.map((x) => x.id); ask = 'closed'; } },
      { label: xs.length > 1 ? `Still open: send ${xs.length} back…` : 'Still open: send back…', icon: 'arrowLeft', danger: true, disabled: !xs.length, act: () => { sel = xs.map((x) => x.id); ask = 'open'; } },
      { label: sel.includes(w.id) ? 'Unselect' : 'Select', icon: sel.includes(w.id) ? 'x' : 'check', sep: true, act: () => (sel = sel.includes(w.id) ? sel.filter((x) => x !== w.id) : [...sel, w.id]) },
      ...(rows.length > 1 ? [{ label: `Select all ${rows.length}`, icon: 'list', act: () => (sel = rows.map((x) => x.id)) }] : []),
      ...(sel.length ? [{ label: 'Clear selection', icon: 'x', act: () => (sel = []) }] : []),
    ];
  }
  function closedMenu(w: WorkItem): MenuItem[] {
    const many = undoSel.includes(w.id) && undoSel.length > 1;
    const xs = (many ? doneRows.filter((x) => undoSel.includes(x.id)) : [w]).filter((x) => x.can_undo_verify);
    return [
      { head: true, label: many ? `${undoSel.length} selected` : `${w.application.swci} · ${w.label}` },
      ...(!many ? [{ label: 'Open', icon: 'external', hint: 'Enter', act: () => (openId = w.id) }] : []),
      { label: xs.length > 1 ? `Back to Verify: ${xs.length}…` : 'Not verified? Back to Verify…', icon: 'arrowLeft', danger: true, disabled: !xs.length, act: () => { undoSel = xs.map((x) => x.id); undoAsk = { reason: '', busy: false }; } },
      { label: undoSel.includes(w.id) ? 'Unselect' : 'Select', icon: undoSel.includes(w.id) ? 'x' : 'check', sep: true, act: () => (undoSel = undoSel.includes(w.id) ? undoSel.filter((x) => x !== w.id) : [...undoSel, w.id]) },
      ...(doneRows.length > 1 ? [{ label: `Select all ${doneRows.length}`, icon: 'list', act: () => (undoSel = doneRows.map((x) => x.id)) }] : []),
    ];
  }
  async function undoMany() {
    if (!undoAsk?.reason.trim()) return;
    undoAsk.busy = true;
    try {
      const r = await api.post<{ done: number[]; failed: { id: number; error: string }[] }>('/api/v1/work/undo-verify',
        { items: undoable.map((w) => ({ id: w.id, version: w.version })), reason: undoAsk.reason.trim() });
      if (r.done.length) toast(`${r.done.length} back to Verify`, 'ok', 4000);
      if (r.failed.length) toast(`${r.failed.length} not changed: ${r.failed.slice(0, 3).map((f) => f.error).join('; ')}`, 'error', 9000);
      undoAsk = null; undoSel = [];
      await load(); onchanged?.();
    } catch (e) { toast((e as Error).message, 'error', 6000); if (undoAsk) undoAsk.busy = false; }
  }
</script>

{#if error}<div class="card empty"><strong>Couldn't load the Verify queue</strong>{error}<br /><br /><button class="btn sm" onclick={load}>Retry</button></div>
{:else if !all}<div class="skeleton" style="height:300px"></div>
{:else}
  <div class="vh">
    <div class="fchips" role="group" aria-label="Show">
      <button class:on={view === 'waiting'} aria-pressed={view === 'waiting'} onclick={() => (view = 'waiting')}>Waiting<b>{rows.length}</b></button>
      <button style="--c:#1f8a5b" class:on={view === 'closed'} aria-pressed={view === 'closed'} onclick={() => (view = 'closed')}>Closed externally · 90 days<b>{doneRows.length}</b></button>
    </div>
    <p class="how muted small"><Icon name="shield" size={13} />{view === 'waiting' ? 'SWCI leads reported these finished. Check each one in the external system, then close it there, or send it back if it is still open.' : 'Checked in the external system and closed: these are done. Open one for its full history.'}</p>
  </div>
  {#if view === 'closed'}
  <div class="card">
    <DataGrid rows={doneRows} columns={closedCols} rowKey={(w) => w.id} selectable={doneRows.some((w) => w.can_undo_verify)} bind:selected={undoSel} rowMenu={closedMenu} onrowopen={(w) => (openId = w.id)}
      storageKey="work-verified" exportName="lego-closed-externally" height="max(260px, calc(100vh - 400px))">
      {#snippet toolbar()}<WorkFilters items={doneBase} bind:swcis bind:inis />{#if undoSel.length}<button class="btn sm" disabled={!undoable.length} onclick={() => (undoAsk = { reason: '', busy: false })} title="Closed by mistake: back to the Verify queue, with your reason on record"><Icon name="arrowLeft" size={13} />Back to Verify · {undoable.length}</button>{:else}<span class="muted small">{doneRows.length} closed · tick any closed by mistake to put them back</span>{/if}{/snippet}
      {#snippet empty()}<strong>Nothing closed externally yet</strong>Items you close in the Waiting list show up here, with who closed them and when.{/snippet}
      {#snippet cell(w: WorkItem, c: GridColumn<WorkItem>)}
        {#if c.key === 'swci'}<a class="mono" href="/work/{w.application.id}">{w.application.swci}</a>
        {:else if c.key === 'title'}<button class="link" onclick={() => (openId = w.id)} title={w.title}>{w.title}</button>
        {:else if c.key === 'external_note'}<span class="muted" title={w.external_note ?? ''}>{w.external_note ?? ''}</span>
        {:else if c.key === 'external_checked_at'}<span title={w.external_checked_at ?? ''}>{w.external_checked_at ? ago(w.external_checked_at) : ''}</span>
        {:else}{c.text ? c.text(w) : (w as any)[c.key] ?? ''}{/if}
      {/snippet}
    </DataGrid>
  </div>
  {:else}
  <div class="card">
    <DataGrid {rows} columns={cols} rowKey={(w) => w.id} selectable bind:selected={sel} rowMenu={waitingMenu} onrowopen={(w) => (openId = w.id)}
      storageKey="work-verify" exportName="lego-verify-queue" height="max(260px, calc(100vh - 400px))">
      {#snippet toolbar()}
        <WorkFilters items={base} bind:swcis bind:inis />
        {#if sel.length}
          <button class="btn sm primary" disabled={!chosen.length || busy} onclick={() => (ask = 'closed')}><Icon name="check" size={13} />Close externally · {chosen.length}</button>
          <button class="btn sm" disabled={!chosen.length || busy} onclick={() => (ask = 'open')}><Icon name="arrowLeft" size={13} />Still open · {chosen.length}</button>
          {#if chosen.length < sel.length}<span class="muted small">{sel.length - chosen.length} of these you can't verify</span>{/if}
        {:else}<span class="muted small">{rows.length} waiting · tick rows to close them together</span>{/if}
      {/snippet}
      {#snippet empty()}<strong>Nothing to verify</strong>Items appear here as soon as a SWCI lead reports them finished.{/snippet}
      {#snippet cell(w: WorkItem, c: GridColumn<WorkItem>)}
        {#if c.key === 'swci'}<a class="mono" href="/work/{w.application.id}">{w.application.swci}</a>
        {:else if c.key === 'title'}<button class="link" onclick={() => (openId = w.id)} title={w.title}>{w.title}</button>
        {:else if c.key === 'last_comment'}<span class="muted" title={w.last_comment ?? ''}>{w.last_comment ?? ''}</span>
        {:else if c.key === 'due_date'}<span class:late={w.overdue}>{fmtDate(w.due_date)}</span>
        {:else}{c.text ? c.text(w) : (w as any)[c.key] ?? ''}{/if}
      {/snippet}
    </DataGrid>
  </div>
  {/if}
{/if}

{#if undoAsk}
  <Modal title="Back to Verify · {undoable.length}" onclose={() => (undoAsk = null)} width={500}>
    <p class="muted small" style="margin:0 0 10px">They open again in the Verify queue, as not verified. The external check is cleared, and your reason is kept in each item's history and in the audit log.</p>
    <label class="field">Why are they not verified? <span class="req">*</span><textarea bind:value={undoAsk.reason} rows="3" maxlength="1000" placeholder="e.g. Checked the wrong host in ServiceNow" style="width:100%;margin-top:4px"></textarea></label>
    {#snippet footer()}<span class="spacer"></span><button class="btn" onclick={() => (undoAsk = null)}>Cancel</button><button class="btn primary" disabled={!undoAsk?.reason.trim() || undoAsk?.busy} onclick={undoMany}><Icon name="arrowLeft" size={13} />{undoAsk?.busy ? 'Saving…' : 'Back to Verify'}</button>{/snippet}
  </Modal>
{/if}
{#if ask}
  <VerifyDialog mode={ask} {busy} items={chosen.map((w) => ({ swci: w.application.swci, label: w.label, title: w.title }))} onconfirm={run} onclose={() => (ask = null)} />
{/if}
{#if openId !== null}<WorkItemDialog id={openId} onclose={() => (openId = null)} onchanged={() => { load(); onchanged?.(); }} />{/if}

<style>
  .spacer { flex: 1; }
  .vh { display: flex; flex-direction: column; gap: 8px; margin: 0 0 10px; }
  .how { display: flex; align-items: center; gap: 6px; margin: 0; }
  .link { border: 0; background: none; padding: 0; color: var(--text-1); font: inherit; text-align: left; cursor: pointer; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 100%; }
  .link:hover { color: var(--accent); }
  .late { color: var(--error); font-weight: 600; }
</style>

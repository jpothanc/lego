<script lang="ts">
  // Delete an initiative's rows; columns, settings and assignees stay. Says what goes with
  // them, offers a copy first, and asks for the name.
  import { api, ApiError } from '$lib/api';
  import Icon from './Icon.svelte';
  import Modal from './Modal.svelte';
  import { download, toCSV } from '$lib/grid';
  import { personName } from '$lib/session.svelte';
  import type { Items, Schema } from '$lib/schema';
  import { toast } from '$lib/toast.svelte';

  let { id, name, onclose, ondone }: { id: number; name: string; onclose: () => void; ondone: () => void } = $props();
  interface Info { rows: number; done: number; swcis: number; open_work: number; open_work_done: number }
  let d = $state<Info | null>(null);
  let error = $state('');
  let scope = $state<'all' | 'done'>('all');
  let typed = $state('');
  let busy = $state(false);
  let saved = $state(false);
  async function load() { try { d = await api.get<Info>(`/api/v1/initiatives/${id}/clear`); } catch (e) { error = (e as Error).message; } }
  $effect(() => { load(); });
  const n = $derived(d ? (scope === 'all' ? d.rows : d.done) : 0);
  const work = $derived(d ? (scope === 'all' ? d.open_work : d.open_work_done) : 0);
  const pl = (k: number, w: string) => `${k.toLocaleString()} ${w}${k === 1 ? '' : 's'}`;

  async function copy() {
    busy = true;
    try {
      const [s, r] = await Promise.all([api.get<Schema>(`/api/v1/initiatives/${id}/schema`), api.get<Items>(`/api/v1/initiatives/${id}/items`)]);
      const cols = s.columns.filter((c) => c.active), safe = (v: unknown) => { const t = v === null || v === undefined ? '' : Array.isArray(v) ? v.join(', ') : typeof v === 'boolean' ? (v ? 'Yes' : 'No') : String(v); return typeof v === 'string' && /^[=+\-@\t\r]/.test(t) ? "'" + t : t; };
      download(`${name.replace(/[^\w-]+/g, '-').toLowerCase()}-rows.csv`, toCSV([['SWCI', ...cols.map((c) => c.label), 'Status', 'Owner', 'Due'],
        ...r.items.map((x: any) => [x.application?.swci ?? '', ...cols.map((c) => safe(x.attributes[c.key!])), x.status, x.owner ? personName(x.owner) : '', x.due_date ?? ''])]));
      saved = !r.truncated;
      if (r.truncated) toast(`Only the first ${r.items.length.toLocaleString()} of ${r.total.toLocaleString()} rows could be saved`, 'error', 7000);
    } catch (e) { toast((e as Error).message, 'error', 5000); } finally { busy = false; }
  }
  async function clear() {
    busy = true; error = '';
    try {
      const r = await api.post<{ deleted: number; withdrawn: number }>(`/api/v1/initiatives/${id}/clear`, { scope, count: n, confirm: typed });
      toast(`${pl(r.deleted, 'row')} deleted${r.withdrawn ? ` · ${pl(r.withdrawn, 'prioritised item')} taken back` : ''}`, 'ok', 4500); ondone();
    } catch (e) { error = (e as Error).message; if (e instanceof ApiError && e.status === 409) load(); } finally { busy = false; }
  }
</script>

<Modal title="Clear the data of {name}" {onclose} width={540}>
  {#if !d && !error}<div class="skeleton" style="height:220px"></div>
  {:else if !d}<div class="empty"><strong>It can't be cleared</strong>{error}</div>
  {:else if !d.rows}<div class="empty"><strong>It is already empty</strong>There are no rows to clear.</div>
  {:else}
    <div class="two" role="radiogroup" aria-label="What to clear">
      <button type="button" role="radio" aria-checked={scope === 'all'} class:on={scope === 'all'} onclick={() => (scope = 'all')}><b>{d.rows.toLocaleString()}</b><span>All rows</span><small>on {pl(d.swcis, 'SWCI')}</small></button>
      <button type="button" role="radio" aria-checked={scope === 'done'} class:on={scope === 'done'} disabled={!d.done} onclick={() => (scope = 'done')}><b>{d.done.toLocaleString()}</b><span>Only finished rows</span><small>the rest stays</small></button>
    </div>
    <ul><li>{pl(n, 'row')} will be deleted. <b>This can't be undone</b>; the values stay in the audit log.</li>
      {#if work}<li class="w">{pl(work, 'prioritised item')} {work === 1 ? 'is' : 'are'} under way and will be taken back. The SWCI leads are told in Lego.</li>{/if}
      <li>Columns, settings, links and assignees stay. Past scores that are final don't change.</li></ul>
    <button type="button" class="btn sm" disabled={busy} onclick={copy}><Icon name={saved ? 'check' : 'download'} size={13} />{saved ? 'Copy saved as CSV' : 'Save a copy first (CSV)'}</button>
    <label class="field">Type <b class="nm">{name}</b> to confirm<input bind:value={typed} autocomplete="off" spellcheck="false" /></label>
    {#if error}<div class="field-error">{error}</div>{/if}
  {/if}
  {#snippet footer()}<button class="btn" onclick={onclose}>{d?.rows ? 'Cancel' : 'Close'}</button>{#if d?.rows}<button class="btn danger" disabled={busy || !n || typed.trim() !== name.trim()} onclick={clear}>{busy ? 'Working…' : `Delete ${pl(n, 'row')}`}</button>{/if}{/snippet}
</Modal>

<style>
  .two { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; } .two button { display: flex; flex-direction: column; gap: 1px; padding: 14px 16px; border: 0; border-radius: 16px; background: var(--wash-2); color: var(--text-1); font: inherit; text-align: left; cursor: pointer; } .two button:hover:not(:disabled) { background: var(--wash); } .two .on { box-shadow: inset 0 0 0 2px var(--mark); } .two button:disabled { opacity: .5; cursor: default; } .two b { font-family: var(--font-display); font-size: 25px; font-weight: 640; line-height: 1.15; letter-spacing: -.02em; } .two span { font-weight: 600; } .two small { color: var(--text-4); font-size: var(--text-sm); }
  ul { margin: 16px 0 14px; padding-left: 18px; line-height: 1.65; color: var(--text-2); } .w { color: var(--warning); font-weight: 550; } .field { margin-top: 16px; } .nm { user-select: all; color: var(--text-1); } input { font-weight: 400; }
</style>

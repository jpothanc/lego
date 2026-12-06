<script lang="ts">
  // Chase the SWCI leads of some work not done yet: a notice in Lego and an email with the note; kept in history and on the scorecard.
  import { api } from '$lib/api';
  import Icon from './Icon.svelte';
  import Modal from './Modal.svelte';
  import { personName } from '$lib/session.svelte';
  import { toast } from '$lib/toast.svelte';
  import type { WorkItem } from '$lib/work';

  let { rows, onclose, ondone }: { rows: WorkItem[]; onclose: () => void; ondone: () => void } = $props();
  let note = $state('');
  let busy = $state(false);

  async function chase() {
    busy = true;
    try {
      const r = await api.post<{ done: number[]; failed: { id: number; error: string }[]; emailed: string[] }>('/api/v1/work/chase',
        { items: rows.map((w) => w.id), note: note.trim() || undefined });
      if (r.done.length) toast(`Chased ${r.done.length} ${r.done.length === 1 ? 'item' : 'items'}${r.emailed.length ? ` · emailed ${r.emailed.length} ${r.emailed.length === 1 ? 'person' : 'people'}` : ' · email is off, told in Lego'}`, 'ok', 5000);
      if (r.failed.length) {
        const name = (id: number) => { const w = rows.find((x) => x.id === id); return w ? `${w.application.swci} ${w.label}` : `#${id}`; };
        toast(`${r.failed.length} not chased: ${r.failed.slice(0, 3).map((f) => `${name(f.id)} (${f.error})`).join('; ')}`, 'error', 9000);
      }
      ondone();
    } catch (e) { toast((e as Error).message, 'error', 6000); busy = false; }
  }
</script>

<Modal title="Chase · {rows.length} {rows.length === 1 ? 'item' : 'items'}" {onclose} width={520}>
  <p class="muted small" style="margin:0 0 10px">Their SWCI leads get an email and a notice in Lego. Each chase is kept in the item's history and shows on the SWCI's scorecard.</p>
  <ul class="chl">{#each rows.slice(0, 6) as w (w.id)}<li><span class="mono">{w.application.swci}</span><b>{w.label}</b><span class="muted">{personName(w.assignee) || 'All leads'}{w.chased ? ` · chased ${w.chased}×` : ''}</span></li>{/each}{#if rows.length > 6}<li class="muted">and {rows.length - 6} more</li>{/if}</ul>
  <label class="field">Note with the chase <span class="hint">optional, goes in the email</span><textarea bind:value={note} rows="3" maxlength="1000" placeholder="e.g. Due Friday: any news?"></textarea></label>
  {#snippet footer()}<span class="spacer"></span><button class="btn" onclick={onclose}>Cancel</button><button class="btn primary" disabled={busy} onclick={chase}><Icon name="bell" size={13} />{busy ? 'Chasing…' : `Chase ${rows.length}`}</button>{/snippet}
</Modal>

<style>
  .chl { margin: 0 0 12px; padding: 8px 10px; list-style: none; border-radius: 10px; background: var(--wash-2); display: flex; flex-direction: column; gap: 4px; font-size: var(--text-sm); } .chl li { display: flex; gap: 8px; } .chl .mono { color: var(--accent); font-weight: 600; }
</style>

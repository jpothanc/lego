<script lang="ts">
  // Saved schemas: create, edit, clone, delete. Initiatives hold copies, so
  // nothing here changes live data.
  import { api, ApiError } from '$lib/api';
  import Icon from '$lib/components/Icon.svelte';
  import Modal from '$lib/components/Modal.svelte';
  import SchemaEditor from '$lib/components/SchemaEditor.svelte';
  import { askConfirm } from '$lib/confirm.svelte';
  import { ago } from '$lib/format';
  import { draft, drafts, errorsByRow, payload, typeLabel, type Draft, type Template } from '$lib/schema';
  import { personName } from '$lib/session.svelte';
  import { toast } from '$lib/toast.svelte';

  let d = $state<{ items: Template[]; can_define: boolean } | null>(null);
  let error = $state<string | null>(null);
  let form = $state<null | { t: Template | null; name: string; description: string; rows: Draft[] }>(null);
  let colErrs = $state<Record<number, string>>({});
  let nameErr = $state('');
  let busy = $state(false);

  async function load() {
    try { d = await api.get('/api/v1/schema-templates'); error = null; }
    catch (e) { error = e instanceof ApiError ? e.message : String(e); }
  }
  $effect(() => { load(); });
  function open(t: Template | null, clone = false) {
    colErrs = {}; nameErr = '';
    form = { t: clone ? null : t, name: t ? t.name + (clone ? ' (copy)' : '') : '', description: t?.description ?? '',
      rows: t ? drafts(t.columns, t.key_column) : [draft()] };
  }
  async function save() {
    if (!form) return;
    busy = true; colErrs = {}; nameErr = '';
    const p = payload(form.rows);
    const body = { name: form.name.trim(), description: form.description.trim() || null, columns: p.columns, key_column: p.key_column };
    try {
      if (form.t) await api.patch(`/api/v1/schema-templates/${form.t.id}`, { ...body, version: form.t.version });
      else await api.post('/api/v1/schema-templates', body);
      toast('Template saved', 'ok', 2200); form = null; await load();
    } catch (e) {
      if (e instanceof ApiError) {
        const { name, ...rest } = e.fieldErrors;
        nameErr = name ?? ''; colErrs = errorsByRow(rest, p.uids);
        if (!Object.keys(e.fieldErrors).length) toast(e.message, 'error', 5000);
      } else toast(String(e), 'error');
    } finally { busy = false; }
  }
  async function remove(t: Template) {
    if (!await askConfirm({ title: `Delete template “${t.name}”`, message: 'Delete this template?', detail: 'Initiatives created from it keep their columns and data.', tone: 'danger', confirmLabel: 'Delete' })) return;
    try { await api.del(`/api/v1/schema-templates/${t.id}`); toast('Template deleted', 'ok', 2200); load(); }
    catch (e) { toast((e as Error).message, 'error'); }
  }
</script>

<div class="page dense">
  <a class="small back" href="/initiatives"><Icon name="arrowLeft" size={13} />Initiatives</a>
  <div class="page-head">
    <div><h1>Schema templates</h1><div class="sub">Reusable sets of columns. An initiative gets its own copy, so editing a template never changes live data.</div></div>
    {#if d?.can_define}<button class="btn primary sm" onclick={() => open(null)}><Icon name="plus" size={14} />New template</button>{/if}
  </div>
  {#if error}<div class="card empty"><strong>Couldn't load templates</strong>{error}</div>
  {:else if !d}<div class="skeleton" style="height:160px"></div>
  {:else if !d.items.length}<div class="card empty"><strong>No templates yet</strong>Create one here, or use “Save as template” on an initiative that already has columns.</div>
  {:else}
    <div class="grid">
      {#each d.items as t (t.id)}
        <div class="card t">
          <div><b>{t.name}</b>{#if t.description}<div class="muted small">{t.description}</div>{/if}</div>
          <div class="cols">{#each t.columns as c}<span class="chip" class:accent={(t.key_columns ?? [t.key_column]).includes(c.key ?? '')} title="{typeLabel(c.type)}{c.required ? ', required' : ''}{(t.key_columns ?? [t.key_column]).includes(c.key ?? '') ? ', identifies a row' : ''}">{c.label}</span>{/each}</div>
          <div class="foot"><span class="muted small">{personName(t.updated_by)} · {ago(t.updated_at)}</span><span class="spacer"></span>
            {#if d.can_define}
              <button class="btn ghost sm" onclick={() => open(t)}>Edit</button><button class="btn ghost sm" onclick={() => open(t, true)}>Clone</button>
              <button class="btn ghost sm danger" onclick={() => remove(t)} aria-label="Delete {t.name}"><Icon name="trash" size={13} /></button>
            {/if}</div>
        </div>
      {/each}
    </div>
  {/if}
</div>

{#if form}
  <Modal title={form.t ? 'Edit template' : 'New template'} onclose={() => (form = null)} width={1000}>
    <div class="two">
      <label class="field">Name <span class="req">*</span><input bind:value={form.name} maxlength="160" placeholder="e.g. Server migration" class:invalid={!!nameErr} />{#if nameErr}<span class="field-error">{nameErr}</span>{/if}</label>
      <label class="field">Description<input bind:value={form.description} maxlength="500" /></label>
    </div>
    <SchemaEditor bind:rows={form.rows} errors={colErrs} />
    {#snippet footer()}
      <button class="btn" onclick={() => (form = null)}>Cancel</button>
      <button class="btn primary" disabled={busy || !form!.name.trim() || !form!.rows.some((r) => r.label.trim())} onclick={save}>{busy ? 'Saving…' : 'Save template'}</button>
    {/snippet}
  </Modal>
{/if}

<style>
  .back { display: inline-flex; align-items: center; gap: 4px; color: var(--text-3); margin-bottom: 10px; }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); gap: 12px; }
  .t { display: flex; flex-direction: column; gap: 10px; padding: 14px; }
  .cols { display: flex; flex-wrap: wrap; gap: 5px; }
  .foot { display: flex; align-items: center; gap: 2px; margin-top: auto; }
  .two { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-bottom: 14px; }
</style>

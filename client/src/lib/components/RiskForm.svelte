<script lang="ts">
  import DatePicker from './DatePicker.svelte';
  // Create / edit a risk. Custom fields render from metadata and follow the
  // selected category (fields scoped to other categories disappear).
  import { api, ApiError } from '$lib/api';
  import FieldInput from './FieldInput.svelte';
  import ScorePicker from './ScorePicker.svelte';
  import Select from './Select.svelte';
  import { riskFields, searchPeople, session, teamOptions, userOptions } from '$lib/session.svelte';
  import type { Application, Page, Risk } from '$lib/types';

  let { risk = null, onsaved, oncancel }: { risk?: Risk | null; onsaved: (r: Risk) => void; oncancel: () => void } = $props();

  const meta = session.meta!;
  const editing = !!risk;
  const initialSeverity = risk?.severity_code ?? '';
  let form = $state({
    title: risk?.title ?? '',
    description: risk?.description ?? '',
    category_code: risk?.category_code ?? '',
    severity_code: risk?.severity_code ?? '',
    risk_owner: risk?.risk_owner ?? session.me?.user_id ?? '',
    remediation_owner: risk?.remediation_owner ?? '',
    remediation_plan: risk?.remediation_plan ?? '',
    due_date: risk?.due_date ?? '',
    source_ref: risk?.source_ref ?? '',
    assigned_team_id: risk?.assigned_team_id ? String(risk.assigned_team_id) : (null as string | null),
    likelihood: risk?.likelihood ?? (null as number | null),
    impact: risk?.impact ?? (null as number | null),
    residual_likelihood: risk?.residual_likelihood ?? (null as number | null),
    residual_impact: risk?.residual_impact ?? (null as number | null),
    reason: ''
  });
  let appIds = $state<number[]>(risk?.applications.map((a) => a.id) ?? []);
  let tags = $state<string[]>(risk ? [...risk.tags] : []);
  let initiativeIds = $state<number[]>(risk?.initiatives?.map((i) => i.id) ?? []);
  let attrs = $state<Record<string, any>>(risk ? { ...risk.attributes } : {});
  let errors = $state<Record<string, string>>({});
  let busy = $state(false);
  let banner = $state<string | null>(null);

  const fields = $derived(riskFields(form.category_code || null));
  const dueExtended = $derived(editing && !!risk?.due_date && !!form.due_date && form.due_date > risk.due_date);
  const needReason = $derived(dueExtended && meta.policy.require_reason_on_due_date_extension);
  const slaHint = $derived.by(() => {
    const s = meta.severities.find((x) => x.code === form.severity_code);
    return !editing && s?.sla_days ? `Leave empty to use the ${s.label} SLA (${s.sla_days} days)` : '';
  });

  // Application picker (typeahead over the registry)
  let apps = $state<Application[]>([]);
  let appQ = $state('');
  let known = $state<Record<number, { swci: string; name: string }>>(
    Object.fromEntries((risk?.applications ?? []).map((a) => [a.id, { swci: a.swci, name: a.name }])));
  $effect(() => {
    const q = appQ.trim();
    const ctl = new AbortController();
    const t = setTimeout(() => {
      api.get<Page<Application>>(`/api/v1/applications?page_size=12&sort=swci${q ? '&q=' + encodeURIComponent(q) : ''}`, ctl.signal)
        .then((r) => (apps = r.items)).catch(() => {});
    }, 150);
    return () => { clearTimeout(t); ctl.abort(); };
  });
  function addApp(a: Application) {
    if (!appIds.includes(a.id)) appIds = [...appIds, a.id];
    known[a.id] = { swci: a.swci, name: a.name };
    appQ = '';
  }
  function removeApp(id: number) { appIds = appIds.filter((x) => x !== id); }
  function makePrimary(id: number) { appIds = [id, ...appIds.filter((x) => x !== id)]; }
  function toggleTag(c: string) { tags = tags.includes(c) ? tags.filter((x) => x !== c) : [...tags, c]; }
  function toggleIni(id: number) {
    initiativeIds = initiativeIds.includes(id) ? initiativeIds.filter((x) => x !== id) : [...initiativeIds, id];
  }

  async function submit(e: Event) {
    e.preventDefault();
    busy = true; errors = {}; banner = null;
    const visibleKeys = new Set(fields.map((f) => f.key));
    const attributes: Record<string, any> = {};
    for (const [k, v] of Object.entries(attrs)) {
      if (visibleKeys.has(k)) attributes[k] = v === '' ? null : v;
    }
    const body: Record<string, any> = {
      ...form, assigned_team_id: form.assigned_team_id ? Number(form.assigned_team_id) : null,
      application_ids: appIds, tags, initiative_ids: initiativeIds, attributes,
      due_date: form.due_date || null, reason: form.reason || undefined
    };
    try {
      let saved: Risk;
      if (editing && risk) {
        body.version = risk.version;
        // Blank attributes on edit must clear, so send keys explicitly as null.
        for (const f of fields) if (!(f.key in attributes)) attributes[f.key] = null;
        saved = await api.patch<Risk>(`/api/v1/risks/${risk.id}`, body);
      } else {
        delete body.reason;
        if (!body.due_date) delete body.due_date;
        for (const k of Object.keys(attributes)) if (attributes[k] === null || attributes[k] === undefined) delete attributes[k];
        saved = await api.post<Risk>('/api/v1/risks', body);
      }
      onsaved(saved);
    } catch (err) {
      if (err instanceof ApiError) {
        errors = err.fieldErrors;
        banner = err.status === 409 ? err.message : Object.keys(errors).length ? 'Please fix the highlighted fields.' : err.message;
      } else banner = String(err);
    } finally { busy = false; }
  }
</script>

<form class="rf" onsubmit={submit} novalidate>
  {#if banner}<div class="banner">{banner}</div>{/if}

  <section>
    <h3>What is the risk?</h3>
    <label class="field span">Title <span class="req">*</span>
      <input bind:value={form.title} maxlength="300" placeholder="Short, specific statement of the risk" class:invalid={!!errors.title} />
      {#if errors.title}<span class="field-error">{errors.title}</span>{/if}</label>
    <div class="two">
      <div class="field">Category <span class="req">*</span>
        <div class="mt"><Select bind:value={form.category_code} invalid={!!errors.category_code} placeholder="Choose a category…"
          options={meta.categories.filter((c) => c.active || c.code === form.category_code).map((c) => ({ value: c.code, label: c.label }))} /></div>
        {#if errors.category_code}<span class="field-error">{errors.category_code}</span>{/if}</div>
      <div class="field">Severity <span class="req">*</span>
        <div class="mt"><Select bind:value={form.severity_code} invalid={!!errors.severity_code} placeholder="Choose a severity…"
          options={meta.severities.filter((s) => s.active || s.code === initialSeverity).map((s) => ({ value: s.code, label: s.label, color: s.color, hint: s.sla_days ? s.sla_days + 'd SLA' : undefined }))} /></div>
        {#if errors.severity_code}<span class="field-error">{errors.severity_code}</span>{/if}</div>
    </div>
    <label class="field span">Description
      <textarea bind:value={form.description} rows="4" placeholder="Context, impact, how it was found"></textarea></label>
  </section>

  <section>
    <h3>Score <span class="hint">· likelihood × impact, optional</span></h3>
    <div class="two">
      <ScorePicker bind:likelihood={form.likelihood} bind:impact={form.impact} label="Inherent" hint="before controls"
        error={errors.likelihood || errors.impact} />
      <ScorePicker bind:likelihood={form.residual_likelihood} bind:impact={form.residual_impact} label="Residual" hint="after controls"
        compare={{ likelihood: form.likelihood, impact: form.impact }} error={errors.residual_likelihood || errors.residual_impact} />
    </div>
  </section>

  <section>
    <h3>Applications (SWCI) <span class="req">*</span></h3>
    <div class="picked">
      {#each appIds as id, i (id)}
        <span class="chip" class:accent={i === 0}>
          <b class="mono">{known[id]?.swci ?? '#' + id}</b> {known[id]?.name ?? ''}
          {#if i === 0}<small>primary</small>{:else}<button type="button" class="x" title="Make primary" onclick={() => makePrimary(id)}>★</button>{/if}
          <button type="button" class="x" onclick={() => removeApp(id)} aria-label="Remove">×</button>
        </span>
      {:else}<span class="muted small">No application linked yet.</span>{/each}
    </div>
    <div class="picker">
      <input bind:value={appQ} placeholder="Find an application by SWCI, name or owner…" class:invalid={!!errors.application_ids} />
      {#if apps.length}
        <div class="options">
          {#each apps.filter((a) => !appIds.includes(a.id)).slice(0, 8) as a (a.id)}
            <button type="button" onclick={() => addApp(a)}><b class="mono">{a.swci}</b> {a.name} <span class="muted">· {a.owner ?? 'no owner'}</span></button>
          {/each}
        </div>
      {/if}
    </div>
    {#if errors.application_ids}<span class="field-error">{errors.application_ids}</span>{/if}
  </section>

  <section>
    <h3>Ownership & timeline</h3>
    <div class="two">
      <div class="field">Risk owner<div class="mt"><Select bind:value={form.risk_owner} options={userOptions(form.risk_owner)} remoteSearch={searchPeople} allowCustom clearable invalid={!!errors.risk_owner} placeholder="Choose a person…" /></div></div>
      <div class="field">Stream<div class="mt"><Select bind:value={form.assigned_team_id} options={teamOptions(risk?.assigned_team_id)} clearable placeholder={editing ? "No stream" : "From the application"} invalid={!!errors.assigned_team_id} /></div>
        {#if errors.assigned_team_id}<span class="field-error">{errors.assigned_team_id}</span>{/if}</div>
      <div class="field">Remediation owner<div class="mt"><Select bind:value={form.remediation_owner} options={userOptions(form.remediation_owner)} remoteSearch={searchPeople} allowCustom clearable invalid={!!errors.remediation_owner} placeholder="Unassigned" /></div></div>
      <label class="field">Due date<span class="dtp"><DatePicker bind:value={form.due_date} label="Due date" invalid={!!errors.due_date} /></span>
        {#if errors.due_date}<span class="field-error">{errors.due_date}</span>{:else if slaHint}<span class="hint">{slaHint}</span>{/if}</label>
      <label class="field">Source reference<input bind:value={form.source_ref} placeholder="Audit report, email, ticket…" /></label>
    </div>
    {#if needReason || errors.reason}
      <label class="field span">Reason for moving the due date out <span class="req">*</span>
        <input bind:value={form.reason} class:invalid={!!errors.reason} placeholder="Recorded in the audit trail" />
        {#if errors.reason}<span class="field-error">{errors.reason}</span>{/if}</label>
    {/if}
    <label class="field span">Remediation plan
      <textarea bind:value={form.remediation_plan} rows="3" placeholder="Steps, milestones, compensating controls"></textarea></label>
  </section>

  <section>
    <h3>Focused initiatives</h3>
    <div class="tagpick">
      {#each (meta.initiatives ?? []).filter((i) => i.active !== false || initiativeIds.includes(i.id)) as i (i.id)}
        <button type="button" class="tagbtn" class:on={initiativeIds.includes(i.id)} style="--c:{i.color}"
          onclick={() => toggleIni(i.id)} title={i.note || undefined}>{i.name}</button>
      {/each}
    </div>
    {#if !(meta.initiatives ?? []).length}<p class="hint">No initiatives yet — create them under Initiatives in the sidebar.</p>{/if}
    {#if errors.initiative_ids}<span class="field-error">{errors.initiative_ids}</span>{/if}
  </section>

  <section>
    <h3>Tags</h3>
    <div class="tagpick">
      {#each meta.tags.filter((t) => t.active || tags.includes(t.code)) as t (t.code)}
        <button type="button" class="tagbtn" class:on={tags.includes(t.code)} style="--c:{t.color}" onclick={() => toggleTag(t.code)}>{t.label}</button>
      {/each}
    </div>
    {#if errors.tags}<span class="field-error">{errors.tags}</span>{/if}
  </section>

  {#if fields.length}
    <section>
      <h3>Additional details</h3>
      <div class="two">
        {#each fields as f (f.key)}
          <FieldInput def={f} bind:value={attrs[f.key]} error={errors['attributes.' + f.key]} />
        {/each}
      </div>
    </section>
  {/if}

  <div class="actions">
    <button type="button" class="btn" onclick={oncancel}>Cancel</button>
    <button type="submit" class="btn primary" disabled={busy}>{busy ? 'Saving…' : editing ? 'Save changes' : 'Raise risk'}</button>
  </div>
</form>

<style>
  .dtp { display: block; margin-top: 6px; font-weight: 400; }
  .rf { display: flex; flex-direction: column; gap: 14px; }
  section { display: flex; flex-direction: column; gap: 10px; padding: 14px; background: var(--tile-bg); border: 1px solid var(--tile-border); border-radius: var(--radius-md); }
  h3 { font-size: var(--text-md); color: var(--text-2); text-transform: uppercase; letter-spacing: 0.04em; }
  .two { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
  .mt { margin-top: 4px; }
  .banner { padding: 10px 12px; border-radius: var(--radius-md); background: var(--error-soft); color: var(--error); font-size: var(--text-md); }
  .picked { display: flex; flex-wrap: wrap; gap: 6px; }
  .picked .chip { height: 24px; }
  .picked small { color: var(--accent-muted); font-size: var(--text-xs); }
  .x { border: 0; background: none; color: inherit; cursor: pointer; padding: 0 2px; font-size: 13px; }
  .picker { position: relative; display: flex; flex-direction: column; }
  .options { display: flex; flex-direction: column; margin-top: 4px; border: 1px solid var(--border-1); border-radius: var(--radius-sm); max-height: 220px; overflow: auto; }
  .options button { text-align: left; border: 0; background: var(--bg-1); color: var(--text-1); padding: 7px 10px; font: inherit; font-size: var(--text-md); cursor: pointer; border-bottom: 1px solid var(--border-1); }
  .options button:hover { background: var(--row-hover); }
  .tagpick { display: flex; flex-wrap: wrap; gap: 6px; }
  .tagbtn { height: 24px; padding: 0 10px; border-radius: 999px; border: 1px solid var(--border-2); background: transparent; color: var(--text-2); font: inherit; font-size: var(--text-sm); cursor: pointer; }
  .tagbtn.on { border-color: var(--c); color: var(--c); background: color-mix(in srgb, var(--c) 12%, transparent); font-weight: 600; }
  .hint { font-weight: 400; color: var(--text-4); }
  .actions { display: flex; justify-content: flex-end; gap: 8px; position: sticky; bottom: 0; padding: 10px 0; background: linear-gradient(transparent, var(--bg-0) 40%); }
  @media (max-width: 720px) { .two { grid-template-columns: 1fr; } }
</style>

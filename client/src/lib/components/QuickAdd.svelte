<script lang="ts">
  import DatePicker from './DatePicker.svelte';
  // Quick add — raise a risk in a few keystrokes from anywhere.
  // Title → SWCI → category → severity → Ctrl+Enter. Due date defaults from
  // the severity SLA; last SWCI/category/severity are remembered; required
  // custom fields for the chosen category appear automatically.
  import { tick } from 'svelte';
  import { api, ApiError } from '$lib/api';
  import FieldInput from './FieldInput.svelte';
  import ScorePicker from './ScorePicker.svelte';
  import Icon from './Icon.svelte';
  import { quick } from '$lib/quickadd.svelte';
  import { myTeams, riskFields, searchPeople, session, teamOptions, userOptions } from '$lib/session.svelte';
  import Select from './Select.svelte';
  import { pushEscape } from '$lib/escape';
  import { toast } from '$lib/toast.svelte';
  import type { Application, Page, Risk } from '$lib/types';

  const meta = $derived(session.meta!);
  interface AppPick { id: number; swci: string; name: string }

  function remembered(): { app: AppPick | null; category: string; severity: string } {
    try { return JSON.parse(localStorage.getItem('lego.quickadd') || 'null') ?? { app: null, category: '', severity: '' }; }
    catch { return { app: null, category: '', severity: '' }; }
  }

  let title = $state('');
  let app = $state<AppPick | null>(null);
  let category = $state('');
  let severity = $state('');
  let owner = $state<string | null>(null);
  let teamId = $state<string | null>(null);
  let due = $state('');
  let likelihood = $state<number | null>(null);
  let impact = $state<number | null>(null);
  let tags = $state<string[]>([]);
  let attrs = $state<Record<string, any>>({});
  let showMore = $state(false);
  let description = $state('');
  let errors = $state<Record<string, string>>({});
  let busy = $state(false);
  let addAnother = $state(false);
  let count = $state(0);
  let titleEl = $state<HTMLInputElement | null>(null);

  // reset/prefill each time the drawer opens
  $effect(() => {
    if (!quick.open) return;
    const r = remembered();
    title = ''; owner = null; due = ''; tags = []; attrs = {}; description = ''; errors = {}; count = 0;
    likelihood = null; impact = null;
    app = quick.preset?.application ?? r.app;
    category = quick.preset?.category_code ?? r.category ?? '';
    severity = r.severity ?? '';
    teamId = (r as any).team ?? (myTeams.ids[0] ? String(myTeams.ids[0]) : null);
    tick().then(() => titleEl?.focus());
  });

  $effect(() => { if (quick.open) return pushEscape(close); });

  const sev = $derived(meta.severities.find((s) => s.code === severity));
  const slaDate = $derived.by(() => {
    if (!sev?.sla_days) return '';
    const d = new Date(); d.setDate(d.getDate() + sev.sla_days);
    return d.toISOString().slice(0, 10);
  });
  const requiredFields = $derived(riskFields(category || null).filter((f) => f.required));
  const ready = $derived(!!title.trim() && !!app && !!category && !!severity);

  // ── SWCI typeahead ───────────────────────────────────────────────────
  let appQ = $state('');
  let appOpts = $state<Application[]>([]);
  let appFocus = $state(false);
  let appIdx = $state(0);
  $effect(() => {
    if (!appFocus) return;
    const q = appQ.trim();
    const ctl = new AbortController();
    const t = setTimeout(() => {
      api.get<Page<Application>>(`/api/v1/applications?page_size=8&sort=swci${q ? '&q=' + encodeURIComponent(q) : ''}`, ctl.signal)
        .then((r) => { appOpts = r.items; appIdx = 0; }).catch(() => {});
    }, 120);
    return () => { clearTimeout(t); ctl.abort(); };
  });
  function pickApp(a: Application) { app = { id: a.id, swci: a.swci, name: a.name }; appQ = ''; appFocus = false; }
  function appKey(e: KeyboardEvent) {
    if (e.key === 'ArrowDown') { appIdx = Math.min(appIdx + 1, appOpts.length - 1); e.preventDefault(); }
    else if (e.key === 'ArrowUp') { appIdx = Math.max(appIdx - 1, 0); e.preventDefault(); }
    else if (e.key === 'Enter' && appOpts[appIdx]) { pickApp(appOpts[appIdx]); e.preventDefault(); }
    else if (e.key === 'Escape') { appFocus = false; e.stopPropagation(); }
  }

  function close() { quick.open = false; }

  async function save(another = addAnother) {
    if (busy) return;
    errors = {};
    if (!ready) {
      if (!title.trim()) errors.title = 'Title is required';
      if (!app) errors.application_ids = 'Pick an application';
      if (!category) errors.category_code = 'Pick a category';
      if (!severity) errors.severity_code = 'Pick a severity';
      return;
    }
    busy = true;
    const attributes = Object.fromEntries(Object.entries(attrs).filter(([, v]) => v !== '' && v !== null && v !== undefined));
    try {
      const r = await api.post<Risk>('/api/v1/risks', {
        title: title.trim(), application_ids: [app!.id], category_code: category, severity_code: severity,
        remediation_owner: owner || null, assigned_team_id: teamId ? Number(teamId) : null, due_date: due || undefined, tags, attributes,
        description: description || null, risk_owner: session.me?.user_id,
        likelihood: likelihood ?? undefined, impact: impact ?? undefined
      });
      try { localStorage.setItem('lego.quickadd', JSON.stringify({ app, category, severity, team: teamId })); } catch { /* ignore */ }
      quick.saved++;
      count++;
      toast(`${r.risk_key} raised`, 'ok', 5000, { href: `/risks/${r.id}`, text: 'Open' });
      if (another) {
        title = ''; description = ''; owner = null; due = ''; attrs = {}; likelihood = null; impact = null;
        await tick(); titleEl?.focus();
      } else close();
    } catch (e) {
      if (e instanceof ApiError) {
        errors = e.fieldErrors;
        if (!Object.keys(errors).length) toast(e.message, 'error');
      }
    } finally { busy = false; }
  }

  function keys(e: KeyboardEvent) {
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); save(e.shiftKey ? true : addAnother); }
  }
</script>

{#if quick.open}
  <div class="scrim" role="presentation" onclick={close}></div>
  <div class="drawer" role="dialog" tabindex="-1" aria-modal="true" aria-label="Quick add risk" onkeydown={keys}>
    <header>
      <div>
        <h2>Quick add risk</h2>
        <span class="muted small">{count ? `${count} added this session · ` : ''}<kbd>Ctrl</kbd>+<kbd>Enter</kbd> to save</span>
      </div>
      <button class="btn ghost sm" onclick={close} aria-label="Close"><Icon name="x" /></button>
    </header>

    <div class="body">
      <label class="field">What's the risk? <span class="req">*</span>
        <input bind:this={titleEl} bind:value={title} maxlength="300" placeholder="e.g. TLS 1.0 enabled on payments gateway"
          class="big" class:invalid={!!errors.title} />
        {#if errors.title}<span class="field-error">{errors.title}</span>{/if}
      </label>

      <div class="field">Application (SWCI) <span class="req">*</span>
        {#if app && !appFocus}
          <button type="button" class="picked" onclick={() => { appFocus = true; appQ = ''; }}>
            <b class="mono">{app.swci}</b><span>{app.name}</span><span class="change">change</span>
          </button>
        {:else}
          <div class="ta">
            <input bind:value={appQ} placeholder="Type SWCI or name…" onfocus={() => (appFocus = true)} onkeydown={appKey}
              onblur={() => setTimeout(() => (appFocus = false), 150)} class:invalid={!!errors.application_ids} />
            {#if appFocus && appOpts.length}
              <div class="opts">
                {#each appOpts as a, i (a.id)}
                  <button type="button" class:hl={i === appIdx} onmousedown={() => pickApp(a)}>
                    <b class="mono">{a.swci}</b> {a.name}</button>
                {/each}
              </div>
            {/if}
          </div>
        {/if}
        {#if errors.application_ids}<span class="field-error">{errors.application_ids}</span>{/if}
      </div>

      <div class="field">Category <span class="req">*</span>
        <div class="chips">
          {#each meta.categories.filter((c) => c.active) as c (c.code)}
            <button type="button" class="pill" class:on={category === c.code} onclick={() => (category = c.code)}>{c.label}</button>
          {/each}
        </div>
        {#if errors.category_code}<span class="field-error">{errors.category_code}</span>{/if}
      </div>

      <div class="field">Severity <span class="req">*</span>
        <div class="seg">
          {#each meta.severities.filter((s) => s.active) as s (s.code)}
            <button type="button" style="--c:{s.color}" class:on={severity === s.code} onclick={() => (severity = s.code)}>
              <i></i>{s.label}</button>
          {/each}
        </div>
        {#if errors.severity_code}<span class="field-error">{errors.severity_code}</span>{/if}
      </div>

      <ScorePicker bind:likelihood bind:impact label="Score (optional)" hint="likelihood × impact" size="sm" />

      <div class="two">
        <div class="field">Stream<div class="mt"><Select bind:value={teamId} options={teamOptions()} clearable placeholder="From the application" /></div></div>
        <div class="field">Remediation owner<div class="mt"><Select bind:value={owner} options={userOptions(owner)} remoteSearch={searchPeople} allowCustom clearable placeholder="Optional" /></div></div>
        <label class="field">Due date<span class="dtp"><DatePicker bind:value={due} label="Due date" invalid={!!errors.due_date} /></span>
          <span class="hint">{due ? '' : slaDate ? `Defaults to ${slaDate} (${sev?.label} SLA)` : 'Optional'}</span></label>
      </div>

      {#each requiredFields as f (f.key)}
        <FieldInput def={f} bind:value={attrs[f.key]} error={errors['attributes.' + f.key]} />
      {/each}

      <button type="button" class="more" onclick={() => (showMore = !showMore)}>
        <Icon name={showMore ? 'chevronDown' : 'chevronRight'} size={13} />Description & tags
      </button>
      {#if showMore}
        <label class="field">Description<textarea bind:value={description} rows="3"></textarea></label>
        <div class="field">Tags
          <div class="chips">
            {#each meta.tags.filter((t) => t.active) as t (t.code)}
              <button type="button" class="pill" class:on={tags.includes(t.code)}
                onclick={() => (tags = tags.includes(t.code) ? tags.filter((x) => x !== t.code) : [...tags, t.code])}>{t.label}</button>
            {/each}
          </div>
        </div>
      {/if}
    </div>

    <footer>
      <label class="row small"><input type="checkbox" bind:checked={addAnother} />Keep open for the next one</label>
      <span class="spacer"></span>
      <a class="btn ghost sm" href="/risks/new" onclick={close}>Full form</a>
      <button class="btn primary" disabled={busy} onclick={() => save()}>{busy ? 'Saving…' : addAnother ? 'Save & next' : 'Save risk'}</button>
    </footer>
  </div>
{/if}

<style>
  .dtp { display: block; margin-top: 6px; font-weight: 400; }
  .scrim { position: fixed; inset: 0; z-index: 45; background: var(--overlay); }
  .drawer {
    position: fixed; z-index: 46; top: 0; right: 0; bottom: 0; width: min(480px, 100vw);
    display: flex; flex-direction: column; background: var(--bg-1);
    border-left: 1px solid var(--border-2); box-shadow: var(--shadow-lg);
    animation: slide 0.16s ease-out;
  }
  @keyframes slide { from { transform: translateX(24px); opacity: 0; } }
  header { display: flex; justify-content: space-between; align-items: flex-start; padding: 16px 18px 8px; }
  kbd { font-family: var(--font-mono); font-size: var(--text-xs); border: 1px solid var(--border-2); border-radius: 3px; padding: 0 4px; }
  .body { flex: 1; overflow: auto; padding: 8px 18px 16px; display: flex; flex-direction: column; gap: 14px; }
  .big { font-size: var(--text-base) !important; padding: 9px 10px !important; }
  .two { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
  .mt { margin-top: 4px; }
  .chips { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; }
  .pill { height: 26px; padding: 0 11px; border-radius: 999px; border: 1px solid var(--border-2); background: var(--bg-1); color: var(--text-2); font: inherit; font-size: var(--text-sm); font-weight: 500; cursor: pointer; }
  .pill:hover { border-color: var(--border-3); }
  .pill.on { background: var(--sel); color: var(--sel-fg); border-color: var(--sel); }
  .seg { display: grid; grid-template-columns: repeat(auto-fit, minmax(80px, 1fr)); gap: 6px; margin-top: 6px; }
  .seg button { display: flex; align-items: center; justify-content: center; gap: 6px; height: 32px; border: 1px solid var(--border-2); border-radius: var(--radius-sm); background: var(--bg-1); color: var(--text-2); font: inherit; font-size: var(--text-md); font-weight: 600; cursor: pointer; }
  .seg i { width: 8px; height: 8px; border-radius: 50%; background: var(--c); }
  .seg button.on { border-color: var(--c); background: color-mix(in srgb, var(--c) 14%, transparent); color: var(--text-1); box-shadow: inset 0 -2px 0 var(--c); }
  .picked { display: flex; align-items: center; gap: 8px; width: 100%; margin-top: 4px; padding: 7px 10px; border: 1px solid var(--border-2); border-radius: var(--radius-sm); background: var(--bg-2); color: var(--text-1); font: inherit; font-size: var(--text-md); cursor: pointer; text-align: left; }
  .picked .change { margin-left: auto; color: var(--accent); font-size: var(--text-sm); }
  .ta { position: relative; margin-top: 4px; }
  .ta input { width: 100%; }
  .opts { position: absolute; z-index: 5; left: 0; right: 0; top: calc(100% + 2px); background: var(--bg-elev); border: 1px solid var(--border-2); border-radius: var(--radius-sm); box-shadow: var(--shadow-md); max-height: 240px; overflow: auto; }
  .opts button { display: block; width: 100%; text-align: left; padding: 7px 10px; border: 0; background: none; color: var(--text-1); font: inherit; font-size: var(--text-md); cursor: pointer; }
  .opts button.hl, .opts button:hover { background: var(--row-selected); }
  .hint { color: var(--text-4); font-weight: 400; }
  .more { display: flex; align-items: center; gap: 4px; border: 0; background: none; color: var(--text-3); font: inherit; font-size: var(--text-md); cursor: pointer; padding: 0; }
  footer { display: flex; align-items: center; gap: 8px; padding: 12px 18px; border-top: 1px solid var(--border-1); }
</style>

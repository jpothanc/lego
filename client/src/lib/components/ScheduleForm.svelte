<script module lang="ts">
  export interface ScheduleDraft { id?: number; version?: number; template_id: number; name: string; cadence: string; weekday: number | null; hour_local: number; email_groups: string[]; enabled: boolean }
</script>

<script lang="ts">
  // When a report is emailed, and to whom: create or edit one schedule.
  import Icon from './Icon.svelte';
  import Modal from './Modal.svelte';
  import SearchBox from './SearchBox.svelte';
  import Select from './Select.svelte';
  import { api, ApiError } from '$lib/api';
  import { hhmm, nextRuns, ordinal, runDay, WEEKDAYS, whenText } from '$lib/schedule';
  import { session } from '$lib/session.svelte';
  import { toast } from '$lib/toast.svelte';

  let { start, templates, groups, icon, onclose, ondone }: {
    start: ScheduleDraft; templates: { id: number; name: string; description: string | null }[]; groups: { group_key: string; name: string; member_count: number }[];
    icon: (id: number) => string; onclose: () => void; ondone: () => void } = $props();

  // svelte-ignore state_referenced_locally
  let f = $state<ScheduleDraft>({ ...start, email_groups: [...start.email_groups] });
  let errs = $state<Record<string, string>>({});
  let busy = $state(false);
  let q = $state('');
  let gq = $state('');
  const CAD = [['daily', 'Daily', 'Every day'], ['weekly', 'Weekly', 'One day a week'], ['monthly', 'Monthly', 'One day a month']] as const;
  const TIMES = [7, 8, 9, 12, 17];
  const tmpl = $derived(templates.find((t) => t.id === f.template_id));
  // The name follows the choices until somebody types one.
  const auto = $derived(tmpl ? `${tmpl.name}, ${f.cadence === 'weekly' ? `every ${WEEKDAYS[f.weekday ?? 0]}` : f.cadence === 'monthly' ? `the ${ordinal(f.weekday ?? 1)} of the month` : 'daily'}` : '');
  // svelte-ignore state_referenced_locally
  let typed = $state(!!start.name);
  const name = $derived(typed ? f.name : auto);
  const found = $derived.by(() => { const w = q.trim().toLowerCase(); return templates.filter((t) => !w || `${t.name} ${t.description ?? ''}`.toLowerCase().includes(w)); });
  const lists = $derived.by(() => { const w = gq.trim().toLowerCase(); return groups.filter((g) => !w || g.name.toLowerCase().includes(w)); });
  const gone = $derived(f.email_groups.filter((k) => !groups.some((g) => g.group_key === k)));
  const people = $derived(groups.filter((g) => f.email_groups.includes(g.group_key)).reduce((n, g) => n + g.member_count, 0));
  const runs = $derived(nextRuns(f));
  const ready = $derived(!!tmpl && !!name.trim() && f.email_groups.length > 0);
  function cadence(c: string) { f.cadence = c; f.weekday = c === 'daily' ? null : c === 'weekly' ? (f.weekday != null && f.weekday <= 6 ? f.weekday : 0) : Math.max(1, f.weekday ?? 1); errs = {}; }
  const toggle = (k: string) => { f.email_groups = f.email_groups.includes(k) ? f.email_groups.filter((x) => x !== k) : [...f.email_groups, k]; errs = {}; };
  async function save() {
    busy = true; errs = {};
    const body = { template_id: f.template_id, name: name.trim(), cadence: f.cadence, weekday: f.cadence === 'daily' ? null : f.weekday, hour_local: f.hour_local, email_groups: f.email_groups, enabled: f.enabled };
    try {
      if (f.id) await api.patch(`/api/v1/reports/schedules/${f.id}`, { ...body, version: f.version });
      else await api.post('/api/v1/reports/schedules', body);
      toast(f.id ? 'Schedule saved' : f.enabled ? `Scheduled · next ${runDay(runs[0])} at ${hhmm(f.hour_local)}` : 'Schedule saved, paused');
      ondone();
    } catch (e) { if (e instanceof ApiError) { errs = e.fieldErrors; if (!Object.keys(errs).length) errs = { all: e.message }; } else errs = { all: String(e) }; }
    finally { busy = false; }
  }
</script>

<Modal title={f.id ? 'Edit schedule' : 'New schedule'} {onclose} width={920}>
  <div class="sum" class:off={!f.enabled}>
    <span class="mk"><Icon name={tmpl ? icon(tmpl.id) : 'clock'} size={19} /></span>
    <div class="st"><b>{tmpl?.name ?? 'Choose a report'}</b><small>{whenText(f)} · {f.email_groups.length ? `${people} ${people === 1 ? 'person' : 'people'}` : 'nobody yet'}</small></div>
    <div class="nx">{#if f.enabled}{#each runs as d, i}<span class:first={i === 0}><small>{i === 0 ? 'Next' : i === 1 ? 'Then' : ''}</small><b>{runDay(d)}</b></span>{/each}{:else}<span class="first"><small>Paused</small><b>Not sent</b></span>{/if}</div>
  </div>

  <div class="g">
    <section>
      <h4>Report</h4>
      {#if templates.length > 8}<SearchBox size="sm" bind:value={q} placeholder="Find a report…" ariaLabel="Find a report" />{/if}
      <div class="list" role="radiogroup" aria-label="Report">{#each found as t (t.id)}{@const on = t.id === f.template_id}<button type="button" role="radio" aria-checked={on} class:on onclick={() => { f.template_id = t.id; errs = {}; }}><span class="ic"><Icon name={on ? 'check' : icon(t.id)} size={15} /></span><span class="tx"><b>{t.name}</b>{#if t.description}<small>{t.description}</small>{/if}</span></button>{:else}<p>Nothing matches</p>{/each}</div>
      {#if errs.template_id}<span class="field-error">{errs.template_id}</span>{/if}
    </section>

    <section>
      <h4>How often</h4>
      <div class="cad" role="radiogroup" aria-label="How often">{#each CAD as [k, label, what]}<button type="button" role="radio" aria-checked={f.cadence === k} class:on={f.cadence === k} onclick={() => cadence(k)}><b>{label}</b><small>{what}</small></button>{/each}</div>
      {#if f.cadence === 'weekly'}<div class="days" role="radiogroup" aria-label="Day of the week">{#each WEEKDAYS as d, i}<button type="button" role="radio" aria-checked={f.weekday === i} aria-label={d} class:on={f.weekday === i} onclick={() => (f.weekday = i)}>{d.slice(0, 3)}</button>{/each}</div>
      {:else if f.cadence === 'monthly'}<div class="days m" role="radiogroup" aria-label="Day of the month">{#each Array.from({ length: 31 }, (_, i) => i + 1) as d}<button type="button" role="radio" aria-checked={f.weekday === d} class:on={f.weekday === d} onclick={() => (f.weekday = d)}>{d}</button>{/each}</div>
        {#if (f.weekday ?? 1) > 28}<p>In shorter months it goes out on the last day.</p>{/if}{/if}
      {#if errs.weekday}<span class="field-error">{errs.weekday}</span>{/if}

      <h4>At</h4>
      <div class="time">{#each TIMES as h}<button type="button" aria-pressed={f.hour_local === h} class:on={f.hour_local === h} onclick={() => (f.hour_local = h)}>{hhmm(h)}</button>{/each}
        <div class="oth"><Select value={TIMES.includes(f.hour_local) ? null : String(f.hour_local)} placeholder="Other…" label="Another time" onchange={(v) => { if (v != null) f.hour_local = Number(v); }} options={Array.from({ length: 24 }, (_, h) => ({ value: String(h), label: hhmm(h) }))} /></div></div>
      <p title="Run manage.py reports every hour on the server">Server time, sent by the server's hourly report job.</p>
      {#if errs.hour_local}<span class="field-error">{errs.hour_local}</span>{/if}
    </section>
  </div>

  <section class="to">
    <h4>Send to {#if f.email_groups.length}<em>{people} {people === 1 ? 'person' : 'people'}</em>{/if}</h4>
    {#if groups.length > 10}<div class="gs"><SearchBox size="sm" bind:value={gq} placeholder="Find an email group…" ariaLabel="Find an email group" /></div>{/if}
    <div class="grp">{#each lists as g (g.group_key)}{@const on = f.email_groups.includes(g.group_key)}<button type="button" aria-pressed={on} class:on onclick={() => toggle(g.group_key)}><span>{#if on}<Icon name="check" size={13} />{:else}<Icon name="inbox" size={13} />{/if}</span>{g.name}<small>{g.member_count}</small></button>{/each}
      {#each gone as k (k)}<button type="button" class="on gone" title="This group is no longer active" onclick={() => toggle(k)}><span><Icon name="alert" size={13} /></span>{k}<small>inactive</small></button>{/each}
      {#if !groups.length}<p>No email groups yet. <a href="/admin?tab=email-groups">Create one under Administration → Email groups</a>.</p>{/if}</div>
    {#if errs.email_groups}<span class="field-error">{errs.email_groups}</span>{/if}
    {#if (session.me?.streams?.length ?? 0) > 1}<p class="warn"><Icon name="alert" size={14} />A scheduled report covers every stream. Choose groups that may see all of them.</p>{/if}
  </section>

  <div class="end"><label class="field">Name<input value={name} oninput={(e) => { typed = !!e.currentTarget.value; f.name = e.currentTarget.value; }} maxlength="160" class:invalid={!!errs.name} />{#if errs.name}<span class="field-error">{errs.name}</span>{/if}</label>
    <label class="act"><span><b>{f.enabled ? 'Active' : 'Paused'}</b><small>{f.enabled ? 'Sent at the times above' : 'Kept, but not sent'}</small></span><span class="tg"><input type="checkbox" role="switch" bind:checked={f.enabled} /><i></i></span></label></div>
  {#if errs.all}<span class="field-error">{errs.all}</span>{/if}
  {#snippet footer()}
    <button class="btn" onclick={onclose}>Cancel</button>
    <button class="btn primary" disabled={busy || !ready} title={f.email_groups.length ? undefined : 'Choose who gets it'} onclick={save}>{busy ? 'Saving…' : f.id ? 'Save' : 'Create schedule'}</button>
  {/snippet}
</Modal>

<style>
  .sum { display: flex; align-items: center; gap: 14px; padding: 12px 16px; border-radius: 18px; background: var(--wash-2); } .mk { flex: none; display: grid; place-items: center; width: 42px; height: 42px; border-radius: 14px; color: var(--accent); background: color-mix(in srgb, var(--accent) 12%, transparent); transition: color .2s, background .2s; } .off .mk { color: var(--text-4); background: var(--wash); } .st { flex: 1; min-width: 0; display: flex; flex-direction: column; line-height: 1.4; } .st b { font-size: 17px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } .st small { color: var(--text-3); } .nx { flex: none; display: flex; gap: 8px; } .nx span { display: flex; flex-direction: column; justify-content: center; padding: 8px 14px; border-radius: 14px; background: var(--bg-elev); line-height: 1.3; white-space: nowrap; } .nx small { min-height: 15px; color: var(--text-4); font-size: 11px; } .nx b { font-weight: 620; color: var(--text-2); } .nx .first { background: var(--sel); } .nx .first b { color: var(--sel-fg); } .nx .first small { color: color-mix(in srgb, var(--sel-fg) 84%, transparent); } .off .nx .first { background: var(--wash); } .off .nx .first b { color: var(--text-2); } .off .nx .first small { color: var(--text-4); }
  .g { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.15fr); gap: 14px; margin-top: 14px; } section { display: flex; flex-direction: column; gap: 10px; min-width: 0; padding: 18px; border-radius: 20px; background: var(--wash-2); } h4 { display: flex; align-items: center; gap: 9px; margin: 0; font-size: var(--text-md); font-weight: 650; } h4:not(:first-child) { margin-top: 8px; } h4 em { padding: 2px 10px; border-radius: 999px; background: var(--wash); color: var(--text-3); font-style: normal; font-size: 11.5px; } p { margin: 0; color: var(--text-4); font-size: var(--text-md); }
  .list { flex: 1 1 280px; display: flex; flex-direction: column; gap: 2px; min-height: 0; max-height: 340px; margin: 0 -8px; overflow: auto; } .list button { flex: none; display: flex; align-items: center; gap: 12px; padding: 6px 8px; border: 0; border-radius: 12px; background: none; color: var(--text-1); font: inherit; text-align: left; cursor: pointer; transition: background .14s; } .list button:hover { background: var(--wash); } .list .on, .list .on:hover { background: var(--sel-row); } .ic { flex: none; display: grid; place-items: center; width: 30px; height: 30px; border-radius: 10px; background: var(--wash); color: var(--text-2); } .on .ic { background: var(--mark); color: var(--mark-fg); } .tx { min-width: 0; display: flex; flex-direction: column; line-height: 1.35; } .tx b { font-weight: 620; } .tx small { color: var(--text-4); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .cad { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; } .cad button { display: flex; flex-direction: column; gap: 2px; padding: 12px 14px; border: 0; border-radius: 15px; background: var(--bg-elev); color: var(--text-1); font: inherit; text-align: left; line-height: 1.35; cursor: pointer; transition: background .14s, color .14s, transform .14s; } .cad button:active { transform: scale(.97); } .cad b { font-weight: 640; } .cad small { color: var(--text-4); } .cad .on { background: var(--sel); color: var(--sel-fg); } .cad .on small { color: color-mix(in srgb, var(--sel-fg) 84%, transparent); }
  .days { display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); gap: 6px; } .days button { display: grid; place-items: center; height: 40px; padding: 0; border: 0; border-radius: 13px; background: var(--bg-elev); color: var(--text-2); font: inherit; font-weight: 600; cursor: pointer; transition: background .14s, color .14s; } .days.m button { height: 34px; border-radius: 11px; font-variant-numeric: tabular-nums; } .days button:hover { background: var(--wash); } .days .on, .days .on:hover { background: var(--sel); color: var(--sel-fg); }
  .time { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; } .time > button { height: 36px; padding: 0 10px; border: 0; border-radius: 12px; background: var(--bg-elev); color: var(--text-2); font: inherit; font-weight: 600; font-variant-numeric: tabular-nums; cursor: pointer; } .time > button:hover { background: var(--wash); } .time > .on, .time > .on:hover { background: var(--sel); color: var(--sel-fg); } .oth { width: 98px; }
  .to { margin-top: 14px; } .gs { display: flex; max-width: 320px; } .gs > :global(*) { flex: 1; } .grp { display: flex; flex-wrap: wrap; gap: 8px; max-height: 148px; overflow: auto; } .grp button { display: inline-flex; align-items: center; gap: 9px; padding: 5px 14px 5px 5px; border: 0; border-radius: 999px; background: var(--bg-elev); color: var(--text-2); font: inherit; font-weight: 600; cursor: pointer; transition: background .14s, color .14s; } .grp button > span { display: grid; place-items: center; width: 28px; height: 28px; border-radius: 50%; background: var(--wash); } .grp small { color: var(--text-4); font-weight: 600; } .grp .on { background: var(--sel); color: var(--sel-fg); } .grp .on > span { background: color-mix(in srgb, var(--sel-fg) 18%, transparent); } .grp .on small { color: color-mix(in srgb, var(--sel-fg) 84%, transparent); } .grp .gone { background: var(--error-soft); color: var(--error); } .grp .gone small { color: inherit; } .warn { display: flex; align-items: center; gap: 8px; color: var(--warning); }
  .end { display: grid; grid-template-columns: minmax(0, 1fr) 280px; gap: 14px; align-items: end; margin-top: 16px; } .act { display: flex; align-items: center; justify-content: space-between; gap: 14px; padding: 10px 16px; border-radius: 16px; background: var(--wash-2); cursor: pointer; line-height: 1.3; } .act b { display: block; font-weight: 620; } .act small { color: var(--text-4); } .tg { position: relative; flex: none; width: 38px; height: 22px; } .tg input { position: absolute; inset: 0; width: 100% !important; height: 100% !important; opacity: 0; cursor: pointer; } .tg i { position: absolute; inset: 0; border-radius: 999px; background: var(--border-3); pointer-events: none; transition: background .2s; } .tg i::after { content: ''; position: absolute; top: 3px; left: 3px; width: 16px; height: 16px; border-radius: 50%; background: #fff; transition: transform .22s cubic-bezier(.3, 1.4, .5, 1); } .tg input:checked + i { background: #1f9d6b; } .tg input:checked + i::after { transform: translateX(16px); } .tg input:focus-visible + i { outline: 2px solid var(--focus); outline-offset: 2px; }
  @media (max-width: 760px) { .g, .end { grid-template-columns: minmax(0, 1fr); } .sum { flex-wrap: wrap; } .st { flex-basis: calc(100% - 80px); } .nx { width: 100%; } .nx span { flex: 1; padding: 8px 10px; } .list { flex: none; max-height: 220px; } .cad button { padding: 10px; } .cad small { display: none; } .cad button { text-align: center; } }
</style>

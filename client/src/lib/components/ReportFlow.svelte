<script module lang="ts">
  /** One delivery of a report: sent now, or a schedule (id when editing one). */
  export interface FlowStart {
    mode: 'now' | 'schedule';
    id?: number; version?: number; name?: string; enabled?: boolean;
    template_id: number; crews: string[]; streams: string[];
    audiences: string[]; email_groups: string[];
    cadence: string; weekday: number | null; hour_local: number;
    days?: number[]; hours?: number[]; skip_empty?: boolean;
  }
</script>

<script lang="ts">
  // Send or schedule a report in four steps: which report and rows, who gets it, when, and a review of exactly
  // who gets what (each audience person only their own rows) with each person's email one click away.
  import FilterMenu from './FilterMenu.svelte';
  import Icon from './Icon.svelte';
  import Modal from './Modal.svelte';
  import SearchBox from './SearchBox.svelte';
  import Select from './Select.svelte';
  import { api, ApiError } from '$lib/api';
  import { NO_CREW, crewsInStreams, type CrewChoice } from '$lib/crews.svelte';
  import { daysOf, hhmm, hoursOf, nextRuns, ordinal, runAt, WEEKDAYS, whenText } from '$lib/schedule';
  import { toast } from '$lib/toast.svelte';

  interface Tmpl { id: number; name: string; description: string | null; definition?: { kind?: string } }
  interface Group { group_key: string; name: string; member_count: number }
  interface Delivery { email: string; name: string; via: 'group' | 'audience'; scope: string; rows: number; roles: string[] }
  interface Look {
    total: number; crew_options?: string[]; crew_choices?: CrewChoice[]; stream_options?: { value: string; label: string }[]; pick_stream?: boolean;
    audiences?: { key: string; label: string; scope: string }[];
    deliveries?: Delivery[]; gaps?: string[]; recipient_count?: number;
    email: { subject: string; html: string; text: string };
  }

  let { start, templates, groups, icon, onclose, ondone }: {
    start: FlowStart; templates: Tmpl[]; groups: Group[]; icon: (id: number) => string; onclose: () => void; ondone: () => void;
  } = $props();

  // svelte-ignore state_referenced_locally
  let f = $state<FlowStart>({ ...start, crews: [...start.crews], streams: [...start.streams], audiences: [...start.audiences], email_groups: [...start.email_groups], enabled: start.enabled ?? true,
    days: daysOf(start), hours: hoursOf(start), skip_empty: start.skip_empty ?? true });
  const STEPS = ['Report', 'Who', 'When', 'Review'] as const;
  let step = $state(0);
  let busy = $state(false);
  let errs = $state<Record<string, string>>({});

  const tmpl = $derived(templates.find((t) => t.id === f.template_id));
  const isWork = $derived(tmpl?.definition?.kind === 'work');
  const AUD_ICON: Record<string, string> = { crew_leads: 'layers', risk_leads: 'shield', stream_leads: 'flag', risk_team: 'team', swci_leads: 'user' };

  // ── step 1: the report and its rows ──
  let q = $state('');
  const found = $derived.by(() => { const w = q.trim().toLowerCase(); return templates.filter((t) => !w || `${t.name} ${t.description ?? ''}`.toLowerCase().includes(w)); });
  let look = $state<Look | null>(null);
  let seq = 0;
  async function loadLook() {
    const n = ++seq, t = f.template_id;
    const qs = new URLSearchParams();
    if (isWork && f.crews.length) qs.set('crews', f.crews.join(','));
    if (isWork && f.streams.length) qs.set('streams', f.streams.join(','));
    try { const r = await api.get<Look>(`/api/v1/reports/templates/${t}/preview?limit=1${qs.size ? '&' + qs : ''}`); if (n === seq) look = r; }
    catch { if (n === seq) look = null; }
  }
  $effect(() => { void f.template_id; void f.crews; void f.streams; loadLook(); });
  // Admins choose a stream, then its crews; everyone else just the crews of their own streams.
  const pickStream = $derived(!!look?.pick_stream);
  const streamOpts = $derived(look?.stream_options ?? []);
  const showCrews = $derived(!pickStream || f.streams.length > 0 || streamOpts.length === 1);
  const crewOpts = $derived(crewsInStreams(look?.crew_choices ?? [], f.streams, (id) => streamOpts.find((o) => o.value === id)?.label ?? id));
  function pickStreams(v: string[]) {
    f.streams = v;
    const ok = new Set(crewsInStreams(look?.crew_choices ?? [], v, (x) => x).map((o) => o.value));
    if (look?.crew_choices) f.crews = !v.length && streamOpts.length > 1 ? [] : f.crews.filter((c) => ok.has(c));
  }
  // A new delivery can carry several reports: one send or one schedule each, same people, rows and times.
  // f.template_id is the lead (the first work report if any): it drives the row filters, audiences and review.
  // svelte-ignore state_referenced_locally
  let picked = $state<number[]>(start.template_id ? [start.template_id] : []);
  const multi = $derived(!f.id);
  const kindOf = (id: number) => templates.find((t) => t.id === id)?.definition?.kind;
  const chosen = $derived(picked.map((id) => templates.find((t) => t.id === id)).filter((t): t is Tmpl => !!t));
  const plain = $derived(chosen.filter((t) => t.definition?.kind !== 'work'));
  function pickTemplate(id: number) {
    if (!multi) {
      if (id === f.template_id) return;
      picked = [id];
    } else if (picked.includes(id)) {
      if (picked.length === 1) return;
      picked = picked.filter((x) => x !== id);
    } else picked = [...picked, id];
    setLead();
  }
  function setLead() {
    const lead = picked.find((x) => kindOf(x) === 'work') ?? picked[0];
    if (lead !== f.template_id) {
      if (kindOf(lead) !== 'work' || kindOf(f.template_id) !== 'work') { f.crews = []; f.streams = []; }
      f.template_id = lead;
    }
    if (kindOf(lead) !== 'work') f.audiences = [];
    errs = {};
  }
  const only = (id: number) => { picked = [id]; setLead(); };

  // ── step 2: who ──
  const audiences = $derived(look?.audiences ?? []);
  let gq = $state('');
  const lists = $derived.by(() => { const w = gq.trim().toLowerCase(); return groups.filter((g) => !w || g.name.toLowerCase().includes(w)); });
  const gone = $derived(f.email_groups.filter((k) => !groups.some((g) => g.group_key === k)));
  const toggleAud = (k: string) => { f.audiences = f.audiences.includes(k) ? f.audiences.filter((x) => x !== k) : [...f.audiences, k]; errs = {}; };
  const toggleGroup = (k: string) => { f.email_groups = f.email_groups.includes(k) ? f.email_groups.filter((x) => x !== k) : [...f.email_groups, k]; errs = {}; };
  const anyone = $derived(f.email_groups.length > 0 || (isWork && f.audiences.length > 0));

  // ── step 3: when ──
  const CAD = [['daily', 'Daily', 'Every day'], ['weekly', 'Weekly', 'Days of the week'], ['monthly', 'Monthly', 'Days of the month']] as const;
  const TIMES = [7, 8, 9, 12, 17];
  // Several days and several times: each a toggle; at least one of each stays on.
  function cadence(c: string) {
    if (c === f.cadence) return;
    f.cadence = c;
    f.days = c === 'daily' ? [] : c === 'weekly' ? ((f.days ?? []).filter((d) => d <= 6).length ? (f.days ?? []).filter((d) => d <= 6) : [0]) : [1];
    errs = {};
  }
  const toggleDay = (d: number) => { const ds = f.days ?? []; f.days = ds.includes(d) ? (ds.length > 1 ? ds.filter((x) => x !== d) : ds) : [...ds, d].sort((a, b) => a - b); errs = {}; };
  const toggleHour = (h: number) => { const hs = f.hours ?? []; f.hours = hs.includes(h) ? (hs.length > 1 ? hs.filter((x) => x !== h) : hs) : [...hs, h].sort((a, b) => a - b); errs = {}; };
  const times = $derived([...new Set([...TIMES, ...(f.hours ?? [])])].sort((a, b) => a - b));
  const when = $derived({ cadence: f.cadence, weekday: f.days?.[0] ?? null, hour_local: f.hours?.[0] ?? 8, days: f.days, hours: f.hours });
  const runs = $derived(nextRuns(when));
  const cadText = $derived(`${f.cadence === 'weekly' ? `every ${(f.days ?? []).map((d) => WEEKDAYS[d].slice(0, 3)).join(', ')}` : f.cadence === 'monthly' ? `the ${(f.days ?? []).map(ordinal).join(', ')} of the month` : 'daily'}${(f.hours?.length ?? 0) > 1 ? `, ${f.hours!.length} times a day` : ''}`);
  const auto = $derived(tmpl ? `${tmpl.name}, ${cadText}` : '');
  // svelte-ignore state_referenced_locally
  let typed = $state(!!start.name);
  const name = $derived(typed ? f.name ?? '' : auto);
  // Reports that can go to the chosen people: report-as-is ones only reach email groups.
  const targets = $derived(chosen.filter((t) => t.definition?.kind === 'work' ? f.audiences.length > 0 || f.email_groups.length > 0 : f.email_groups.length > 0));
  const left = $derived(chosen.filter((t) => !targets.includes(t)));
  const many = $derived(targets.length > 1);
  const nameFor = (t: Tmpl) => !many ? name.trim() : typed && f.name?.trim() ? `${f.name.trim()} · ${t.name}` : `${t.name}, ${cadText}`;
  const bodyFor = (t: Tmpl) => ({ email_groups: f.email_groups, ...(t.definition?.kind === 'work' ? { audiences: f.audiences, crews: f.crews, streams: f.streams } : {}) });

  // ── step 4: review ──
  let review = $state<Look | null>(null);
  let reviewErr = $state('');
  let who = $state<string | null>(null);
  let mail = $state<Look['email'] | null>(null);
  const body = () => ({ email_groups: f.email_groups, ...(isWork ? { audiences: f.audiences, crews: f.crews, streams: f.streams } : {}) });
  // Nothing in the report right now: with skip on, a send now sends nothing (a schedule skips such runs).
  const blank = $derived(!!review && review.total === 0);
  const holds = $derived(blank && !!f.skip_empty);
  async function loadReview() {
    review = null; reviewErr = ''; who = null; mail = null;
    try {
      review = await api.post<Look>(`/api/v1/reports/templates/${f.template_id}/email-preview`, body());
      const first = review.deliveries?.[0]?.email ?? null;
      if (first) await openPerson(first); else mail = review.email;
    } catch (e) { reviewErr = e instanceof ApiError ? e.message : String(e); }
  }
  async function openPerson(email: string) {
    who = email;
    try { mail = (await api.post<Look>(`/api/v1/reports/templates/${f.template_id}/email-preview`, { ...body(), person: email })).email; }
    catch (e) { toast(e instanceof ApiError ? e.message : String(e), 'error'); }
  }
  const people = $derived(review?.deliveries ?? []);
  const viaAudience = $derived(people.filter((d) => d.via === 'audience').length);

  const canNext = $derived(step === 0 ? !!tmpl : step === 1 ? anyone : step === 2 ? f.mode === 'now' || !!name.trim() : true);
  function go(n: number) {
    if (n > step && !canNext) return;
    step = Math.max(0, Math.min(3, n));
    if (step === 3) loadReview();
  }

  async function finish(dry = false) {
    busy = true; errs = {};
    try {
      if (many && !f.id) {
        let ok = 0, emails = 0, skipped = 0;
        const failed: string[] = [];
        for (const t of targets) {
          try {
            if (f.mode === 'now') {
              const r = await api.post<{ status: string; recipient_count: number }>(`/api/v1/reports/templates/${t.id}/send`, { ...bodyFor(t), dry_run: dry, skip_empty: f.skip_empty });
              if (r.status === 'skipped') skipped++; else { ok++; emails += r.recipient_count; }
            } else {
              await api.post('/api/v1/reports/schedules', { template_id: t.id, name: nameFor(t), cadence: f.cadence, days: f.cadence === 'daily' ? [] : f.days, hours: f.hours,
                skip_empty: f.skip_empty, audiences: [], crews: [], streams: [], ...bodyFor(t), enabled: f.enabled });
              ok++;
            }
          } catch (e) { failed.push(`${t.name}: ${e instanceof ApiError ? Object.values(e.fieldErrors)[0] ?? e.message : String(e)}`); }
        }
        const n = (k: number, w: string) => `${k} ${w}${k === 1 ? '' : 's'}`;
        const msg = f.mode === 'now'
          ? `${dry ? 'Dry run' : 'Sent'}: ${n(ok, 'report')}, ${n(emails, 'email')}${dry ? ' would go out' : ''}${skipped ? ` · ${skipped} with nothing to report` : ''}`
          : `${n(ok, 'schedule')} created${f.enabled && ok ? ` · next ${runAt(runs[0])}` : f.enabled ? '' : ', paused'}`;
        if (failed.length) toast(`${msg}. Not done: ${failed.join('; ')}`, 'error', 8000); else toast(msg, 'ok', 4000);
        if (ok && !dry) ondone();
      } else if (f.mode === 'now') {
        const r = await api.post<{ status: string; recipient_count: number }>(`/api/v1/reports/templates/${f.template_id}/send`, { ...body(), dry_run: dry, skip_empty: f.skip_empty });
        if (r.status === 'skipped') { toast('Nothing to report: not sent', 'info', 4000); return; }
        toast(dry ? `Dry run: ${r.recipient_count} ${r.recipient_count === 1 ? 'email' : 'emails'} would go out` : `Sent: ${r.recipient_count} ${r.recipient_count === 1 ? 'email' : 'emails'}`, 'ok', 4000);
        if (!dry) ondone();
      } else {
        const s = { template_id: f.template_id, name: name.trim(), cadence: f.cadence, days: f.cadence === 'daily' ? [] : f.days, hours: f.hours, skip_empty: f.skip_empty,
          email_groups: f.email_groups, audiences: isWork ? f.audiences : [], crews: isWork ? f.crews : [], streams: isWork ? f.streams : [], enabled: f.enabled };
        if (f.id) await api.patch(`/api/v1/reports/schedules/${f.id}`, { ...s, version: f.version });
        else await api.post('/api/v1/reports/schedules', s);
        toast(f.id ? 'Schedule saved' : f.enabled ? `Scheduled · next ${runAt(runs[0])}` : 'Schedule saved, paused', 'ok', 4000);
        ondone();
      }
    } catch (e) {
      if (e instanceof ApiError) { errs = e.fieldErrors; toast(Object.values(e.fieldErrors)[0] ?? e.message, 'error', 6000); }
      else toast(String(e), 'error', 6000);
    } finally { busy = false; }
  }

  const whoText = $derived([...f.audiences.map((k) => audiences.find((a) => a.key === k)?.label ?? k), ...f.email_groups.map((k) => groups.find((g) => g.group_key === k)?.name ?? k)].join(', '));
  const rowsText = $derived([f.crews.length ? f.crews.map((c) => (c === NO_CREW ? 'no crew' : c)).join(', ') : '', pickStream && f.streams.length ? f.streams.map((x) => streamOpts.find((o) => o.value === x)?.label ?? x).join(', ') : ''].filter(Boolean).join(' · '));
</script>

<Modal title={f.mode === 'now' ? (picked.length > 1 ? `Send ${picked.length} reports` : 'Send a report') : f.id ? 'Edit schedule' : picked.length > 1 ? `Schedule ${picked.length} reports` : 'Schedule a report'} {onclose} width={920}>
  <ol class="steps" aria-label="Steps">
    {#each STEPS as s, i}<li><button type="button" class:on={step === i} class:done={i < step} aria-current={step === i ? 'step' : undefined} disabled={i > step && !canNext} onclick={() => go(i)}>
      <span class="n">{#if i < step}<Icon name="check" size={12} />{:else}{i + 1}{/if}</span><span class="l"><b>{s}</b><small>{i === 0 ? (picked.length > 1 ? `${picked.length} reports` : tmpl?.name ?? 'Choose') : i === 1 ? whoText || 'Nobody yet' : i === 2 ? (f.mode === 'now' ? 'Now' : whenText(when)) : 'Check, then go'}</small></span></button></li>{/each}
  </ol>

  <div class="body">
    {#if step === 0}
      <div class="two">
        <section>
          <h4>{multi ? 'Reports' : 'Report'}{#if multi}<small>{picked.length > 1 ? `${picked.length} chosen · one ${f.mode === 'now' ? 'send' : 'schedule'} each` : 'tick as many as you like'}</small>{/if}
            {#if multi && picked.length > 1}<button class="lk end" onclick={() => only(f.template_id)}>Just one</button>{/if}</h4>
          {#if templates.length > 8}<SearchBox size="sm" bind:value={q} placeholder="Find a report…" ariaLabel="Find a report" />{/if}
          {#if multi}
            <div class="list" role="group" aria-label="Reports">{#each found as t (t.id)}{@const on = picked.includes(t.id)}<button type="button" role="checkbox" aria-checked={on} class:on onclick={() => pickTemplate(t.id)}><span class="cb" class:on><Icon name="check" size={11} /></span><span class="ic"><Icon name={icon(t.id)} size={13} /></span><span class="tx"><b>{t.name}</b>{#if t.description}<small>{t.description}</small>{/if}</span>{#if on && picked.length > 1 && t.id === f.template_id}<span class="ld" title="Its rows, people and email are shown in the next steps">preview</span>{/if}</button>{:else}<p class="hint">Nothing matches</p>{/each}</div>
          {:else}
            <div class="list" role="radiogroup" aria-label="Report">{#each found as t (t.id)}{@const on = t.id === f.template_id}<button type="button" role="radio" aria-checked={on} class:on onclick={() => pickTemplate(t.id)}><span class="ic"><Icon name={on ? 'check' : icon(t.id)} size={13} /></span><span class="tx"><b>{t.name}</b>{#if t.description}<small>{t.description}</small>{/if}</span></button>{:else}<p class="hint">Nothing matches</p>{/each}</div>
          {/if}
        </section>
        <section>
          <h4>Which rows</h4>
          {#if isWork}
            <p class="hint">{pickStream ? (showCrews ? 'Everyone it goes to gets only these crews. None chosen: the whole stream.' : 'Pick a stream to choose its crews. None: every stream.') : 'Only your streams. Pick crews, or none for all of them.'}</p>
            {#if pickStream && (streamOpts.length > 1 || f.streams.length)}<div class="flt">
              <FilterMenu label="Stream" selected={f.streams} options={streamOpts} onchange={pickStreams} />
              {#if f.streams.length}<button class="btn ghost sm" onclick={() => pickStreams([])}>Clear</button>{/if}
            </div>{/if}
            {#if showCrews && (crewOpts.length || f.crews.length)}
              {@const stale = f.crews.filter((c) => !crewOpts.some((o) => o.value === c))}
              <div class="ch">
                <div class="chh"><b>Crews{#if pickStream && f.streams.length === 1} in {streamOpts.find((o) => o.value === f.streams[0])?.label}{/if}</b>
                  <small>{f.crews.length ? `${f.crews.length} of ${crewOpts.length} chosen` : `all ${crewOpts.length}`}</small>
                  <span class="spacer"></span>
                  {#if f.crews.length}<button class="lk" onclick={() => (f.crews = [])}>All crews</button>{/if}</div>
                <div class="chips" role="group" aria-label="Crews">
                  {#each crewOpts as o (o.value)}{@const on = f.crews.includes(o.value)}
                    <button type="button" class="chip" class:on class:none={o.value === NO_CREW} aria-pressed={on} onclick={() => (f.crews = on ? f.crews.filter((c) => c !== o.value) : [...f.crews, o.value])}>
                      <span class="cb" class:on><Icon name="check" size={10} /></span>{o.label}</button>
                  {/each}
                  {#each stale as c (c)}<button type="button" class="chip on gone" title="No longer one of your crews" onclick={() => (f.crews = f.crews.filter((x) => x !== c))}><Icon name="x" size={11} />{c}</button>{/each}
                </div>
              </div>
            {/if}
          {:else}<p class="hint">This report is sent as it is.</p>{/if}
          {#if isWork && plain.length}<p class="hint">{plain.map((t) => t.name).join(', ')} {plain.length === 1 ? 'is' : 'are'} sent as {plain.length === 1 ? 'it is' : 'they are'}, without these filters.</p>{/if}
          <div class="big"><b>{look ? look.total : '…'}</b><span>{look?.total === 1 ? 'row' : 'rows'} in {picked.length > 1 ? tmpl?.name ?? 'the report' : 'the report'}{rowsText ? `, ${rowsText}` : ''}</span></div>
        </section>
      </div>

    {:else if step === 1}
      <section>
        <h4>Audiences <small>each person gets only the rows they look after</small></h4>
        {#if isWork}
          <div class="aud">{#each audiences as a (a.key)}{@const on = f.audiences.includes(a.key)}<button type="button" class:on aria-pressed={on} onclick={() => toggleAud(a.key)}>
            <span class="ai"><Icon name={on ? 'check' : AUD_ICON[a.key] ?? 'user'} size={16} /></span><span class="at"><b>{a.label}</b><small>{a.scope}</small></span></button>{/each}</div>
        {:else}<p class="hint">Only work reports go to audiences. Choose email groups below.</p>{/if}
      </section>
      <section class="mt">
        <h4>Email groups <small>get the whole report{rowsText ? ` (${rowsText})` : ''}</small></h4>
        {#if groups.length > 10}<div class="gs"><SearchBox size="sm" bind:value={gq} placeholder="Find an email group…" ariaLabel="Find an email group" /></div>{/if}
        <div class="grp">{#each lists as g (g.group_key)}{@const on = f.email_groups.includes(g.group_key)}<button type="button" aria-pressed={on} class:on onclick={() => toggleGroup(g.group_key)}><span><Icon name={on ? 'check' : 'inbox'} size={13} /></span>{g.name}<small>{g.member_count}</small></button>{/each}
          {#each gone as k (k)}<button type="button" class="on gone" title="This group is no longer active" onclick={() => toggleGroup(k)}><span><Icon name="alert" size={13} /></span>{k}<small>inactive</small></button>{/each}
          {#if !groups.length}<p class="hint">No email groups yet. <a href="/admin?tab=email-groups">Create one under Administration → Email groups</a>.</p>{/if}</div>
        {#if errs.email_groups || errs.audiences}<span class="field-error">{errs.email_groups || errs.audiences}</span>{/if}
        {#if left.length && anyone}<p class="warnline"><Icon name="alert" size={13} />{left.map((t) => t.name).join(', ')} only {left.length === 1 ? 'goes' : 'go'} to email groups: choose one, or {left.length === 1 ? 'it is' : 'they are'} left out.</p>{/if}
      </section>

    {:else if step === 2}
      <div class="mode" role="radiogroup" aria-label="When">
        <button type="button" role="radio" aria-checked={f.mode === 'now'} class:on={f.mode === 'now'} disabled={!!f.id} onclick={() => (f.mode = 'now')}><Icon name="send" size={17} /><span><b>Send now</b><small>Once, straight away</small></span></button>
        <button type="button" role="radio" aria-checked={f.mode === 'schedule'} class:on={f.mode === 'schedule'} onclick={() => (f.mode = 'schedule')}><Icon name="clock" size={17} /><span><b>On a schedule</b><small>Several days and times if you like</small></span></button>
      </div>
      <label class="act skip"><span><b>Skip when there's nothing to report</b><small>{f.skip_empty ? 'No rows, no email: the run is logged as skipped' : 'Sent even when the report is empty'}</small></span><span class="tg"><input type="checkbox" role="switch" bind:checked={f.skip_empty} /><i></i></span></label>
      {#if f.mode === 'schedule'}
        <div class="two mt">
          <section>
            <h4>How often</h4>
            <div class="cad" role="radiogroup" aria-label="How often">{#each CAD as [k, label, what]}<button type="button" role="radio" aria-checked={f.cadence === k} class:on={f.cadence === k} onclick={() => cadence(k)}><b>{label}</b><small>{what}</small></button>{/each}</div>
            {#if f.cadence === 'weekly'}<div class="dh"><span class="hint">On</span><span class="spacer"></span><button class="lk" onclick={() => (f.days = [0, 1, 2, 3, 4])}>Weekdays</button><button class="lk" onclick={() => (f.days = [0])}>Mondays</button></div>
              <div class="days" role="group" aria-label="Days of the week">{#each WEEKDAYS as d, i}{@const on = (f.days ?? []).includes(i)}<button type="button" aria-pressed={on} aria-label={d} class:on onclick={() => toggleDay(i)}>{d.slice(0, 3)}</button>{/each}</div>
            {:else if f.cadence === 'monthly'}<div class="days m" role="group" aria-label="Days of the month">{#each Array.from({ length: 31 }, (_, i) => i + 1) as d}{@const on = (f.days ?? []).includes(d)}<button type="button" aria-pressed={on} class:on onclick={() => toggleDay(d)}>{d}</button>{/each}</div>
              {#if (f.days ?? []).some((d) => d > 28)}<p class="hint">In shorter months those go out on the last day.</p>{/if}{/if}
            {#if errs.days}<span class="field-error">{errs.days}</span>{/if}
            <h4 class="mt">At <small>pick as many times as you like</small></h4>
            <div class="time">{#each times as h}{@const on = (f.hours ?? []).includes(h)}<button type="button" aria-pressed={on} class:on onclick={() => toggleHour(h)}>{hhmm(h)}</button>{/each}
              <div class="oth"><Select size="sm" value={null} placeholder="Add…" label="Add a time" onchange={(v) => { if (v != null && !(f.hours ?? []).includes(Number(v))) toggleHour(Number(v)); }} options={Array.from({ length: 24 }, (_, h) => ({ value: String(h), label: hhmm(h) })).filter((o) => !(f.hours ?? []).includes(Number(o.value)))} /></div></div>
            {#if errs.hours}<span class="field-error">{errs.hours}</span>{/if}
            <p class="hint">{whenText(when)}. Server time, sent by the server's hourly report job.</p>
          </section>
          <section>
            <h4>Name{#if many}<small>{typed && f.name?.trim() ? `shared start, then the report: “${nameFor(targets[0])}”` : `one per report: “${nameFor(targets[0])}”`}</small>{/if}</h4>
            <input value={many && !typed ? '' : name} placeholder={many ? 'Optional shared start, e.g. Monday pack' : ''} oninput={(e) => { typed = !!e.currentTarget.value; f.name = e.currentTarget.value; }} maxlength="160" class:invalid={!!errs.name} aria-label="Schedule name" />
            {#if errs.name}<span class="field-error">{errs.name}</span>{/if}
            <label class="act"><span><b>{f.enabled ? 'Active' : 'Paused'}</b><small>{f.enabled ? 'Sent at the times on the left' : 'Kept, but not sent'}</small></span><span class="tg"><input type="checkbox" role="switch" bind:checked={f.enabled} /><i></i></span></label>
            {#if f.enabled}<div class="next">{#each runs as d, i}<span class:first={i === 0}><small>{i === 0 ? 'Next' : i === 1 ? 'Then' : ''}</small><b>{runAt(d)}</b></span>{/each}</div>{/if}
          </section>
        </div>
      {/if}

    {:else}
      {#if reviewErr}<div class="empty"><strong>Couldn't build the review</strong>{reviewErr}<br /><br /><button class="btn sm" onclick={loadReview}>Retry</button></div>
      {:else if !review}<div class="skeleton" style="height:380px"></div>
      {:else}
        <div class="sum">
          <span class="mk"><Icon name={tmpl ? icon(tmpl.id) : 'layers'} size={19} /></span>
          <div class="st"><b>{tmpl?.name}{#if many}<span class="also"> + {targets.filter((t) => t.id !== tmpl?.id).map((t) => t.name).join(', ')}</span>{/if}</b><small>{f.mode === 'now' ? 'Now' : `${whenText(when)}${f.enabled ? '' : ', paused'}`} · {review.recipient_count} {review.recipient_count === 1 ? 'email' : 'emails'}{viaAudience ? `, ${viaAudience} cut to the person` : ''}{rowsText ? ` · only ${rowsText}` : ''}</small></div>
        </div>
        {#if many}<div class="gaps calm"><Icon name="layers" size={14} /><span><b>{targets.length} reports, the same people and times</b><span>The people and email below are for {tmpl?.name}. {f.mode === 'now' ? 'Each report goes out as its own email.' : 'Each report becomes its own schedule, so you can pause or change one without the others.'}{left.length ? ` Left out (no email group): ${left.map((t) => t.name).join(', ')}.` : ''}</span></span></div>{/if}
        {#if blank}<div class="gaps calm"><Icon name="check" size={14} /><span><b>Nothing to report right now</b><span>{f.skip_empty ? (f.mode === 'now' ? 'Nothing will be sent. To send it empty anyway, switch off the skip on the When step.' : 'Runs with nothing to report send nothing and are logged as skipped.') : 'It will be sent empty.'}</span></span></div>{/if}
        {#if review.gaps?.length}<div class="gaps"><Icon name="alert" size={14} /><span><b>Not reached</b>{#each review.gaps as g}<span>{g}</span>{/each}</span></div>{/if}
        <div class="rv">
          <div class="ppl" role="listbox" aria-label="Who gets it">
            {#each people as d (d.email)}<button type="button" role="option" aria-selected={who === d.email} class:on={who === d.email} onclick={() => openPerson(d.email)}>
              <span class="av" class:g={d.via === 'group'}>{#if d.via === 'group'}<Icon name="inbox" size={13} />{:else}{d.name.split(/\s+/).map((x) => x[0]).slice(0, 2).join('').toUpperCase()}{/if}</span>
              <span class="pt"><b>{d.name}</b><small>{d.via === 'group' ? 'Email group' : d.roles.join(', ')} · {d.scope}</small></span><span class="rc">{d.rows}</span></button>
            {:else}<p class="hint pad">{blank ? 'Nobody: there is nothing to report at the moment.' : 'Nobody would get anything. Go back and choose who gets it.'}</p>{/each}
          </div>
          <div class="mail">
            {#if mail}<div class="subj"><span>Subject</span><b>{mail.subject}</b></div>{#key mail.html}<iframe title="Email preview" sandbox="" srcdoc={mail.html}></iframe>{/key}{/if}
          </div>
        </div>
      {/if}
    {/if}
  </div>

  {#snippet footer()}
    {#if step > 0}<button class="btn" onclick={() => go(step - 1)}><Icon name="arrowLeft" size={13} />Back</button>{/if}
    <span class="spacer"></span>
    <button class="btn ghost" onclick={onclose}>Cancel</button>
    {#if step < 3}<button class="btn primary" disabled={!canNext} onclick={() => go(step + 1)}>{step === 2 ? 'Review' : 'Next'}<Icon name="chevronRight" size={13} /></button>
    {:else if f.mode === 'now'}
      <button class="btn" disabled={busy || (!many && (!people.length || holds))} onclick={() => finish(true)}>Dry run</button>
      <button class="btn primary" disabled={busy || (!many && (!people.length || holds))} onclick={() => finish(false)}><Icon name="send" size={13} />{busy ? 'Sending…' : many ? `Send ${targets.length} reports` : holds ? 'Nothing to send' : `Send ${review?.recipient_count ?? ''} ${review?.recipient_count === 1 ? 'email' : 'emails'}`}</button>
    {:else}<button class="btn primary" disabled={busy || (!many && !people.length)} onclick={() => finish()}><Icon name="check" size={13} />{busy ? 'Saving…' : f.id ? 'Save schedule' : many ? `Create ${targets.length} schedules` : 'Create schedule'}</button>{/if}
  {/snippet}
</Modal>

<style>
  .steps { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 6px; margin: 0 0 14px; padding: 0; list-style: none; }
  .steps button { width: 100%; display: flex; align-items: center; gap: 10px; padding: 8px 10px; border: 0; border-radius: 12px; background: var(--wash-2); color: var(--text-2); font: inherit; text-align: left; cursor: pointer; transition: background .14s; }
  .steps button:disabled { cursor: default; opacity: .6; } .steps button:hover:not(:disabled) { background: var(--wash); }
  .steps .n { flex: none; display: grid; place-items: center; width: 24px; height: 24px; border-radius: 50%; background: var(--bg-elev); font-size: 12px; font-weight: 700; color: var(--text-3); }
  .steps .l { min-width: 0; display: flex; flex-direction: column; line-height: 1.3; } .steps b { font-weight: 640; } .steps small { color: var(--text-4); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .steps .on, .steps .on:hover { background: var(--sel); color: var(--sel-fg); } .steps .on .n { background: var(--mark); color: var(--mark-fg); } .steps .on small { color: color-mix(in srgb, var(--sel-fg) 80%, transparent); }
  .steps .done .n { background: #1f9d6b; color: #fff; }
  .body { min-height: 420px; }
  .two { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 12px; }
  section { display: flex; flex-direction: column; gap: 10px; min-width: 0; padding: 16px; border-radius: 16px; background: var(--wash-2); }
  .mt { margin-top: 12px; } h4.mt { margin-top: 6px; }
  h4 { display: flex; align-items: baseline; gap: 8px; margin: 0; font-size: var(--text-md); font-weight: 650; } h4 small { color: var(--text-4); font-weight: 500; }
  .hint { margin: 0; color: var(--text-4); font-size: var(--text-md); } .pad { padding: 14px; }
  .list { display: flex; flex-direction: column; gap: 2px; max-height: 360px; margin: 0 -8px; overflow: auto; }
  .list button { flex: none; display: flex; align-items: center; gap: 12px; padding: 6px 8px; border: 0; border-radius: 10px; background: none; color: var(--text-1); font: inherit; text-align: left; cursor: pointer; transition: background .14s; }
  .list button:hover { background: var(--wash); } .list .on, .list .on:hover { background: var(--sel-row); }
  .ic { flex: none; display: grid; place-items: center; width: 28px; height: 28px; border-radius: 9px; background: var(--wash); color: var(--text-2); } .on .ic { background: var(--mark); color: var(--mark-fg); }
  .tx { min-width: 0; display: flex; flex-direction: column; line-height: 1.35; } .tx b { font-weight: 620; } .tx small { color: var(--text-4); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .flt { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
  .big { display: flex; align-items: baseline; gap: 10px; margin-top: auto; padding: 14px 16px; border-radius: 12px; background: var(--bg-elev); }
  .big b { font-family: var(--font-display); font-size: 30px; letter-spacing: -.03em; font-variant-numeric: tabular-nums; } .big span { color: var(--text-3); }
  .aud { display: grid; grid-template-columns: repeat(auto-fill, minmax(190px, 1fr)); gap: 8px; }
  .aud button { display: flex; align-items: center; gap: 11px; padding: 11px 12px; border: 0; border-radius: 12px; background: var(--bg-elev); color: var(--text-1); font: inherit; text-align: left; cursor: pointer; transition: background .14s, transform .14s; }
  .aud button:active { transform: scale(.98); } .aud button:hover { background: var(--wash); }
  .ai { flex: none; display: grid; place-items: center; width: 32px; height: 32px; border-radius: 10px; background: var(--wash); color: var(--text-2); }
  .at { min-width: 0; display: flex; flex-direction: column; line-height: 1.3; } .at b { font-weight: 640; } .at small { color: var(--text-4); }
  .aud .on, .aud .on:hover { background: var(--sel); color: var(--sel-fg); } .aud .on .ai { background: var(--mark); color: var(--mark-fg); } .aud .on small { color: color-mix(in srgb, var(--sel-fg) 80%, transparent); }
  .gs { display: flex; max-width: 320px; } .gs > :global(*) { flex: 1; }
  .grp { display: flex; flex-wrap: wrap; gap: 8px; max-height: 148px; overflow: auto; }
  .grp button { display: inline-flex; align-items: center; gap: 9px; padding: 4px 13px 4px 4px; border: 0; border-radius: 999px; background: var(--bg-elev); color: var(--text-2); font: inherit; font-weight: 600; cursor: pointer; transition: background .14s, color .14s; }
  .grp button > span { display: grid; place-items: center; width: 26px; height: 26px; border-radius: 50%; background: var(--wash); } .grp small { color: var(--text-4); font-weight: 600; }
  .grp .on { background: var(--sel); color: var(--sel-fg); } .grp .on > span { background: color-mix(in srgb, var(--sel-fg) 18%, transparent); } .grp .on small { color: color-mix(in srgb, var(--sel-fg) 84%, transparent); }
  .grp .gone { background: var(--error-soft); color: var(--error); } .grp .gone small { color: inherit; }
  .mode { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
  .mode button { display: flex; align-items: center; gap: 12px; padding: 14px 16px; border: 0; border-radius: 14px; background: var(--wash-2); color: var(--text-1); font: inherit; text-align: left; cursor: pointer; transition: background .14s; }
  .mode button:disabled { opacity: .5; cursor: not-allowed; } .mode button span { display: flex; flex-direction: column; line-height: 1.35; } .mode b { font-weight: 640; } .mode small { color: var(--text-4); }
  .mode .on { background: var(--sel); color: var(--sel-fg); } .mode .on small { color: color-mix(in srgb, var(--sel-fg) 80%, transparent); }
  .cad { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; }
  .cad button { display: flex; flex-direction: column; gap: 2px; padding: 10px 12px; border: 0; border-radius: 12px; background: var(--bg-elev); color: var(--text-1); font: inherit; text-align: left; line-height: 1.35; cursor: pointer; } .cad b { font-weight: 640; } .cad small { color: var(--text-4); }
  .cad .on { background: var(--sel); color: var(--sel-fg); } .cad .on small { color: color-mix(in srgb, var(--sel-fg) 84%, transparent); }
  .days { display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); gap: 6px; }
  .days button { display: grid; place-items: center; height: 34px; padding: 0; border: 0; border-radius: 10px; background: var(--bg-elev); color: var(--text-2); font: inherit; font-weight: 600; cursor: pointer; } .days.m button { height: 30px; font-variant-numeric: tabular-nums; }
  .days .on { background: var(--sel); color: var(--sel-fg); }
  .time { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
  .time > button { height: 30px; padding: 0 10px; border: 0; border-radius: 10px; background: var(--bg-elev); color: var(--text-2); font: inherit; font-weight: 600; font-variant-numeric: tabular-nums; cursor: pointer; }
  .time > .on { background: var(--sel); color: var(--sel-fg); } .oth { width: 98px; }
  input[aria-label='Schedule name'] { width: 100%; }
  .act { display: flex; align-items: center; justify-content: space-between; gap: 14px; padding: 10px 14px; border-radius: 12px; background: var(--bg-elev); cursor: pointer; line-height: 1.3; } .act b { display: block; font-weight: 620; } .act small { color: var(--text-4); }
  .tg { position: relative; flex: none; width: 38px; height: 22px; } .tg input { position: absolute; inset: 0; width: 100% !important; height: 100% !important; opacity: 0; cursor: pointer; }
  .tg i { position: absolute; inset: 0; border-radius: 999px; background: var(--border-3); pointer-events: none; transition: background .2s; }
  .tg i::after { content: ''; position: absolute; top: 3px; left: 3px; width: 16px; height: 16px; border-radius: 50%; background: #fff; transition: transform .22s cubic-bezier(.3, 1.4, .5, 1); }
  .tg input:checked + i { background: #1f9d6b; } .tg input:checked + i::after { transform: translateX(16px); } .tg input:focus-visible + i { outline: 2px solid var(--focus); outline-offset: 2px; }
  .next { display: flex; gap: 6px; } .next span { flex: 1; display: flex; flex-direction: column; padding: 8px 12px; border-radius: 12px; background: var(--bg-elev); line-height: 1.3; } .next small { min-height: 15px; color: var(--text-4); font-size: 11px; } .next b { font-weight: 620; color: var(--text-2); }
  .next .first { background: var(--sel); } .next .first b { color: var(--sel-fg); } .next .first small { color: color-mix(in srgb, var(--sel-fg) 84%, transparent); }
  .sum { display: flex; align-items: center; gap: 12px; padding: 10px 14px; border-radius: 14px; background: var(--wash-2); }
  .mk { flex: none; display: grid; place-items: center; width: 38px; height: 38px; border-radius: 12px; color: var(--accent); background: color-mix(in srgb, var(--accent) 12%, transparent); }
  .st { min-width: 0; display: flex; flex-direction: column; line-height: 1.4; } .st b { font-size: 15px; } .st small { color: var(--text-3); }
  .gaps { display: flex; gap: 8px; margin-top: 8px; padding: 8px 12px; border-radius: 12px; background: var(--warning-soft); color: var(--warning); font-size: var(--text-md); }
  .gaps > span { display: flex; flex-direction: column; gap: 2px; } .gaps b { font-weight: 640; } .gaps.calm { background: var(--wash-2); color: var(--text-2); }
  .skip { margin-top: 10px; background: var(--wash-2); }
  .dh { display: flex; align-items: center; gap: 10px; } .lk { border: 0; background: none; padding: 0; color: var(--accent); font: inherit; font-size: var(--text-md); cursor: pointer; } .lk:hover { text-decoration: underline; }
  .rv { display: grid; grid-template-columns: 320px minmax(0, 1fr); gap: 10px; margin-top: 10px; height: 430px; }
  .ppl { display: flex; flex-direction: column; gap: 2px; padding: 6px; border-radius: 14px; background: var(--wash-2); overflow: auto; }
  .ppl button { display: flex; align-items: center; gap: 10px; padding: 7px 8px; border: 0; border-radius: 10px; background: none; color: var(--text-1); font: inherit; text-align: left; cursor: pointer; transition: background .12s; }
  .ppl button:hover { background: var(--wash); } .ppl .on, .ppl .on:hover { background: var(--sel-row); }
  .av { flex: none; display: grid; place-items: center; width: 30px; height: 30px; border-radius: 50%; background: var(--accent-soft); color: var(--accent-muted); font-size: 11px; font-weight: 700; } .av.g { background: var(--wash); color: var(--text-2); }
  .pt { flex: 1; min-width: 0; display: flex; flex-direction: column; line-height: 1.3; } .pt b { font-weight: 620; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } .pt small { color: var(--text-4); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .rc { flex: none; min-width: 26px; padding: 1px 8px; border-radius: 999px; background: var(--wash); color: var(--text-2); font-size: var(--text-sm); font-weight: 650; text-align: center; font-variant-numeric: tabular-nums; }
  .mail { display: flex; flex-direction: column; min-width: 0; min-height: 0; }
  .subj { display: flex; gap: 10px; align-items: baseline; padding: 8px 12px; border: 1px solid var(--border-1); border-bottom: 0; border-radius: 14px 14px 0 0; background: var(--bg-elev); font-size: var(--text-md); } .subj span { color: var(--text-4); } .subj b { font-weight: 620; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  iframe { display: block; flex: 1; min-height: 0; width: 100%; border: 1px solid var(--border-1); border-radius: 0 0 14px 14px; background: #fff; }
  .empty { padding: 40px 16px; text-align: center; color: var(--text-3); } .empty strong { display: block; color: var(--text-1); }
  .spacer { flex: 1; }
  /* crews in the panel */
  .ch { display: flex; flex-direction: column; gap: 6px; padding: 8px 10px; border-radius: 10px; background: var(--bg-elev); box-shadow: inset 0 0 0 1px var(--border-1); }
  .chh { display: flex; align-items: baseline; gap: 8px; font-size: var(--text-sm); } .chh b { font-weight: 650; } .chh small { color: var(--text-4); }
  .chips { display: flex; flex-wrap: wrap; gap: 5px; max-height: 168px; overflow: auto; }
  .chip { display: inline-flex; align-items: center; gap: 6px; height: 26px; padding: 0 10px 0 6px; border: 0; border-radius: 999px; background: var(--wash-2); color: var(--text-2); font: inherit; font-size: 12px; font-weight: 600; cursor: pointer; box-shadow: inset 0 0 0 1px var(--border-1); transition: background .12s, color .12s, box-shadow .12s; }
  .chip:hover { background: var(--wash); }
  .chip.on { background: color-mix(in srgb, #1f9d6b 12%, var(--bg-elev)); color: var(--text-1); box-shadow: inset 0 0 0 1px color-mix(in srgb, #1f9d6b 45%, transparent); }
  .chip.none { font-style: italic; }
  .chip.gone { background: var(--error-soft); color: var(--error); box-shadow: none; padding-left: 8px; }
  /* multi-report pick */
  .cb { flex: none; display: grid; place-items: center; width: 16px; height: 16px; border-radius: 5px; box-shadow: inset 0 0 0 1.5px var(--border-3); color: transparent; transition: background .12s, box-shadow .12s, color .12s; }
  .cb.on { background: #1f9d6b; box-shadow: none; color: #fff; }
  .list .on .ic { background: var(--bg-elev); color: var(--text-2); }
  .ld { flex: none; margin-left: auto; padding: 0 7px; border-radius: 999px; background: var(--bg-elev); color: var(--text-3); font-size: 10.5px; font-weight: 650; line-height: 18px; }
  h4 .end { margin-left: auto; font-size: var(--text-sm); font-weight: 600; }
  .warnline { display: flex; align-items: center; gap: 6px; margin: 0; color: var(--warning); font-size: var(--text-sm); }
  .also { color: var(--text-3); font-weight: 520; font-size: var(--text-md); }
  /* compact */
  .steps { gap: 4px; margin-bottom: 10px; }
  .steps button { gap: 8px; padding: 5px 8px; border-radius: 10px; }
  .steps .n { width: 20px; height: 20px; font-size: 11px; }
  .steps b { font-size: var(--text-md); } .steps small { font-size: 11.5px; } .steps .l { line-height: 1.25; }
  .body { min-height: 340px; }
  .two { gap: 8px; }
  section { gap: 7px; padding: 10px 12px; border-radius: 12px; }
  .mt { margin-top: 8px; } h4.mt { margin-top: 4px; }
  h4 { font-size: 12.5px; } h4 small { font-size: 11.5px; }
  .hint { font-size: var(--text-sm); }
  .list { max-height: 300px; margin: 0 -6px; gap: 1px; }
  .list button { gap: 8px; padding: 4px 6px; border-radius: 8px; }
  .ic { width: 24px; height: 24px; border-radius: 7px; }
  .tx { line-height: 1.25; } .tx b { font-size: 12.5px; } .tx small { font-size: 11px; }
  .big { gap: 8px; padding: 8px 12px; border-radius: 10px; } .big b { font-size: 22px; } .big span { font-size: var(--text-sm); }
  .aud { grid-template-columns: repeat(auto-fill, minmax(170px, 1fr)); gap: 5px; }
  .aud button { gap: 8px; padding: 6px 8px; border-radius: 10px; }
  .ai { width: 26px; height: 26px; border-radius: 8px; } .at { line-height: 1.25; } .at b { font-size: 12.5px; } .at small { font-size: 11px; }
  .grp { gap: 5px; max-height: 120px; } .grp button { gap: 6px; padding: 2px 10px 2px 2px; font-size: 12.5px; } .grp button > span { width: 22px; height: 22px; }
  .mode { gap: 6px; } .mode button { gap: 10px; padding: 8px 12px; border-radius: 11px; } .mode b { font-size: 12.5px; } .mode small { font-size: 11px; } .mode button span { line-height: 1.25; }
  .cad { gap: 5px; } .cad button { padding: 6px 9px; border-radius: 9px; line-height: 1.25; } .cad b { font-size: 12.5px; } .cad small { font-size: 11px; }
  .days { gap: 4px; } .days button { height: 28px; border-radius: 8px; font-size: 12px; } .days.m button { height: 26px; }
  .time { gap: 4px; } .time > button { height: 26px; padding: 0 8px; border-radius: 8px; font-size: 12px; } .oth { width: 90px; }
  .act { gap: 10px; padding: 7px 10px; border-radius: 10px; } .act b { font-size: 12.5px; } .act small { font-size: 11px; }
  .tg { width: 32px; height: 18px; } .tg i::after { top: 2px; left: 2px; width: 14px; height: 14px; } .tg input:checked + i::after { transform: translateX(14px); }
  .skip { margin-top: 6px; }
  .next { gap: 4px; } .next span { padding: 5px 9px; border-radius: 9px; } .next b { font-size: 12px; } .next small { font-size: 10.5px; min-height: 13px; }
  .sum { gap: 10px; padding: 7px 10px; border-radius: 11px; } .mk { width: 30px; height: 30px; border-radius: 9px; } .st { line-height: 1.3; } .st b { font-size: 13.5px; } .st small { font-size: 11.5px; }
  .gaps { margin-top: 6px; padding: 6px 10px; border-radius: 10px; font-size: var(--text-sm); }
  .rv { grid-template-columns: 280px minmax(0, 1fr); gap: 8px; margin-top: 8px; height: 390px; }
  .ppl { padding: 4px; border-radius: 11px; } .ppl button { gap: 8px; padding: 4px 6px; border-radius: 8px; }
  .av { width: 24px; height: 24px; font-size: 9.5px; } .pt { line-height: 1.25; } .pt b { font-size: 12.5px; } .pt small { font-size: 11px; }
  .subj { padding: 6px 10px; border-radius: 11px 11px 0 0; font-size: var(--text-sm); } iframe { border-radius: 0 0 11px 11px; }
  /* ── modern ── */
  /* stepper: dots on a progress line */
  .steps { position: relative; gap: 0; margin-bottom: 12px; padding: 4px; border-radius: 14px; background: var(--wash-2); box-shadow: inset 0 0 0 1px var(--border-1); }
  .steps li { position: relative; }
  .steps li + li::before { content: ''; position: absolute; left: -10px; top: 50%; width: 20px; height: 2px; border-radius: 2px; background: var(--border-2); transform: translateY(-50%); z-index: 1; }
  .steps li:has(.done) + li::before, .steps li:has(.on) + li::before { background: color-mix(in srgb, var(--mark) 55%, var(--border-2)); }
  .steps button { padding: 6px 10px; background: none; border-radius: 10px; }
  .steps button:hover:not(:disabled) { background: var(--bg-elev); }
  .steps .on, .steps .on:hover { background: var(--bg-elev); color: var(--text-1); box-shadow: var(--shadow-sm), inset 0 0 0 1px var(--border-1); }
  .steps .on small { color: var(--text-3); }
  .steps .n { background: var(--bg-elev); box-shadow: inset 0 0 0 1.5px var(--border-2); }
  .steps .on .n { background: var(--mark); color: var(--mark-fg); box-shadow: 0 0 0 4px color-mix(in srgb, var(--mark) 18%, transparent); }
  .steps .done .n { background: color-mix(in srgb, var(--mark) 14%, var(--bg-elev)); color: var(--mark); box-shadow: none; }
  /* panels: raised cards */
  section { background: var(--bg-elev); box-shadow: var(--shadow-card), inset 0 0 0 1px var(--border-1); }
  h4 { letter-spacing: -.005em; }
  .big, .ch, .act, .aud button, .grp button, .cad button, .days button, .time > button, .next span { box-shadow: inset 0 0 0 1px var(--border-1); }
  .big { background: linear-gradient(135deg, color-mix(in srgb, var(--mark) 8%, var(--bg-elev)), var(--bg-elev)); }
  .big b { color: var(--mark); }
  .ch, .act, .aud button, .grp button, .cad button, .days button, .time > button, .next span { background: var(--wash-2); }
  /* selected: soft tint, outline, tick */
  .list button.on, .list .on:hover { background: color-mix(in srgb, var(--mark) 9%, transparent); box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--mark) 35%, transparent); }
  .list .on .ic { background: var(--mark); color: var(--mark-fg); }
  .cb.on { background: var(--mark); color: var(--mark-fg); }
  .chip.on { background: color-mix(in srgb, var(--mark) 10%, var(--bg-elev)); box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--mark) 45%, transparent); }
  .aud .on, .aud .on:hover, .grp .on, .cad .on, .days .on, .time > .on, .mode .on {
    background: color-mix(in srgb, var(--mark) 11%, var(--bg-elev)); color: var(--text-1);
    box-shadow: inset 0 0 0 1.5px var(--mark), 0 4px 12px -6px color-mix(in srgb, var(--mark) 45%, transparent); }
  .aud .on small, .cad .on small, .mode .on small, .grp .on small { color: var(--text-3); }
  .aud .on .ai { background: var(--mark); color: var(--mark-fg); }
  .grp .on > span { background: var(--mark); color: var(--mark-fg); }
  .days .on, .time > .on { color: var(--mark); font-weight: 700; }
  .aud button:hover:not(.on), .grp button:hover:not(.on), .cad button:hover:not(.on), .days button:hover:not(.on), .time > button:hover:not(.on) { background: var(--wash); }
  .mode button { background: var(--bg-elev); box-shadow: var(--shadow-card), inset 0 0 0 1px var(--border-1); }
  .mode button :global(svg) { color: var(--text-3); } .mode .on :global(svg) { color: var(--mark); }
  .tg input:checked + i { background: var(--mark); }
  .next .first { background: var(--mark); box-shadow: 0 6px 16px -8px color-mix(in srgb, var(--mark) 70%, transparent); } .next .first b { color: var(--mark-fg); } .next .first small { color: color-mix(in srgb, var(--mark-fg) 80%, transparent); }
  /* review */
  .sum { background: linear-gradient(120deg, color-mix(in srgb, var(--mark) 10%, var(--bg-elev)), var(--bg-elev) 75%); box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--mark) 22%, transparent); }
  .mk { background: var(--mark); color: var(--mark-fg); box-shadow: 0 6px 14px -6px color-mix(in srgb, var(--mark) 70%, transparent); }
  .ppl { background: var(--bg-elev); box-shadow: inset 0 0 0 1px var(--border-1); }
  .ppl .on, .ppl .on:hover { background: var(--sel); color: var(--sel-fg); }
  .rc { background: color-mix(in srgb, var(--mark) 12%, transparent); color: var(--mark); }
  .gaps { box-shadow: inset 0 0 0 1px color-mix(in srgb, currentColor 18%, transparent); }
  .gaps.calm { background: var(--wash-2); box-shadow: inset 0 0 0 1px var(--border-1); }
  .body > * { animation: rise .2s ease-out; }
  @keyframes rise { from { opacity: 0; transform: translateY(4px); } }
  @media (max-width: 760px) {
    .steps li + li::before { display: none; }
    .steps { grid-template-columns: repeat(4, minmax(0, 1fr)); } .steps .l small { display: none; } .steps button { justify-content: center; padding: 8px 4px; } .steps .l b { font-size: var(--text-sm); }
    .two, .mode, .rv { grid-template-columns: minmax(0, 1fr); } .rv { height: auto; } .ppl { max-height: 240px; } .mail { height: 380px; } .cad small { display: none; }
  }
</style>

<script lang="ts">
  import { glide } from '$lib/glide';
  // The email audit: everything that was sent, is waiting or failed. Filter by period, kind,
  // status and person; a row opens the email exactly as it was sent, with its history.
  import { page } from '$app/state';
  import { goto } from '$app/navigation';
  import { api } from '$lib/api';
  import Chart, { type ChartTheme } from './Chart.svelte';
  import DataGrid from './DataGrid.svelte';
  import DatePicker from './DatePicker.svelte';
  import FilterMenu from './FilterMenu.svelte';
  import Icon from './Icon.svelte';
  import Modal from './Modal.svelte';
  import SearchBox from './SearchBox.svelte';
  import type { GridColumn } from '$lib/grid';
  import { fmtDate, fmtDateTime } from '$lib/format';
  import { toast } from '$lib/toast.svelte';

  interface Line { id: number; kind: string; label: string; recipient: string; subject: string | null; status: string; actor_name: string; at: string; created_at: string; attempts: number; detail: string | null; can_retry: boolean }
  interface Log { items: Line[]; counts: Record<string, number>; people: number; truncated: boolean; today: string; per_day: { day: string; sent: number; failed: number }[]; kinds: { value: string; label: string }[] }
  interface One { subject: string | null; html: string; recipients: { email: string }[]; blocked: string | null; events: { at: string; action: string; actor: string; detail: string | null }[] }
  let { onchanged, tick = 0 }: { onchanged?: () => void; tick?: number } = $props();

  const PERIODS: [string, string][] = [['1', 'Last day'], ['7', '7 days'], ['17', '17 days'], ['30', '30 days'], ['all', 'All'], ['custom', 'Custom']];
  // In the address, so a filtered audit can be reloaded or shared.
  const qp = (k: string) => page.url.searchParams.get(k) ?? '';
  function set(o: Record<string, string>) {
    const p = new URLSearchParams(page.url.searchParams);
    for (const [k, v] of Object.entries(o)) if (v) p.set(k, v); else p.delete(k);
    goto('?' + p, { replaceState: true, keepFocus: true, noScroll: true });
  }
  const period = $derived(PERIODS.some(([v]) => v === qp('days')) ? qp('days') : '7');
  const status = $derived(qp('status'));
  const kinds = $derived(qp('kind').split(',').filter(Boolean));
  const since = $derived(qp('since')), until = $derived(qp('until'));
  let find = $state(page.url.searchParams.get('find') ?? '');
  const q = $derived(qp('find'));
  let wait: ReturnType<typeof setTimeout>;
  function typed() { clearTimeout(wait); wait = setTimeout(() => set({ find: find.trim() }), 300); }

  let d = $state<Log | null>(null);
  let error = $state('');
  let turn = 0;
  const query = $derived.by(() => {
    const p = new URLSearchParams();
    if (period === 'custom') { if (since) p.set('since', since); if (until) p.set('until', until); } else if (period !== 'all') p.set('days', period);
    if (kinds.length) p.set('kind', kinds.join(',')); if (status) p.set('status', status); if (q) p.set('q', q);
    return p.toString();
  });
  async function load(s: string) {
    const t = ++turn;
    try { const r = await api.get<Log>('/api/v1/admin/mail/log' + (s ? '?' + s : '')); if (t === turn) { d = r; error = ''; } } catch (e) { if (t === turn) error = (e as Error).message; }
  }
  $effect(() => { void tick; load(query); });
  $effect(() => { const t = setInterval(() => { if (document.visibilityState === 'visible') load(query); }, 15000); return () => { clearInterval(t); clearTimeout(wait); }; });
  const any = $derived(!!(status || kinds.length || q || period !== '7'));
  function clear() { find = ''; set({ days: '', status: '', kind: '', find: '', since: '', until: '' }); }

  const STATUS: Record<string, [string, string]> = { queued: ['Waiting', 'var(--info)'], sending: ['Sending', 'var(--info)'], sent: ['Sent', 'var(--success)'], failed: ['Failed', 'var(--error)'], cancelled: ['Not needed', 'var(--text-4)'] };
  const TABS = ['', 'sent', 'queued', 'failed', 'cancelled'];
  const total = $derived(d ? Object.values(d.counts).reduce((a, b) => a + b, 0) : 0);
  // Days without email count too: a gap is information.
  const bars = $derived.by(() => {
    if (!d) return [];
    const have = new Map(d.per_day.map((x) => [x.day, x]));
    const iso = (t: Date) => `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, '0')}-${String(t.getDate()).padStart(2, '0')}`;
    const last = period === 'custom' && until && until < d.today ? until : d.today;
    const first = period === 'custom' ? since || d.per_day[0]?.day || last : period === 'all' ? d.per_day[0]?.day ?? last : '';
    const end = new Date(last + 'T12:00:00'), n = first ? Math.round((end.getTime() - new Date(first + 'T12:00:00').getTime()) / 864e5) + 1 : Math.max(7, Number(period) + 1);
    return Array.from({ length: Math.max(1, Math.min(92, n)) }, (_, i, a = Math.max(1, Math.min(92, n))) => { const t = new Date(end); t.setDate(t.getDate() - (a - 1 - i)); const k = iso(t); return have.get(k) ?? { day: k, sent: 0, failed: 0 }; });
  });
  const opt = $derived((t: ChartTheme) => ({
    grid: { left: 2, right: 2, top: 8, bottom: 0, containLabel: true }, tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, formatter: (p: any[]) => { const x = bars[p[0].dataIndex]; return `<b>${fmtDate(x.day)}</b><br/>${x.sent} sent${x.failed ? `<br/>${x.failed} failed` : ''}`; } },
    xAxis: { type: 'category', data: bars.map((x) => fmtDate(x.day).replace(/,? \d{4}$/, '')), axisTick: { show: false }, axisLine: { lineStyle: { color: t.grid } }, axisLabel: { color: t.muted, fontSize: 10, hideOverlap: true } },
    yAxis: { type: 'value', minInterval: 1, show: false },
    series: [['Sent', '#2ea56f', 'sent'], ['Failed', '#e5484d', 'failed']].map(([name, color, k]) => ({ name, type: 'bar', stack: 's', barMaxWidth: 22, itemStyle: { color, borderRadius: 4, borderColor: t.edge, borderWidth: 1 }, data: bars.map((x) => (x as any)[k] || null) })),
  }));
  function pickDay(p: any) { const x = bars[p.dataIndex]; if (x) set({ days: 'custom', since: x.day, until: x.day }); }

  const cols: GridColumn<Line>[] = [
    { key: 'at', label: 'When', width: 160, value: (l) => l.at, text: (l) => fmtDateTime(l.at) }, { key: 'status', label: 'Status', width: 120, value: (l) => STATUS[l.status]?.[0] ?? l.status, text: (l) => STATUS[l.status]?.[0] ?? l.status },
    { key: 'label', label: 'Email', width: 160 }, { key: 'recipient', label: 'To', width: 230 }, { key: 'subject', label: 'Subject', width: 330, text: (l) => l.subject ?? '' },
    { key: 'actor_name', label: 'By', width: 130 }, { key: 'attempts', label: 'Tries', width: 70, align: 'right' }, { key: 'detail', label: 'Detail', width: 240, text: (l) => l.detail ?? '' },
    { key: 'retry', label: '', width: 110, sortable: false, filterable: false, text: () => '' },
  ];
  async function retry(l: Line) {
    try { await api.post(`/api/v1/admin/mail/log/${l.id}/retry`, {}); toast('It will be sent again', 'ok', 2500); } catch (e) { toast((e as Error).message, 'error', 5000); }
    load(query); onchanged?.();
  }
  let open = $state<Line | null>(null);
  let one = $state<One | null>(null);
  let oneErr = $state('');
  async function show(l: Line) {
    open = l; one = null; oneErr = '';
    try { const r = await api.get<One>(`/api/v1/admin/mail/log/${l.id}`); if (open?.id === l.id) one = r; } catch (e) { oneErr = (e as Error).message; }
  }
</script>

<section class="card">
  <div class="card-head lh"><h3>Email audit</h3>
    <div class="seg" use:glide role="group" aria-label="Period">{#each PERIODS as [v, label] (v)}<button class:on={period === v} aria-pressed={period === v} onclick={() => set({ days: v === '7' ? '' : v, ...(v === 'custom' ? {} : { since: '', until: '' }) })}>{label}</button>{/each}</div>
    {#if period === 'custom'}<span class="dp"><DatePicker size="sm" value={since} onchange={(v) => set({ since: v })} label="From" /></span><span class="muted small">to</span><span class="dp"><DatePicker size="sm" value={until} onchange={(v) => set({ until: v })} label="Until" /></span>{/if}
    <span class="spacer"></span>
    <FilterMenu label="Email" selected={kinds} options={d?.kinds ?? []} onchange={(v) => set({ kind: v.join(',') })} />
    <div class="fd"><SearchBox size="sm" bind:value={find} placeholder="Person, address or subject…" ariaLabel="Find in the email audit" oninput={typed} onclear={typed} /></div>
    {#if any}<button class="btn ghost sm" onclick={clear}>Clear</button>{/if}
    <button class="btn ghost sm" onclick={() => load(query)} aria-label="Refresh" title="Refresh"><Icon name="refresh" size={13} /></button></div>

  {#if error && !d}<div class="empty none"><strong>Couldn't load the audit</strong>{error}<br /><br /><button class="btn sm" onclick={() => load(query)}>Retry</button></div>
  {:else if !d}<div class="skeleton" style="height:420px;margin:0 18px 18px"></div>
  {:else}
    <div class="top"><div class="pills">{#each TABS as k (k)}{@const n = k ? (d.counts[k] ?? 0) : total}{#if n || !k || k === 'sent' || k === status}<button style="--c:{STATUS[k]?.[1] ?? 'var(--text-2)'}" class:on={status === k} aria-pressed={status === k} onclick={() => set({ status: k })}><b>{n}</b><span>{k ? STATUS[k][0] : 'All'}</span></button>{/if}{/each}<div class="ppl"><b>{d.people}</b><span>{d.people === 1 ? 'person' : 'people'} reached</span></div></div>
      {#if d.per_day.length}<div class="ch"><Chart option={opt} height={92} onpick={pickDay} /></div>{/if}</div>
    {#if !total}<div class="empty none"><strong>{any ? 'Nothing matches' : 'No emails in the last 7 days'}</strong>{any ? 'Try a longer period or fewer filters.' : 'They appear here as soon as one is waiting or sent.'}{#if any}<br /><br /><button class="btn sm" onclick={clear}>Clear filters</button>{/if}</div>
    {:else}
      {#if d.truncated}<p class="muted small tr">Showing the latest {d.items.length.toLocaleString()}. Choose a shorter period to see or export the rest.</p>{/if}
      <DataGrid rows={d.items} columns={cols} rowKey={(l) => l.id} exportName="lego-email-audit" storageKey="admin-mail-audit" height="420px" onrowopen={show}>
        {#snippet cell(l: Line, c: GridColumn<Line>)}
          {#if c.key === 'status'}<span class="chip2" style="--c:{STATUS[l.status]?.[1]}"><i></i>{STATUS[l.status]?.[0] ?? l.status}</span>
          {:else if c.key === 'subject'}<button class="subj" onclick={(e) => { e.stopPropagation(); show(l); }} title="Show this email">{l.subject ?? 'Show'}</button>
          {:else if c.key === 'retry'}{#if l.can_retry}<button class="btn ghost sm" onclick={(e) => { e.stopPropagation(); retry(l); }}>Send again</button>{/if}
          {:else}{c.text ? c.text(l) : (l as any)[c.key]}{/if}
        {/snippet}
        {#snippet empty()}<strong>Nothing matches</strong>No email has this status in the period.{/snippet}
      </DataGrid>{/if}
  {/if}
</section>

{#if open}
  <Modal title={open.subject ?? open.label} onclose={() => (open = null)} width={820} zIndex={60}>
    <dl><div><dt>Status</dt><dd><span class="chip2" style="--c:{STATUS[open.status]?.[1]}"><i></i>{STATUS[open.status]?.[0]}</span></dd></div><div><dt>Email</dt><dd>{open.label}</dd></div><div><dt>To</dt><dd>{open.recipient}</dd></div><div><dt>By</dt><dd>{open.actor_name}</dd></div><div><dt>Asked for</dt><dd>{fmtDateTime(open.created_at)}</dd></div></dl>
    {#if oneErr}<div class="field-error">{oneErr}</div>{:else if !one}<div class="skeleton" style="height:360px"></div>
    {:else}
      {#if one.events.length}<ol>{#each one.events as e}<li style="--c:{STATUS[e.action]?.[1] ?? 'var(--text-3)'}"><i></i><b>{STATUS[e.action]?.[0] ?? 'Send again requested'}</b> {fmtDateTime(e.at)}{#if e.detail}<span class="muted">{e.detail}</span>{/if}</li>{/each}</ol>{/if}
      {#if one.html}<iframe title="The email as it was sent" sandbox="" srcdoc={one.html}></iframe>{:else}<p class="muted">{one.blocked}</p>{/if}
    {/if}
    {#snippet footer()}{#if open?.can_retry}<button class="btn" style="margin-right:auto" onclick={() => { retry(open!); open = null; }}>Send again</button>{/if}<button class="btn" onclick={() => (open = null)}>Close</button>{/snippet}
  </Modal>
{/if}

<style>
  section { margin-bottom: 14px; } .lh { justify-content: flex-start; flex-wrap: wrap; gap: 8px 10px; } h3 { margin: 0 6px 0 0; font-size: 15px; } .fd { width: 230px; max-width: 100%; display: flex; } .dp { width: 140px; }
  .seg { display: inline-flex; flex-wrap: wrap; padding: 3px; border-radius: 12px; background: var(--wash); } .seg button { padding: 5px 11px; border: 0; border-radius: 9px; background: none; color: var(--text-3); font: inherit; font-size: var(--text-md); font-weight: 600; cursor: pointer; } .seg .on { background: var(--bg-elev); color: var(--text-1); box-shadow: var(--shadow-sm); }
  .top { display: grid; grid-template-columns: auto minmax(0, 1fr); align-items: center; gap: 10px 30px; padding: 4px 18px 14px; } .pills { display: flex; flex-wrap: wrap; gap: 4px; } .pills button, .ppl { display: flex; flex-direction: column; padding: 9px 15px; border: 0; border-radius: 14px; background: none; font: inherit; text-align: left; } .pills button { cursor: pointer; } .pills button:hover { background: var(--row-hover); } .pills .on { background: color-mix(in srgb, var(--c) 11%, transparent); } .pills b { font-family: var(--font-display); font-size: 23px; font-weight: 640; letter-spacing: -.02em; line-height: 1.15; color: var(--c, var(--text-2)); font-variant-numeric: tabular-nums; } .pills span { color: var(--text-3); font-size: var(--text-sm); font-weight: 600; } .ch { min-width: 0; }
  .chip2 { display: inline-flex; align-items: center; gap: 6px; padding: 2px 10px 2px 8px; border-radius: 999px; font-weight: 600; color: var(--c); background: color-mix(in srgb, var(--c) 12%, transparent); } .chip2 i { width: 6px; height: 6px; border-radius: 50%; background: var(--c); }
  .subj { max-width: 100%; padding: 0; border: 0; background: none; font: inherit; font-weight: 600; color: var(--text-1); text-align: left; overflow: hidden; text-overflow: ellipsis; cursor: pointer; } .subj:hover { color: var(--accent); } .none { padding: 34px 18px; } .tr { margin: 0 18px 8px; }
  dl { display: flex; flex-wrap: wrap; gap: 10px 28px; margin: 0 0 14px; } dt { color: var(--text-4); font-size: var(--text-sm); } dd { margin: 2px 0 0; overflow-wrap: anywhere; } ol { list-style: none; margin: 0 0 14px; padding: 12px 14px; border-radius: 14px; background: var(--wash-2); display: flex; flex-direction: column; gap: 7px; } li { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 9px; } li i { width: 8px; height: 8px; border-radius: 50%; background: var(--c); }
  iframe { display: block; width: 100%; height: min(460px, 50vh); border: 0; border-radius: 14px; background: #eef1f4; box-shadow: 0 0 0 1px var(--border-1); }
  @media (max-width: 900px) { .top { grid-template-columns: minmax(0, 1fr); } .fd { width: 100%; } }
</style>

<script lang="ts">
  import { risksOn } from '$lib/session.svelte';
  // Stream page — the stream lead's overview: queue health, who carries what,
  // the unassigned items (one-click assignment), people and applications.
  import { page } from '$app/state';
  import { api, ApiError } from '$lib/api';
  import Badge from '$lib/components/Badge.svelte';
  import Icon from '$lib/components/Icon.svelte';
  import { glide } from '$lib/glide';
  import Kpi from '$lib/components/Kpi.svelte';
  import RiskMatrix from '$lib/components/RiskMatrix.svelte';
  import ScoreChip from '$lib/components/ScoreChip.svelte';
  import Select from '$lib/components/Select.svelte';
  import { fmtDate, relDays } from '$lib/format';
  import { can, personName, session } from '$lib/session.svelte';
  import { toast } from '$lib/toast.svelte';
  import type { Page, Risk, Summary, Team, TeamMember } from '$lib/types';
  import { giveAccess } from '$lib/access.svelte';
  import StreamMembers from '$lib/components/StreamMembers.svelte';
  import StreamCrews from '$lib/components/StreamCrews.svelte';
  import { names, ROLE_LABEL, withRole } from '$lib/streams';

  type Load = TeamMember & { team_open: number; team_overdue: number; team_high: number; all_open: number };
  interface Workload {
    team: Omit<Team, 'members'> & { members: Load[] }; outside_owners: { user_id: string; team_open: number }[]; unassigned: number;
    is_member: boolean; my_role: string | null; can_manage: boolean; can_set_risk_lead: boolean; can_set_stream_lead: boolean; can_set_stream_admin?: boolean;
    applications: { id: number; swci: string; name: string; crew_id: number | null }[];
  }

  const id = $derived(Number(page.params.id));
  let wl = $state<Workload | null>(null);
  let sum = $state<Summary | null>(null);
  let queue = $state<Page<Risk> | null>(null);
  let error = $state<string | null>(null);
  let matrixKind = $state<'inherent' | 'residual'>('inherent');
  let busy = $state<number | null>(null);

  async function load() {
    error = null;
    try {
      const [w, s, q] = await Promise.all([
        api.get<Workload>(`/api/v1/teams/${id}/workload`),
        api.get<Summary>(`/api/v1/dashboard/summary?team=${id}`),
        api.get<Page<Risk>>(`/api/v1/risks?team=${id}&open=true&unassigned=true&sort=-severity,due_date&page_size=50`),
      ]);
      wl = w; sum = s; queue = q;
    } catch (e) { error = e instanceof ApiError ? e.message : String(e); }
  }
  $effect(() => { void id; if (session.me) { wl = null; sum = null; queue = null; load(); } });

  const t = $derived(wl?.team);
  const k = $derived(sum?.kpis);
  const ex = (extra: string) => `/risks?team=${id}&${extra}`;
  const maxLoad = $derived(Math.max(1, ...(wl?.team.members ?? []).map((m) => m.team_open)));
  const memberOpts = $derived((wl?.team.members ?? []).map((m) => ({ value: m.user_id, label: m.display_name, hint: `${m.team_open} open here` })));
  // Lightest load first: a gentle nudge for fair assignment.
  const suggested = $derived([...(wl?.team.members ?? [])].sort((a, b) => a.team_open - b.team_open || a.all_open - b.all_open)[0]);

  async function assign(r: Risk, user: string | null) {
    if (!user) return;
    busy = r.id;
    try {
      await api.patch(`/api/v1/risks/${r.id}`, { version: r.version, remediation_owner: user });
      toast(`${r.risk_key} → ${personName(user)}`, 'ok', 2500);
      load();
    } catch (e) { toast((e as Error).message, 'error'); } finally { busy = null; }
  }
</script>

<div class="page dense">
  <a class="small back" href="/streams"><Icon name="arrowLeft" size={13} />Streams</a>

  {#if error}
    <div class="card empty"><strong>Stream not available</strong>{error}</div>
  {:else if !t}
    <div class="skeleton" style="height:32px;width:40%;margin:10px 0 16px"></div>
    <div class="skeleton" style="height:300px"></div>
  {:else}
    <div class="page-head">
      <div class="th" style="--c:{t.color ?? '#9ca3af'}">
        <span class="sw"></span>
        <div>
          <h1>{t.name}{#if !t.active} <span class="chip">inactive</span>{/if}</h1>
          <div class="sub">{t.description || 'Stream'}{#if t.email} · <a href="mailto:{t.email}">{t.email}</a>{/if}</div>
          <div class="leads small">
            <span>Stream lead <b>{names(withRole(t.members as TeamMember[], 'stream_lead')) || '—'}</b></span>
            <span>Risk lead <b>{names(withRole(t.members as TeamMember[], 'risk_lead')) || '—'}</b></span>
            {#if wl?.my_role}<span class="chip accent">You: {ROLE_LABEL[wl.my_role] ?? wl.my_role}</span>{/if}
          </div>
        </div>
      </div>
      <div class="row">
        {#if !risksOn()}<a class="btn sm" href="/?stream={id}"><Icon name="dashboard" size={14} />Control Tower</a><a class="btn sm" href="/explorer?stream={id}"><Icon name="list" size={14} />Explorer</a>{:else}
        <a class="btn sm" href={`/?team=${id}`} title="Control Tower filtered to this stream"><Icon name="dashboard" size={14} />Stream dashboard</a>
        <a class="btn sm" href={ex('open=true')}><Icon name="list" size={14} />Open in Explorer</a>{/if}
        {#if can('admin.users')}<a class="btn sm" href="/admin?tab=teams"><Icon name="settings" size={14} />Manage</a>{/if}
      </div>
    </div>

    {#if risksOn()}<section class="kpis">
      <Kpi label="Open" value={k?.open} loading={!k} tone="accent" href={ex('open=true')} />
      <Kpi label="Overdue" value={k?.overdue} loading={!k} tone="danger" href={ex('overdue=true')}
        hint={k && k.open ? `${Math.round((k.overdue / k.open) * 100)}% of open` : ''} />
      <Kpi label="Unassigned" value={wl?.unassigned} tone="warn" href={ex('open=true&unassigned=true')} hint="no remediation owner" />
      {#each k?.due_windows?.slice(0, 1) ?? [] as w}
        <Kpi label={`Due ≤ ${w.days}d`} value={w.count} tone="warn" href={ex(`due_within=${w.days}`)} />
      {/each}
      <Kpi label="Score ≥ 15" value={k?.high_inherent} loading={!k} tone="danger" href={ex('open=true&score_min=15')} />
      <Kpi label="Closed · 30d" value={k?.closed_30d} loading={!k} tone="ok" href={ex('closed_within=30')} />
    </section>{/if}

    <div class="layout">
      {#if risksOn()}<section class="card">
        <div class="card-head"><h3>Workload</h3><span class="muted small">open risks owned · this team / everywhere</span></div>
        {#if !t.members.length}
          <div class="none">No people yet.</div>
        {:else}
          <table class="wl">
            <thead><tr><th>Member</th><th></th><th class="r">Here</th><th class="r">Overdue</th><th class="r">Score ≥ 15</th><th class="r">All teams</th></tr></thead>
            <tbody>
              {#each t.members as m (m.user_id)}
                <tr>
                  <td><a href={ex(`open=true&remediation_owner=${encodeURIComponent(m.user_id)}`)}>{m.display_name}</a>
                    {#if m.role !== 'member'}<span class="chip">{ROLE_LABEL[m.admin ? 'stream_admin' : m.role]}</span>{/if}</td>
                  <td class="barcell"><div class="bar"><i style="width:{(m.team_open / maxLoad) * 100}%"></i>
                    <i class="o" style="width:{(m.team_overdue / maxLoad) * 100}%"></i></div></td>
                  <td class="r num">{m.team_open}</td>
                  <td class="r num" class:late={m.team_overdue > 0}>{m.team_overdue}</td>
                  <td class="r num" class:late={m.team_high > 0}>{m.team_high}</td>
                  <td class="r num muted">{m.all_open}</td>
                </tr>
              {/each}
              {#each wl?.outside_owners ?? [] as o (o.user_id)}
                <tr class="outside" title="Owns risks in this queue but isn't a member">
                  <td><a href={ex(`open=true&remediation_owner=${encodeURIComponent(o.user_id)}`)}>{personName(o.user_id)}</a> <span class="chip">outside stream</span></td>
                  <td class="barcell"><div class="bar"><i style="width:{(o.team_open / maxLoad) * 100}%"></i></div></td>
                  <td class="r num">{o.team_open}</td><td></td><td></td><td></td>
                </tr>
              {/each}
            </tbody>
          </table>
        {/if}
      </section>

      <section class="card">
        <div class="card-head">
          <h3>Risk matrix</h3>
          <div class="seg small" use:glide role="group" aria-label="Score">
            <button class:on={matrixKind === 'inherent'} onclick={() => (matrixKind = 'inherent')}>Inherent</button>
            <button class:on={matrixKind === 'residual'} onclick={() => (matrixKind = 'residual')}>Residual</button>
          </div>
        </div>
        <div class="card-body mx">
          {#if sum}<RiskMatrix cells={sum.scoring?.[matrixKind] ?? []} kind={matrixKind} baseQuery={`team=${id}`} />
          {:else}<div class="skeleton" style="height:240px"></div>{/if}
        </div>
      </section>

      <section class="card span">
        <div class="card-head">
          <h3>Unassigned queue</h3><span class="count">{wl?.unassigned ?? 0}</span>
          {#if suggested && queue?.items.length}<span class="muted small">· lightest load: <b>{suggested.display_name}</b> ({suggested.team_open} here)</span>{/if}
        </div>
        {#if !queue}<div class="skeleton" style="height:120px;margin:10px"></div>
        {:else}
          {#each queue.items as r (r.id)}
            <div class="qrow">
              <a class="mono key" href="/risks/{r.id}">{r.risk_key}</a>
              <span class="main"><a class="tt" href="/risks/{r.id}" title={r.title}>{r.title}</a>
                <span class="small muted">{r.applications.map((a) => a.swci).join(', ')}{#if r.due_date} · due {fmtDate(r.due_date)} <span class:late={r.is_overdue}>({relDays(r.days_to_due)})</span>{/if}</span></span>
              <ScoreChip score={r.inherent_score} label={false} />
              <Badge kind="severity" code={r.severity_code} />
              {#if can('risk.update')}
                <div class="pick"><Select size="sm" value={null} options={memberOpts} placeholder={busy === r.id ? 'Assigning…' : 'Assign to…'}
                  label="Assign {r.risk_key}" onchange={(v) => assign(r, v)} /></div>
                {#if wl?.is_member}
                  <button class="btn sm" disabled={busy === r.id} onclick={() => assign(r, session.me!.user_id)}>Take it</button>
                {/if}
              {/if}
            </div>
          {:else}
            <div class="none">Nothing unassigned — every open item in this queue has an owner.</div>
          {/each}
          {#if queue.total > queue.items.length}<a class="more" href={ex('open=true&unassigned=true')}>All {queue.total} in Explorer →</a>{/if}
        {/if}
      </section>{/if}

      <section class="card">
        <div class="card-head"><h3>People</h3>{#if wl?.can_manage}<button class="btn sm" onclick={() => giveAccess({ kind: 'stream', places: [{ id, name: t.name, color: t.color }], ondone: load, roles: ['risk_team', 'member', ...(wl?.can_set_risk_lead ? ['risk_lead'] : []), ...(wl?.can_set_stream_lead ? ['stream_lead'] : [])] })}><Icon name="user" size={13} />Give access</button>{/if}</div>
        <div class="card-body">
          <StreamMembers streamId={id} streamName={t.name} members={t.members as TeamMember[]} canManage={wl?.can_manage}
            canSetRiskLead={wl?.can_set_risk_lead} canSetStreamLead={wl?.can_set_stream_lead} canSetStreamAdmin={wl?.can_set_stream_admin} onchange={load} />
        </div>
      </section>

      <StreamCrews streamId={id} streamName={t.name} apps={wl?.applications ?? []} canManage={wl?.can_manage} onchange={load} />

      <section class="card">
        <div class="card-head"><h3>{risksOn() ? 'Applications' : 'SWCIs'}</h3>{#if risksOn()}<a class="small" href={`/applications?stream=${id}`}>All →</a>{/if}</div>
        {#each wl?.applications ?? [] as a (a.id)}
          <a class="qrow link" href="/applications/{a.id}"><b class="mono key">{a.swci}</b><span class="main"><span class="tt">{a.name}</span></span></a>
        {:else}
          <div class="none">No applications in this stream yet.{#if can('application.write')}&nbsp;<a href="/applications?stream=none">Assign some →</a>{/if}
            <br /><span class="small">New risks on a stream's applications land in the stream automatically.</span></div>
        {/each}
      </section>

      {#if risksOn()}<section class="card span">
        <div class="card-head"><h3>Upcoming deadlines</h3><a class="small" href={ex('open=true&sort=due_date')}>Explorer →</a></div>
        {#each sum?.upcoming ?? [] as u (u.id)}
          <a class="qrow link" href="/risks/{u.id}">
            <span class="when" class:late={u.days_to_due < 0} class:soon={u.days_to_due >= 0 && u.days_to_due <= 7}>{relDays(u.days_to_due)}</span>
            <span class="main"><span class="tt"><b class="mono">{u.risk_key}</b> {u.title}</span></span>
            <span class="small muted">{u.remediation_owner ? personName(u.remediation_owner) : 'unassigned'}</span>
            <Badge kind="severity" code={u.severity_code} />
          </a>
        {:else}<div class="none">{sum ? 'No open items with a due date.' : ''}</div>{/each}
      </section>{/if}
    </div>
  {/if}
</div>

<style>
  .back { display: inline-flex; align-items: center; gap: 4px; color: var(--text-3); margin-bottom: 10px; }
  .th { display: flex; align-items: center; gap: 12px; }
  .leads { display: flex; gap: 14px; align-items: center; flex-wrap: wrap; margin-top: 4px; color: var(--text-3); }
  .leads b { color: var(--text-1); font-weight: 600; }
  .sw { width: 16px; height: 16px; border-radius: 5px; background: var(--c); flex: none; }
  .kpis { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 10px; margin-bottom: 14px; }
  .layout { display: grid; grid-template-columns: minmax(0, 1.25fr) minmax(0, 1fr); gap: 12px; align-items: start; }
  .span { grid-column: 1 / -1; }
  .card-head h3 + .count { margin-left: 8px; color: var(--text-3); font-variant-numeric: tabular-nums; }
  .card-head .count + .muted { margin-left: 6px; }
  .wl { width: 100%; border-collapse: collapse; font-size: var(--text-md); }
  .wl th { text-align: left; font-weight: 500; color: var(--text-3); font-size: var(--text-sm); padding: 6px 14px; border-bottom: 1px solid var(--border-1); white-space: nowrap; }
  .wl td { padding: 7px 14px; border-bottom: 1px solid var(--border-1); white-space: nowrap; }
  .wl .r { text-align: right; }
  .wl .num { font-variant-numeric: tabular-nums; }
  .wl .chip { margin-left: 6px; }
  .wl tr.outside td { color: var(--text-2); }
  .barcell { width: 40%; }
  .bar { position: relative; height: 8px; border-radius: 4px; background: var(--bg-3); overflow: hidden; }
  .bar i { position: absolute; left: 0; top: 0; bottom: 0; background: color-mix(in srgb, var(--accent) 55%, var(--bg-3)); border-radius: 4px; }
  .bar i.o { background: var(--error); }
  .late { color: var(--error); }
  .mx { min-height: 260px; }
  .qrow { display: flex; align-items: center; gap: 10px; padding: 8px 14px; border-top: 1px solid var(--border-1); color: var(--text-1); text-decoration: none; }
  a.qrow:hover { background: var(--row-selected); text-decoration: none; }
  .key { flex: none; width: 84px; font-size: var(--text-sm); color: var(--accent); font-weight: 600; }   /* SWCI and risk IDs are red everywhere */
  .main { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
  .tt { color: var(--text-1); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: var(--text-md); }
  .pick { width: 180px; flex: none; }
  .when { flex: none; width: 84px; font-size: var(--text-sm); color: var(--text-2); font-variant-numeric: tabular-nums; }
  .when.soon { color: #b45309; }
  .none { padding: 14px; color: var(--text-3); font-size: var(--text-md); border-top: 1px solid var(--border-1); }
  .more { display: block; padding: 8px 14px; border-top: 1px solid var(--border-1); font-size: var(--text-md); }
  @media (max-width: 1000px) { .layout { grid-template-columns: 1fr; } .pick { width: 140px; } }
</style>

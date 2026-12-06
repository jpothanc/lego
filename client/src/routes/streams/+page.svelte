<script lang="ts">
  import { risksOn } from '$lib/session.svelte';
  // Streams — one card per stream with queue health; your streams first.
  // Each card shows its stream lead and risk leads.
  import { api, ApiError } from '$lib/api';
  import Icon from '$lib/components/Icon.svelte';
  import { can, session } from '$lib/session.svelte';
  import type { Team } from '$lib/types';
  import { ROLE_LABEL, withRole } from '$lib/streams';

  type Stats = { open: number; overdue: number; unassigned: number; due_7: number; high_score: number; top_sev: number };
  type Card = Team & { stats: Stats; mine: boolean; my_role: string | null; can_manage: boolean; applications: number };
  let data = $state<{ items: Card[]; no_team: Stats; top_severities: { code: string; label: string }[] } | null>(null);
  let error = $state<string | null>(null);
  let q = $state('');
  let onlyMine = $state(false);

  $effect(() => {
    if (!session.me) return;
    api.get<typeof data>('/api/v1/teams/overview').then((d) => (data = d))
      .catch((e) => (error = e instanceof ApiError ? e.message : String(e)));
  });

  const shown = $derived((data?.items ?? []).filter((t) =>
    (!onlyMine || t.mine) && (!q.trim() || (t.name + ' ' + t.members.map((m) => m.display_name).join(' ')).toLowerCase().includes(q.trim().toLowerCase()))));
  const sevLabel = $derived((data?.top_severities ?? []).map((s) => s.label).join(' + '));
  const leads = (t: Team) => withRole(t.members, 'risk_lead');
  const slead = (t: Team) => withRole(t.members, 'stream_lead');
  const initials = (n: string) => n.split(/[\s.]+/).filter(Boolean).slice(0, 2).map((x) => x[0]?.toUpperCase()).join('');
</script>

<div class="page dense">
  <div class="page-head">
    <div><h1>Streams</h1><div class="sub">Each stream owns its applications and risks — only its people (and admins) see them</div></div>
    <div class="row">
      <input class="find" bind:value={q} placeholder="Find a stream or person…" aria-label="Find a stream" />
      {#if data?.items.some((t) => t.mine)}
        <button class="btn sm toggle" class:on={onlyMine} onclick={() => (onlyMine = !onlyMine)}>My streams</button>
      {/if}
      {#if can('admin.users')}<a class="btn sm" href="/admin?tab=teams"><Icon name="settings" size={14} />Manage streams</a>{/if}
    </div>
  </div>

  {#if error}
    <div class="card empty"><strong>Couldn't load streams</strong>{error}</div>
  {:else if !data}
    <div class="cards">{#each [1, 2, 3, 4, 5, 6] as _}<div class="skeleton" style="height:130px"></div>{/each}</div>
  {:else if !data.items.length}
    <div class="card empty">
      <strong>No streams yet</strong>
      A stream (e.g. Agency Trading) owns applications and their risks. Its stream lead gets the overview, risk leads run it, members work it — and only they see its risks.
      {#if can('admin.users')}<br /><br /><a class="btn primary" href="/admin?tab=teams">Create the first stream</a>{:else}<br /><br />Ask an admin to set up your stream.{/if}
    </div>
  {:else}
    <div class="cards">
      {#each shown as t (t.id)}
        <a class="card team" href="/streams/{t.id}" style="--c:{t.color ?? '#9ca3af'}">
          <div class="th">
            <span class="sw"></span>
            <div class="tn"><b>{t.name}</b>
              <span class="muted small">{#if slead(t).length}Stream lead {slead(t).map((m) => m.display_name).join(', ')}{:else}No stream lead{/if}{#if leads(t).length}&nbsp;· risk lead {leads(t).map((m) => m.display_name).join(', ')}{/if}</span>
              <span class="muted small">{t.members.length} {t.members.length === 1 ? 'person' : 'people'} · {t.applications} application{t.applications === 1 ? '' : 's'}</span></div>
            {#if t.my_role}<span class="chip accent">{ROLE_LABEL[t.my_role] ?? 'your stream'}</span>{/if}
          </div>
          {#if risksOn()}<div class="nums">
            <div><b>{t.stats.open}</b><span>open</span></div>
            <div class:bad={t.stats.overdue > 0}><b>{t.stats.overdue}</b><span>overdue</span></div>
            <div class:warn={t.stats.unassigned > 0}><b>{t.stats.unassigned}</b><span>unassigned</span></div>
            <div class:bad={t.stats.high_score > 0}><b>{t.stats.high_score}</b><span>score ≥ 15</span></div>
          </div>
          {#if t.stats.open}
            <div class="bar" title="{t.stats.overdue} overdue · {t.stats.due_7} due within 7 days · {t.stats.open - t.stats.overdue - t.stats.due_7} later">
              <i class="o" style="width:{(t.stats.overdue / t.stats.open) * 100}%"></i>
              <i class="s" style="width:{(t.stats.due_7 / t.stats.open) * 100}%"></i>
            </div>
            <div class="foot muted small">{t.stats.top_sev} {sevLabel.toLowerCase()} · {t.stats.due_7} due in 7 days</div>
          {:else}
            <div class="foot muted small">Queue is clear.</div>
          {/if}{/if}
          <div class="people">
            {#each t.members.slice(0, 8) as m (m.user_id)}
              <span class="av" class:lead={m.role === 'risk_lead'} class:slead={m.role === 'stream_lead'} title="{m.display_name} · {ROLE_LABEL[m.role]}">{initials(m.display_name)}</span>
            {/each}
            {#if t.members.length > 8}<span class="more">+{t.members.length - 8}</span>{/if}
          </div>
        </a>
      {/each}
      {#if risksOn() && !onlyMine && !q.trim() && (can('risk.read_all') || data.no_team.open)}
        <a class="card team none" href="/risks?team=none&open=true">
          <div class="th"><span class="sw"></span><div class="tn"><b>No stream</b><span class="muted small">Open risks not in any stream — only admins and named people see these</span></div></div>
          <div class="nums">
            <div><b>{data.no_team.open}</b><span>open</span></div>
            <div class:bad={data.no_team.overdue > 0}><b>{data.no_team.overdue}</b><span>overdue</span></div>
            <div class:warn={data.no_team.unassigned > 0}><b>{data.no_team.unassigned}</b><span>unassigned</span></div>
            <div class:bad={data.no_team.high_score > 0}><b>{data.no_team.high_score}</b><span>score ≥ 15</span></div>
          </div>
          <div class="foot muted small">Put their applications in a stream (Applications → Stream) to route them →</div>
        </a>
      {/if}
    </div>
    {#if !shown.length}<div class="card empty"><strong>No match</strong>No stream or person matches “{q}”.</div>{/if}
  {/if}
</div>

<style>
  .find { width: 220px; height: 30px; }
  .toggle.on { background: var(--accent-soft); border-color: var(--accent); color: var(--accent-muted); }
  .cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 8px; }
  .team { display: flex; flex-direction: column; gap: 8px; padding: 10px 12px; color: var(--text-1); text-decoration: none; transition: border-color .12s, box-shadow .12s; }
  .team:hover { border-color: var(--border-3); box-shadow: var(--shadow-md); text-decoration: none; }
  .th { display: flex; align-items: center; gap: 10px; }
  .sw { flex: none; width: 12px; height: 12px; border-radius: 4px; background: var(--c); }
  .none .sw { background: var(--border-3); }
  .tn { display: flex; flex-direction: column; gap: 1px; min-width: 0; flex: 1; }
  .tn b { font-size: var(--text-base); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .nums { display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; }
  .nums div { display: flex; flex-direction: column; }
  .nums b { font-size: 15px; font-variant-numeric: tabular-nums; line-height: 1.1; }
  .nums span { font-size: var(--text-xs, 11px); color: var(--text-3); }
  .nums .bad b { color: var(--error); }
  .nums .warn b { color: #b45309; }
  .bar { display: flex; height: 6px; border-radius: 3px; background: var(--bg-3); overflow: hidden; }
  .bar .o { background: var(--error); }
  .bar .s { background: #f59e0b; }
  .foot { margin-top: -4px; }
  .people { display: flex; gap: 4px; flex-wrap: wrap; margin-top: auto; }
  .av { width: 22px; height: 22px; border-radius: 50%; display: inline-flex; align-items: center; justify-content: center; font-size: 10px; font-weight: 600;
    background: color-mix(in srgb, var(--c, #9ca3af) 16%, var(--bg-1)); color: var(--text-2); }
  .av.lead { box-shadow: 0 0 0 2px var(--c, #9ca3af); }
  .av.slead { background: var(--c, #9ca3af); color: #fff; }
  .more { font-size: var(--text-sm); color: var(--text-3); align-self: center; }
</style>

<script lang="ts">
  import { onLive } from '$lib/live.svelte';
  // Inbox of the risk team: what needs you (to sign off, to verify, blocked) beside the messages.
  import { api } from '$lib/api';
  import SwciInbox from './SwciInbox.svelte';
  import WorkItemDialog from './WorkItemDialog.svelte';
  import FilterMenu from './FilterMenu.svelte';
  import Icon from './Icon.svelte';
  import { crewFilterOptions, crewFits } from '$lib/crews.svelte';
  import WorkLine from './WorkLine.svelte';
  import { refreshInbox } from '$lib/inbox.svelte';
  import { personName } from '$lib/session.svelte';
  import ListTools from './ListTools.svelte';
  import SearchBox from './SearchBox.svelte';
  import { glide } from '$lib/glide';
  import { workTable } from '$lib/copy';
  import type { WorkItem } from '$lib/work';

  let items = $state.raw<WorkItem[] | null>(null);
  let error = $state('');
  let openId = $state<number | null>(null);
  async function load() {
    try { items = (await api.get<{ items: WorkItem[] }>('/api/v1/work/items?only=attention')).items; error = ''; } catch (e) { error = (e as Error).message; }
  }
  $effect(() => { load(); });
  // Something new arrived (live updates): reload at once.
  $effect(() => onLive(() => { if (openId === null) load(); }));
  let q = $state('');
  let crewSel = $state<string[]>([]);
  const crewOpts = $derived(crewFilterOptions([...new Map((items ?? []).map((w) => [w.application.id, w.application.crew])).values()]));
  const words = $derived(q.trim().toLowerCase().split(/\s+/).filter(Boolean));
  const hit = (w: WorkItem) => crewFits(crewSel, w.application.crew) && words.every((x) => `${w.application.swci} ${w.application.name} ${w.application.crew ?? ''} ${w.label} ${w.title} ${personName(w.status_by)} ${w.last_comment ?? ''}`.toLowerCase().includes(x));
  const sign = $derived((items ?? []).filter((w) => w.can_sign));
  const verify = $derived((items ?? []).filter((w) => w.can_verify));
  const blocked = $derived((items ?? []).filter((w) => w.can_manage && w.state === 'open' && w.status === 'blocked'));
  const TABS = $derived([{ k: 'sign', label: 'To sign off', icon: 'edit', n: sign.length }, { k: 'verify', label: 'To verify', icon: 'shield', n: verify.length }, { k: 'blocked', label: 'Blocked', icon: 'alert', n: blocked.length }]);
  let picked = $state('');
  const tab = $derived(picked || (TABS.find((t) => t.n)?.k ?? 'sign'));
  const list = $derived((tab === 'sign' ? sign : tab === 'verify' ? verify : blocked).filter(hit));
  const total = $derived(sign.length + verify.length + blocked.length);
  const NONE: Record<string, string> = { sign: 'Nothing is waiting for your sign-off.', verify: 'Nothing to verify.', blocked: 'Nothing is blocked.' };
</script>

<SwciInbox sub="What needs you, and what the SWCI leads reported." to="/explorer">
  {#snippet needs()}
    <div class="ph">
      <h3><Icon name="flag" size={15} />Needs you{#if total}<b class="nb">{total}</b>{/if}</h3>
      <span class="spacer"></span>
      {#if list.length}<ListTools rows={() => workTable(list)} name={`lego-${tab === 'sign' ? 'to-sign-off' : tab === 'verify' ? 'to-verify' : 'blocked'}`} />{/if}
      {#if tab === 'verify' && verify.length}<a class="btn ghost sm" href="/work?tab=verify" title="Close many at once">Verify queue →</a>{/if}
    </div>
    <div class="bar">
      <span class="glide" use:glide role="group" aria-label="What">
        {#each TABS as t (t.k)}<button class:on={tab === t.k} aria-pressed={tab === t.k} onclick={() => (picked = t.k)}><Icon name={t.icon} size={15} />{t.label}<em>{t.n}</em></button>{/each}
      </span>
      {#if crewOpts.length > 1 || crewSel.length}<FilterMenu label="Crew" bind:selected={crewSel} options={crewOpts} />{/if}
      <div class="qf"><SearchBox size="sm" bind:value={q} placeholder="Find a SWCI, item or person…" ariaLabel="Filter what needs you" /></div>
    </div>
    <div class="pb dense">
      {#if error}<div class="empty"><strong>Couldn't load</strong>{error}<br /><br /><button class="btn sm" onclick={load}>Retry</button></div>
      {:else if !items}{#each Array(5) as _}<div class="skeleton" style="height:36px;margin:6px 10px"></div>{/each}
      {:else}
        {#each list as w (w.id)}
          <WorkLine {w} dense sub={w.label} quote={`${personName(w.status_by)}${w.last_comment ? `: “${w.last_comment}”` : ''}`} onopen={() => (openId = w.id)}>
            {#snippet actions()}<button class="btn sm" class:primary={w.can_sign || w.can_verify} onclick={() => (openId = w.id)}>{w.can_sign ? 'Sign off' : w.can_complete ? 'Mark complete' : w.can_verify ? 'Verify' : 'Open'}</button>{/snippet}
          </WorkLine>
        {:else}<div class="empty"><span class="ok"><Icon name="check" size={18} /></span>{words.length || crewSel.length ? 'Nothing matches the filter.' : NONE[tab]}</div>{/each}
      {/if}
    </div>
  {/snippet}
</SwciInbox>

{#if openId !== null}<WorkItemDialog id={openId} onclose={() => (openId = null)} onchanged={() => { load(); refreshInbox(); }} />{/if}

<style>
  .ph { display: flex; align-items: center; gap: 8px; padding: 12px 14px 8px; }
  .ph h3 { display: flex; align-items: center; gap: 8px; margin: 0; font-size: 14.5px; font-weight: 700; letter-spacing: -.01em; }
  .ph h3 :global(svg) { color: var(--text-3); }
  .nb { padding: 1px 8px; border-radius: 999px; background: var(--mark); color: var(--mark-fg); font-size: var(--text-xs); font-weight: 650; }
  .spacer { flex: 1; }
  .bar { display: flex; align-items: center; gap: 8px; padding: 4px 14px 10px; border-bottom: 1px solid var(--border-1); flex-wrap: wrap; }
  .qf { flex: 1 1 160px; min-width: 140px; display: flex; } .qf > :global(.sb.sm) { flex: 1 1 auto; }
  .pb { flex: 1; min-height: 0; overflow: auto; padding: 6px 0 8px; }
  .empty { display: flex; align-items: center; justify-content: center; gap: 10px; padding: 40px 16px; color: var(--text-3); text-align: center; flex-wrap: wrap; }
  .empty strong { color: var(--text-1); }
  .ok { display: grid; place-items: center; width: 34px; height: 34px; border-radius: 11px; background: var(--success-soft); color: var(--success); }
</style>

<script lang="ts">
  // Stream people: stream lead / risk lead / member. Used by Administration
  // and by stream leads / risk leads on the stream page. The server enforces
  // who may do what; options here only mirror it.
  import { api, ApiError } from '$lib/api';
  import Icon from './Icon.svelte';
  import Select from './Select.svelte';
  import { askConfirm } from '$lib/confirm.svelte';
  import { loadMyTeams, people, personName, reloadMeta, searchPeople, userOptions } from '$lib/session.svelte';
  import { toast } from '$lib/toast.svelte';
  import type { TeamMember } from '$lib/types';
  import { ROLE_LABEL } from '$lib/streams';

  type Role = 'stream_lead' | 'risk_lead' | 'member';
  let {
    streamId, streamName, members, canManage = false, canSetRiskLead = false, canSetStreamLead = false, onchange,
  }: {
    streamId: number; streamName: string; members: TeamMember[]; canManage?: boolean; canSetRiskLead?: boolean;
    canSetStreamLead?: boolean; onchange?: () => void;
  } = $props();

  const ROLE_HINT: Record<Role, string> = {
    stream_lead: 'Sees the whole stream; manages risk leads and members',
    risk_lead: 'Runs the stream day to day; adds members; approves acceptances',
    member: 'Works the stream’s risks',
  };
  const assignable = $derived<Role[]>((['stream_lead', 'risk_lead', 'member'] as Role[]).filter((r) =>
    r === 'member' ? canManage : r === 'risk_lead' ? canSetRiskLead : canSetStreamLead));
  const canTouch = (m: TeamMember) => canManage && (m.role === 'member' || (m.role === 'risk_lead' && canSetRiskLead) || canSetStreamLead);

  // ── add ──────────────────────────────────────────────────────────────
  let pick = $state<string | null>(null);
  let role = $state<Role>('member');
  let newName = $state('');
  let newEmail = $state('');
  let errs = $state<Record<string, string>>({});
  let busy = $state(false);
  const isNew = $derived(!!pick && !people.items.some((p) => p.user_id.toLowerCase() === pick!.toLowerCase()));
  const options = $derived(userOptions().filter((o) => !members.some((m) => m.user_id.toLowerCase() === o.value.toLowerCase())));

  async function add() {
    if (!pick) return;
    busy = true; errs = {};
    try {
      await api.post(`/api/v1/streams/${streamId}/members`, { user_id: pick, role,
        display_name: isNew ? newName || undefined : undefined, email: isNew ? newEmail || undefined : undefined });
      toast(`${isNew ? newName || pick : personName(pick)} added as ${ROLE_LABEL[role].toLowerCase()}`, 'ok', 2500);
      pick = null; newName = ''; newEmail = ''; role = 'member';
      await done();
    } catch (e) {
      if (e instanceof ApiError) { errs = e.fieldErrors; if (!Object.keys(errs).length) toast(e.message, 'error', 5000); }
    } finally { busy = false; }
  }
  async function setRole(m: TeamMember, r: string | null) {
    if (!r || r === m.role) return;
    try {
      await api.post(`/api/v1/streams/${streamId}/members`, { user_id: m.user_id, role: r });
      toast(`${m.display_name} is now ${ROLE_LABEL[r].toLowerCase()}`, 'ok', 2200);
      await done();
    } catch (e) { toast((e as Error).message, 'error', 5000); }
  }
  async function remove(m: TeamMember) {
    if (!await askConfirm({ title: 'Remove from stream', message: `Remove ${m.display_name} from ${streamName}?`,
      detail: 'They will no longer see this stream’s risks, except ones they are personally named on.', tone: 'warn', confirmLabel: 'Remove' })) return;
    try { await api.del(`/api/v1/streams/${streamId}/members/${encodeURIComponent(m.user_id)}`); toast('Removed', 'ok', 2000); await done(); }
    catch (e) { toast((e as Error).message, 'error', 5000); }
  }
  async function done() { await Promise.all([reloadMeta(), loadMyTeams()]); onchange?.(); }

  const groups = $derived((['stream_lead', 'risk_lead', 'member'] as Role[]).map((r) => ({
    role: r, people: members.filter((m) => ((m.role as string) === 'lead' ? 'risk_lead' : m.role) === r) })));
</script>

<div class="sm">
  {#if canManage}
    <div class="add">
      <div class="grow"><Select bind:value={pick} {options} remoteSearch={searchPeople} allowCustom placeholder="Add a person (name or login)…" /></div>
      <div class="role"><Select size="sm" bind:value={role as any} options={assignable.map((r) => ({ value: r, label: ROLE_LABEL[r], hint: ROLE_HINT[r] }))} label="Role" /></div>
      <button class="btn sm primary" disabled={!pick || busy || (isNew && !newName.trim())} onclick={add}>{busy ? 'Adding…' : 'Add'}</button>
    </div>
    {#if isNew}
      <div class="newp">
        <span class="muted small"><b>{pick}</b> isn't in Lego yet — they'll be added as a User.</span>
        <div class="two">
          <input bind:value={newName} placeholder="Full name *" class:invalid={!!errs.display_name} />
          <input bind:value={newEmail} type="email" placeholder="Email (optional)" class:invalid={!!errs.email} />
        </div>
        {#if errs.display_name || errs.email}<span class="field-error">{errs.display_name || errs.email}</span>{/if}
      </div>
    {/if}
  {/if}

  {#each groups as g (g.role)}
    <div class="grp">
      <div class="gh"><span>{ROLE_LABEL[g.role]}{g.people.length > 1 ? 's' : ''}</span><span class="muted">{g.people.length}</span></div>
      {#each g.people as m (m.user_id)}
        <div class="p">
          <span class="av r-{g.role}">{m.display_name.slice(0, 1).toUpperCase()}</span>
          <span class="who"><b>{m.display_name}</b><small class="mono">{m.user_id}</small></span>
          <span class="spacer"></span>
          {#if canTouch(m) && assignable.length > 1}
            <div class="rs"><Select size="sm" value={(m.role as string) === 'lead' ? 'risk_lead' : m.role}
              options={assignable.map((r) => ({ value: r, label: ROLE_LABEL[r] }))} label="Role of {m.display_name}"
              onchange={(v) => setRole(m, v)} /></div>
          {/if}
          {#if canTouch(m)}
            <button class="btn ghost sm danger" onclick={() => remove(m)} aria-label="Remove {m.display_name}"><Icon name="x" size={13} /></button>
          {/if}
        </div>
      {:else}
        <div class="none muted small">{g.role === 'stream_lead' ? 'No stream lead yet' + (canSetStreamLead ? ' — add one above.' : ' — an admin assigns one.') : g.role === 'risk_lead' ? 'No risk lead yet.' : 'No members yet.'}</div>
      {/each}
    </div>
  {/each}
</div>

<style>
  .sm { display: flex; flex-direction: column; gap: 10px; }
  .add { display: flex; gap: 6px; align-items: center; }
  .grow { flex: 1; min-width: 0; }
  .role { width: 130px; flex: none; }
  .newp { display: flex; flex-direction: column; gap: 6px; padding: 8px 10px; border-radius: var(--radius-sm); background: var(--bg-2, var(--bg-3)); }
  .two { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; }
  .grp { display: flex; flex-direction: column; }
  .gh { display: flex; justify-content: space-between; font-size: 10px; text-transform: uppercase; letter-spacing: .05em; color: var(--text-3); padding: 4px 2px; border-bottom: 1px solid var(--border-1); }
  .p { display: flex; align-items: center; gap: 9px; padding: 6px 2px; border-bottom: 1px solid var(--border-1); }
  .av { width: 26px; height: 26px; border-radius: 50%; display: grid; place-items: center; font-size: 11px; font-weight: 700; background: var(--bg-3); color: var(--text-2); flex: none; }
  .av.r-stream_lead { background: var(--accent-strong); color: #fff; }
  .av.r-risk_lead { box-shadow: 0 0 0 2px var(--accent); }
  .who { display: flex; flex-direction: column; line-height: 1.2; min-width: 0; }
  .who small { color: var(--text-4); font-size: var(--text-xs); }
  .rs { width: 130px; }
  .none { padding: 6px 2px; }
</style>

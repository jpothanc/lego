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

  type Role = 'stream_admin' | 'stream_lead' | 'risk_lead' | 'member';
  let {
    streamId, streamName, members, canManage = false, canSetRiskLead = false, canSetStreamLead = false, canSetStreamAdmin = false, onchange,
  }: {
    streamId: number; streamName: string; members: TeamMember[]; canManage?: boolean; canSetRiskLead?: boolean;
    canSetStreamLead?: boolean; canSetStreamAdmin?: boolean; onchange?: () => void;
  } = $props();
  // A stream admin is a stream lead with the admin flag: shown, and set, as its own role.
  const roleOf = (m: TeamMember): Role => (m.admin ? 'stream_admin' : (m.role as string) === 'lead' ? 'risk_lead' : m.role);

  const ROLE_HINT: Record<Role, string> = {
    stream_admin: "A stream lead who also manages the stream's people in Users & access",
    stream_lead: 'Sees the whole stream; manages risk leads and members',
    risk_lead: 'Runs the stream day to day: prioritises, signs off, adds members',
    member: 'Works the stream’s items; risk team people are members',
  };
  const assignable = $derived<Role[]>((['stream_admin', 'stream_lead', 'risk_lead', 'member'] as Role[]).filter((r) =>
    r === 'member' ? canManage : r === 'risk_lead' ? canSetRiskLead : r === 'stream_lead' ? canSetStreamLead : canSetStreamAdmin));
  // Risk team people are members of a stream, never its leads.
  const isTeam = (m: TeamMember) => m.level === 'risk_member';
  const canTouch = (m: TeamMember) => canManage && (roleOf(m) === 'stream_admin' ? canSetStreamAdmin : m.role === 'member' || (m.role === 'risk_lead' && canSetRiskLead) || canSetStreamLead);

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
    if (!r || r === roleOf(m)) return;
    try {
      await api.post(`/api/v1/streams/${streamId}/members`, { user_id: m.user_id, role: r });
      toast(`${m.display_name} is now ${ROLE_LABEL[r].toLowerCase()}`, 'ok', 2200);
      await done();
    } catch (e) { toast((e as Error).message, 'error', 5000); }
  }
  async function remove(m: TeamMember) {
    if (!await askConfirm({ title: 'Remove from stream', message: `Remove ${m.display_name} from ${streamName}?`,
      detail: 'They will no longer see anything of this stream.', tone: 'warn', confirmLabel: 'Remove' })) return;
    try { await api.del(`/api/v1/streams/${streamId}/members/${encodeURIComponent(m.user_id)}`); toast('Removed', 'ok', 2000); await done(); }
    catch (e) { toast((e as Error).message, 'error', 5000); }
  }
  async function done() { await Promise.all([reloadMeta(), loadMyTeams()]); onchange?.(); }

  const groups = $derived((['stream_admin', 'stream_lead', 'risk_lead', 'member'] as Role[]).map((r) => ({
    role: r, people: members.filter((m) => roleOf(m) === r) })).filter((g) => g.role !== 'stream_admin' || g.people.length || canSetStreamAdmin));
</script>

<div class="ppl">
  {#if canManage}
    <div class="add">
      <div class="grow"><Select bind:value={pick} {options} remoteSearch={searchPeople} allowCustom placeholder="Add a person…" label="Person" /></div>
      <div class="role"><Select bind:value={role as any} options={assignable.map((r) => ({ value: r, label: ROLE_LABEL[r], hint: ROLE_HINT[r] }))} label="Role" /></div>
      <button class="btn primary" disabled={!pick || busy || (isNew && !newName.trim())} onclick={add}><Icon name="plus" size={14} />{busy ? 'Adding…' : 'Add'}</button>
    </div>
    {#if isNew}
      <div class="newp">
        <span><b>{pick}</b> isn't in Lego yet and will be added as a User.</span>
        <div class="two">
          <input bind:value={newName} placeholder="Full name *" aria-label="Full name" class:invalid={!!errs.display_name} />
          <input bind:value={newEmail} type="email" placeholder="Email (optional)" aria-label="Email" class:invalid={!!errs.email} />
        </div>
      </div>
    {/if}
    {#if Object.keys(errs).length}<span class="field-error">{Object.values(errs)[0]}</span>{/if}
  {/if}

  {#each groups as g (g.role)}
    <section>
      <h4>{ROLE_LABEL[g.role]}{g.people.length > 1 ? 's' : ''}<em>{g.people.length}</em></h4>
      {#each g.people as m (m.user_id)}
        <div class="p">
          <span class="av" class:top={g.role !== 'member'}>{m.display_name.split(/\s+/).map((x) => x[0]).slice(0, 2).join('').toUpperCase()}</span>
          <span class="who"><b>{m.display_name}</b><small>{m.user_id}</small></span>
          {#if isTeam(m)}<span class="lv">Risk team</span>{/if}
          <span class="spacer"></span>
          {#if canTouch(m) && assignable.length > 1 && !isTeam(m)}
            <div class="rs"><Select size="sm" value={roleOf(m)}
              options={assignable.map((r) => ({ value: r, label: ROLE_LABEL[r] }))} label="Role of {m.display_name}"
              onchange={(v) => setRole(m, v)} /></div>
          {/if}
          {#if canTouch(m)}<button class="rm" onclick={() => remove(m)} aria-label="Remove {m.display_name}" title="Remove from the stream"><Icon name="x" size={14} /></button>{/if}
        </div>
      {:else}
        <div class="none">{g.role === 'stream_admin' ? "Nobody yet: a stream admin manages this stream's people" : g.role === 'stream_lead' ? 'Nobody yet' + (canSetStreamLead ? '' : ': an admin appoints one') : 'Nobody yet'}</div>
      {/each}
    </section>
  {/each}
</div>

<style>
  .ppl { display: flex; flex-direction: column; gap: 10px; } .add { display: flex; gap: 6px; align-items: center; } .grow { flex: 1; min-width: 0; } .role { width: 130px; flex: none; }
  .newp { display: flex; flex-direction: column; gap: 8px; padding: 10px 12px; border-radius: 10px; background: var(--wash-2); color: var(--text-3); } .two { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
  section { display: flex; flex-direction: column; gap: 2px; }
  h4 { display: flex; align-items: center; gap: 6px; margin: 0 0 2px; font-size: 10.5px; font-weight: 700; letter-spacing: .06em; text-transform: uppercase; color: var(--text-4); }
  h4 em { padding: 0 6px; border-radius: 999px; background: var(--wash); font-style: normal; font-size: 10.5px; letter-spacing: 0; color: var(--text-3); line-height: 16px; }
  .p { display: flex; align-items: center; gap: 9px; height: 34px; padding: 0 6px; margin: 0 -6px; border-radius: 9px; transition: background .12s; } .p:hover { background: var(--wash-2); }
  .av { flex: none; display: grid; place-items: center; width: 24px; height: 24px; border-radius: 50%; background: var(--wash); color: var(--text-2); font-size: 10px; font-weight: 700; } .av.top { background: var(--sel); color: var(--sel-fg); }
  .who { display: flex; align-items: baseline; gap: 7px; min-width: 0; overflow: hidden; white-space: nowrap; } .who b { font-weight: 600; font-size: var(--text-md); overflow: hidden; text-overflow: ellipsis; } .who small { color: var(--text-4); font-size: var(--text-sm); font-family: var(--font-mono, monospace); }
  .lv { flex: none; padding: 0 7px; border-radius: 6px; background: var(--wash); color: var(--text-3); font-size: 10.5px; font-weight: 600; line-height: 18px; } .rs { flex: none; width: 118px; }
  .rm { flex: none; display: grid; place-items: center; width: 26px; height: 26px; padding: 0; border: 0; border-radius: 8px; background: none; color: var(--text-4); cursor: pointer; opacity: 0; transition: background .12s, color .12s, opacity .12s; } .p:hover .rm, .rm:focus-visible { opacity: 1; } .rm:hover { background: var(--error-soft); color: var(--error); }
  .none { padding: 2px 0 4px; color: var(--text-4); font-size: var(--text-sm); }
  @media (hover: none) { .rm { opacity: 1; } }
  @media (max-width: 560px) { .add { flex-wrap: wrap; } .grow { flex-basis: 100%; } .role { flex: 1; } .two { grid-template-columns: 1fr; } .rs { width: 108px; } .lv { display: none; } }
</style>

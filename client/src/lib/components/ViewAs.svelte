<script lang="ts">
  import Select from './Select.svelte';
  import { session } from '$lib/session.svelte';
  import { setViewAs } from '$lib/viewas';
  const list = $derived(session.me?.view_as ?? []);
  const ROLE: Record<string, string> = {
    admin: 'Admin', risk_lead: 'Risk lead', stream_lead: 'Stream lead',
    risk_member: 'Risk team', swci_lead: 'SWCI lead', crew: 'Crew', user: 'User',
  };
  function pick(v: string | null) {
    const u = list.find((x) => x.user_id === v);
    if (!u || u.user_id === session.me?.user_id) return;
    // Risk team and risk lead share the same home.
    const home = u.role === 'swci_lead' ? '/my' : u.role === 'crew' ? '/crews' : '/';
    // Stay in the chosen stream when the person works in it (admins see every stream).
    const s = session.me?.streams?.find((x) => x.id === session.me?.stream)?.name;
    setViewAs(u.is_default ? null : u.user_id, home, !!s && (u.role === 'admin' || !!u.streams?.includes(s)));
  }
</script>

{#if list.length}
  <div class="va" title={session.me?.signed_in_with_password ? 'Admins: see Lego as someone else, read-only. Recorded in the audit log' : 'Testing only: shown when Lego runs with dev sign-in'}>
    <span class="muted small">View as</span>
    <div class="w"><Select value={session.me?.user_id ?? null} options={list.map((u) => ({ value: u.user_id, label: `${u.display_name} · ${ROLE[u.role] ?? u.role}`, hint: u.streams?.length ? (u.streams.length > 1 ? `${u.streams.length} streams` : u.streams[0]) : u.role === 'admin' ? 'All streams' : 'No stream' }))} onchange={pick} label="View as" /></div>
  </div>
{/if}

<style>
  .va { display: flex; align-items: center; gap: 6px; }
  .w { width: 280px; }
  .va span { white-space: nowrap; }
  @media (max-width: 900px) { .va span { display: none; } .w { width: 200px; } }
  @media (max-width: 560px) { .va { flex: 40 1 0; min-width: 0; } .w { width: 100%; min-width: 0; } }
</style>

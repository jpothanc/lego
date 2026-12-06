<script lang="ts">
  // Which stream's data is on screen. Admins can look at all of them or one; people in several streams likewise.
  import Icon from './Icon.svelte';
  import Select from './Select.svelte';
  import { session } from '$lib/session.svelte';
  import { setStream } from '$lib/viewas';
  const list = $derived(session.me?.streams ?? []);
  const all = $derived(session.me?.sees_all_streams ? 'All streams' : 'All my streams');
  const now = $derived(session.me?.stream ? String(session.me.stream) : 'all');
</script>

{#if list.length > 1}
  <div class="st" title="Everything on screen is limited to the stream chosen here">
    <Select value={now} options={[{ value: 'all', label: all }, ...list.map((s) => ({ value: String(s.id), label: s.name, color: s.color }))]}
      onchange={(v) => { if (v && v !== now) setStream(v === 'all' ? null : v); }} label="Stream" /></div>
{:else if list.length === 1}
  <span class="one" title="Your stream"><i style="background:{list[0].color ?? 'var(--text-4)'}"></i>{list[0].name}</span>
{:else if session.me && !session.me.sees_all_streams && session.me.role !== 'swci_lead' && session.me.role !== 'crew' && !session.me.crews?.length && session.me.streams}
  <span class="one none" title="Ask an admin to add you to a stream"><Icon name="alert" size={13} />No stream yet</span>
{/if}

<style>
  .st { flex: none; width: 200px; }
  .one { flex: none; display: inline-flex; align-items: center; gap: 8px; padding: 7px 13px; border-radius: 999px; background: var(--wash); color: var(--text-2); font-weight: 600; font-size: var(--text-md); white-space: nowrap; } .one i { width: 9px; height: 9px; border-radius: 50%; } .none { color: var(--warning); }
  @media (max-width: 900px) { .st { width: 150px; } .one { max-width: 150px; overflow: hidden; text-overflow: ellipsis; } }
  @media (max-width: 560px) { .st { flex: 40 1 0; width: auto; min-width: 0; } .one { flex: 0 1 auto; min-width: 0; max-width: 110px; } }
</style>

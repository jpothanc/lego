<script lang="ts">
  // People with more than one access level pick the one they act in. Switching reloads the app.
  import { glide } from '$lib/glide';
  import { session } from '$lib/session.svelte';
  import { setActAs } from '$lib/viewas';
  const LEVEL: Record<string, string> = { admin: 'Admin', user: 'User', swci_lead: 'SWCI lead', risk_member: 'Risk team', crew: 'Crew' };
  const held = $derived(session.me?.can_act_as ?? []);
  const now = $derived(session.me?.role ?? '');
  function pick(lvl: string) {
    if (lvl === now) return;
    setActAs(lvl === held[0] ? null : lvl);
  }
</script>

{#if held.length > 1 && !session.me?.viewed_by}
  <div class="rs" title="You hold more than one access level. Pick the one to work in">
    <span class="muted small">Acting as</span>
    <span class="glide small" use:glide role="group" aria-label="Acting as">
      {#each held as lvl (lvl)}<button class:on={lvl === now} aria-pressed={lvl === now} onclick={() => pick(lvl)}>{LEVEL[lvl] ?? lvl}</button>{/each}
    </span>
  </div>
{/if}

<style>
  .rs { display: flex; align-items: center; gap: 6px; }
  .rs > span.muted { white-space: nowrap; }
  @media (max-width: 900px) { .rs > span.muted { display: none; } }
</style>

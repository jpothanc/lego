<script lang="ts">
  // Short, stable share links: /r/RSK-00012 resolves to the risk page. The key
  // never changes, so links pasted into emails, chats or tickets keep working.
  import { goto } from '$app/navigation';
  import { page } from '$app/state';
  import { api, ApiError } from '$lib/api';
  import Icon from '$lib/components/Icon.svelte';

  let error = $state<string | null>(null);
  $effect(() => {
    const key = page.params.key;
    api.get<{ id: number }>(`/api/v1/risks/key/${encodeURIComponent(key)}`)
      .then((r) => goto(`/risks/${r.id}`, { replaceState: true }))
      .catch((e) => (error = e instanceof ApiError && e.status === 404
        ? `${key} doesn't exist, or you don't have access to it.` : String((e as Error).message)));
  });
</script>

<div class="page">
  {#if error}
    <div class="card empty"><Icon name="link" size={24} /><strong>Link not available</strong>{error}<br /><br /><a class="btn" href="/risks">Go to Risk Explorer</a></div>
  {:else}
    <div class="muted" style="padding:40px;text-align:center">Opening {page.params.key}…</div>
  {/if}
</div>

<style>
  .empty { display: flex; flex-direction: column; align-items: center; gap: 6px; max-width: 480px; margin: 40px auto; padding: 32px; text-align: center; color: var(--text-3); }
  .empty strong { color: var(--text-1); font-size: var(--text-lg); }
</style>

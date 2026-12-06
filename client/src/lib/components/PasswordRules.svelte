<script lang="ts">
  // The password rules as a live checklist: each turns green as it is met.
  import Icon from './Icon.svelte';
  import { passed, RULES } from '$lib/password';

  let { password, login = '' }: { password: string; login?: string } = $props();
  const ok = $derived(passed(password, login));
</script>

<ul class="rules" aria-label="Password rules">
  {#each RULES as r (r.key)}
    <li class:ok={ok[r.key]}><span class="tick">{#if ok[r.key]}<Icon name="check" size={11} />{/if}</span>{r.label}</li>
  {/each}
</ul>

<style>
  .rules { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: 1fr 1fr; gap: 5px 14px; }
  li { display: flex; align-items: center; gap: 7px; font-size: var(--text-sm); color: var(--text-3); transition: color .15s; }
  .tick { flex: none; width: 15px; height: 15px; border-radius: 50%; border: 1.5px solid var(--border-3); display: grid; place-items: center; color: #fff; transition: background .15s, border-color .15s; }
  li.ok { color: var(--text-1); }
  li.ok .tick { background: #1f9d6b; border-color: #1f9d6b; }
  @media (max-width: 480px) { .rules { grid-template-columns: 1fr; } }
</style>

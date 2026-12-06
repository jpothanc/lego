<script lang="ts">
  import { goto } from '$app/navigation';
  import Icon from '$lib/components/Icon.svelte';
  import RiskForm from '$lib/components/RiskForm.svelte';
  import { can } from '$lib/session.svelte';
  import { toast } from '$lib/toast.svelte';
</script>

<div class="page narrow dense">
  <div class="page-head">
    <div>
      <a class="small back" href="/risks"><Icon name="arrowLeft" size={13} />Risk Explorer</a>
      <h1>Raise a risk</h1>
      <div class="sub">It starts in the initial lifecycle status and is recorded in the audit trail.</div>
    </div>
  </div>
  {#if can('risk.create')}
    <RiskForm onsaved={(r) => { toast(`${r.risk_key} raised`); goto(`/risks/${r.id}`); }} oncancel={() => history.back()} />
  {:else}
    <div class="card empty"><strong>You can't raise risks</strong>Ask an administrator for the Risk Lead or Application Owner role.</div>
  {/if}
</div>

<style>
  .narrow { max-width: 880px; }
  .back { display: inline-flex; align-items: center; gap: 4px; color: var(--text-3); margin-bottom: 6px; }
</style>

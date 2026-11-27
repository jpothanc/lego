<script lang="ts">
  // Compact risk detail for Explorer Quick review (RHS). Fast load, key facts,
  // simple lifecycle moves; complex steps send the user to the full page.
  import { api, ApiError } from '$lib/api';
  import Badge from './Badge.svelte';
  import Icon from './Icon.svelte';
  import ScoreChip from './ScoreChip.svelte';
  import { ago, fmtDate, relDays } from '$lib/format';
  import { cat, personName, sev, stat } from '$lib/session.svelte';
  import { toast } from '$lib/toast.svelte';
  import type { AllowedTransition, Risk } from '$lib/types';

  let {
    riskId = null,
    onchanged,
  }: {
    riskId?: number | null;
    onchanged?: (r: Risk) => void;
  } = $props();

  let risk = $state<Risk | null>(null);
  let error = $state<string | null>(null);
  let loading = $state(false);
  let busy = $state(false);

  $effect(() => {
    const id = riskId;
    risk = null; error = null;
    if (!id) return;
    loading = true;
    const ctl = new AbortController();
    api.get<Risk>(`/api/v1/risks/${id}`, ctl.signal)
      .then((r) => { risk = r; error = null; })
      .catch((e) => { if (e.name !== 'AbortError') error = e instanceof ApiError ? e.message : String(e); })
      .finally(() => { if (!ctl.signal.aborted) loading = false; });
    return () => ctl.abort();
  });

  function needsFull(t: AllowedTransition) {
    return !!(t.requires_approval || t.requires_evidence || t.requires_expiry || t.requires_reason);
  }

  async function runTransition(t: AllowedTransition) {
    if (!risk) return;
    if (needsFull(t)) {
      window.location.href = `/risks/${risk.id}?move=${encodeURIComponent(t.to_status)}`;
      return;
    }
    busy = true;
    try {
      const updated = await api.post<Risk>(`/api/v1/risks/${risk.id}/transition`, {
        to_status: t.to_status, version: risk.version,
      });
      risk = updated;
      toast(t.label || 'Updated');
      onchanged?.(updated);
    } catch (e) {
      toast(e instanceof ApiError ? e.message : String(e), 'error');
    } finally { busy = false; }
  }
</script>

{#if !riskId}
  <div class="empty">
    <Icon name="list" size={22} />
    <strong>Select a risk</strong>
    <p class="muted">Click a row on the left, or use ↑ ↓ / j k to move.</p>
  </div>
{:else if loading && !risk}
  <div class="pad">
    <div class="skeleton" style="height:28px;width:40%;margin-bottom:12px"></div>
    <div class="skeleton" style="height:18px;width:70%;margin-bottom:8px"></div>
    <div class="skeleton" style="height:120px"></div>
  </div>
{:else if error}
  <div class="empty"><strong>Couldn’t load risk</strong><p class="muted">{error}</p></div>
{:else if risk}
  <div class="pane">
    <header class="head">
      <div class="ids muted small">
        <span class="mono">{risk.risk_key}</span>
        <span>·</span>
        <span>{cat(risk.category_code)?.label}</span>
        <span>·</span>
        <span>{ago(risk.updated_at)}</span>
      </div>
      <h2>{risk.title}</h2>
      <div class="badges">
        <Badge kind="severity" code={risk.severity_code} />
        <Badge kind="status" code={risk.status_code} />
        {#if risk.inherent_score}<ScoreChip score={risk.inherent_score} />{/if}
        {#if risk.is_overdue}<span class="chip danger"><Icon name="alert" size={12} />{relDays(risk.days_to_due)}</span>
        {:else if risk.days_to_due != null && risk.days_to_due <= 15}<span class="chip warn"><Icon name="clock" size={12} />{relDays(risk.days_to_due)}</span>{/if}
        {#each risk.initiatives ?? [] as i}
          <a class="chip" href={`/initiatives/${i.id}`} style="--c:{i.color}"><i class="dot" style="background:{i.color}"></i>{i.name}</a>
        {/each}
        {#each risk.tags.slice(0, 4) as t}<Badge kind="tag" code={t} />{/each}
      </div>
      <div class="acts">
        {#each (risk.allowed_transitions ?? []).slice(0, 4) as t (t.to_status)}
          <button class="btn sm" style="--c:{t.color}" disabled={busy} onclick={() => runTransition(t)}
            title={needsFull(t) ? 'Opens full page (reason / evidence / approval)' : t.label}>
            <i class="tdot"></i>{t.label}{#if needsFull(t)}…{/if}
          </button>
        {/each}
        <a class="btn sm primary" href={`/risks/${risk.id}`}><Icon name="external" size={13} />Full page</a>
        {#if risk.can_edit}<a class="btn sm" href={`/risks/${risk.id}?edit=1`}><Icon name="edit" size={13} />Edit</a>{/if}
      </div>
    </header>

    <dl class="facts">
      <div><dt>Due</dt><dd class:late={risk.is_overdue}>{fmtDate(risk.due_date)}{#if risk.days_to_due != null}<small> · {relDays(risk.days_to_due)}</small>{/if}</dd></div>
      <div><dt>Remediation</dt><dd>{personName(risk.remediation_owner) || '—'}</dd></div>
      <div><dt>Risk owner</dt><dd>{personName(risk.risk_owner) || '—'}</dd></div>
      <div><dt>Stream</dt><dd>{risk.team?.name || '—'}</dd></div>
      <div class="span"><dt>SWCI</dt>
        <dd class="apps">{#each risk.applications as a}<a class="chip mono" href={`/applications/${a.id}`}>{a.swci}</a>{:else}<span class="muted">—</span>{/each}</dd>
      </div>
    </dl>

    <section>
      <h3>Description</h3>
      <p class="prose">{risk.description || '—'}</p>
    </section>
    <section>
      <h3>Remediation plan</h3>
      <p class="prose">{risk.remediation_plan || 'No plan recorded yet.'}</p>
    </section>
  </div>
{/if}

<style>
  .empty {
    display: flex; flex-direction: column; align-items: center; justify-content: center;
    gap: 6px; height: 100%; min-height: 240px; text-align: center; color: var(--text-3); padding: 24px;
  }
  .pad { padding: 16px; }
  .pane { display: flex; flex-direction: column; gap: 14px; padding: 14px 16px 24px; }
  .head { display: flex; flex-direction: column; gap: 8px; }
  .ids { display: flex; flex-wrap: wrap; gap: 6px; }
  h2 { margin: 0; font-size: var(--text-xl); line-height: 1.25; }
  .badges { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
  .acts { display: flex; flex-wrap: wrap; gap: 6px; }
  .tdot { width: 7px; height: 7px; border-radius: 50%; background: var(--c, var(--accent)); display: inline-block; }
  .dot { width: 7px; height: 7px; border-radius: 50%; display: inline-block; }
  a.chip { text-decoration: none; display: inline-flex; align-items: center; gap: 5px; }
  .facts {
    display: grid; grid-template-columns: 1fr 1fr; gap: 8px 14px; margin: 0;
    padding: 10px 12px; background: var(--bg-2); border-radius: var(--radius-sm); border: 1px solid var(--border-1);
    font-size: var(--text-md);
  }
  .facts .span { grid-column: 1 / -1; }
  .facts div { display: grid; grid-template-columns: 100px 1fr; gap: 6px; align-items: baseline; }
  dt { margin: 0; color: var(--text-4); font-weight: 600; font-size: var(--text-xs); text-transform: uppercase; letter-spacing: 0.03em; }
  dd { margin: 0; }
  .late { color: var(--error); font-weight: 600; }
  .apps { display: flex; flex-wrap: wrap; gap: 4px; }
  section h3 { margin: 0 0 6px; font-size: var(--text-sm); color: var(--text-3); text-transform: uppercase; letter-spacing: 0.04em; }
  .prose { margin: 0; white-space: pre-wrap; color: var(--text-1); font-size: var(--text-base); line-height: 1.45; max-height: 180px; overflow: auto; }
  @media (max-width: 700px) {
    .facts { grid-template-columns: 1fr; }
    .facts div { grid-template-columns: 90px 1fr; }
  }
</style>

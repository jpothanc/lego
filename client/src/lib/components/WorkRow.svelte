<script lang="ts">
  // One prioritised item on one line, for long lists (Priorities, a SWCI's page). The whole row opens it.
  import type { Snippet } from 'svelte';
  import { ago, fmtDate, relDays } from '$lib/format';
  import { personName } from '$lib/session.svelte';
  import { isoIn, REPORTED, stage, WORK, type WorkItem } from '$lib/work';

  let { w, onopen, swci = false, lead: before }: { w: WorkItem; onopen: () => void; swci?: boolean; lead?: Snippet } = $props();
  const days = $derived(Math.round((Date.parse(w.due_date) - Date.parse(isoIn(0))) / 864e5));
  const color = $derived(w.state === 'done' ? '#1f8a5b' : REPORTED.includes(w.status) ? '#a87400' : WORK[w.status]?.color ?? '#8c8c8c');
  const what = $derived(w.can_ack ? 'Accept' : w.can_sign ? 'Sign off' : w.can_complete ? 'Complete' : w.can_verify ? 'Verify' : '');
  const said = $derived([w.note, w.last_comment && w.last_comment !== w.note ? `“${w.last_comment}”` : ''].filter(Boolean).join(' · '));
</script>

<div class="r" class:sw={swci} style="--c:{color}"><div class="w">
  {#if before}{@render before()}{/if}
  <button class="hit" onclick={onopen} title={said || undefined}>
    {#if swci}<em title={w.application.name}>{w.application.swci}</em>{/if}
    <b title={w.title}>{w.title}</b><span class="in">{w.label}</span><span class="by">{w.assignee ? personName(w.assignee) : 'All leads'}</span>
    <span class="st"><i></i><span>{stage(w).replace('awaiting sign-off', 'sign off')}</span></span>
    {#if w.state === 'done'}<time class="due" title={fmtDate(w.signed_at!)}>{ago(w.signed_at!)}</time>{:else}<time class="due" class:late={w.overdue} title={relDays(days)}>{fmtDate(w.due_date)}</time>{/if}
    <span class="go" class:act={!!what}>{what}</span>
  </button>
</div></div>

<style>
  .r { container-type: inline-size; } .w { display: flex; align-items: center; border-radius: 10px; } .w:hover { background: var(--wash-2); } .hit { flex: 1; min-width: 0; display: grid; grid-template-columns: minmax(0, 1.7fr) minmax(0, 1fr) 112px 148px 92px 96px; align-items: center; gap: 12px; height: 34px; padding: 0 10px; border: 0; background: none; color: var(--text-1); font: inherit; text-align: left; cursor: pointer; } .sw .hit { grid-template-columns: 92px minmax(0, 1.7fr) minmax(0, 1fr) 112px 148px 92px 96px; }
  .hit > * { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } em { font-style: normal; font-family: var(--font-mono); font-weight: 600; color: var(--accent); } b { font-weight: 580; } .in, .by { color: var(--text-3); } .st { display: flex; align-items: center; gap: 8px; color: var(--text-2); } .st i { flex: none; width: 8px; height: 8px; border-radius: 50%; background: var(--c); } .st span { overflow: hidden; text-overflow: ellipsis; } .due { text-align: right; color: var(--text-2); font-variant-numeric: tabular-nums; } .due.late { color: var(--error); font-weight: 640; } .go { justify-self: end; max-width: 100%; } .go.act { padding: 2px 10px; border-radius: 999px; background: var(--sel); color: var(--sel-fg); font-size: 12px; font-weight: 640; }
  @container (max-width: 1060px) { .in { display: none; } .hit { grid-template-columns: minmax(0, 1fr) 92px 132px 88px 84px; } .sw .hit { grid-template-columns: 92px minmax(0, 1fr) 92px 132px 88px 84px; } }
  @container (max-width: 780px) { .by { display: none; } .hit { grid-template-columns: minmax(0, 1fr) 132px 88px 84px; } .sw .hit { grid-template-columns: 92px minmax(0, 1fr) 132px 88px 84px; } }
  @container (max-width: 600px) { .hit, .sw .hit { display: flex; flex-wrap: wrap; gap: 1px 10px; height: auto; min-height: 44px; padding: 7px 10px; } b { flex: 1 1 100%; white-space: normal; } .by { display: none; } .st { flex: 1; min-width: 0; } em, .st, .due { font-size: var(--text-md); } }
</style>

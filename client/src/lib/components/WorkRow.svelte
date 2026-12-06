<script lang="ts">
  // One prioritised item on one line, for long lists (Priorities, a SWCI's page). The whole row opens it.
  import type { Snippet } from 'svelte';
  import Icon from './Icon.svelte';
  import { copyWork, itemMenu } from '$lib/copy';
  import { ago, fmtDate, relDays } from '$lib/format';
  import { personName } from '$lib/session.svelte';
  import { isoIn, REPORTED, stage, WORK, type WorkItem } from '$lib/work';

  // picked: a tick box (true/false), a blank in its place (null), or no column at all (undefined).
  let { w, onopen, swci = false, lead: before, onmenu, picked, onpick }:
    { w: WorkItem; onopen: () => void; swci?: boolean; lead?: Snippet; onmenu?: (e: MouseEvent) => void; picked?: boolean | null; onpick?: () => void } = $props();
  const open = (e: MouseEvent) => { if ((e.ctrlKey || e.metaKey) && typeof picked === 'boolean') onpick?.(); else onopen(); };
  const days = $derived(Math.round((Date.parse(w.due_date) - Date.parse(isoIn(0))) / 864e5));
  const color = $derived(w.state === 'done' ? '#1f8a5b' : REPORTED.includes(w.status) ? '#a87400' : WORK[w.status]?.color ?? '#8c8c8c');
  const what = $derived(w.can_ack ? 'Accept' : w.can_sign ? 'Sign off' : w.can_complete ? 'Complete' : w.can_verify ? 'Verify' : '');
  const said = $derived([w.note, w.last_comment && w.last_comment !== w.note ? `“${w.last_comment}”` : ''].filter(Boolean).join(' · '));
</script>

<div class="r" class:sw={swci} style="--c:{color}"><div class="w" class:on={picked === true} role="group" oncontextmenu={(e) => (onmenu ? onmenu(e) : itemMenu(e, w, onopen))}>
  {#if picked !== undefined}<span class="pk">{#if picked !== null}<input type="checkbox" checked={picked} onchange={() => onpick?.()} aria-label="Select to chase" title="Select to chase" />{/if}</span>{/if}
  {#if before}{@render before()}{/if}
  <button class="hit" onclick={open} title={said || undefined}>
    {#if swci}<em title={w.application.name}>{w.application.swci}</em>{/if}
    <b title={w.title}>{w.title}</b><span class="in">{w.label}</span><span class="by">{w.assignee ? personName(w.assignee) : 'All leads'}</span>
    <span class="st"><i></i><span>{stage(w).replace('awaiting sign-off', 'sign off')}</span></span>
    {#if w.state === 'done'}<time class="due" title={fmtDate(w.signed_at!)}>{ago(w.signed_at!)}</time>{:else}<time class="due" class:late={w.overdue} title={relDays(days)}>{fmtDate(w.due_date)}</time>{/if}
    <span class="go" class:act={!!what}>{what}</span>
  </button>
  <button class="cp" onclick={() => copyWork(w)} title="Copy to clipboard" aria-label="Copy to clipboard"><Icon name="copy" size={13} /></button>
</div></div>

<style>
  .r { container-type: inline-size; } .w { display: flex; align-items: center; border-radius: 8px; } .w:hover { background: var(--wash-2); } .hit { flex: 1; min-width: 0; display: grid; grid-template-columns: minmax(0, 1.7fr) minmax(0, 1fr) 104px 136px 80px 84px; align-items: center; gap: 10px; height: 28px; padding: 0 8px; border: 0; background: none; color: var(--text-1); font: inherit; font-size: var(--text-md); text-align: left; cursor: pointer; } .sw .hit { grid-template-columns: 84px minmax(0, 1.7fr) minmax(0, 1fr) 104px 136px 80px 84px; }
  .hit > * { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } em { font-style: normal; font-family: var(--font-mono); font-size: var(--text-id); font-weight: 600; color: var(--accent); } b { font-weight: 560; } .in, .by { color: var(--text-3); font-size: var(--text-sm); } .st { display: flex; align-items: center; gap: 6px; color: var(--text-2); font-size: var(--text-sm); } .st i { flex: none; width: 7px; height: 7px; border-radius: 50%; background: var(--c); } .st span { overflow: hidden; text-overflow: ellipsis; } .due { text-align: right; color: var(--text-2); font-size: var(--text-sm); font-variant-numeric: tabular-nums; } .due.late { color: var(--error); font-weight: 640; } .go { justify-self: end; max-width: 100%; } .go.act { padding: 1px 8px; border-radius: 999px; background: var(--sel); color: var(--sel-fg); font-size: 11px; font-weight: 640; }
  .cp { flex: none; display: grid; place-items: center; width: 22px; height: 22px; margin-right: 4px; border: 0; border-radius: 7px; background: none; color: var(--text-3); cursor: pointer; opacity: 0; transition: opacity .1s; }
  .w.on { background: var(--sel); } .pk { flex: none; display: grid; place-items: center; width: 24px; } .pk input { margin: 0; }
  .w:hover .cp, .cp:focus-visible { opacity: 1; } .cp:hover { background: var(--wash); color: var(--text-1); } @media (hover: none) { .cp { opacity: 1; } }
  @container (max-width: 1060px) { .in { display: none; } .hit { grid-template-columns: minmax(0, 1fr) 92px 132px 88px 84px; } .sw .hit { grid-template-columns: 92px minmax(0, 1fr) 92px 132px 88px 84px; } }
  @container (max-width: 780px) { .by { display: none; } .hit { grid-template-columns: minmax(0, 1fr) 132px 88px 84px; } .sw .hit { grid-template-columns: 92px minmax(0, 1fr) 132px 88px 84px; } }
  @container (max-width: 600px) { .hit, .sw .hit { display: flex; flex-wrap: wrap; gap: 1px 10px; height: auto; min-height: 44px; padding: 7px 10px; } b { flex: 1 1 100%; white-space: normal; } .by { display: none; } .st { flex: 1; min-width: 0; } em, .st, .due { font-size: var(--text-md); } }
</style>

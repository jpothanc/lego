<script lang="ts">
  // One prioritised item in a list (My work, Inbox, a SWCI's page): what, where it stands, when, and what to do.
  import type { Snippet } from 'svelte';
  import Icon from './Icon.svelte';
  import { copyWork, itemMenu } from '$lib/copy';
  import { fmtDate, relDays, ago } from '$lib/format';
  import { personName } from '$lib/session.svelte';
  import { isoIn, REPORTED, stage, WORK, type WorkItem } from '$lib/work';

  let { w, sub, onopen, swci = true, quote = '', actions, lead: before, dense = false, onmenu, picked = false }:
    { w: WorkItem; sub: string; onopen: () => void; swci?: boolean; quote?: string; actions?: Snippet; lead?: Snippet; dense?: boolean;
      onmenu?: (e: MouseEvent) => void; picked?: boolean } = $props();
  const days = $derived(Math.round((Date.parse(w.due_date) - Date.parse(isoIn(0))) / 864e5));
  const icon = $derived(w.state === 'done' ? 'check' : w.status === 'blocked' ? 'alert' : w.status === 'verify' ? 'eye' : REPORTED.includes(w.status) ? 'edit' : w.status === 'in_progress' ? 'refresh' : 'clock');
  const color = $derived(w.state === 'done' ? '#1f8a5b' : REPORTED.includes(w.status) ? '#a87400' : WORK[w.status]?.color ?? '#8c8c8c');
</script>

<!-- svelte-ignore a11y_no_static_element_interactions -->
<div class="l" class:dense class:picked style="--c:{color}" oncontextmenu={(e) => { if ((e.target as HTMLElement).closest('input, textarea')) return; if (onmenu) onmenu(e); else itemMenu(e, w, onopen); }}>
  {#if before}{@render before()}{/if}
  <button class="hit" onclick={onopen}>
    <span class="ic"><Icon name={icon} size={dense ? 12 : 15} /></span>
    <span class="tx"><b>{w.title}</b><span class="s">{#if swci}<em>{w.application.swci}</em>&ensp;{/if}{sub}</span>{#if quote}<span class="q">{quote}</span>{/if}</span>
    <span class="st">{stage(w)}</span>
    <span class="due" class:late={w.overdue} class:soon={!w.overdue && days <= 2 && w.state === 'open' && !REPORTED.includes(w.status)}>{#if w.state === 'done'}<b>{ago(w.signed_at!)}</b><small>{personName(w.signed_by)}</small>{:else}<b>{fmtDate(w.due_date)}</b><small>{relDays(days)}</small>{/if}</span>
  </button>
  <button class="cp" onclick={() => copyWork(w)} title="Copy to clipboard" aria-label="Copy to clipboard"><Icon name="copy" size={13} /></button>
  {#if actions}<span class="ac">{@render actions()}</span>{/if}
</div>

<style>
  .l { display: flex; align-items: center; gap: 4px; padding: 0 14px 0 6px; margin: 0 8px; border-radius: 16px; transition: background .12s; } .l:hover { background: var(--row-hover); } .hit { flex: 1; min-width: 0; display: flex; align-items: center; gap: 12px; padding: 7px 8px; border: 0; background: none; font: inherit; color: var(--text-1); text-align: left; cursor: pointer; }
  .ic { flex: none; display: grid; place-items: center; width: 30px; height: 30px; border-radius: 10px; color: color-mix(in srgb, var(--c) 78%, var(--text-1)); background: color-mix(in srgb, var(--c) 14%, transparent); } .tx { flex: 1; min-width: 0; display: flex; flex-direction: column; line-height: 1.35; } .tx b { font-weight: 630; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } .s { color: var(--text-3); font-size: var(--text-md); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } em { font-style: normal; font-family: var(--font-mono); font-size: var(--text-id); font-weight: 600; color: var(--accent); } .q { color: var(--text-4); font-size: var(--text-sm); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .st { flex: none; padding: 3px 10px; border-radius: 999px; font-size: var(--text-md); font-weight: 600; color: color-mix(in srgb, var(--c) 72%, var(--text-1)); background: color-mix(in srgb, var(--c) 12%, transparent); } .due { flex: none; width: 108px; text-align: right; line-height: 1.35; } .due b { display: block; font-weight: 600; } .due small { color: var(--text-4); font-size: var(--text-sm); } .late b, .late small { color: var(--error); } .soon small { color: var(--warning); font-weight: 600; } .ac { flex: none; display: flex; gap: 6px; }
  .cp { flex: none; display: grid; place-items: center; width: 26px; height: 26px; border: 0; border-radius: 7px; background: none; color: var(--text-3); cursor: pointer; opacity: 0; transition: opacity .1s; }
  .l:hover .cp, .cp:focus-visible { opacity: 1; } .cp:hover { background: var(--wash); color: var(--text-1); } @media (hover: none) { .cp { opacity: 1; } }
  /* Dense: one tighter row (Inbox panes). */
  .dense { margin: 0 6px; border-radius: 10px; padding-right: 8px; } .dense .hit { gap: 9px; padding: 4px 6px; } .dense .ic { width: 20px; height: 20px; border-radius: 6px; }
  .dense .tx, .dense .due { line-height: 1.25; }
  .dense .tx b { font-size: var(--text-md); } .dense .s, .dense .q { font-size: var(--text-sm); } .dense .st { max-width: 120px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; padding: 2px 8px; font-size: var(--text-sm); } .dense .due { width: 88px; font-size: var(--text-sm); }
  .l.picked, .l.picked:hover { background: var(--sel-row); }
  @media (max-width: 760px) { .l { flex-wrap: wrap; padding: 0 6px 8px; margin: 0 2px; } .hit { flex-wrap: wrap; gap: 6px 12px; flex-basis: 100%; } .tx { flex-basis: calc(100% - 60px); } .tx b, .s, .q { white-space: normal; } .st { margin-left: 42px; } .due { width: auto; margin-left: auto; } .ac { margin-left: 50px; } .hit { padding: 10px 8px; } }
</style>

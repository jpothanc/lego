<script lang="ts">
  // The SWCIs beside a SWCI's page: go to another one without going back. Always in the same order, so
  // the list doesn't jump while working through it. On small screens: a menu with previous and next.
  import { goto } from '$app/navigation';
  import { glide } from '$lib/glide';
  import Icon from './Icon.svelte';
  import SearchBox from './SearchBox.svelte';
  import Select from './Select.svelte';
  import type { AppRow } from '$lib/work';

  let { apps, id, view = $bindable('all'), find = $bindable('') }: { apps: AppRow[]; id: number; view?: 'all' | 'todo'; find?: string } = $props();
  const list = $derived.by(() => {
    const ws = find.trim().toLowerCase().split(/\s+/).filter(Boolean);
    return apps.filter((a) => (view === 'all' || a.todo > 0 || a.id === id) && ws.every((x) => `${a.swci} ${a.name} ${a.leads.map((l) => l.display_name).join(' ')}`.toLowerCase().includes(x)));
  });
  const at = $derived(list.findIndex((a) => a.id === id));
  const to = (a?: AppRow) => a && goto('/work/' + a.id, { noScroll: true, keepFocus: true });
  const step = (n: number) => to(at < 0 ? list[0] : list[at + n]);
  const STEP = 80;
  let cap = $state(STEP);
  let box = $state<HTMLElement | null>(null);
  $effect(() => { void find; void view; cap = STEP; });
  // Bring the open one into view, also when it is far down the list.
  $effect(() => { if (at >= cap) cap = at + 20; const i = at; queueMicrotask(() => box?.querySelector<HTMLElement>(`[data-i="${i}"]`)?.scrollIntoView({ block: 'nearest' })); });
  function key(e: KeyboardEvent) {
    if (!e.altKey || (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') || document.querySelector('[role=dialog]')) return;
    e.preventDefault(); step(e.key === 'ArrowDown' ? 1 : -1);
  }
</script>

<svelte:window onkeydown={key} />

<aside class="card rail">
  <div class="hd"><SearchBox size="sm" bind:value={find} placeholder="Find a SWCI or person…" ariaLabel="Find a SWCI" /></div>
  <div class="vw"><span class="small" use:glide role="group" aria-label="Which SWCIs">{#each [['all', 'All', apps.length], ['todo', 'To prioritise', apps.filter((a) => a.todo > 0).length]] as [k, l, n]}<button class:on={view === k} aria-pressed={view === k} onclick={() => (view = k as 'all' | 'todo')}>{l}<em>{n}</em></button>{/each}</span></div>
  <div class="ls" bind:this={box} onscroll={(e) => { const x = e.currentTarget; if (x.scrollHeight - x.scrollTop - x.clientHeight < 300 && cap < list.length) cap += STEP; }}>
    {#each list.slice(0, cap) as a, i (a.id)}<a href="/work/{a.id}" data-i={i} class:on={a.id === id} aria-current={a.id === id ? 'page' : undefined} data-sveltekit-noscroll title="{a.name}: {a.todo} to prioritise, {a.open} prioritised{a.overdue ? `, ${a.overdue} overdue` : ''}"><b>{a.swci}</b><span>{a.name}</span>{#if a.overdue}<i class="late">{a.overdue}</i>{/if}{#if a.todo}<i>{a.todo}</i>{/if}</a>
    {:else}<p>No SWCI matches.</p>{/each}
  </div>
  <div class="ft">The number is how many items are not prioritised yet; red is overdue</div>
</aside>
<div class="jump"><button class="btn sm" disabled={at === 0 || !list.length} onclick={() => step(-1)} aria-label="Previous SWCI" title="Previous SWCI (Alt+↑)"><Icon name="arrowLeft" size={14} /></button>
  <div><Select size="sm" value={String(id)} options={apps.map((a) => ({ value: String(a.id), label: `${a.swci} ${a.name}`, hint: a.todo ? `${a.todo} to prioritise` : undefined }))} label="SWCI" onchange={(x) => x && to(apps.find((a) => String(a.id) === x))} /></div>
  <button class="btn sm nx" disabled={at === list.length - 1} onclick={() => step(1)} aria-label="Next SWCI" title="Next SWCI (Alt+↓)"><Icon name="arrowLeft" size={14} /></button></div>

<style>
  .rail { position: sticky; top: 64px; display: flex; flex-direction: column; height: calc(100vh - 80px); padding: 0; overflow: hidden; } .hd { display: flex; padding: 8px 8px 4px; } .hd > :global(*) { flex: 1; } .vw { padding: 0 8px 4px; } .ls { flex: 1; min-height: 0; overflow-y: auto; padding: 0 4px 4px; } .ls a { display: flex; align-items: center; gap: 6px; height: 26px; padding: 0 6px 0 8px; border-radius: 8px; color: var(--text-1); font-size: var(--text-md); text-decoration: none; scroll-margin: 40px; } .ls a:hover { background: var(--wash-2); } .ls a.on { background: var(--sel); } .ls b { flex: none; font-family: var(--font-mono); font-size: var(--text-id); font-weight: 600; color: var(--accent); } .ls span { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  i { flex: none; display: inline-flex; align-items: center; justify-content: center; min-width: 18px; height: 16px; padding: 0 5px; border-radius: 999px; background: var(--wash); color: var(--text-2); font-size: 10.5px; font-style: normal; font-weight: 700; line-height: 1; font-variant-numeric: tabular-nums; } i.late { background: color-mix(in srgb, var(--error) 13%, transparent); color: var(--error); } p { padding: 8px; color: var(--text-4); font-size: var(--text-sm); } .ft { padding: 5px 10px 6px; border-top: 1px solid var(--line-soft); color: var(--text-4); font-size: 11px; line-height: 1.3; }
  .jump { display: none; align-items: center; gap: 6px; margin-bottom: 10px; } .jump > div { flex: 1; min-width: 0; } .nx :global(svg) { transform: rotate(180deg); }
  @media (max-width: 1100px) { .rail { display: none; } .jump { display: flex; } }
</style>

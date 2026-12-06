<script lang="ts">
  // The app's right-click menu (lib/menu.svelte.ts): icons, hints, sub-menus, keyboard (↑ ↓ → ← Enter Esc), kept in view.
  import { tick } from 'svelte';
  import Icon from './Icon.svelte';
  import { pushEscape } from '$lib/escape';
  import { closeMenu, menu, type MenuItem } from '$lib/menu.svelte';
  import { track } from '$lib/usage.svelte';

  let box = $state<HTMLDivElement | null>(null);
  let pos = $state({ x: 0, y: 0 });
  let active = $state(-1);
  let sub = $state<{ i: number; x: number; y: number; active: number } | null>(null);
  let subBox = $state<HTMLDivElement | null>(null);

  const usable = (xs: MenuItem[]) => xs.map((x, i) => (!x.head && !x.disabled ? i : -1)).filter((i) => i >= 0);

  // Open: place it inside the window, focus it, Esc closes.
  $effect(() => {
    if (!menu.open) { sub = null; return; }
    active = -1; sub = null;
    pos = { x: menu.x, y: menu.y };
    tick().then(() => {
      if (!box) return;
      const r = box.getBoundingClientRect(), pad = 8;
      pos = { x: Math.max(pad, Math.min(menu.x, innerWidth - r.width - pad)), y: Math.max(pad, Math.min(menu.y, innerHeight - r.height - pad)) };
      box.focus({ preventScroll: true });
    });
    const off = pushEscape(() => (sub ? (sub = null) : closeMenu()));
    const away = (e: Event) => { const t = e.target as HTMLElement; if (!t?.closest?.('.cmenu')) closeMenu(); };
    const gone = () => closeMenu();
    window.addEventListener('mousedown', away, true);
    window.addEventListener('contextmenu', away, true);
    window.addEventListener('resize', gone);
    window.addEventListener('scroll', gone, true);
    window.addEventListener('blur', gone);
    return () => {
      off();
      window.removeEventListener('mousedown', away, true);
      window.removeEventListener('contextmenu', away, true);
      window.removeEventListener('resize', gone);
      window.removeEventListener('scroll', gone, true);
      window.removeEventListener('blur', gone);
    };
  });

  async function openSub(i: number, el: HTMLElement, focusFirst = false) {
    const r = el.getBoundingClientRect();
    sub = { i, x: r.right + 2, y: r.top - 5, active: focusFirst ? usable(menu.items[i].items ?? [])[0] ?? -1 : -1 };
    await tick();
    if (!subBox) return;
    const s = subBox.getBoundingClientRect(), pad = 8;
    sub = { ...sub, x: r.right + s.width + pad > innerWidth ? Math.max(pad, r.left - s.width - 2) : r.right + 2, y: Math.max(pad, Math.min(r.top - 5, innerHeight - s.height - pad)) };
  }
  function run(it: MenuItem) {
    if (it.disabled || it.head || it.items) return;
    closeMenu();
    track('Menu', it.label);
    it.act?.();
  }
  function move(list: MenuItem[], from: number, step: number) {
    const u = usable(list);
    if (!u.length) return -1;
    const at = u.indexOf(from);
    if (at < 0) return step > 0 ? u[0] : u[u.length - 1];
    return u[(at + step + u.length) % u.length];
  }
  function key(e: KeyboardEvent) {
    const inSub = !!sub && sub.active >= 0;
    const list = inSub ? menu.items[sub!.i].items ?? [] : menu.items;
    const cur = inSub ? sub!.active : active;
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      const n = move(list, cur, e.key === 'ArrowDown' ? 1 : -1);
      if (inSub) sub = { ...sub!, active: n }; else { active = n; sub = null; }
    } else if (e.key === 'ArrowRight' && !inSub && active >= 0 && menu.items[active]?.items) {
      e.preventDefault();
      const el = box?.querySelectorAll<HTMLElement>('[data-i]')[active];
      if (el) openSub(active, el, true);
    } else if (e.key === 'ArrowLeft' && inSub) {
      e.preventDefault(); sub = null;
    } else if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      const it = list[cur];
      if (!it) return;
      if (it.items && !inSub) { const el = box?.querySelectorAll<HTMLElement>('[data-i]')[cur]; if (el) openSub(cur, el, true); }
      else run(it);
    } else if (e.key === 'Tab') { e.preventDefault(); closeMenu(); }
  }
</script>

{#snippet row(it: MenuItem, i: number, on: boolean, inSub: boolean)}
  {#if it.sep}<hr />{/if}
  {#if it.head}<div class="mh">{it.label}</div>
  {:else}
    <button type="button" role="menuitem" data-i={i} class:on class:danger={it.danger} disabled={it.disabled} aria-haspopup={it.items ? 'menu' : undefined}
      aria-expanded={it.items ? sub?.i === i : undefined}
      onmouseenter={(e) => { if (inSub) { sub = { ...sub!, active: i }; } else { active = i; if (it.items) openSub(i, e.currentTarget); else sub = null; } }}
      onclick={(e) => (it.items && !inSub ? openSub(i, e.currentTarget, true) : run(it))}>
      <span class="ic">{#if it.checked}<Icon name="check" size={14} />{:else if it.icon}<Icon name={it.icon} size={15} />{/if}</span>
      <span class="lb">{it.label}</span>
      {#if it.items}<span class="ar"><Icon name="chevronRight" size={13} /></span>{:else if it.hint}<kbd>{it.hint}</kbd>{/if}
    </button>
  {/if}
{/snippet}

{#if menu.open}
  <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
  <div class="cmenu" role="menu" tabindex="-1" aria-label={menu.title || 'Actions'} bind:this={box} style="left:{pos.x}px; top:{pos.y}px" onkeydown={key} oncontextmenu={(e) => e.preventDefault()}>
    {#if menu.title}<div class="tt">{menu.title}</div>{/if}
    {#each menu.items as it, i}{@render row(it, i, active === i || sub?.i === i, false)}{/each}
  </div>
  {#if sub && menu.items[sub.i]?.items}
    <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
    <div class="cmenu subm" role="menu" tabindex="-1" bind:this={subBox} style="left:{sub.x}px; top:{sub.y}px" onkeydown={key} oncontextmenu={(e) => e.preventDefault()}>
      {#each menu.items[sub.i].items ?? [] as it, i}{@render row(it, i, sub.active === i, true)}{/each}
    </div>
  {/if}
{/if}

<style>
  .cmenu { position: fixed; z-index: 400; min-width: 210px; max-width: 320px; max-height: calc(100vh - 16px); overflow: auto; padding: 5px;
    border: 1px solid var(--glass-line); border-radius: 12px; background: var(--glass); backdrop-filter: blur(14px) saturate(1.2);
    box-shadow: 0 1px 2px rgba(14, 18, 32, .06), 0 12px 32px -10px rgba(14, 18, 32, .28); outline: none;
    animation: pop .12s cubic-bezier(.2, .9, .3, 1); transform-origin: top left; }
  @keyframes pop { from { opacity: 0; transform: scale(.97) translateY(-2px); } }
  .tt { padding: 6px 9px 6px; margin-bottom: 2px; border-bottom: 1px solid var(--line-soft); color: var(--text-3); font-size: var(--text-sm); font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  button { display: flex; align-items: center; gap: 9px; width: 100%; height: 30px; padding: 0 9px 0 7px; border: 0; border-radius: 8px; background: none;
    color: var(--text-1); font: inherit; font-size: var(--text-md); text-align: left; cursor: pointer; }
  button.on:not(:disabled) { background: var(--sel); color: var(--sel-fg); }
  button:disabled { opacity: .42; cursor: default; }
  .ic { flex: none; display: grid; place-items: center; width: 18px; color: var(--text-3); }
  button.on .ic { color: var(--sel-fg); }
  .lb { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  kbd { flex: none; font-family: var(--font-mono); font-size: 11px; color: var(--text-4); }
  button.on kbd { color: color-mix(in srgb, var(--sel-fg) 70%, transparent); }
  .ar { flex: none; display: grid; place-items: center; color: var(--text-4); }
  button.danger { color: var(--error); } button.danger .ic { color: var(--error); }
  button.danger.on { background: var(--error-soft); color: var(--error); }
  hr { border: 0; border-top: 1px solid var(--line-soft); margin: 4px 4px; }
  .mh { padding: 7px 9px 3px; font-size: 11px; font-weight: 700; letter-spacing: .04em; text-transform: uppercase; color: var(--text-4); }
  @media (prefers-reduced-motion: reduce) { .cmenu { animation: none; } }
</style>

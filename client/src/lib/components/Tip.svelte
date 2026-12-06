<script lang="ts">
  // The one tooltip for the app. Mount it once. Every `title` on the page
  // becomes this tip — the black browser tooltip never shows.
  import { onMount } from 'svelte';

  let text = $state('');
  let open = $state(false);
  let ready = $state(false);
  let x = $state(0);
  let y = $state(0);
  let below = $state(false);
  let arrow = $state(16);
  let box = $state<HTMLDivElement | null>(null);

  let anchor: Element | null = null;
  let wait: ReturnType<typeof setTimeout> | undefined;

  onMount(() => {
    const onScroll = () => hide();
    document.addEventListener('scroll', onScroll, true);
    // Take every title as soon as it appears, so the browser's black tip never has time to show.
    const sweep = (root: ParentNode) => root.querySelectorAll('[title]').forEach((el) => claim(el));
    sweep(document);
    const seen = new MutationObserver((recs) => {
      for (const rec of recs) {
        if (rec.type === 'attributes' && rec.target instanceof Element && rec.target.hasAttribute('title')) claim(rec.target);
        else if (rec.type === 'childList') rec.addedNodes.forEach((n) => { if (n instanceof Element) { if (n.hasAttribute('title')) claim(n); sweep(n); } });
      }
    });
    seen.observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ['title'] });
    return () => {
      document.removeEventListener('scroll', onScroll, true);
      seen.disconnect();
    };
  });

  function claim(el: Element): string {
    const raw = el.getAttribute('title');
    if (raw != null) {
      el.setAttribute('data-tip', raw);
      el.removeAttribute('title');
      return raw.trim();
    }
    return (el.getAttribute('data-tip') || '').trim();
  }

  function hostOf(node: EventTarget | null): Element | null {
    let n = node instanceof Element ? node : null;
    while (n && n !== document.documentElement) {
      if (n.hasAttribute('title') || n.hasAttribute('data-tip')) return n;
      n = n.parentElement;
    }
    return null;
  }

  function hide() {
    clearTimeout(wait);
    wait = undefined;
    open = false;
    ready = false;
    text = '';
    anchor = null;
  }

  function place() {
    if (!anchor || !box) return;
    const r = anchor.getBoundingClientRect();
    if (r.width === 0 && r.height === 0) { hide(); return; }
    const w = box.offsetWidth;
    const h = box.offsetHeight;
    const gap = 8;
    const pad = 8;
    const under = r.top < h + gap + pad;
    let left = r.left + r.width / 2 - w / 2;
    left = Math.max(pad, Math.min(left, window.innerWidth - w - pad));
    below = under;
    x = left;
    y = under ? r.bottom + gap : r.top - h - gap;
    arrow = Math.max(12, Math.min(r.left + r.width / 2 - left, w - 12));
    ready = true;
  }

  function arm(el: Element, delay: number) {
    const next = claim(el);
    if (!next) {
      if (anchor === el) hide();
      return;
    }
    // Moving inside the same control must not restart the delay.
    if (el === anchor) {
      text = next;
      return;
    }
    clearTimeout(wait);
    anchor = el;
    open = false;
    ready = false;
    text = next;
    wait = setTimeout(() => {
      if (anchor === el) open = true;
    }, delay);
  }

  function onOver(e: PointerEvent) {
    if (e.pointerType === 'touch') return;
    const el = hostOf(e.target);
    if (!el) return;
    arm(el, 380);
  }

  function onOut(e: PointerEvent) {
    if (!anchor) return;
    const to = e.relatedTarget;
    if (to instanceof Node && anchor.contains(to)) return;
    if (hostOf(e.target) !== anchor && !(e.target instanceof Node && anchor.contains(e.target))) return;
    // Still inside the control (moving between its children, or a leave with no target).
    if (e.clientX || e.clientY) {
      const hit = document.elementFromPoint(e.clientX, e.clientY);
      if (hit && anchor.contains(hit)) return;
    }
    hide();
  }

  function onFocusIn(e: FocusEvent) {
    const el = hostOf(e.target);
    if (el) arm(el, 200);
  }

  function onFocusOut(e: FocusEvent) {
    if (!anchor) return;
    const to = e.relatedTarget;
    if (to instanceof Node && anchor.contains(to)) return;
    hide();
  }

  function onKey(e: KeyboardEvent) {
    if (e.key === 'Escape') hide();
  }

  $effect(() => {
    if (open && box && text) place();
  });
</script>

<svelte:window
  onpointerover={onOver}
  onpointerout={onOut}
  onfocusin={onFocusIn}
  onfocusout={onFocusOut}
  onkeydown={onKey}
  onpointerdown={hide}
/>

{#if open && text}
  <div
    class="tip"
    class:below
    class:ready
    bind:this={box}
    style="left:{x}px; top:{y}px; --arrow:{arrow}px"
    role="tooltip"
  >{text}</div>
{/if}

<style>
  .tip {
    position: fixed;
    z-index: 400;
    max-width: min(300px, calc(100vw - 16px));
    padding: 7px 10px;
    border-radius: 10px;
    background: var(--bg-elev);
    color: var(--text-1);
    border: 1px solid var(--border-2);
    box-shadow: 0 1px 2px rgba(14, 18, 32, .06), 0 10px 28px -8px rgba(14, 18, 32, .22);
    font-size: var(--text-sm);
    font-weight: 600;
    line-height: 1.4;
    letter-spacing: -0.01em;
    white-space: pre-wrap;
    pointer-events: none;
    visibility: hidden;
  }
  .tip.ready {
    visibility: visible;
    animation: tip-in .12s ease-out;
  }
  .tip::after {
    content: '';
    position: absolute;
    left: var(--arrow);
    width: 8px;
    height: 8px;
    background: var(--bg-elev);
    border-right: 1px solid var(--border-2);
    border-bottom: 1px solid var(--border-2);
    transform: translate(-50%, 50%) rotate(45deg);
    bottom: 0;
  }
  .tip.below::after {
    bottom: auto;
    top: 0;
    transform: translate(-50%, -50%) rotate(225deg);
  }
  @keyframes tip-in {
    from { opacity: 0; }
    to { opacity: 1; }
  }
  @media (prefers-reduced-motion: reduce) {
    .tip { animation: none; }
  }
</style>

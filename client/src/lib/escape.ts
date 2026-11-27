// One Escape key, one layer. Anything that can be dismissed (dialogs, the
// Quick add drawer, menus, popovers, full-screen views) registers while it is
// open; Escape closes only the most recently opened layer. This stops a
// single key press from closing a dropdown *and* the dialog behind it.
//
// Components that already handle Escape themselves (open pickers, in-cell
// editors) stop propagation, so they are never double-closed here.

type Layer = { id: number; close: () => void };
const stack: Layer[] = [];
let seq = 0;
let installed = false;

function onKey(e: KeyboardEvent) {
  if (e.key !== 'Escape' || e.defaultPrevented || !stack.length) return;
  e.preventDefault();
  stack[stack.length - 1].close();
}

/** Register a dismissible layer; returns the unregister function. */
export function pushEscape(close: () => void): () => void {
  if (!installed && typeof window !== 'undefined') {
    window.addEventListener('keydown', onKey);
    installed = true;
  }
  const id = ++seq;
  stack.push({ id, close });
  return () => {
    const i = stack.findIndex((l) => l.id === id);
    if (i >= 0) stack.splice(i, 1);
  };
}

/** Svelte action: `<div use:escape={close}>` — registered while mounted. */
export function escape(_node: HTMLElement, close: () => void) {
  let current = close;
  const pop = pushEscape(() => current());
  return { update(next: () => void) { current = next; }, destroy: pop };
}

export function layersOpen(): number {
  return stack.length;
}

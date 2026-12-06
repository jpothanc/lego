// The right-click menu, one for the whole app (drawn by ContextMenu.svelte in the layout).
// Open it from anywhere: openMenu(event, items). Items may have an icon, a shortcut hint, a sub-menu and a danger tone.

export interface MenuItem {
  label: string;
  icon?: string;
  hint?: string;
  act?: () => void;
  items?: MenuItem[];        // a sub-menu (opens on hover or →)
  sep?: boolean;             // a line above it
  head?: boolean;            // a small heading, not clickable
  disabled?: boolean;
  danger?: boolean;
  checked?: boolean;         // a tick in front (the current status, say)
}

export const menu = $state<{ open: boolean; x: number; y: number; items: MenuItem[]; title: string }>({ open: false, x: 0, y: 0, items: [], title: '' });

/** Opens the menu at the pointer (or at x/y). Items left empty after filtering do nothing. */
export function openMenu(at: MouseEvent | { x: number; y: number }, items: (MenuItem | false | null | undefined)[], title = ''): void {
  const list = tidy(items.filter(Boolean) as MenuItem[]);
  if (!list.length) return;
  if ('preventDefault' in at) { at.preventDefault(); at.stopPropagation(); }
  const x = 'clientX' in at ? at.clientX : at.x, y = 'clientY' in at ? at.clientY : at.y;
  Object.assign(menu, { open: true, x, y, items: list, title });
}
export function closeMenu(): void { menu.open = false; }

/** No line at the top, none twice. */
function tidy(xs: MenuItem[]): MenuItem[] {
  return xs.map((x, i) => (i === 0 && x.sep ? { ...x, sep: false } : x));
}

/** Move a popup to the end of <body>, so no blurred, clipped or transformed ancestor can trap it. */
export function portal(node: HTMLElement) {
  document.body.appendChild(node);
  return { destroy() { node.remove(); } };
}

/** A tab bar whose highlight glides to the chosen tab (the child with class "on"). Looks: .glide in ui.css. */
export function glide(node: HTMLElement) {
  let frame = 0, first = true;
  function place() {
    const on = node.querySelector<HTMLElement>(':scope > .on');
    node.style.setProperty('--gx', `${on?.offsetLeft ?? 0}px`);
    node.style.setProperty('--gw', `${on?.offsetWidth ?? 0}px`);
    node.style.setProperty('--gy', `${on?.offsetTop ?? 0}px`);
    node.style.setProperty('--gh', `${on?.offsetHeight ?? 0}px`);
    node.classList.toggle('none', !on);
    // Keep the chosen tab in view when the bar scrolls (phones).
    if (on && node.scrollWidth > node.clientWidth) node.scrollTo({ left: on.offsetLeft - (node.clientWidth - on.offsetWidth) / 2, behavior: first ? 'auto' : 'smooth' });
    // Only from the second time on: it shouldn't fly in from the left when the page opens.
    if (first && on) { first = false; setTimeout(() => node.classList.add('moves'), 60); }
  }
  const later = () => { cancelAnimationFrame(frame); frame = requestAnimationFrame(place); };
  node.classList.add('glide');
  place();
  const sees = new MutationObserver((l) => { if (l.some((m) => m.target !== node || m.type !== 'attributes')) place(); });
  sees.observe(node, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ['class'] });
  const sized = new ResizeObserver(later);
  sized.observe(node);
  document.fonts?.ready.then(place);
  return { destroy() { sees.disconnect(); sized.disconnect(); cancelAnimationFrame(frame); } };
}

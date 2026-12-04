// "View as": try Lego as someone else. Only offered, and only honoured by the
// server, in dev sign-in (auth.mode: dev). Kept per browser tab.
const KEY = 'lego.viewAs';
const STREAM = 'lego.stream';
export function viewAs(): string | null {
  try { return sessionStorage.getItem(KEY); } catch { return null; }
}
/** keepStream: the person works in the chosen stream, so it stays chosen. */
export function setViewAs(user: string | null, to = '/', keepStream = false) {
  try { if (user) sessionStorage.setItem(KEY, user); else sessionStorage.removeItem(KEY); if (!keepStream) sessionStorage.removeItem(STREAM); } catch { /* storage blocked */ }
  location.href = to;   // a full load: nothing of the previous person stays on screen
}
/** The stream chosen in the header; the server limits everything to it. Per browser tab. */
export function chosenStream(): string | null {
  try { return sessionStorage.getItem(STREAM); } catch { return null; }
}
export function setStream(id: string | null, to?: string) {
  try { if (id) sessionStorage.setItem(STREAM, id); else sessionStorage.removeItem(STREAM); } catch { /* storage blocked */ }
  // Stay on the same screen, but not on a record: it may belong to the stream being left.
  location.href = to ?? '/' + location.pathname.split('/')[1] + (location.pathname.startsWith('/admin') ? location.search : '');
}
export const viewAsHeaders = (): Record<string, string> => {
  const u = viewAs(), s = chosenStream();
  return { ...(u ? { 'X-User': u } : {}), ...(s ? { 'X-Stream': s } : {}) };
};

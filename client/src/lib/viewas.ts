// "View as": see Lego as someone else. With dev sign-in, for anyone (testing). With password sign-in,
// for Admins only and read-only: the server checks the signed-in Admin on every request, and each
// switch is recorded in the audit log (POST /auth/view-as). Kept per browser tab. An Admin may switch on
// "Make changes as …" to act for that person (to test a workflow end to end): requests then carry X-View-Act,
// the server makes the change with that person's rights, and the audit names the Admin (acted_by).
const KEY = 'lego.viewAs';
const STREAM = 'lego.stream';
export function viewAs(): string | null {
  try { return sessionStorage.getItem(KEY); } catch { return null; }
}
const ACTING = 'lego.viewAct';
/** Making changes as the person viewed: on only for that person, in this tab, until switched off or left. */
export function viewActing(): boolean {
  try { const u = viewAs(); return !!u && sessionStorage.getItem(ACTING) === u; } catch { return false; }
}
export function setViewActing(on: boolean) {
  try { const u = viewAs(); if (on && u) sessionStorage.setItem(ACTING, u); else sessionStorage.removeItem(ACTING); } catch { /* storage blocked */ }
}
import { toast } from './toast.svelte';

let passwords = false;
/** Set by the session: with password sign-in, a switch is first recorded by the server. */
export function usePasswordViewAs(on: boolean) { passwords = on; }
/** Forget a choice the server no longer honours (that person left, or you are not an Admin any more). */
export function dropViewAs() {
  try { sessionStorage.removeItem(KEY); sessionStorage.removeItem(ACTING); } catch { /* storage blocked */ }
}
/** keepStream: the person works in the chosen stream, so it stays chosen. */
export async function setViewAs(user: string | null, to = '/', keepStream = false) {
  if (passwords) {
    const r = await fetch((import.meta.env.VITE_API_BASE ?? '') + '/api/v1/auth/view-as', {
      method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ user_id: user }) });
    if (!r.ok && user) { toast((await r.json().catch(() => null))?.error?.message ?? 'Could not view as that person.', 'error', 5000); return; }
  }
  try { if (user) sessionStorage.setItem(KEY, user); else sessionStorage.removeItem(KEY); sessionStorage.removeItem(ACTING); if (!keepStream) sessionStorage.removeItem(STREAM); } catch { /* storage blocked */ }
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
/** Someone with more than one access level (say Admin and Risk team) acts in one at a time. Kept per browser;
 *  the server honours it only for a level the person holds, so a stale choice simply falls back to their main one. */
const ACT = 'lego.actAs';
export function actAs(): string | null {
  try { return localStorage.getItem(ACT); } catch { return null; }
}
export function setActAs(role: string | null) {
  try { if (role) localStorage.setItem(ACT, role); else localStorage.removeItem(ACT); sessionStorage.removeItem(STREAM); } catch { /* storage blocked */ }
  location.href = '/';  // a full load: menus, landing page and rights all follow the new level
}
export const viewAsHeaders = (): Record<string, string> => {
  const u = viewAs(), s = chosenStream(), a = actAs();
  return { ...(u ? { 'X-User': u } : {}), ...(u && viewActing() ? { 'X-View-Act': '1' } : {}), ...(s ? { 'X-Stream': s } : {}), ...(a ? { 'X-Act-As': a } : {}) };
};

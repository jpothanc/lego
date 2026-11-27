// Unread notifications count for the header bell. Polls cheaply while the tab
// is visible; any screen that reads items calls refreshInbox() to update it.
import { api } from '$lib/api';

export const inbox = $state({ unread: 0 });

let timer: ReturnType<typeof setInterval> | null = null;

export async function refreshInbox() {
  try {
    const r = await api.get<{ unread: number }>('/api/v1/inbox/count');
    inbox.unread = r.unread;
  } catch { /* offline / signed out: keep last value */ }
}

export function startInboxPolling(everyMs = 45000) {
  if (timer) return;
  refreshInbox();
  timer = setInterval(() => { if (document.visibilityState === 'visible') refreshInbox(); }, everyMs);
  document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') refreshInbox(); });
}

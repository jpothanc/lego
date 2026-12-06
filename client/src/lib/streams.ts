// Streams (stored as "teams"): Agency Trading, Cash Equities, … Each has a
// stream lead (overview), risk lead(s) (run it, add people, approve) and members.
import type { TeamMember } from '$lib/types';

export const ROLE_LABEL: Record<string, string> = {
  stream_admin: 'Stream admin', stream_lead: 'Stream lead', risk_lead: 'Risk lead', member: 'Member', lead: 'Risk lead',
};

export function withRole(members: TeamMember[], role: 'stream_lead' | 'risk_lead' | 'member'): TeamMember[] {
  return members.filter((m) => (m.role === ('lead' as string) ? 'risk_lead' : m.role) === role);
}

export function names(members: TeamMember[]): string {
  return members.map((m) => m.display_name).join(', ');
}

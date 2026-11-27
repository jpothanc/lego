// Risk filters <-> URL query string. The Explorer, dashboard drill-downs and
// saved views all speak this one format (same keys as GET /api/v1/risks).

export const LIST_KEYS = ['status', 'severity', 'category', 'application_id', 'tag', 'initiative', 'region', 'business_area', 'team',
  'likelihood', 'impact', 'residual_likelihood', 'residual_impact'] as const;
export const SCALAR_KEYS = ['q', 'owner', 'risk_owner', 'remediation_owner', 'open', 'overdue', 'due_within',
  'due_from', 'due_to', 'unassigned', 'mine', 'my_teams', 'closed_within',
  'score_min', 'residual_min', 'unscored', 'accepted_within', 'awaiting_approval'] as const;

export type Filters = Record<string, string | string[]>;

export function readFilters(sp: URLSearchParams): Filters {
  const f: Filters = {};
  for (const k of LIST_KEYS) {
    const v = sp.getAll(k).flatMap((x) => x.split(',')).filter(Boolean);
    if (v.length) f[k] = v;
  }
  for (const k of SCALAR_KEYS) {
    const v = sp.get(k);
    if (v) f[k] = v;
  }
  for (const [k] of sp) {
    if (k.startsWith('attr.')) {
      const v = sp.getAll(k).flatMap((x) => x.split(',')).filter(Boolean);
      if (v.length) f[k] = v;
    }
  }
  return f;
}

export function toQuery(f: Filters, extra: Record<string, string | number | undefined> = {}): string {
  const u = new URLSearchParams();
  for (const [k, v] of Object.entries(f)) {
    if (Array.isArray(v)) { if (v.length) u.set(k, v.join(',')); }
    else if (v !== '' && v !== undefined) u.set(k, v);
  }
  for (const [k, v] of Object.entries(extra)) if (v !== undefined && v !== '') u.set(k, String(v));
  const s = u.toString();
  return s ? '?' + s : '';
}

export function explorerHref(f: Filters): string {
  return '/risks' + toQuery(f);
}

export function countActive(f: Filters): number {
  return Object.entries(f).filter(([k, v]) => k !== 'q' && (Array.isArray(v) ? v.length : v)).length;
}

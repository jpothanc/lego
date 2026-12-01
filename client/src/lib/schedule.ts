// When a scheduled report goes out. Mirrors ReportService._schedule_due on the server.
export interface When { cadence: string; weekday: number | null; hour_local: number }
export const WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
export const hhmm = (h: number) => `${String(h).padStart(2, '0')}:00`;
export const ordinal = (n: number) => n + (n % 100 >= 11 && n % 100 <= 13 ? 'th' : ['th', 'st', 'nd', 'rd'][n % 10] ?? 'th');
export const cadenceLabel = (c: string) => (c === 'weekly' ? 'Weekly' : c === 'monthly' ? 'Monthly' : 'Daily');
export const whenText = (s: When) => (s.cadence === 'weekly' ? `Every ${WEEKDAYS[s.weekday ?? 0]}` : s.cadence === 'monthly' ? `The ${ordinal(s.weekday ?? 1)} of every month` : 'Every day') + ` at ${hhmm(s.hour_local)}`;

/** The next times it goes out, soonest first. */
export function nextRuns(s: When, n = 3, from = new Date()): Date[] {
  const out: Date[] = [];
  for (let i = 0; out.length < n && i < 400; i++) {
    const d = new Date(from.getFullYear(), from.getMonth(), from.getDate() + i, s.hour_local);
    const last = new Date(d.getFullYear(), d.getMonth() + 1, 0).getDate();
    const hit = s.cadence === 'weekly' ? (d.getDay() + 6) % 7 === s.weekday : s.cadence === 'monthly' ? d.getDate() === Math.min(s.weekday ?? 1, last) : true;
    if (hit && d > from) out.push(d);
  }
  return out;
}
export const runDay = (d: Date) => d.toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' });

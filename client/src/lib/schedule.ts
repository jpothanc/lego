// When a scheduled report goes out. Mirrors ReportService._schedule_due on the server.
export interface When { cadence: string; weekday: number | null; hour_local: number; days?: number[]; hours?: number[] }
export const WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
export const hhmm = (h: number) => `${String(h).padStart(2, '0')}:00`;
export const ordinal = (n: number) => n + (n % 100 >= 11 && n % 100 <= 13 ? 'th' : ['th', 'st', 'nd', 'rd'][n % 10] ?? 'th');
export const cadenceLabel = (c: string) => (c === 'weekly' ? 'Weekly' : c === 'monthly' ? 'Monthly' : 'Daily');
/** Its days (weekdays 0=Mon, or days of the month) and times, also for schedules saved with one of each. */
export const daysOf = (s: When) => (s.cadence === 'daily' ? [] : s.days?.length ? [...s.days].sort((a, b) => a - b) : s.weekday != null ? [s.weekday] : []);
export const hoursOf = (s: When) => (s.hours?.length ? [...s.hours].sort((a, b) => a - b) : [s.hour_local]);
const list = (xs: string[]) => (xs.length < 2 ? xs.join('') : `${xs.slice(0, -1).join(', ')} and ${xs[xs.length - 1]}`);
export function whenText(s: When) {
  const d = daysOf(s), weekdays = d.join() === '0,1,2,3,4';
  const day = s.cadence === 'weekly' ? (weekdays ? 'Every weekday' : `Every ${list(d.map((x) => WEEKDAYS[x] ?? '?'))}`)
    : s.cadence === 'monthly' ? `The ${list(d.map(ordinal))} of every month` : 'Every day';
  return `${day} at ${list(hoursOf(s).map(hhmm))}`;
}

/** The next times it goes out, soonest first. */
export function nextRuns(s: When, n = 3, from = new Date()): Date[] {
  const out: Date[] = [], days = daysOf(s), hours = hoursOf(s);
  for (let i = 0; out.length < n && i < 400; i++) {
    const day = new Date(from.getFullYear(), from.getMonth(), from.getDate() + i);
    const last = new Date(day.getFullYear(), day.getMonth() + 1, 0).getDate();
    const hit = s.cadence === 'weekly' ? days.includes((day.getDay() + 6) % 7) : s.cadence === 'monthly' ? days.some((x) => day.getDate() === Math.min(x, last)) : true;
    if (!hit) continue;
    for (const h of hours) { const d = new Date(day.getFullYear(), day.getMonth(), day.getDate(), h); if (d > from && out.length < n) out.push(d); }
  }
  return out;
}
export const runDay = (d: Date) => d.toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' });
/** Day and time of one run: "Mon 7 Dec, 08:00". */
export const runAt = (d: Date) => `${runDay(d)}, ${hhmm(d.getHours())}`;

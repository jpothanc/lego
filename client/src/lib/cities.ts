/** Cities for the world clock. */

export type CityRegion = 'APAC' | 'Europe' | 'Americas';

export interface City {
  id: string;
  name: string;
  tz: string;
  region: CityRegion;
}

export const CITIES: City[] = [
  { id: 'syd', name: 'Sydney', tz: 'Australia/Sydney', region: 'APAC' },
  { id: 'tyo', name: 'Tokyo', tz: 'Asia/Tokyo', region: 'APAC' },
  { id: 'sel', name: 'Seoul', tz: 'Asia/Seoul', region: 'APAC' },
  { id: 'hkg', name: 'Hong Kong', tz: 'Asia/Hong_Kong', region: 'APAC' },
  { id: 'sha', name: 'Shanghai', tz: 'Asia/Shanghai', region: 'APAC' },
  { id: 'sgp', name: 'Singapore', tz: 'Asia/Singapore', region: 'APAC' },
  { id: 'mum', name: 'Mumbai', tz: 'Asia/Kolkata', region: 'APAC' },
  { id: 'lon', name: 'London', tz: 'Europe/London', region: 'Europe' },
  { id: 'nyc', name: 'New York', tz: 'America/New_York', region: 'Americas' },
  { id: 'chi', name: 'Chicago', tz: 'America/Chicago', region: 'Americas' },
];

export type DayPhase = 'night' | 'dawn' | 'day' | 'dusk';

function partsInTz(now: Date, tz: string) {
  const fmt = new Intl.DateTimeFormat('en-GB', {
    timeZone: tz,
    weekday: 'short',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
    hourCycle: 'h23',
  });
  const map: Record<string, string> = {};
  for (const p of fmt.formatToParts(now)) {
    if (p.type !== 'literal') map[p.type] = p.value;
  }
  let hour = Number(map.hour);
  if (hour === 24) hour = 0;
  return {
    weekday: map.weekday,
    hour,
    minute: Number(map.minute),
    second: Number(map.second),
    hm: `${String(hour).padStart(2, '0')}:${String(map.minute).padStart(2, '0')}`,
    hms: `${String(hour).padStart(2, '0')}:${String(map.minute).padStart(2, '0')}:${String(map.second).padStart(2, '0')}`,
  };
}

function phaseForHour(h: number): DayPhase {
  if (h >= 5 && h < 8) return 'dawn';
  if (h >= 8 && h < 17) return 'day';
  if (h >= 17 && h < 20) return 'dusk';
  return 'night';
}

export function citySnapshot(c: City, now = new Date()) {
  const p = partsInTz(now, c.tz);
  const localDay = partsInTz(now, Intl.DateTimeFormat().resolvedOptions().timeZone).weekday;
  return {
    ...c,
    ...p,
    phase: phaseForHour(p.hour),
    dayOffset: p.weekday !== localDay ? p.weekday : null as string | null,
  };
}

export function offsetLabel(tz: string, now = new Date()): string {
  const fmt = new Intl.DateTimeFormat('en-GB', { timeZone: tz, timeZoneName: 'shortOffset' });
  const part = fmt.formatToParts(now).find((p) => p.type === 'timeZoneName')?.value ?? '';
  return part.replace('GMT', 'UTC');
}

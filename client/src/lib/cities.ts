/** Cities for the world clock. */

export type CityRegion = 'Asia' | 'Middle East' | 'Europe' | 'Americas' | 'Pacific';
export interface City { id: string; name: string; country: string; tz: string; region: CityRegion }
export const REGIONS: CityRegion[] = ['Asia', 'Middle East', 'Europe', 'Americas', 'Pacific'];

const ALL: [CityRegion, string][] = [
  ['Asia', `Tokyo|Japan|Asia/Tokyo;Osaka|Japan|Asia/Tokyo;Seoul|South Korea|Asia/Seoul;Busan|South Korea|Asia/Seoul;Beijing|China|Asia/Shanghai;Shanghai|China|Asia/Shanghai;Shenzhen|China|Asia/Shanghai;Guangzhou|China|Asia/Shanghai;Chengdu|China|Asia/Shanghai;Hong Kong|Hong Kong SAR|Asia/Hong_Kong;Macau|Macau SAR|Asia/Macau;Taipei|Taiwan|Asia/Taipei;Ulaanbaatar|Mongolia|Asia/Ulaanbaatar;Singapore|Singapore|Asia/Singapore;Kuala Lumpur|Malaysia|Asia/Kuala_Lumpur;Labuan|Malaysia|Asia/Kuching;Manila|Philippines|Asia/Manila;Cebu|Philippines|Asia/Manila;Jakarta|Indonesia|Asia/Jakarta;Bali|Indonesia|Asia/Makassar;Bangkok|Thailand|Asia/Bangkok;Phuket|Thailand|Asia/Bangkok;Ho Chi Minh City|Vietnam|Asia/Ho_Chi_Minh;Hanoi|Vietnam|Asia/Ho_Chi_Minh;Phnom Penh|Cambodia|Asia/Phnom_Penh;Vientiane|Laos|Asia/Vientiane;Yangon|Myanmar|Asia/Yangon;Bandar Seri Begawan|Brunei|Asia/Brunei;Dili|Timor-Leste|Asia/Dili;Mumbai|India|Asia/Kolkata;Delhi|India|Asia/Kolkata;Bengaluru|India|Asia/Kolkata;Hyderabad|India|Asia/Kolkata;Pune|India|Asia/Kolkata;Chennai|India|Asia/Kolkata;Kolkata|India|Asia/Kolkata;Kochi|India|Asia/Kolkata;Colombo|Sri Lanka|Asia/Colombo;Dhaka|Bangladesh|Asia/Dhaka;Kathmandu|Nepal|Asia/Kathmandu;Thimphu|Bhutan|Asia/Thimphu;Malé|Maldives|Indian/Maldives;Karachi|Pakistan|Asia/Karachi;Lahore|Pakistan|Asia/Karachi;Kabul|Afghanistan|Asia/Kabul;Tashkent|Uzbekistan|Asia/Tashkent;Almaty|Kazakhstan|Asia/Almaty`],
  ['Middle East', `Dubai|UAE|Asia/Dubai;Abu Dhabi|UAE|Asia/Dubai;Riyadh|Saudi Arabia|Asia/Riyadh;Doha|Qatar|Asia/Qatar;Kuwait City|Kuwait|Asia/Kuwait;Manama|Bahrain|Asia/Bahrain;Muscat|Oman|Asia/Muscat;Tel Aviv|Israel|Asia/Jerusalem;Istanbul|Türkiye|Europe/Istanbul`],
  ['Europe', `London|United Kingdom|Europe/London;Zurich|Switzerland|Europe/Zurich;Geneva|Switzerland|Europe/Zurich;Frankfurt|Germany|Europe/Berlin;Paris|France|Europe/Paris;Amsterdam|Netherlands|Europe/Amsterdam;Luxembourg|Luxembourg|Europe/Luxembourg;Dublin|Ireland|Europe/Dublin;Milan|Italy|Europe/Rome;Madrid|Spain|Europe/Madrid;Stockholm|Sweden|Europe/Stockholm;Kraków|Poland|Europe/Warsaw;Wrocław|Poland|Europe/Warsaw;Johannesburg|South Africa|Africa/Johannesburg`],
  ['Americas', `New York|United States|America/New_York;Stamford|United States|America/New_York;Nashville|United States|America/Chicago;Chicago|United States|America/Chicago;Denver|United States|America/Denver;San Francisco|United States|America/Los_Angeles;Toronto|Canada|America/Toronto;Mexico City|Mexico|America/Mexico_City;São Paulo|Brazil|America/Sao_Paulo;Buenos Aires|Argentina|America/Argentina/Buenos_Aires`],
  ['Pacific', `Sydney|Australia|Australia/Sydney;Melbourne|Australia|Australia/Melbourne;Brisbane|Australia|Australia/Brisbane;Perth|Australia|Australia/Perth;Auckland|New Zealand|Pacific/Auckland`],
];
export const CITIES: City[] = ALL.flatMap(([region, list]) => list.split(';').map((x) => {
  const [name, country, tz] = x.split('|');
  return { id: name, name, country, tz, region };
}));
/** Shown under "My cities" until somebody chooses their own. */
export const DEFAULT_PINS = ['Hong Kong', 'Singapore', 'Shanghai', 'Tokyo', 'Mumbai', 'Pune', 'Zurich', 'London', 'New York'];

export type DayPhase = 'night' | 'dawn' | 'day' | 'dusk';
export const phaseForHour = (h: number): DayPhase => (h >= 5 && h < 8 ? 'dawn' : h >= 8 && h < 17 ? 'day' : h >= 17 && h < 20 ? 'dusk' : 'night');

const formats = new Map<string, Intl.DateTimeFormat>();
function format(tz: string) {
  let f = formats.get(tz);
  if (!f) formats.set(tz, (f = new Intl.DateTimeFormat('en-GB', { timeZone: tz, year: 'numeric', month: 'numeric', day: 'numeric', weekday: 'short', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })));
  return f;
}
export interface Snap { hour: number; minute: number; hm: string; weekday: string; phase: DayPhase; /** minutes ahead of UTC */ offset: number; /** office hours there */ work: boolean }
export function snapshot(tz: string, at: Date): Snap {
  const m: Record<string, string> = {};
  for (const p of format(tz).formatToParts(at)) m[p.type] = p.value;
  const hour = Number(m.hour) % 24, minute = Number(m.minute);
  const offset = Math.round((Date.UTC(Number(m.year), Number(m.month) - 1, Number(m.day), hour, minute) - Math.floor(at.getTime() / 60000) * 60000) / 60000);
  return { hour, minute, hm: `${m.hour}:${m.minute}`, weekday: m.weekday, phase: phaseForHour(hour), offset, work: hour >= 9 && hour < 18 && !['Sat', 'Sun'].includes(m.weekday) };
}
/** "3 h ahead", "5½ h behind" compared with another offset. */
export function apart(minutes: number): string {
  if (!minutes) return 'Same time';
  const a = Math.abs(minutes), h = Math.floor(a / 60), frac = { 0: '', 15: '¼', 30: '½', 45: '¾' }[a % 60] ?? ` ${a % 60} m`;
  return `${h || !frac ? h : ''}${frac} h ${minutes > 0 ? 'ahead' : 'behind'}`;
}

// SWCI scores (server/app/services/scoring.py): types, grades and periods.

export type Kind = 'quarter' | 'half' | 'year';
export interface Part { key: string; label: string; weight: number }
export interface Period { key: string; label: string; kind: Kind; start: string; end: string; running: boolean; frozen: boolean; previous: string; parts: Part[]; min_items: number }
export interface ScoreLine {
  application: { id: number; swci: string; name: string; stream_id: number | null; crew_id?: number | null; crew?: string | null }; lead: { user_id: string; display_name: string } | null;
  score: number | null; grade: string | null; previous: number | null; change: number | null; rank?: number;
  items: number; late: number; carried: number; parts: Record<string, number | null>; why: string[];
  /** Times the risk team chased this SWCI's items in the period (shown, not weighed). */
  chased?: number;
  badges?: Badge[];
}
export interface Badge { key: 'top' | 'improved' | 'streak' | 'clean'; label: string; hint: string }
export interface CrewScore { crew_id: number; crew: string | null; stream_id: number | null; swcis: number; scored: number; score: number | null; grade: string | null;
  previous: number | null; change: number | null; late: number; chased: number; badges: number; rank?: number }
export interface Scorecard { period: Period; items: ScoreLine[]; initiatives: { id: number; name: string }[]; average: number | null; crews?: CrewScore[] }
export interface ScoreRow {
  id: number; title: string; label: string; initiative_name: string | null; weight: number; due: string; moved: boolean; assignee: string | null;
  carry: boolean; finished: string | null; late: number; returns: number; paused: number; why: string[];
}
export interface ScoreDetail {
  application: { id: number; swci: string; name: string }; period: Period; lead: { user_id: string; display_name: string } | null; lead_then: string | null;
  score: number | null; grade: string | null; items: number; late: number; carried: number; frozen_at: string | null; parts: Record<string, number | null>;
  rows: ScoreRow[]; notes: { at: string; actor: string; body: string }[]; names: Record<string, string>;
  trend: { key: string; label: string; score: number | null; grade: string | null; items: number; running: boolean }[];
  lead_changes: { at: string; old: string; new: string | null }[];
}
export interface MyScores { period: Period; items: { application: { id: number; swci: string; name: string }; score: number | null; grade: string | null; items: number; late: number; previous: number | null; badges?: Badge[] }[] }
/** How each badge looks, wherever it is shown. */
export const BADGE: Record<Badge['key'], { icon: string; color: string }> = {
  top: { icon: 'award', color: '#c48a00' }, improved: { icon: 'trendUp', color: '#1f8a5b' }, streak: { icon: 'flag', color: '#7c3aed' }, clean: { icon: 'shield', color: '#17739f' } };

export const GRADE: Record<string, string> = { A: 'var(--success)', B: 'var(--info)', C: 'var(--warning)', D: 'var(--error)' };
/** For charts, which can't read CSS tokens; the same hues as the rest of Control Tower. */
export const GRADE_FILL: Record<string, string> = { A: '#2ea56f', B: '#4f6bed', C: '#f2b632', D: '#e5484d' };
export const gradeColor = (g: string | null | undefined) => (g ? GRADE[g] : 'var(--text-4)');
export const KINDS: { value: Kind; label: string; back: number }[] = [{ value: 'quarter', label: 'Quarter', back: 8 }, { value: 'half', label: 'Half year', back: 6 }, { value: 'year', label: 'Year', back: 4 }];

export const kindOf = (key: string): Kind => (key.length === 4 ? 'year' : key[5] === 'Q' ? 'quarter' : 'half');
export const labelOf = (key: string) => (key.length === 4 ? key : `${key.slice(5)} ${key.slice(0, 4)}`);
export function keyFor(d: Date, kind: Kind): string {
  const y = d.getFullYear(), m = d.getMonth();
  return kind === 'year' ? String(y) : kind === 'quarter' ? `${y}-Q${Math.floor(m / 3) + 1}` : `${y}-H${m < 6 ? 1 : 2}`;
}
/** The running period and the ones before it, newest first. */
export function periods(kind: Kind): { value: string; label: string }[] {
  const now = new Date(), months = { quarter: 3, half: 6, year: 12 }[kind], back = KINDS.find((k) => k.value === kind)!.back;
  return Array.from({ length: back }, (_, i) => {
    const key = keyFor(new Date(now.getFullYear(), now.getMonth() - i * months, 1), kind);
    return { value: key, label: labelOf(key) + (i ? '' : ' so far') };
  });
}

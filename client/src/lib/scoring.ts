// Likelihood × impact scoring: one place for bands, colours and labels.
import { listLabel } from '$lib/session.svelte';

export interface Band { key: 'low' | 'medium' | 'high' | 'critical'; label: string; color: string; min: number }

// Score = likelihood (1–5) × impact (1–5) → 1–25.
export const BANDS: Band[] = [
  { key: 'critical', label: 'Critical', color: '#b91c1c', min: 15 },
  { key: 'high', label: 'High', color: '#ea580c', min: 10 },
  { key: 'medium', label: 'Medium', color: '#d97706', min: 5 },
  { key: 'low', label: 'Low', color: '#15803d', min: 1 },
];

export function band(score: number | null | undefined): Band | null {
  if (!score) return null;
  return BANDS.find((b) => score >= b.min) ?? null;
}

export const SCALE = [1, 2, 3, 4, 5];

/** "4 · Likely" from the admin-managed value list, falling back to the number. */
export function scaleLabel(kind: 'likelihood' | 'impact', v: number | null | undefined): string {
  if (!v) return '—';
  return listLabel(kind, String(v)) || String(v);
}

/** Short word only ("Likely"), for tight cells. */
export function scaleWord(kind: 'likelihood' | 'impact', v: number): string {
  const l = scaleLabel(kind, v);
  const i = l.indexOf('·');
  return i >= 0 ? l.slice(i + 1).trim() : l;
}

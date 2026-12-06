// Avatars: initials on a colour of their own, the same for a person everywhere (picked from their login, not their position in a list).
const HUES = ['#2c6bd6', '#7c4dcc', '#0f8a7e', '#c2366b', '#c4501c', '#a86b00', '#1f8a5b', '#4f46e5', '#0e7490', '#b4458f', '#5b7a1e', '#9a5b13'];

export function avatarColor(id: string | null | undefined): string {
  const s = (id || '?').toLowerCase();
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); }
  return HUES[(h >>> 0) % HUES.length];
}

export function initials(name: string | null | undefined): string {
  return (name || '?').split(/[\s.]+/).filter(Boolean).slice(0, 2).map((x) => x[0]?.toUpperCase()).join('') || '?';
}

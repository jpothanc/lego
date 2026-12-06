// Password rules, checked as the person types. The server checks the same rules (services/auth_service.py).

export interface Rule { key: string; label: string }

export const RULES: Rule[] = [
  { key: 'length', label: 'At least 10 characters' },
  { key: 'upper', label: 'An upper-case letter' },
  { key: 'lower', label: 'A lower-case letter' },
  { key: 'digit', label: 'A number' },
  { key: 'symbol', label: 'A symbol, such as ! ? # or %' },
  { key: 'login', label: 'Not your login name' }
];

export function passed(pw: string, login: string): Record<string, boolean> {
  const low = pw.toLowerCase();
  return {
    length: pw.length >= 10 && pw.length <= 128,
    upper: /[A-Z]/.test(pw),
    lower: /[a-z]/.test(pw),
    digit: /\d/.test(pw),
    symbol: /[^A-Za-z0-9]/.test(pw),
    login: !!pw && !(login && low.includes(login.toLowerCase()))
  };
}

export function strong(pw: string, login: string): boolean {
  return Object.values(passed(pw, login)).every(Boolean);
}

// Thin typed client over /api/v1. Errors arrive as {error:{code,message,details}}.

import { viewAsHeaders } from './viewas';

const BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? '';

export interface FieldIssue { field: string; message: string }

export class ApiError extends Error {
  status: number;
  code: string;
  details: unknown;
  correlationId: string | null;
  constructor(status: number, code: string, message: string, details: unknown, cid: string | null) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
    this.correlationId = cid;
  }
  /** Field-level problems as a {field: message} map for forms. */
  get fieldErrors(): Record<string, string> {
    const out: Record<string, string> = {};
    if (Array.isArray(this.details)) {
      for (const d of this.details as FieldIssue[]) if (d?.field) out[d.field] = d.message;
    }
    return out;
  }
}

export interface Timed<T> { data: T; ms: number | null }

// Big lists carry an ETag: the last answer is kept in this tab, and "unchanged" (304) reuses it as it is,
// so nothing is sent, parsed or drawn again. Never kept beyond the page, and apart per person and stream.
const kept = new Map<string, { tag: string; data: unknown }>();
const KEEP = 24;
const keyOf = (path: string) => JSON.stringify(viewAsHeaders()) + path;
function keep(key: string, tag: string, data: unknown) {
  kept.delete(key);
  kept.set(key, { tag, data });
  if (kept.size > KEEP) kept.delete(kept.keys().next().value!);
}

/** Someone else signed in, or signed out: nothing kept from before. */
export function forgetKept(): void { kept.clear(); }

async function request<T>(method: string, path: string, body?: unknown, signal?: AbortSignal): Promise<Timed<T>> {
  let res: Response;
  const key = method === 'GET' ? keyOf(path) : '', old = key ? kept.get(key) : undefined;
  try {
    res = await fetch(BASE + path, {
      method,
      headers: { ...viewAsHeaders(), ...(old ? { 'If-None-Match': old.tag } : {}), ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}) },
      ...(old ? { cache: 'no-store' as RequestCache } : {}),
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal,
      credentials: 'same-origin'
    });
  } catch (e) {
    if ((e as Error).name === 'AbortError') throw e;
    throw new ApiError(0, 'network', 'Cannot reach the Lego API. Is the server running?', null, null);
  }
  const cid = res.headers.get('X-Correlation-Id');
  const ms = Number(res.headers.get('X-Duration-Ms')) || null;
  if (res.status === 304 && old) { keep(key, old.tag, old.data); return { data: old.data as T, ms }; }
  if (res.status === 204) return { data: undefined as T, ms };
  const text = await res.text();
  let json: any = null;
  try { json = text ? JSON.parse(text) : null; } catch { /* non-JSON */ }
  if (!res.ok) {
    const err = json?.error;
    // Password sign-in on and the session ended (or never started): the layout shows the sign-in.
    if (res.status === 401 && err?.details?.reason === 'signin' && !path.startsWith('/api/v1/auth/')) window.dispatchEvent(new Event('lego:signin'));
    throw new ApiError(res.status, err?.code ?? 'http_' + res.status,
      err?.message ?? `Request failed (${res.status})`, err?.details ?? null, cid);
  }
  const tag = key ? res.headers.get('ETag') : null;
  if (tag) keep(key, tag, json);
  return { data: json as T, ms };
}

async function uploadRequest<T>(path: string, form: FormData, signal?: AbortSignal): Promise<T> {
  let res: Response;
  try {
    res = await fetch(BASE + path, { method: 'POST', headers: viewAsHeaders(), body: form, signal, credentials: 'same-origin' });
  } catch (e) {
    if ((e as Error).name === 'AbortError') throw e;
    throw new ApiError(0, 'network', 'Cannot reach the Lego API. Is the server running?', null, null);
  }
  const cid = res.headers.get('X-Correlation-Id');
  const text = await res.text();
  let json: any = null;
  try { json = text ? JSON.parse(text) : null; } catch { /* non-JSON */ }
  if (!res.ok) {
    const err = json?.error;
    throw new ApiError(res.status, err?.code ?? 'http_' + res.status,
      err?.message ?? `Request failed (${res.status})`, err?.details ?? null, cid);
  }
  return json as T;
}

export const api = {
  get: <T>(path: string, signal?: AbortSignal) => request<T>('GET', path, undefined, signal).then((r) => r.data),
  /** What this tab last got for a list, at once; api.get then checks it. Treat it as read-only. */
  last: <T>(path: string): T | null => (kept.get(keyOf(path))?.data as T) ?? null,
  timed: <T>(path: string, signal?: AbortSignal) => request<T>('GET', path, undefined, signal),
  post: <T>(path: string, body: unknown = {}) => request<T>('POST', path, body).then((r) => r.data),
  patch: <T>(path: string, body: unknown) => request<T>('PATCH', path, body).then((r) => r.data),
  put: <T>(path: string, body: unknown) => request<T>('PUT', path, body).then((r) => r.data),
  del: (path: string) => request<void>('DELETE', path).then(() => undefined),
  upload: <T>(path: string, form: FormData, signal?: AbortSignal) => uploadRequest<T>(path, form, signal),
  href: (path: string) => BASE + path
};

export function qs(params: Record<string, unknown>): string {
  const u = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === '' || (Array.isArray(v) && !v.length)) continue;
    if (Array.isArray(v)) u.set(k, v.join(','));
    else u.set(k, String(v));
  }
  const s = u.toString();
  return s ? '?' + s : '';
}

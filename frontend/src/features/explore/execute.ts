import { API_BASE, ApiError } from '@/api/client';
import type { ExecutionResult, Operation } from './types';

export type ParamValues = Record<string, string | number | boolean | null | undefined>;

/** Fills `{param}` placeholders; throws when a path value is missing. */
export function buildPath(op: Operation, values: ParamValues): string {
  return op.path.replace(/\{([^}]+)\}/g, (_, name: string) => {
    const v = values[name];
    if (v === undefined || v === null || v === '') throw new Error(`Missing value for ${name}.`);
    return encodeURIComponent(String(v));
  });
}

export function buildQuery(op: Operation, values: ParamValues): string {
  const params = new URLSearchParams();
  for (const p of op.params) {
    if (p.in !== 'query') continue;
    const v = values[p.name];
    if (v === undefined || v === null || v === '') continue;
    params.set(p.name, String(v));
  }
  const qs = params.toString();
  return qs ? `?${qs}` : '';
}

/** Calls one operation with the signed-in session and returns status, timing and the parsed body. */
export async function executeOperation(
  op: Operation,
  values: ParamValues,
  body: unknown,
  signal?: AbortSignal,
): Promise<ExecutionResult> {
  const url = `${API_BASE}${buildPath(op, values)}${buildQuery(op, values)}`;
  const sendBody = op.method !== 'GET' && op.method !== 'DELETE' && body !== undefined;
  const started = performance.now();
  const response = await fetch(url, {
    method: op.method,
    credentials: 'include',
    signal,
    headers: { Accept: 'application/json', ...(sendBody ? { 'Content-Type': 'application/json' } : {}) },
    body: sendBody ? JSON.stringify(body) : undefined,
  });
  const durationMs = Math.round(performance.now() - started);
  const requestId = response.headers.get('x-request-id') ?? response.headers.get('x-correlation-id');
  const contentType = response.headers.get('content-type') ?? '';
  let data: unknown = null;
  if (response.status !== 204) {
    const text = await response.text();
    if (contentType.includes('json')) {
      try {
        data = text ? JSON.parse(text) : null;
      } catch {
        data = text;
      }
    } else {
      data = text;
    }
  }
  if (!response.ok) {
    const detail =
      data && typeof data === 'object' && 'detail' in data
        ? typeof (data as { detail: unknown }).detail === 'string'
          ? (data as { detail: string }).detail
          : JSON.stringify((data as { detail: unknown }).detail)
        : typeof data === 'string' && data
          ? data.slice(0, 500)
          : `HTTP ${response.status} ${response.statusText}`;
    throw new ApiError({ status: response.status, endpoint: url, detail, requestId, rawBody: data });
  }
  return { status: response.status, contentType, data, requestId, durationMs, url };
}

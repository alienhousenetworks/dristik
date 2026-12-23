/**
 * Dristik Enterprise API Client
 * - Base path strictly /api/v1
 * - Authentication via HttpOnly cookie (credentials: 'include'); never stores tokens in JS storage
 * - Preserves exact HTTP status, endpoint, backend detail, and request ID for honest diagnostics
 */

export const API_BASE = '/api/v1';

export class ApiError extends Error {
  readonly status: number;
  readonly endpoint: string;
  readonly detail: string;
  readonly requestId: string | null;
  readonly rawBody: unknown;

  constructor(params: {
    status: number;
    endpoint: string;
    detail: string;
    requestId: string | null;
    rawBody?: unknown;
  }) {
    super(params.detail);
    this.name = 'ApiError';
    this.status = params.status;
    this.endpoint = params.endpoint;
    this.detail = params.detail;
    this.requestId = params.requestId;
    this.rawBody = params.rawBody;
  }
}

export interface RequestOptions extends Omit<RequestInit, 'body'> {
  body?: unknown;
  query?: Record<string, string | number | boolean | null | undefined>;
}

function buildUrl(path: string, query?: RequestOptions['query']): string {
  const normalized = path.startsWith('/') ? path : `/${path}`;
  const full = normalized.startsWith(API_BASE) ? normalized : `${API_BASE}${normalized}`;
  if (!query) return full;
  const params = new URLSearchParams();
  for (const [k, v] of Object.entries(query)) {
    if (v !== undefined && v !== null && v !== '') {
      params.set(k, String(v));
    }
  }
  const qs = params.toString();
  return qs ? `${full}?${qs}` : full;
}

/** The readable part of an error `detail`: text, or the `message` of a structured one. */
function detailText(detail: unknown): string {
  if (typeof detail === 'string') return detail;
  const message = (detail as { message?: unknown } | null)?.message;
  return typeof message === 'string' && message ? message : JSON.stringify(detail);
}

export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { body, query, headers, ...rest } = options;
  const url = buildUrl(path, query);

  // Files and blobs are sent as raw bytes; everything else as JSON.
  const isBlob = typeof Blob !== 'undefined' && body instanceof Blob;
  const response = await fetch(url, {
    ...rest,
    credentials: 'include',
    headers: {
      ...(body !== undefined ? { 'Content-Type': isBlob ? 'application/octet-stream' : 'application/json' } : {}),
      Accept: 'application/json',
      ...headers,
    },
    body: body === undefined ? undefined : isBlob ? (body as Blob) : JSON.stringify(body),
  });

  const requestId =
    response.headers.get('x-request-id') ??
    response.headers.get('x-correlation-id') ??
    null;

  if (!response.ok) {
    let rawBody: unknown = null;
    let detail = `HTTP ${response.status} ${response.statusText}`;
    // Read once as text: a body cannot be read again after JSON parsing fails.
    const text = await response.text().catch(() => '');
    try {
      rawBody = JSON.parse(text);
      if (rawBody && typeof rawBody === 'object' && 'detail' in rawBody) {
        detail = detailText((rawBody as { detail: unknown }).detail);
      }
    } catch {
      // Plain text explains the failure; a proxy's HTML error page does not.
      if (text && !text.trimStart().startsWith('<')) detail = text;
    }
    throw new ApiError({
      status: response.status,
      endpoint: url,
      detail,
      requestId,
      rawBody,
    });
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return (await response.json()) as T;
}

type CallOptions = Omit<RequestOptions, 'method' | 'body' | 'query'>;

export const api = {
  get: <T>(path: string, query?: RequestOptions['query'], options?: CallOptions) =>
    apiRequest<T>(path, { ...options, method: 'GET', query }),
  post: <T>(path: string, body?: unknown, query?: RequestOptions['query'], options?: CallOptions) =>
    apiRequest<T>(path, { ...options, method: 'POST', body, query }),
  put: <T>(path: string, body?: unknown, options?: CallOptions) =>
    apiRequest<T>(path, { ...options, method: 'PUT', body }),
  patch: <T>(path: string, body?: unknown, options?: CallOptions) =>
    apiRequest<T>(path, { ...options, method: 'PATCH', body }),
  upload: <T>(path: string, file: Blob, headers?: Record<string, string>, options?: CallOptions) =>
    apiRequest<T>(path, { ...options, method: 'POST', body: file, headers }),
  delete: <T>(path: string, options?: CallOptions) =>
    apiRequest<T>(path, { ...options, method: 'DELETE' }),
};

export class ApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

export async function readError(response: Response, fallback: string): Promise<string> {
  try {
    const body = await response.json();
    if (typeof body?.detail === 'string') return body.detail;
    if (Array.isArray(body?.detail) && body.detail[0]?.msg) return String(body.detail[0].msg);
  } catch {
    /* non-JSON error body */
  }
  return `${fallback} (${response.status})`;
}

const anonymousPaths = [
  '/api/v1/auth/login',
  '/api/v1/auth/signup',
  '/api/v1/auth/me',
  '/api/v1/auth/refresh',
  '/api/v1/auth/forgot-password',
  '/api/v1/auth/reset-password',
];

export type SessionRefreshState = 'ok' | 'unauthorized' | 'offline';

let refreshInFlight: Promise<SessionRefreshState> | null = null;

/** Renew the session cookie. One reload shares a single refresh so parallel 401s do not log the user out. */
export function refreshSessionState(): Promise<SessionRefreshState> {
  if (!refreshInFlight) {
    refreshInFlight = fetch('/api/v1/auth/refresh', {
      method: 'POST',
      credentials: 'include',
      cache: 'no-store',
    })
      .then((response): SessionRefreshState => {
        if (response.ok) return 'ok';
        if (response.status === 401) return 'unauthorized';
        return 'offline';
      })
      .catch(() => 'offline' as SessionRefreshState)
      .finally(() => {
        refreshInFlight = null;
      });
  }
  return refreshInFlight;
}

export function refreshSession(): Promise<boolean> {
  return refreshSessionState().then((state) => state === 'ok');
}

export async function api<T>(path: string, init: RequestInit = {}, fallback = 'Request failed', allowRefresh = true): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json');
  const response = await fetch(path, {
    credentials: 'include',
    cache: 'no-store',
    ...init,
    headers,
  });
  if (!response.ok) {
    const isAnonymous = anonymousPaths.some((item) => path.startsWith(item));
    if (response.status === 401 && !isAnonymous && allowRefresh) {
      const state = await refreshSessionState();
      if (state === 'ok') return api<T>(path, init, fallback, false);
      if (state === 'unauthorized') {
        window.dispatchEvent(new CustomEvent('dristik:unauthorized'));
      }
      throw new ApiError(await readError(response, fallback), response.status);
    }
    if (response.status === 401 && !isAnonymous) {
      window.dispatchEvent(new CustomEvent('dristik:unauthorized'));
    }
    throw new ApiError(await readError(response, fallback), response.status);
  }
  if (response.status === 204) return undefined as T;
  const text = await response.text();
  if (!text) return undefined as T;
  return JSON.parse(text) as T;
}

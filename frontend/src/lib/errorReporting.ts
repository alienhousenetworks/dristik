/**
 * Frontend error reporting: crashes, uncaught errors and unhandled promise rejections are sent to
 * POST /api/v1/client-errors, which logs them, stores them for the admin list and forwards them to
 * Sentry when SENTRY_DSN is set on the server. No page content, form values or tokens are sent.
 */
import { API_BASE } from '@/api/client';

export interface ClientErrorReport {
  kind: 'render' | 'route' | 'error' | 'unhandledrejection';
  message: string;
  stack?: string;
  component_stack?: string;
  url: string;
  release?: string;
}

const MAX_PER_SESSION = 20;
const ENV = ((import.meta as unknown as { env?: Record<string, string | undefined> }).env ?? {});
const sent = new Set<string>();
let count = 0;

/** Paths only: strips query strings and fragments, which can carry tokens. */
function safeUrl(href: string): string {
  try {
    const u = new URL(href, window.location.origin);
    return u.pathname;
  } catch {
    return '';
  }
}

function toMessage(value: unknown): { message: string; stack?: string } {
  if (value instanceof Error) return { message: value.message || value.name, stack: value.stack };
  if (typeof value === 'string') return { message: value };
  try {
    return { message: JSON.stringify(value).slice(0, 500) };
  } catch {
    return { message: String(value) };
  }
}

/** Errors that say nothing about our code: extensions, cancelled loads, cross-origin "Script error.". */
function ignorable(message: string, stack?: string): boolean {
  return (
    message === 'Script error.' ||
    /ResizeObserver loop/.test(message) ||
    /AbortError|The user aborted a request/.test(message) ||
    /(chrome|moz|safari)-extension:\/\//.test(stack ?? '')
  );
}

export function reportError(value: unknown, kind: ClientErrorReport['kind'], extra: Partial<ClientErrorReport> = {}): void {
  if (typeof window === 'undefined' || ENV.MODE === 'test') return;
  const { message, stack } = toMessage(value);
  if (!message || ignorable(message, stack)) return;
  const key = `${kind}:${message}:${(stack ?? '').split('\n')[1] ?? ''}`;
  if (sent.has(key) || count >= MAX_PER_SESSION) return;
  sent.add(key);
  count += 1;
  const report: ClientErrorReport = {
    kind,
    message: message.slice(0, 1000),
    stack: stack?.slice(0, 8000),
    url: safeUrl(window.location.href),
    release: ENV.VITE_RELEASE ?? undefined,
    ...extra,
  };
  const body = JSON.stringify(report);
  const endpoint = `${API_BASE}/client-errors`;
  try {
    if (navigator.sendBeacon && navigator.sendBeacon(endpoint, new Blob([body], { type: 'application/json' }))) return;
  } catch {
    /* fall through to fetch */
  }
  void fetch(endpoint, { method: 'POST', credentials: 'include', keepalive: true, headers: { 'Content-Type': 'application/json' }, body }).catch(() => undefined);
}

let installed = false;

export function installErrorReporting(): void {
  if (installed || typeof window === 'undefined') return;
  installed = true;
  window.addEventListener('error', (e) => reportError(e.error ?? e.message, 'error'));
  window.addEventListener('unhandledrejection', (e) => reportError(e.reason, 'unhandledrejection'));
}

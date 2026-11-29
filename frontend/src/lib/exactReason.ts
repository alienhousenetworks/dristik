import { ApiError } from '@/api/client';
import type { AnalysisSummary } from '@/features/dashboard/api';

/**
 * Extracts the exact error message returned by the backend without inventing generic fallback copy.
 */
export function extractExactError(err: unknown): string {
  if (!err) return 'Unknown error (no details returned)';
  if (err instanceof ApiError) {
    const detail = err.detail || err.message;
    return err.status ? `HTTP ${err.status}: ${detail}` : detail;
  }
  if (err instanceof Error) return err.message;
  if (typeof err === 'string') return err;
  return String(err);
}

/**
 * Formats a numeric metric, returning "—" (never 0 / 0 ms / $0.00) when unmeasured (null/undefined/NaN).
 */
export function formatMetricOrDash(
  value: number | null | undefined,
  formatter?: (n: number) => string,
): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  return formatter ? formatter(value) : String(value);
}

/** Date and time an audit ran (completed, else started), in the user's locale. */
export function formatAuditDateTime(a: AnalysisSummary): string {
  const raw = a.completed_at || a.started_at;
  if (!raw) return 'time unknown';
  const d = new Date(raw);
  return Number.isNaN(d.getTime()) ? raw : d.toLocaleString();
}

/** Unambiguous audit label: URL · date time · audit id. */
export function formatAuditOptionLabel(a: AnalysisSummary): string {
  return `${a.website_url || a.domain} · ${formatAuditDateTime(a)} · ${a.analysis_id}`;
}

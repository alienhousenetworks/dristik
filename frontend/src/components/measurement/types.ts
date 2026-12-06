/** Mirrors backend app/workspace/measurement.py. A value exists only for value-bearing statuses. */
export type MeasurementStatus =
  | 'MEASURED'
  | 'ESTIMATED'
  | 'DERIVED'
  | 'NOT_CONFIGURED'
  | 'NOT_CONNECTED'
  | 'NOT_MEASURED'
  | 'UNAVAILABLE'
  | 'FAILED'
  | 'STALE'
  | 'BUDGET_EXCEEDED';

export type EvidenceClass = 'OBSERVED' | 'ESTIMATED_THIRD_PARTY' | 'COMPUTED' | 'NONE';

export interface MetricAction {
  type: string;
  provider?: string;
  project_id?: string;
  analysis_id?: string;
  integration_id?: string;
  url?: string;
  domain?: string;
}

export interface MetricEnvelope {
  metric_id: string;
  label: string;
  value: number | null;
  unit: string;
  measurement_status: MeasurementStatus;
  evidence_class: EvidenceClass;
  source: { provider: string; adapter: string; observation_id?: string | null; method?: string | null };
  scope: {
    org_id?: string | null;
    project_id?: string | null;
    domain?: string | null;
    market?: string | null;
    language?: string | null;
    device?: string | null;
    period_start?: string | null;
    period_end?: string | null;
  };
  sample?: { valid?: number | null; attempted?: number | null; denominator_label?: string | null } | null;
  observed_at?: string | null;
  reason?: string | null;
  action?: MetricAction | null;
}

export const VALUE_STATUSES: ReadonlySet<MeasurementStatus> = new Set(['MEASURED', 'ESTIMATED', 'DERIVED', 'STALE']);

export const STATUS_LABEL: Record<MeasurementStatus, string> = {
  MEASURED: 'Measured',
  ESTIMATED: 'Third-party estimate',
  DERIVED: 'Derived',
  NOT_CONFIGURED: 'Not configured',
  NOT_CONNECTED: 'Not connected',
  NOT_MEASURED: 'Not measured',
  UNAVAILABLE: 'Unavailable',
  FAILED: 'Failed',
  STALE: 'Stale',
  BUDGET_EXCEEDED: 'Budget exceeded',
};

export const PROVIDER_LABEL: Record<string, string> = {
  google_search_console: 'Search Console',
  google_analytics_4: 'Google Analytics 4',
  dristik_audit: 'Dristik audit',
  dristik_events: 'Dristik analytics',
  dataforseo: 'DataForSEO',
  ahrefs: 'Ahrefs',
  semrush: 'Semrush',
  majestic: 'Majestic',
  moz: 'Moz',
  commoncrawl: 'Common Crawl',
};

export function formatMetricValue(env: Pick<MetricEnvelope, 'value' | 'unit'>): string {
  if (env.value === null || env.value === undefined) return '—';
  const v = env.value;
  if (env.unit === 'percent') return `${v.toFixed(v % 1 === 0 ? 0 : 1)}%`;
  if (env.unit === 'score' || env.unit === 'position') return v.toFixed(v % 1 === 0 ? 0 : 1);
  if (env.unit === 'currency') return v.toLocaleString(undefined, { maximumFractionDigits: 0 });
  if (Math.abs(v) >= 1_000_000) return `${(v / 1_000_000).toFixed(1)}M`;
  if (Math.abs(v) >= 10_000) return `${(v / 1_000).toFixed(1)}K`;
  return Math.round(v).toLocaleString();
}

export function relativeTime(iso?: string | null): string {
  if (!iso) return '';
  const t = Date.parse(iso);
  if (Number.isNaN(t)) return '';
  const mins = Math.round((Date.now() - t) / 60000);
  if (mins < 1) return 'just now';
  if (mins < 60) return `${mins}m ago`;
  const hours = Math.round(mins / 60);
  if (hours < 48) return `${hours}h ago`;
  return `${Math.round(hours / 24)}d ago`;
}

import { AlertTriangle, Clock, Info, Link2, Plug } from 'lucide-react';
import { Link } from '@/lib/projectRouting';
import { cn } from '@/lib/cn';
import {
  PROVIDER_LABEL,
  STATUS_LABEL,
  VALUE_STATUSES,
  formatMetricValue,
  relativeTime,
  type MetricAction,
  type MetricEnvelope,
} from './types';

const STATUS_TONE: Record<string, string> = {
  MEASURED: 'text-status-ok border-status-ok',
  DERIVED: 'text-status-ok border-status-ok',
  ESTIMATED: 'text-status-degraded border-status-degraded',
  STALE: 'text-status-degraded border-status-degraded',
  FAILED: 'text-status-failed border-status-failed',
  BUDGET_EXCEEDED: 'text-status-failed border-status-failed',
};

export function actionLink(action: MetricAction | null | undefined): { to: string; label: string } | null {
  if (!action) return null;
  switch (action.type) {
    case 'sync':
    case 'select_property':
      if (action.provider === 'google_search_console' || action.provider === 'google_analytics_4')
        return { to: '/seo/performance', label: action.type === 'sync' ? 'Sync now' : 'Choose property' };
      return { to: `/integrations?provider=${encodeURIComponent(action.provider ?? '')}`, label: 'Sync now' };
    case 'connect':
    case 'verify_connection':
      return { to: `/integrations?provider=${encodeURIComponent(action.provider ?? '')}`, label: action.type === 'connect' ? 'Connect' : 'Verify' };
    case 'start_audit':
      return { to: `/audits/new${action.url ? `?url=${encodeURIComponent(action.url)}` : ''}`, label: 'Run audit' };
    case 'open_audit':
      return action.analysis_id ? { to: `/audits/${action.analysis_id}/overview`, label: 'Open audit' } : null;
    case 'install_snippet':
      return { to: '/geo/ai-traffic', label: 'Install snippet' };
    case 'edit_brand':
    case 'edit_competitors':
    case 'edit_markets':
      return action.project_id ? { to: `/projects/${action.project_id}`, label: 'Edit' } : null;
    default:
      return null;
  }
}

export function MeasurementBadge({ status }: { status: MetricEnvelope['measurement_status'] }) {
  return (
    <span
      className={cn(
        'inline-flex items-center rounded border px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide',
        STATUS_TONE[status] ?? 'border-line-subtle text-ink-muted',
      )}
    >
      {STATUS_LABEL[status] ?? status}
    </span>
  );
}

export function MetricCard({ env, title, className }: { env: MetricEnvelope; title?: string; className?: string }) {
  const hasValue = VALUE_STATUSES.has(env.measurement_status) && env.value !== null;
  const provider = PROVIDER_LABEL[env.source?.provider] ?? env.source?.provider ?? '';
  const link = actionLink(env.action);
  const period =
    env.scope?.period_start && env.scope?.period_end
      ? `${env.scope.period_start.slice(0, 10)} → ${env.scope.period_end.slice(0, 10)}`
      : null;

  return (
    <div
      className={cn(
        'flex min-h-[132px] flex-col justify-between rounded-card border border-line-subtle p-4',
        hasValue ? 'bg-surface' : 'surface-hatched',
        className,
      )}
      data-testid={`metric-${env.metric_id}`}
    >
      <div className="flex items-start justify-between gap-2">
        <span className="text-[12px] font-medium text-ink-secondary">{title ?? env.label}</span>
        <MeasurementBadge status={env.measurement_status} />
      </div>

      {hasValue ? (
        <div>
          <div className="text-[28px] font-semibold leading-tight tracking-tight text-ink-primary">
            {formatMetricValue(env)}
          </div>
          <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11px] text-ink-muted">
            <span className="inline-flex items-center gap-1" title={env.source?.method ?? undefined}>
              <Link2 className="h-3 w-3" />
              {provider}
              {env.measurement_status === 'ESTIMATED' && env.source?.method ? ` · ${env.source.method}` : ''}
            </span>
            {env.observed_at ? (
              <span className="inline-flex items-center gap-1" title={env.observed_at}>
                <Clock className="h-3 w-3" />
                {relativeTime(env.observed_at)}
              </span>
            ) : null}
            {env.sample?.valid ? (
              <span>
                n={env.sample.valid.toLocaleString()} {env.sample.denominator_label ?? ''}
              </span>
            ) : null}
            {period ? <span>{period}</span> : null}
          </div>
          {env.measurement_status === 'STALE' ? (
            <div className="mt-1 inline-flex items-center gap-1 text-[11px] text-status-degraded">
              <AlertTriangle className="h-3 w-3" /> Older than its freshness window
            </div>
          ) : null}
        </div>
      ) : (
        <div>
          <div className="text-[28px] font-semibold leading-tight text-ink-muted" aria-label="No value">—</div>
          <p className="mt-1 flex items-start gap-1 text-[11px] leading-snug text-ink-secondary">
            {env.measurement_status === 'NOT_CONNECTED' || env.measurement_status === 'NOT_CONFIGURED' ? (
              <Plug className="mt-0.5 h-3 w-3 shrink-0" />
            ) : (
              <Info className="mt-0.5 h-3 w-3 shrink-0" />
            )}
            <span>{env.reason}</span>
          </p>
        </div>
      )}

      {link && !hasValue ? (
        <Link to={link.to} className="mt-2 self-start text-[12px] font-medium text-accent hover:text-accent-hover">
          {link.label} →
        </Link>
      ) : null}
    </div>
  );
}

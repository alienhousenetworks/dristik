import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { AlertTriangle, Bell, Check, CheckCircle2, Plus, Trash2 } from 'lucide-react';
import { Link } from '@/lib/projectRouting';
import { api } from '@/api/client';
import type { MeasurementStatus } from '@/api/types';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { ScoreRing } from '@/components/trust/ScoreRing';
import { SeverityBadge } from '@/components/trust/SeverityBadge';
import { ProvenanceBadge } from '@/components/trust/ProvenanceBadge';
import { useActiveAudit } from '@/lib/useActiveAudit';
import {
  ImpactEffortScatterChart,
  PillarRadarChart,
  ScoreTrendChart,
  type ScatterPoint,
} from '@/components/charts/Charts';
import { extractPriorityActions, useAnalysesList, useAnalysisReport } from './api';

function toMeasurementStatus(raw: string | null | undefined, score: number | null | undefined): MeasurementStatus {
  if (typeof score === 'number') return 'MEASURED';
  if (raw === 'NOT_CONFIGURED' || raw === 'DATA_UNAVAILABLE' || raw === 'INSUFFICIENT_DATA') return raw;
  return 'NOT_MEASURED';
}

export function HealthLanesPage() {
  const { audit: latest, isLoading: listLoading, error: listError } = useActiveAudit(null, 50);
  const reportQuery = useAnalysisReport(latest?.analysis_id ?? null);

  if (listLoading || reportQuery.isLoading) return <LoadingSkeleton rows={5} />;
  if (listError) return <ErrorState error={listError} />;
  if (reportQuery.error) return <ErrorState error={reportQuery.error} onRetry={() => void reportQuery.refetch()} />;

  const hs = reportQuery.data?.honest_scores;
  const lanes = [
    {
      label: 'Technical & Human UX',
      score: hs?.human_score ?? null,
      status: toMeasurementStatus(hs?.human_status, hs?.human_score),
      reason: hs?.human_reason ?? null,
      link: '/seo/technical',
    },
    {
      label: 'SEO (Google Search)',
      score: hs?.google_score ?? null,
      status: toMeasurementStatus(hs?.google_status, hs?.google_score),
      reason: hs?.google_reason ?? hs?.google_search_reason ?? null,
      link: '/seo',
    },
    {
      label: 'GEO (Site AI Readiness, audit)',
      score: hs?.ai_readiness_score ?? null,
      status: toMeasurementStatus(hs?.ai_readiness_status, hs?.ai_readiness_score),
      reason: hs?.ai_readiness_reason ?? null,
      link: '/geo',
    },
    {
      label: 'AI Visibility (Live)',
      score: hs?.live_ai_citation_score ?? null,
      status: toMeasurementStatus(hs?.ai_visibility_status, hs?.live_ai_citation_score),
      reason: hs?.ai_visibility_reason ?? null,
      link: '/geo/visibility',
    },
    {
      label: 'AEO (Answer Engine)',
      score: latest?.score_aeo ?? null,
      status: toMeasurementStatus(null, latest?.score_aeo),
      reason: null,
      link: '/aeo',
    },
    {
      label: 'CRO (Conversion)',
      score: latest?.score_cro ?? null,
      status: toMeasurementStatus(latest?.cro_score_status, latest?.score_cro),
      reason: latest?.cro_score_reason ?? null,
      link: '/cro',
    },
  ];

  const radarData = lanes
    .filter((l) => typeof l.score === 'number')
    .map((l) => ({ subject: l.label.split(' ')[0] ?? l.label, value: Math.round(l.score!) }));

  return (
    <div className="space-y-5">
      <PageHeader
        title="Five-Pillar Health Lanes"
        description={
          latest
            ? `Independent pillar health for ${latest.domain} (${latest.analysis_id})${latest.url_coverage ? ` · URL coverage: ${latest.url_coverage}` : ''}.`
            : 'Complete an audit to inspect five-pillar health lanes.'
        }
      />
      {radarData.length >= 3 ? (
        <section className="rounded-card border border-line-subtle bg-surface p-5">
          <h2 className="mb-2 text-[15px] font-semibold text-ink-primary">Pillar Balance Overview</h2>
          <PillarRadarChart data={radarData} primaryLabel={latest?.domain ?? 'Audit'} height={260} />
        </section>
      ) : null}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
        {lanes.map((lane) => (
          <div key={lane.label} className="space-y-2">
            <ScoreRing
              label={lane.label}
              value={{
                score: typeof lane.score === 'number' ? lane.score : null,
                status: lane.status,
                reason: lane.reason,
                formula_version: hs?.formula_version,
                evidence_coverage: hs?.evidence_coverage,
              }}
            />
            <Link to={lane.link} className="inline-block text-[12px] font-medium text-accent hover:underline">
              Inspect {lane.label} →
            </Link>
          </div>
        ))}
      </div>
    </div>
  );
}

export function WorkspaceActivityPage() {
  const logsQuery = useQuery({
    queryKey: ['dashboard', 'activity', 'audit-logs'],
    queryFn: () => api.get<Array<Record<string, unknown>> | { logs?: Array<Record<string, unknown>> }>('/audit-logs'),
    retry: false,
  });

  if (logsQuery.isLoading) return <LoadingSkeleton rows={6} />;
  if (logsQuery.error) return <ErrorState error={logsQuery.error} onRetry={() => void logsQuery.refetch()} />;

  const items = Array.isArray(logsQuery.data) ? logsQuery.data : logsQuery.data?.logs ?? [];

  return (
    <div className="space-y-4">
      <PageHeader
        title="Workspace Activity"
        description="Chronological audit trail with originating actor, action, object, and timestamp."
      />
      {items.length === 0 ? (
        <EmptyState title="No activity events yet" description="Audit runs, patches, and org changes appear here." />
      ) : (
        <ul className="divide-y divide-line-subtle rounded-card border border-line-subtle bg-surface">
          {items.slice(0, 100).map((ev, idx) => (
            <li key={idx} className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 text-[13px]">
              <div>
                <span className="font-medium text-ink-primary">{String(ev.action ?? ev.event ?? 'Event')}</span>
                <span className="ml-2 text-ink-secondary">{String(ev.user_id ?? ev.actor ?? ev.user_email ?? '—')}</span>
                {ev.resource_type || ev.resource_id ? (
                  <span className="ml-2 font-mono text-[11px] text-ink-muted">
                    {[ev.resource_type, ev.resource_id].filter(Boolean).map(String).join(':')}
                  </span>
                ) : null}
              </div>
              <span className="font-mono text-[11px] text-ink-muted">
                {String(ev.timestamp ?? ev.created_at ?? '')}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function PrioritiesMatrixPage() {
  const { audit: latest, isLoading: listLoading, error: listError } = useActiveAudit(null, 50);
  const reportQuery = useAnalysisReport(latest?.analysis_id ?? null);

  if (listLoading || reportQuery.isLoading) return <LoadingSkeleton rows={5} />;
  if (listError) return <ErrorState error={listError} />;
  if (reportQuery.error) return <ErrorState error={reportQuery.error} onRetry={() => void reportQuery.refetch()} />;

  const actions = extractPriorityActions(reportQuery.data);
  const parseLevel = (raw?: string | null): number | null => {
    const v = String(raw ?? '').toLowerCase();
    if (v.includes('low')) return 1;
    if (v.includes('med')) return 2;
    if (v.includes('high') || v.includes('crit')) return 3;
    return null;
  };
  const scatterPoints: ScatterPoint[] = [];
  actions.forEach((a, idx) => {
    const imp = parseLevel(a.impact);
    const eff = parseLevel(a.effort);
    if (imp !== null && eff !== null) {
      // Deterministic tiny jitter so overlapping quadrant points remain visible
      const jitterX = ((idx % 5) - 2) * 0.08;
      const jitterY = ((Math.floor(idx / 5) % 5) - 2) * 0.08;
      scatterPoints.push({
        title: a.title,
        impact: imp + jitterY,
        effort: eff + jitterX,
        severity: a.severity ?? 'INFO',
      });
    }
  });

  return (
    <div className="space-y-5">
      <PageHeader
        title="Priorities Matrix"
        description="Highest-value actions ranked by severity, impact, and effort — unplotted items are never placed at invented coordinates."
      />
      {scatterPoints.length > 0 ? (
        <section className="rounded-card border border-line-subtle bg-surface p-5">
          <div className="mb-2 flex items-center justify-between">
            <h2 className="text-[15px] font-semibold text-ink-primary">Impact vs. Effort Quadrant</h2>
            <span className="text-[11px] text-ink-muted">
              Plotted {scatterPoints.length} of {actions.length} actions (top-left = Quick Wins)
            </span>
          </div>
          <ImpactEffortScatterChart data={scatterPoints} height={270} />
        </section>
      ) : null}
      {actions.length === 0 ? (
        <EmptyState
          title="No prioritized actions available"
          description="Complete an audit to populate impact/effort priorities."
        />
      ) : (
        <div className="overflow-x-auto rounded-card border border-line-subtle bg-surface">
          <table className="w-full border-collapse text-left text-[13px]">
            <thead>
              <tr className="border-b border-line-subtle bg-elevated text-[12px] font-medium text-ink-muted">
                <th className="px-[var(--cell-px)] py-2.5">Action</th>
                <th className="px-[var(--cell-px)] py-2.5">Severity</th>
                <th className="px-[var(--cell-px)] py-2.5">Impact</th>
                <th className="px-[var(--cell-px)] py-2.5">Effort</th>
                <th className="px-[var(--cell-px)] py-2.5">Provenance</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line-subtle">
              {actions.map((a, idx) => (
                <tr key={a.finding_id ?? idx} className="h-[var(--row-height)]">
                  <td className="px-[var(--cell-px)] font-medium text-ink-primary">
                    {a.finding_id ? (
                      <Link
                        to={`/findings?finding_id=${encodeURIComponent(a.finding_id)}`}
                        className="hover:text-accent hover:underline"
                      >
                        {a.title}
                      </Link>
                    ) : (
                      a.title
                    )}
                  </td>
                  <td className="px-[var(--cell-px)]">
                    {a.severity ? <SeverityBadge severity={a.severity} /> : '—'}
                  </td>
                  <td className="px-[var(--cell-px)] font-mono text-[12px] text-ink-secondary">
                    {a.impact ?? 'Unplotted'}
                  </td>
                  <td className="px-[var(--cell-px)] font-mono text-[12px] text-ink-secondary">
                    {a.effort ?? 'Unplotted'}
                  </td>
                  <td className="px-[var(--cell-px)]">
                    <ProvenanceBadge epistemicClass="RECOMMENDATION" />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

export function ScoreTrendsPage() {
  const analysesQuery = useAnalysesList(50);
  if (analysesQuery.isLoading) return <LoadingSkeleton rows={5} />;
  if (analysesQuery.error) return <ErrorState error={analysesQuery.error} onRetry={() => void analysesQuery.refetch()} />;

  const completed = (analysesQuery.data ?? []).filter(
    (a) => String(a.status).toLowerCase() === 'completed',
  );

  const chartData = [...completed].reverse().map((run) => ({
    label: run.completed_at
      ? new Date(run.completed_at).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
      : run.domain.slice(0, 12),
    overall: typeof run.score_overall === 'number' ? Math.round(run.score_overall) : null,
    cro: typeof run.score_cro === 'number' ? Math.round(run.score_cro) : null,
  }));

  return (
    <div className="space-y-4">
      <PageHeader
        title="Score Trends"
        description="Longitudinal score table with explicit audit timestamps and sample count. Null values remain gaps, never 0."
      />
      {completed.length >= 2 ? (
        <section className="rounded-card border border-line-subtle bg-surface p-5">
          <h2 className="mb-3 text-[15px] font-semibold text-ink-primary">Score Trajectory Over Time</h2>
          <ScoreTrendChart
            data={chartData}
            series={[
              { key: 'overall', name: 'Overall Score', color: 'var(--accent-primary)' },
              { key: 'cro', name: 'CRO Score', color: 'var(--prov-python)' },
            ]}
            height={260}
          />
        </section>
      ) : null}
      {completed.length === 0 ? (
        <EmptyState title="No historical runs" description="Complete two or more audits to inspect score trends." />
      ) : (
        <div className="overflow-x-auto rounded-card border border-line-subtle bg-surface">
          <table className="w-full border-collapse text-left text-[13px]">
            <thead>
              <tr className="border-b border-line-subtle bg-elevated text-[12px] font-medium text-ink-muted">
                <th className="px-[var(--cell-px)] py-2.5">Domain</th>
                <th className="px-[var(--cell-px)] py-2.5">Completed At</th>
                <th className="px-[var(--cell-px)] py-2.5">Overall</th>
                <th className="px-[var(--cell-px)] py-2.5">CRO</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line-subtle">
              {completed.map((run) => (
                <tr key={run.analysis_id} className="h-[var(--row-height)]">
                  <td className="px-[var(--cell-px)] font-medium text-ink-primary">{run.domain}</td>
                  <td className="px-[var(--cell-px)] font-mono text-[11px] text-ink-muted">
                    {run.completed_at ? new Date(run.completed_at).toLocaleString() : '—'}
                  </td>
                  <td className="tabular-nums px-[var(--cell-px)] font-mono">
                    {typeof run.score_overall === 'number' ? Math.round(run.score_overall) : 'Gap (null)'}
                  </td>
                  <td className="tabular-nums px-[var(--cell-px)] font-mono">
                    {typeof run.score_cro === 'number' ? Math.round(run.score_cro) : 'Gap (null)'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="border-t border-line-subtle bg-elevated px-4 py-2 text-[11px] text-ink-muted">
            Sample size n = {completed.length} completed audits. Trend comparisons break across formula_version changes.
          </div>
        </div>
      )}
    </div>
  );
}

interface OrgAlertItem {
  alert_id: string;
  source: string;
  severity: string;
  title: string;
  detail: string;
  rule?: string | null;
  domain?: string | null;
  analysis_id?: string | null;
  status: 'open' | 'acknowledged' | 'resolved';
  created_at?: string | null;
}

interface OrgAlertRule {
  rule_id: string;
  name: string;
  metric: string;
  threshold?: number | null;
  webhook_url?: string | null;
  enabled: boolean;
}

const ALERT_METRIC_OPTIONS = [
  { value: 'site_health_drop', label: 'Site health score dropped' },
  { value: 'ai_visibility_drop', label: 'AI answer presence dropped' },
  { value: 'search_clicks_drop', label: 'Organic clicks dropped (%)' },
  { value: 'ai_traffic_drop', label: 'AI-referred visits dropped (%)' },
  { value: 'audit_execution_failed', label: 'Audit execution failed' },
];

export function AlertsCenterPage() {
  const qc = useQueryClient();
  const [statusFilter, setStatusFilter] = useState<'all' | 'open' | 'acknowledged' | 'resolved'>('all');
  const [ruleName, setRuleName] = useState('');
  const [ruleMetric, setRuleMetric] = useState('site_health_drop');
  const [ruleThreshold, setRuleThreshold] = useState('5');
  const [ruleWebhook, setRuleWebhook] = useState('');

  const alertsQ = useQuery({
    queryKey: ['org-alerts', statusFilter],
    queryFn: () =>
      api.get<{ alerts: OrgAlertItem[] }>(
        statusFilter === 'all' ? '/projects/alerts' : `/projects/alerts?status=${statusFilter}`,
      ),
  });

  const rulesQ = useQuery({
    queryKey: ['org-alert-rules'],
    queryFn: () => api.get<{ rules: OrgAlertRule[] }>('/projects/alerts/rules'),
  });

  const statusMut = useMutation({
    mutationFn: ({ alertId, status }: { alertId: string; status: 'open' | 'acknowledged' | 'resolved' }) =>
      api.patch(`/projects/alerts/${encodeURIComponent(alertId)}`, { status }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['org-alerts'] }),
  });

  const createRuleMut = useMutation({
    mutationFn: (body: { name: string; metric: string; threshold?: number; webhook_url?: string }) =>
      api.post<OrgAlertRule>('/projects/alerts/rules', body),
    onSuccess: () => {
      setRuleName('');
      setRuleWebhook('');
      void qc.invalidateQueries({ queryKey: ['org-alert-rules'] });
    },
  });

  const deleteRuleMut = useMutation({
    mutationFn: (ruleId: string) => api.delete(`/projects/alerts/rules/${encodeURIComponent(ruleId)}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['org-alert-rules'] }),
  });

  if (alertsQ.isLoading) return <LoadingSkeleton rows={4} />;
  if (alertsQ.error) return <ErrorState error={alertsQ.error} onRetry={() => void alertsQ.refetch()} />;

  const alerts = alertsQ.data?.alerts ?? [];
  const rules = rulesQ.data?.rules ?? [];

  return (
    <div className="space-y-6">
      <PageHeader
        title="Operational Alerts"
        description="Real execution failures, monitoring regressions, and custom alert rules with webhook delivery."
      />

      <div className="flex flex-wrap items-center gap-2">
        {(['all', 'open', 'acknowledged', 'resolved'] as const).map((tab) => (
          <button
            key={tab}
            type="button"
            onClick={() => setStatusFilter(tab)}
            className={`rounded-control border px-3 py-1 text-xs capitalize transition ${
              statusFilter === tab
                ? 'border-accent bg-accent/15 font-medium text-accent'
                : 'border-line-subtle bg-surface text-ink-secondary hover:text-ink-primary'
            }`}
          >
            {tab}
          </button>
        ))}
      </div>

      {alerts.length === 0 ? (
        <EmptyState
          title="No alerts matching this filter"
          description="Failed runs, regressions, and triggered monitoring rules will surface here automatically."
        />
      ) : (
        <ul className="space-y-2">
          {alerts.map((alert) => (
            <li
              key={alert.alert_id}
              className="flex flex-wrap items-center justify-between gap-3 rounded-card border border-line-subtle bg-surface p-4"
            >
              <div className="flex items-start gap-2.5">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-[var(--sev-critical)]" />
                <div>
                  <div className="flex flex-wrap items-center gap-2 text-[13px] font-semibold text-ink-primary">
                    <span>{alert.title}</span>
                    <span className="rounded-full border border-line-subtle bg-elevated px-2 py-0.5 text-[10px] font-medium uppercase text-ink-secondary">
                      {alert.status}
                    </span>
                  </div>
                  {alert.detail ? <div className="mt-0.5 text-xs text-ink-secondary">{alert.detail}</div> : null}
                  {alert.analysis_id ? (
                    <div className="mt-0.5 font-mono text-[11px] text-ink-muted">{alert.analysis_id}</div>
                  ) : null}
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                {alert.analysis_id ? (
                  <Link
                    to={`/execution/${alert.analysis_id}`}
                    className="text-[12px] font-medium text-accent hover:underline"
                  >
                    Inspect →
                  </Link>
                ) : null}
                {alert.status !== 'acknowledged' && alert.status !== 'resolved' ? (
                  <button
                    type="button"
                    disabled={statusMut.isPending}
                    onClick={() => statusMut.mutate({ alertId: alert.alert_id, status: 'acknowledged' })}
                    className="inline-flex items-center gap-1 rounded-control border border-line-subtle bg-elevated px-2.5 py-1 text-xs text-ink-primary hover:border-accent"
                  >
                    <Check className="h-3 w-3" /> Ack
                  </button>
                ) : null}
                {alert.status !== 'resolved' ? (
                  <button
                    type="button"
                    disabled={statusMut.isPending}
                    onClick={() => statusMut.mutate({ alertId: alert.alert_id, status: 'resolved' })}
                    className="inline-flex items-center gap-1 rounded-control bg-accent px-2.5 py-1 text-xs font-medium text-white disabled:opacity-50"
                  >
                    <CheckCircle2 className="h-3 w-3" /> Resolve
                  </button>
                ) : null}
              </div>
            </li>
          ))}
        </ul>
      )}

      <div className="space-y-3 rounded-card border border-line-subtle bg-surface p-4">
        <div className="flex items-center gap-2 text-sm font-semibold text-ink-primary">
          <Bell className="h-4 w-4 text-accent" /> Alert Rules
        </div>
        <div className="grid grid-cols-1 gap-2 md:grid-cols-4">
          <input
            value={ruleName}
            onChange={(e) => setRuleName(e.target.value)}
            placeholder="Rule name (e.g. Health drop > 5)"
            aria-label="Rule name"
            className="rounded-control border border-line-subtle bg-elevated px-3 py-1.5 text-xs text-ink-primary"
          />
          <select
            value={ruleMetric}
            onChange={(e) => setRuleMetric(e.target.value)}
            aria-label="Metric"
            className="rounded-control border border-line-subtle bg-elevated px-3 py-1.5 text-xs text-ink-primary"
          >
            {ALERT_METRIC_OPTIONS.map((m) => (
              <option key={m.value} value={m.value}>
                {m.label}
              </option>
            ))}
          </select>
          <input
            type="number"
            value={ruleThreshold}
            onChange={(e) => setRuleThreshold(e.target.value)}
            placeholder="Threshold"
            aria-label="Threshold"
            className="rounded-control border border-line-subtle bg-elevated px-3 py-1.5 text-xs text-ink-primary"
          />
          <input
            value={ruleWebhook}
            onChange={(e) => setRuleWebhook(e.target.value)}
            placeholder="Webhook URL (optional)"
            aria-label="Webhook URL"
            className="rounded-control border border-line-subtle bg-elevated px-3 py-1.5 text-xs text-ink-primary"
          />
        </div>
        <button
          type="button"
          disabled={ruleName.trim().length < 2 || createRuleMut.isPending}
          onClick={() =>
            createRuleMut.mutate({
              name: ruleName.trim(),
              metric: ruleMetric,
              threshold: ruleThreshold ? Number(ruleThreshold) : undefined,
              webhook_url: ruleWebhook.trim() || undefined,
            })
          }
          className="inline-flex items-center gap-1.5 rounded-control bg-accent px-3 py-1.5 text-xs font-medium text-white disabled:opacity-50"
        >
          <Plus className="h-3.5 w-3.5" /> Add rule
        </button>
        {createRuleMut.error ? <ErrorState error={createRuleMut.error} /> : null}

        {rules.length > 0 ? (
          <div className="divide-y divide-line-subtle pt-2">
            {rules.map((r) => (
              <div key={r.rule_id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                <div>
                  <div className="text-xs font-medium text-ink-primary">{r.name}</div>
                  <div className="text-[11px] text-ink-secondary">
                    metric: {r.metric}
                    {r.threshold != null ? ` · threshold: ${r.threshold}` : ''}
                    {r.webhook_url ? ` · webhook: ${r.webhook_url}` : ''}
                  </div>
                </div>
                <button
                  type="button"
                  disabled={deleteRuleMut.isPending}
                  onClick={() => deleteRuleMut.mutate(r.rule_id)}
                  className="inline-flex items-center gap-1 rounded-control border border-line-subtle px-2 py-1 text-xs text-ink-secondary hover:text-[var(--sev-critical)]"
                >
                  <Trash2 className="h-3 w-3" /> Delete
                </button>
              </div>
            ))}
          </div>
        ) : (
          <div className="text-xs text-ink-muted">No custom alert rules configured yet.</div>
        )}
      </div>
    </div>
  );
}

export { OutcomesPage } from './OutcomesPage';

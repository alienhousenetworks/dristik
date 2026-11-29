import { useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import { AlertTriangle } from 'lucide-react';
import { Link } from 'react-router-dom';
import { api } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { ScoreRing } from '@/components/trust/ScoreRing';
import { NotMeasured } from '@/components/trust/NotMeasured';
import { SeverityBadge } from '@/components/trust/SeverityBadge';
import { ProvenanceBadge } from '@/components/trust/ProvenanceBadge';
import { extractPriorityActions, useAnalysesList, useAnalysisReport } from './api';

export function HealthLanesPage() {
  const analysesQuery = useAnalysesList(20);
  const latest = useMemo(
    () => (analysesQuery.data ?? []).find((a) => String(a.status).toLowerCase() === 'completed') ?? null,
    [analysesQuery.data],
  );
  const reportQuery = useAnalysisReport(latest?.analysis_id ?? null);

  if (analysesQuery.isLoading || reportQuery.isLoading) return <LoadingSkeleton rows={5} />;
  if (reportQuery.error) return <ErrorState error={reportQuery.error} onRetry={() => void reportQuery.refetch()} />;

  const hs = reportQuery.data?.honest_scores;
  const lanes = [
    { label: 'Technical & Human UX', score: hs?.human_score ?? null, link: '/seo/technical' },
    { label: 'SEO (Google Search)', score: hs?.google_score ?? null, link: '/seo' },
    { label: 'GEO (AI Readiness)', score: hs?.ai_readiness_score ?? null, link: '/geo' },
    { label: 'AI Visibility (Live)', score: hs?.live_ai_citation_score ?? null, link: '/geo/visibility' },
    { label: 'CRO (Conversion)', score: latest?.score_cro ?? null, link: '/cro' },
  ];

  return (
    <div className="space-y-5">
      <PageHeader
        title="Five-Pillar Health Lanes"
        description={
          latest
            ? `Independent pillar health for ${latest.domain} (${latest.analysis_id}).`
            : 'Complete an audit to inspect five-pillar health lanes.'
        }
      />
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
        {lanes.map((lane) => (
          <div key={lane.label} className="space-y-2">
            <ScoreRing
              label={lane.label}
              value={{
                score: typeof lane.score === 'number' ? lane.score : null,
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
                <span className="ml-2 text-ink-secondary">{String(ev.actor ?? ev.user_email ?? '')}</span>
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
  const analysesQuery = useAnalysesList(20);
  const latest = (analysesQuery.data ?? []).find((a) => String(a.status).toLowerCase() === 'completed') ?? null;
  const reportQuery = useAnalysisReport(latest?.analysis_id ?? null);

  if (analysesQuery.isLoading || reportQuery.isLoading) return <LoadingSkeleton rows={5} />;
  if (reportQuery.error) return <ErrorState error={reportQuery.error} onRetry={() => void reportQuery.refetch()} />;

  const actions = extractPriorityActions(reportQuery.data);

  return (
    <div className="space-y-5">
      <PageHeader
        title="Priorities Matrix"
        description="Highest-value actions ranked by severity, impact, and effort — unplotted items are never placed at invented coordinates."
      />
      {actions.length === 0 ? (
        <EmptyState
          title="No prioritized actions available"
          description="Complete an audit to populate impact/effort priorities."
        />
      ) : (
        <div className="overflow-x-auto rounded-card border border-line-subtle bg-surface">
          <table className="w-full border-collapse text-left text-[13px]">
            <thead>
              <tr className="border-b border-line-subtle bg-elevated text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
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
                  <td className="px-[var(--cell-px)] font-medium text-ink-primary">{a.title}</td>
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

  return (
    <div className="space-y-4">
      <PageHeader
        title="Score Trends"
        description="Longitudinal score table with explicit audit timestamps and sample count. Null values remain gaps, never 0."
      />
      {completed.length === 0 ? (
        <EmptyState title="No historical runs" description="Complete two or more audits to inspect score trends." />
      ) : (
        <div className="overflow-x-auto rounded-card border border-line-subtle bg-surface">
          <table className="w-full border-collapse text-left text-[13px]">
            <thead>
              <tr className="border-b border-line-subtle bg-elevated text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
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

export function AlertsCenterPage() {
  const analysesQuery = useAnalysesList(50);
  if (analysesQuery.isLoading) return <LoadingSkeleton rows={4} />;
  if (analysesQuery.error) return <ErrorState error={analysesQuery.error} onRetry={() => void analysesQuery.refetch()} />;

  const failedRuns = (analysesQuery.data ?? []).filter(
    (a) => String(a.status).toLowerCase() === 'failed',
  );

  return (
    <div className="space-y-4">
      <PageHeader
        title="Operational Alerts"
        description="Real execution failures, critical findings, and integrity blockers — no fabricated notification API."
      />
      {failedRuns.length === 0 ? (
        <EmptyState
          title="No failed executions in recent audits"
          description="Failed runs, regressions, and publication blockers will surface here automatically."
        />
      ) : (
        <ul className="space-y-2">
          {failedRuns.map((run) => (
            <li
              key={run.analysis_id}
              className="flex items-center justify-between gap-3 rounded-card border border-[var(--sev-critical)]/30 bg-surface p-4"
            >
              <div className="flex items-center gap-2.5">
                <AlertTriangle className="h-4 w-4 text-[var(--sev-critical)]" />
                <div>
                  <div className="text-[13px] font-semibold text-ink-primary">
                    Execution failed · {run.domain}
                  </div>
                  <div className="font-mono text-[11px] text-ink-muted">{run.analysis_id}</div>
                </div>
              </div>
              <Link
                to={`/execution/${run.analysis_id}`}
                className="text-[12px] font-medium text-accent hover:underline"
              >
                Inspect failure →
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function OutcomesPage() {
  const analysesQuery = useAnalysesList(20);
  const latest = (analysesQuery.data ?? []).find((a) => String(a.status).toLowerCase() === 'completed') ?? null;

  const outcomeQuery = useQuery({
    queryKey: ['dashboard', 'outcomes', latest?.analysis_id],
    queryFn: () => api.get<Record<string, unknown>>(`/outcomes/${latest?.analysis_id}`),
    enabled: Boolean(latest?.analysis_id),
    retry: false,
  });

  if (analysesQuery.isLoading || outcomeQuery.isLoading) return <LoadingSkeleton rows={4} />;

  return (
    <div className="space-y-4">
      <PageHeader
        title="Measured Outcomes & ROI"
        description="Measured outcomes separated strictly from modelled ROI assumptions."
      />
      {outcomeQuery.error || !outcomeQuery.data ? (
        <NotMeasured
          status="DATA_UNAVAILABLE"
          reason="No measured outcome run recorded for the latest audit yet. Schedule an outcome verification run after deploying fixes."
        />
      ) : (
        <pre className="overflow-auto rounded-card border border-line-subtle bg-surface p-5 font-mono text-[12px]">
          {JSON.stringify(outcomeQuery.data, null, 2)}
        </pre>
      )}
    </div>
  );
}

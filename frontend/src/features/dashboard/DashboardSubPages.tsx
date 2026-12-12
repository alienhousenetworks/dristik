import { useQuery } from '@tanstack/react-query';
import { AlertTriangle } from 'lucide-react';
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
  HorizontalScoreBarChart,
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
            ? `Independent pillar health for ${latest.domain} (${latest.analysis_id}).`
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
  const { audit: latest, isLoading: listLoading, error: listError } = useActiveAudit(null, 50);

  const outcomeQuery = useQuery({
    queryKey: ['dashboard', 'outcomes', latest?.analysis_id],
    queryFn: () => api.get<Record<string, unknown>>(`/outcomes/${latest?.analysis_id}`),
    enabled: Boolean(latest?.analysis_id),
    retry: false,
  });

  if (listLoading || outcomeQuery.isLoading) return <LoadingSkeleton rows={4} />;
  if (listError) return <ErrorState error={listError} />;

  const entries = outcomeQuery.data ? Object.entries(outcomeQuery.data) : [];
  const numericOutcomes = entries
    .filter(([, val]) => typeof val === 'number' && Number.isFinite(val))
    .map(([key, val]) => ({
      name: key.replace(/_/g, ' '),
      value: Math.round(Number(val) * 100) / 100,
    }));

  return (
    <div className="space-y-4">
      <PageHeader
        title="Measured Outcomes & ROI"
        description={
          latest
            ? `Measured outcomes for ${latest.domain} (${latest.analysis_id}), separated strictly from modelled assumptions.`
            : 'Measured outcomes separated strictly from modelled ROI assumptions.'
        }
      />
      {numericOutcomes.length > 0 ? (
        <section className="rounded-card border border-line-subtle bg-surface p-5">
          <h2 className="mb-3 text-[15px] font-semibold text-ink-primary">Measured Numeric Outcomes</h2>
          <HorizontalScoreBarChart
            data={numericOutcomes}
            maxValue={Math.max(100, ...numericOutcomes.map((d) => d.value))}
          />
        </section>
      ) : null}
      {outcomeQuery.error ? (
        <ErrorState error={outcomeQuery.error} onRetry={() => void outcomeQuery.refetch()} />
      ) : entries.length === 0 ? (
        <EmptyState
          title="No outcome records returned"
          description="Backend returned an empty outcome payload for the selected audit."
        />
      ) : (
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-3">
          {entries.map(([key, val]) => (
            <div key={key} className="rounded-card border border-line-subtle bg-surface p-4">
              <div className="font-mono text-[11px] uppercase tracking-wider text-ink-muted">{key}</div>
              <div className="mt-1 break-words text-[13px] font-medium text-ink-primary">
                {val === null || val === undefined
                  ? '—'
                  : typeof val === 'object'
                    ? JSON.stringify(val)
                    : String(val)}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

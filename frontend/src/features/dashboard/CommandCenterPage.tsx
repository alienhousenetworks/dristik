import { useEffect, useMemo } from 'react';
import { Activity, ArrowRight, Plus, Radio } from 'lucide-react';
import { Link, useNavigate } from 'react-router-dom';
import { PageHeader } from '@/components/shell/PageHeader';
import { ScoreRing } from '@/components/trust/ScoreRing';
import { AiStatusBanner, IntegrityStrip } from '@/components/trust/IntegrityStrip';
import { SeverityBadge } from '@/components/trust/SeverityBadge';
import { ProvenanceBadge } from '@/components/trust/ProvenanceBadge';
import { EmptyState, ErrorState, LoadingSkeleton, PermissionState } from '@/components/states/DataStates';
import { ApiError } from '@/api/client';
import { useUiStore } from '@/stores/uiStore';
import { DeleteAuditButton } from '@/features/audits/DeleteAuditButton';
import { auditStatusLabel, extractHonestScoreCards, extractPriorityActions, isRunningAudit, useAnalysesList, useAnalysisReport } from './api';

export function CommandCenterPage() {
  const navigate = useNavigate();
  const setContext = useUiStore((s) => s.setContext);
  const analysesQuery = useAnalysesList(50, { refetchInterval: 8000 });

  const analyses = useMemo(
    () => (Array.isArray(analysesQuery.data) ? analysesQuery.data : []),
    [analysesQuery.data],
  );
  const runningAudits = useMemo(() => analyses.filter((a) => isRunningAudit(a.status)), [analyses]);
  const latestCompleted = useMemo(
    () => analyses.find((a) => String(a.status).toLowerCase() === 'completed') ?? null,
    [analyses],
  );

  const reportQuery = useAnalysisReport(latestCompleted?.analysis_id ?? null);

  useEffect(() => {
    if (latestCompleted) {
      setContext({
        domain: latestCompleted.domain,
        auditId: latestCompleted.analysis_id,
        auditStatus: String(latestCompleted.status),
      });
    }
  }, [latestCompleted, setContext]);

  if (analysesQuery.isLoading) {
    return <LoadingSkeleton rows={5} />;
  }

  if (analysesQuery.error) {
    if (analysesQuery.error instanceof ApiError && (analysesQuery.error.status === 401 || analysesQuery.error.status === 402 || analysesQuery.error.status === 403)) {
      return (
        <PermissionState
          status={analysesQuery.error.status}
          reason={analysesQuery.error.detail}
          onAction={() => navigate(analysesQuery.error instanceof ApiError && analysesQuery.error.status === 401 ? '/login' : '/billing')}
        />
      );
    }
    return <ErrorState error={analysesQuery.error} onRetry={() => void analysesQuery.refetch()} />;
  }

  const scores = extractHonestScoreCards(reportQuery.data);
  const topPriorities = extractPriorityActions(reportQuery.data).slice(0, 5);

  return (
    <div className="space-y-6">
      <PageHeader
        title="Command Center"
        description="Executive health snapshot across four independent measurement dimensions — never averaged."
        actions={
          <>
            <Link
              to="/audits/quick-scan"
              className="rounded-control border border-line-subtle bg-surface px-3.5 py-2 text-[13px] font-medium text-ink-primary hover:bg-elevated"
            >
              Quick Scan
            </Link>
            <Link
              to="/audits/new"
              className="inline-flex items-center gap-1.5 rounded-control bg-accent px-3.5 py-2 text-[13px] font-medium text-white hover:bg-accent-hover"
            >
              <Plus className="h-4 w-4" />
              New Audit
            </Link>
          </>
        }
      />

      {runningAudits.length > 0 ? (
        <section aria-label="Running audits" className="rounded-card border border-accent/30 bg-surface p-4">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-[13px] font-semibold text-ink-primary">
              <Radio className="h-4 w-4 text-accent" />
              <span>Active Executions ({runningAudits.length})</span>
            </div>
            <Link to="/audits/running" className="text-[12px] font-medium text-accent hover:underline">
              View all running
            </Link>
          </div>
          <div className="mt-3 grid grid-cols-1 gap-2 md:grid-cols-2">
            {runningAudits.slice(0, 4).map((run) => (
              <Link
                key={run.analysis_id}
                to={`/execution/${run.analysis_id}`}
                className="flex items-center justify-between rounded-control border border-line-subtle bg-elevated px-3.5 py-2.5 transition-colors duration-micro hover:border-accent"
              >
                <div className="min-w-0">
                  <div className="truncate text-[13px] font-medium text-ink-primary">{run.domain}</div>
                  <div className="font-mono text-[11px] text-ink-muted">
                    {auditStatusLabel(run.status)}
                    {typeof run.progress === 'number' ? ` · ${Math.round(run.progress)}%` : ''}
                  </div>
                </div>
                <span className="inline-flex items-center gap-1 text-[12px] font-medium text-accent">
                  Live Studio
                  <ArrowRight className="h-3.5 w-3.5" />
                </span>
              </Link>
            ))}
          </div>
        </section>
      ) : null}

      {!latestCompleted ? (
        <EmptyState
          title="No completed audits yet"
          description="Launch your first website intelligence audit to measure Human UX, Google Search, AI Readiness, and AI Visibility."
          actionLabel="Start First Audit"
          onAction={() => navigate('/audits/new')}
        />
      ) : (
        <>
          {reportQuery.data?.narrative_mode === 'deterministic_fallback' ? (
            <AiStatusBanner mode="deterministic_fallback" />
          ) : null}

          <IntegrityStrip
            certificationStatus={reportQuery.data?.certification_status}
            publicationStatus={reportQuery.data?.publication_status}
            blockerCount={reportQuery.data?.blockers?.length ?? 0}
            withheldCount={reportQuery.data?.withheld_sections?.length ?? 0}
            repairCount={reportQuery.data?.integrity_repairs_log?.length ?? 0}
            narrativeMode={reportQuery.data?.narrative_mode}
            onInspectIntegrity={() => navigate(`/reports/${latestCompleted.analysis_id}`)}
          />

          <section aria-label="Independent HonestScores">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-[15px] font-semibold text-ink-primary">
                Independent Score Dimensions · {latestCompleted.domain}
              </h2>
              <Link
                to={`/reports/${latestCompleted.analysis_id}`}
                className="text-[12px] font-medium text-accent hover:underline"
              >
                Open full report
              </Link>
            </div>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <ScoreRing
                label="Human Experience"
                value={scores.human}
                onExplain={() => navigate(`/reports/${latestCompleted.analysis_id}`)}
              />
              <ScoreRing
                label="Google Search"
                value={scores.google}
                onExplain={() => navigate('/seo')}
              />
              <ScoreRing
                label="AI Readiness"
                value={scores.aiReadiness}
                onExplain={() => navigate('/geo')}
              />
              <ScoreRing
                label="AI Visibility (Live)"
                value={scores.aiVisibility}
                onExplain={() => navigate('/geo')}
              />
            </div>
          </section>

          <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
            <section className="rounded-card border border-line-subtle bg-surface p-5 lg:col-span-7">
              <div className="flex items-center justify-between">
                <h2 className="text-[15px] font-semibold text-ink-primary">Top Priorities</h2>
                <Link to="/findings" className="text-[12px] font-medium text-accent hover:underline">
                  Explore all findings
                </Link>
              </div>
              {topPriorities.length === 0 ? (
                <p className="mt-4 text-[13px] text-ink-muted">
                  No top priority actions returned for this audit.
                </p>
              ) : (
                <ul className="mt-3 divide-y divide-line-subtle">
                  {topPriorities.map((item, idx) => (
                    <li key={item.finding_id ?? idx} className="flex items-start justify-between gap-3 py-3">
                      <div className="min-w-0">
                        <div className="text-[13px] font-medium text-ink-primary">{item.title}</div>
                        <div className="mt-1 flex flex-wrap items-center gap-2">
                          {item.severity ? <SeverityBadge severity={item.severity} /> : null}
                          <ProvenanceBadge epistemicClass="RECOMMENDATION" />
                          {item.pillar ? (
                            <span className="font-mono text-[11px] uppercase text-ink-muted">
                              {item.pillar}
                            </span>
                          ) : null}
                        </div>
                      </div>
                      <Link
                        to="/findings"
                        className="shrink-0 text-[12px] font-medium text-accent hover:underline"
                      >
                        Inspect
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section className="rounded-card border border-line-subtle bg-surface p-5 lg:col-span-5">
              <div className="flex items-center justify-between">
                <h2 className="text-[15px] font-semibold text-ink-primary">Recent Audits</h2>
                <Link to="/audits" className="text-[12px] font-medium text-accent hover:underline">
                  View all
                </Link>
              </div>
              <ul className="mt-3 divide-y divide-line-subtle">
                {analyses.slice(0, 6).map((a) => (
                  <li key={a.analysis_id} className="flex items-center justify-between gap-2 py-2.5 text-[13px]">
                    <div className="min-w-0">
                      <Link
                        to={`/audits/${a.analysis_id}/overview`}
                        className="block truncate font-medium text-ink-primary hover:text-accent"
                      >
                        {a.domain}
                      </Link>
                      <span className="font-mono text-[11px] text-ink-muted">{auditStatusLabel(a.status)}</span>
                    </div>
                    <div className="flex items-center gap-2">
                      <span className="tabular-nums font-mono text-[12px] text-ink-secondary">
                        {typeof a.score_overall === 'number' ? Math.round(a.score_overall) : '—'}
                      </span>
                      <Link
                        to={`/execution/${a.analysis_id}`}
                        title="Open Live Audit Studio"
                        className="rounded-control border border-line-subtle p-1 text-ink-muted hover:bg-elevated hover:text-accent"
                      >
                        <Activity className="h-3.5 w-3.5" />
                      </Link>
                      <DeleteAuditButton analysisId={a.analysis_id} label={a.domain} />
                    </div>
                  </li>
                ))}
              </ul>
            </section>
          </div>
        </>
      )}
    </div>
  );
}

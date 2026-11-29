import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { api } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { ScoreRing } from '@/components/trust/ScoreRing';
import { AiStatusBanner, IntegrityStrip } from '@/components/trust/IntegrityStrip';
import { NotMeasured } from '@/components/trust/NotMeasured';
import { extractHonestScoreCards, type ReportSummaryPayload } from '@/features/dashboard/api';

type ReportTab = 'overview' | 'scorecard' | 'coverage' | 'integrity' | 'ai-health';

const TABS: Array<{ id: ReportTab; label: string }> = [
  { id: 'overview', label: 'Executive Overview' },
  { id: 'scorecard', label: 'Scorecard' },
  { id: 'coverage', label: 'Coverage & Gaps' },
  { id: 'integrity', label: 'Integrity & Blockers' },
  { id: 'ai-health', label: 'AI Health' },
];

interface FullReportPayload extends ReportSummaryPayload {
  story_summary?: string | null;
  category_scores?: Record<string, number | null>;
  evidence_gaps?: Array<{ reason?: string; surface?: string; impact?: string }>;
}

export function AuditReportWorkspacePage() {
  const { id } = useParams<{ id: string }>();
  const [tab, setTab] = useState<ReportTab>('overview');

  const reportQuery = useQuery({
    queryKey: ['reports', 'workspace', id],
    queryFn: () => api.get<FullReportPayload>(`/analyses/${id}/report`),
    enabled: Boolean(id),
  });

  if (reportQuery.isLoading) return <LoadingSkeleton rows={6} />;
  if (reportQuery.error) {
    return <ErrorState error={reportQuery.error} onRetry={() => void reportQuery.refetch()} />;
  }

  const report = reportQuery.data;
  const scores = extractHonestScoreCards(report);
  const categoryEntries = Object.entries(report?.category_scores ?? {});

  return (
    <div className="mx-auto max-w-report space-y-6">
      <PageHeader
        title={`Audit Report · ${report?.domain ?? id}`}
        description="Editorial intelligence workspace with explicit provenance, coverage, and publication integrity."
        actions={
          <>
            <Link
              to={`/findings?audit=${id}`}
              className="rounded-control border border-line-subtle bg-surface px-3 py-1.5 text-[12px] font-medium text-ink-primary hover:bg-elevated"
            >
              Findings Explorer
            </Link>
            <Link
              to={`/execution/${id}`}
              className="rounded-control bg-accent px-3 py-1.5 text-[12px] font-medium text-white hover:bg-accent-hover"
            >
              Live Audit Studio
            </Link>
          </>
        }
      />

      <IntegrityStrip
        certificationStatus={report?.certification_status}
        publicationStatus={report?.publication_status}
        blockerCount={report?.blockers?.length ?? 0}
        withheldCount={report?.withheld_sections?.length ?? 0}
        repairCount={report?.integrity_repairs_log?.length ?? 0}
        narrativeMode={report?.narrative_mode}
        onInspectIntegrity={() => setTab('integrity')}
      />

      {report?.narrative_mode === 'deterministic_fallback' ? (
        <AiStatusBanner mode="deterministic_fallback" />
      ) : null}

      <div className="flex flex-wrap gap-1 border-b border-line-subtle pb-2" role="tablist">
        {TABS.map((t) => (
          <button
            key={t.id}
            role="tab"
            type="button"
            aria-selected={tab === t.id}
            onClick={() => setTab(t.id)}
            className={`rounded-control px-3 py-1.5 text-[13px] font-medium transition-colors duration-micro ${
              tab === t.id
                ? 'bg-accent-soft text-accent'
                : 'text-ink-secondary hover:bg-elevated hover:text-ink-primary'
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {tab === 'overview' ? (
        <div className="space-y-6">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <ScoreRing label="Human Experience" value={scores.human} />
            <ScoreRing label="Google Search" value={scores.google} />
            <ScoreRing label="AI Readiness" value={scores.aiReadiness} />
            <ScoreRing label="AI Visibility (Live)" value={scores.aiVisibility} />
          </div>

          <section className="rounded-card border border-line-subtle bg-surface p-6">
            <div className="mb-3 flex items-center justify-between gap-2">
              <h2 className="text-[18px] font-semibold text-ink-primary">Executive Narrative</h2>
              <AiStatusBanner mode={report?.narrative_mode ?? 'ai_generated'} />
            </div>
            {report?.story_summary ? (
              <p className="whitespace-pre-line text-[15px] leading-relaxed text-ink-secondary">
                {report.story_summary}
              </p>
            ) : (
              <NotMeasured
                status="DATA_UNAVAILABLE"
                reason="No executive narrative returned for this audit."
              />
            )}
          </section>
        </div>
      ) : null}

      {tab === 'scorecard' ? (
        <section className="rounded-card border border-line-subtle bg-surface p-6">
          <h2 className="text-[18px] font-semibold text-ink-primary">Category Scorecard</h2>
          {categoryEntries.length === 0 ? (
            <div className="mt-4">
              <NotMeasured reason="No category scores returned by backend." />
            </div>
          ) : (
            <table className="mt-4 w-full border-collapse text-left text-[13px]">
              <thead>
                <tr className="border-b border-line-subtle text-[11px] uppercase text-ink-muted">
                  <th className="py-2">Category</th>
                  <th className="py-2 text-right">Score</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line-subtle">
                {categoryEntries.map(([cat, val]) => (
                  <tr key={cat} className="h-[var(--row-height)]">
                    <td className="font-medium capitalize text-ink-primary">
                      {cat.replace(/_/g, ' ')}
                    </td>
                    <td className="tabular-nums text-right font-mono text-ink-secondary">
                      {typeof val === 'number' ? Math.round(val) : 'Not measured'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      ) : null}

      {tab === 'coverage' ? (
        <section className="space-y-3 rounded-card border border-line-subtle bg-surface p-6">
          <h2 className="text-[18px] font-semibold text-ink-primary">Evidence & Telemetry Gaps</h2>
          {(report?.evidence_gaps ?? []).length === 0 ? (
            <p className="text-[13px] text-ink-secondary">No explicit evidence gaps reported.</p>
          ) : (
            <ul className="space-y-2">
              {report!.evidence_gaps!.map((g, i) => (
                <li key={i} className="rounded-control border border-line-subtle bg-elevated p-3 text-[13px]">
                  <div className="font-medium text-ink-primary">{g.surface ?? 'Telemetry gap'}</div>
                  <div className="text-ink-secondary">{g.reason ?? 'Not measured'}</div>
                </li>
              ))}
            </ul>
          )}
        </section>
      ) : null}

      {tab === 'integrity' ? (
        <section className="space-y-3 rounded-card border border-line-subtle bg-surface p-6 text-[13px]">
          <h2 className="text-[18px] font-semibold text-ink-primary">Publication Integrity</h2>
          <dl className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div className="rounded-control bg-elevated p-3">
              <dt className="text-[11px] text-ink-muted">Certification</dt>
              <dd className="mt-1 font-mono text-ink-primary">
                {report?.certification_status ?? 'Not certified'}
              </dd>
            </div>
            <div className="rounded-control bg-elevated p-3">
              <dt className="text-[11px] text-ink-muted">Publication Blockers</dt>
              <dd className="mt-1 tabular-nums font-mono text-ink-primary">
                {report?.blockers?.length ?? 0}
              </dd>
            </div>
            <div className="rounded-control bg-elevated p-3">
              <dt className="text-[11px] text-ink-muted">Withheld Sections</dt>
              <dd className="mt-1 tabular-nums font-mono text-ink-primary">
                {report?.withheld_sections?.length ?? 0}
              </dd>
            </div>
          </dl>
        </section>
      ) : null}

      {tab === 'ai-health' ? (
        <section className="space-y-3 rounded-card border border-line-subtle bg-surface p-6">
          <h2 className="text-[18px] font-semibold text-ink-primary">AI Narrative & Execution Health</h2>
          <AiStatusBanner mode={report?.narrative_mode ?? 'unavailable'} />
          <p className="text-[13px] text-ink-secondary">
            Deterministic measurements remain valid even when AI synthesis falls back or is unavailable.
          </p>
        </section>
      ) : null}
    </div>
  );
}

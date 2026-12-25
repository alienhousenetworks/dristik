import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { Link } from '@/lib/projectRouting';
import { api } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { ScoreRing } from '@/components/trust/ScoreRing';
import { AiStatusBanner, IntegrityStrip } from '@/components/trust/IntegrityStrip';
import { NotMeasured } from '@/components/trust/NotMeasured';
import { extractHonestScoreCards, type ReportSummaryPayload } from '@/features/dashboard/api';
import { CopywritingPanel, type PageReportPayload } from '@/features/cro/CopywritingPanel';
import { FiveBooksPanel } from '@/features/deliverables/FiveBooksPanel';
import { SectionReportsPanel } from '@/features/deliverables/SectionReportsPanel';
import {
  DonutBreakdownChart,
  HorizontalScoreBarChart,
  PillarRadarChart,
} from '@/components/charts/Charts';
import { useActiveAudit } from '@/lib/useActiveAudit';

type ReportTab = 'overview' | 'pdfs' | 'scorecard' | 'copywriting' | 'coverage' | 'integrity' | 'ai-health';

const TABS: Array<{ id: ReportTab; label: string }> = [
  { id: 'overview', label: 'Executive Overview' },
  { id: 'pdfs', label: '5 Main PDFs & Exports' },
  { id: 'scorecard', label: 'Scorecard' },
  { id: 'copywriting', label: 'Copywriting' },
  { id: 'coverage', label: 'Coverage & Gaps' },
  { id: 'integrity', label: 'Integrity & Blockers' },
  { id: 'ai-health', label: 'AI Health' },
];

interface CoverageSourceRow {
  source: string;
  status: string;
  coverage: string;
  notes?: string | null;
  reason?: string | null;
}

interface CoveragePayload {
  coverage_pct?: number;
  sampling_status?: string;
  crawled_urls?: string[];
  failed_urls?: string[];
  failed_urls_detail?: Record<string, string>;
  sources?: CoverageSourceRow[];
}

interface FullReportPayload extends ReportSummaryPayload {
  story_summary?: string | null;
  category_scores?: Record<string, number | null>;
  evidence_gaps?: Array<{ reason?: string; surface?: string; impact?: string }>;
  page_reports?: PageReportPayload[];
}

export function AuditReportWorkspacePage() {
  const { id } = useParams<{ id: string }>();
  useActiveAudit(id ?? null, 50);
  const [tab, setTab] = useState<ReportTab>('overview');

  const reportQuery = useQuery({
    queryKey: ['reports', 'workspace', id],
    queryFn: () => api.get<FullReportPayload>(`/analyses/${id}/report`),
    enabled: Boolean(id),
  });

  const coverageQuery = useQuery({
    queryKey: ['reports', 'coverage', id],
    queryFn: () => api.get<CoveragePayload>(`/audits/${id}/coverage`),
    enabled: Boolean(id) && tab === 'coverage',
    retry: false,
  });

  if (reportQuery.isLoading) return <LoadingSkeleton rows={6} />;
  if (reportQuery.error) {
    return <ErrorState error={reportQuery.error} onRetry={() => void reportQuery.refetch()} />;
  }

  const report = reportQuery.data;
  const scores = extractHonestScoreCards(report);
  const categoryEntries = Object.entries(report?.category_scores ?? {});
  const measuredCategories = categoryEntries
    .filter(([, val]) => typeof val === 'number')
    .map(([cat, val]) => ({
      name: cat.replace(/_/g, ' '),
      value: Math.round(val as number),
    }))
    .sort((a, b) => b.value - a.value);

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
      ) : report?.narrative_mode === 'excluded' ? (
        <AiStatusBanner mode="excluded" />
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
            <ScoreRing label="Site AI Readiness (audit)" value={scores.aiReadiness} />
            <ScoreRing label="AI Visibility (Live)" value={scores.aiVisibility} />
          </div>

          {measuredCategories.length > 0 ? (
            <section className="rounded-card border border-line-subtle bg-surface p-6">
              <div className="mb-3 flex items-center justify-between">
                <h2 className="text-[16px] font-semibold text-ink-primary">Category Score Breakdown</h2>
                <button
                  type="button"
                  onClick={() => setTab('scorecard')}
                  className="text-[12px] font-medium text-accent hover:underline"
                >
                  Full scorecard
                </button>
              </div>
              <HorizontalScoreBarChart data={measuredCategories.slice(0, 8)} />
            </section>
          ) : null}

          <section className="rounded-card border border-line-subtle bg-surface p-6">
            <div className="mb-3 flex items-center justify-between gap-2">
              <h2 className="text-[18px] font-semibold text-ink-primary">Executive Narrative</h2>
              <AiStatusBanner
                mode={report?.narrative_mode ?? 'unavailable'}
                reason={report?.narrative_unavailable_reason ?? undefined}
              />
            </div>
            {report?.story_summary ? (
              <p className="whitespace-pre-line text-[15px] leading-relaxed text-ink-secondary">
                {report.story_summary}
              </p>
            ) : (
              <NotMeasured
                status="DATA_UNAVAILABLE"
                reason={
                  report?.narrative_unavailable_reason ??
                  'No executive narrative returned by backend for this audit.'
                }
              />
            )}
          </section>

          <FiveBooksPanel auditId={id ?? null} showExtras={false} />
        </div>
      ) : null}

      {tab === 'pdfs' ? (
        <div className="space-y-4">
          <FiveBooksPanel auditId={id ?? null} showExtras />
          {id ? <SectionReportsPanel auditId={id} /> : null}
        </div>
      ) : null}

      {tab === 'scorecard' ? (
        <section className="space-y-6 rounded-card border border-line-subtle bg-surface p-6">
          <h2 className="text-[18px] font-semibold text-ink-primary">Category Scorecard</h2>
          {measuredCategories.length > 0 ? (
            <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
              <div>
                <h3 className="mb-2 text-[13px] font-semibold text-ink-secondary">Ranked Scores</h3>
                <HorizontalScoreBarChart data={measuredCategories} />
              </div>
              {measuredCategories.length >= 3 ? (
                <div>
                  <h3 className="mb-2 text-[13px] font-semibold text-ink-secondary">Category Balance</h3>
                  <PillarRadarChart
                    data={measuredCategories.slice(0, 8).map((c) => ({ subject: c.name, value: c.value }))}
                    primaryLabel={report?.domain ?? 'Audit'}
                    height={260}
                  />
                </div>
              ) : null}
            </div>
          ) : null}
          {categoryEntries.length === 0 ? (
            <div className="mt-4">
              <NotMeasured reason="No category scores returned by backend." />
            </div>
          ) : (
            <table className="mt-4 w-full border-collapse text-left text-[13px]">
              <thead>
                <tr className="border-b border-line-subtle text-[12px] text-ink-muted">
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

      {tab === 'copywriting' ? (
        <CopywritingPanel pageReports={report?.page_reports ?? []} />
      ) : null}

      {tab === 'coverage' ? (
        <div className="space-y-4">
          {coverageQuery.data &&
          ((coverageQuery.data.crawled_urls?.length ?? 0) > 0 ||
            (coverageQuery.data.failed_urls?.length ?? 0) > 0) ? (
            <section className="rounded-card border border-line-subtle bg-surface p-6">
              <h2 className="mb-3 text-[16px] font-semibold text-ink-primary">Crawl Coverage Overview</h2>
              <DonutBreakdownChart
                centerLabel="URLs"
                height={180}
                data={[
                  {
                    name: 'Crawled OK',
                    value: coverageQuery.data.crawled_urls?.length ?? 0,
                    color: 'var(--status-ok)',
                  },
                  {
                    name: 'Failed URLs',
                    value: coverageQuery.data.failed_urls?.length ?? 0,
                    color: 'var(--status-failed)',
                  },
                ]}
              />
            </section>
          ) : null}
          <section className="space-y-3 rounded-card border border-line-subtle bg-surface p-6">
            <h2 className="text-[18px] font-semibold text-ink-primary">Data Source Coverage &amp; Exact Unavailability Reasons</h2>
            {coverageQuery.isLoading ? (
              <LoadingSkeleton rows={4} />
            ) : coverageQuery.error ? (
              <ErrorState error={coverageQuery.error} onRetry={() => void coverageQuery.refetch()} />
            ) : (coverageQuery.data?.sources ?? []).length > 0 ? (
              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-left text-[13px]">
                  <thead>
                    <tr className="border-b border-line-subtle text-[12px] text-ink-muted">
                      <th className="py-2 pr-3">Source</th>
                      <th className="py-2 pr-3">Status</th>
                      <th className="py-2 pr-3">Coverage</th>
                      <th className="py-2">Exact Detail / Reason</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-line-subtle">
                    {coverageQuery.data!.sources!.map((src) => (
                      <tr key={src.source} className="align-top">
                        <td className="py-2.5 pr-3 font-medium text-ink-primary">{src.source}</td>
                        <td className="py-2.5 pr-3 font-mono text-[11px] text-ink-secondary">{src.status}</td>
                        <td className="py-2.5 pr-3 font-mono text-[12px] text-ink-secondary">{src.coverage}</td>
                        <td className="py-2.5 text-ink-secondary">{src.reason || src.notes || '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : null}

            {coverageQuery.data?.failed_urls_detail &&
            Object.keys(coverageQuery.data.failed_urls_detail).length > 0 ? (
              <div className="mt-4 space-y-2 border-t border-line-subtle pt-4">
                <h3 className="text-[14px] font-semibold text-ink-primary">
                  Failed URLs ({Object.keys(coverageQuery.data.failed_urls_detail).length})
                </h3>
                <ul className="space-y-1.5 text-[12px]">
                  {Object.entries(coverageQuery.data.failed_urls_detail).map(([url, err]) => (
                    <li key={url} className="rounded-control border border-line-subtle bg-elevated px-3 py-2">
                      <div className="font-mono text-ink-primary">{url}</div>
                      <div className="text-[var(--sev-high)]">{err}</div>
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}
          </section>

          <section className="space-y-3 rounded-card border border-line-subtle bg-surface p-6">
            <h2 className="text-[18px] font-semibold text-ink-primary">Evidence &amp; Telemetry Gaps</h2>
            {(report?.evidence_gaps ?? []).length === 0 ? (
              <p className="text-[13px] text-ink-secondary">No explicit evidence gaps reported.</p>
            ) : (
              <ul className="space-y-2">
                {report!.evidence_gaps!.map((g, i) => (
                  <li key={i} className="rounded-control border border-line-subtle bg-elevated p-3 text-[13px]">
                    <div className="font-medium text-ink-primary">{g.surface ?? 'Telemetry gap'}</div>
                    <div className="text-ink-secondary">{g.reason ?? '—'}</div>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      ) : null}

      {tab === 'integrity' ? (
        <section className="space-y-5 rounded-card border border-line-subtle bg-surface p-6 text-[13px]">
          <h2 className="text-[18px] font-semibold text-ink-primary">Publication Integrity</h2>
          <DonutBreakdownChart
            centerLabel="Checks"
            height={170}
            data={[
              {
                name: 'Blockers',
                value: report?.blockers?.length ?? 0,
                color: 'var(--sev-critical)',
              },
              {
                name: 'Withheld Sections',
                value: report?.withheld_sections?.length ?? 0,
                color: 'var(--sev-high)',
              },
              {
                name: 'Integrity Repairs',
                value: report?.integrity_repairs_log?.length ?? 0,
                color: 'var(--accent-primary)',
              },
            ]}
          />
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

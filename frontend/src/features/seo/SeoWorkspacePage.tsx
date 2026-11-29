import { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useSearchParams } from 'react-router-dom';
import { api } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { ScoreRing } from '@/components/trust/ScoreRing';
import { EngineChip } from '@/components/trust/IntegrityStrip';
import { SeverityBadge } from '@/components/trust/SeverityBadge';
import { NotMeasured } from '@/components/trust/NotMeasured';
import { FindingDrawer } from '@/components/drawers/FindingDrawer';
import type { ForensicFinding } from '@/components/drawers/FindingDetailContent';
import { useAnalysesList } from '@/features/dashboard/api';

type SeoSection =
  | 'overview'
  | 'technical'
  | 'crawl'
  | 'indexation'
  | 'on-page'
  | 'keywords'
  | 'links'
  | 'performance'
  | 'schema';

const SEO_TABS: Array<{ id: SeoSection; label: string }> = [
  { id: 'overview', label: 'Overview' },
  { id: 'technical', label: 'Technical' },
  { id: 'crawl', label: 'Crawl & Pages' },
  { id: 'indexation', label: 'Indexation' },
  { id: 'on-page', label: 'On-Page & Meta' },
  { id: 'keywords', label: 'Keywords & SERP' },
  { id: 'links', label: 'Links & Graph' },
  { id: 'performance', label: 'Performance (Lab vs Field)' },
  { id: 'schema', label: 'Schema & Security' },
];

interface SeoReportSlice {
  category_scores?: Record<string, number | null>;
  crawl_summary?: { pages_planned?: number; pages_fetched?: number; pages_failed?: number };
  google_performance?: {
    lab?: Record<string, number | string | null>;
    field?: Record<string, number | string | null>;
  } | null;
}

export function SeoWorkspacePage({ initialTab = 'overview' }: { initialTab?: SeoSection }) {
  const [params, setParams] = useSearchParams();
  const [tab, setTab] = useState<SeoSection>(initialTab);
  const [engineTab, setEngineTab] = useState<'Core' | 'SEO Engine'>('Core');
  const [selectedFinding, setSelectedFinding] = useState<ForensicFinding | null>(null);

  const analysesQuery = useAnalysesList(30);
  const analyses = useMemo(() => analysesQuery.data ?? [], [analysesQuery.data]);
  const selectedAuditId =
    params.get('audit') ||
    analyses.find((a) => String(a.status).toLowerCase() === 'completed')?.analysis_id ||
    analyses[0]?.analysis_id ||
    null;

  const reportQuery = useQuery({
    queryKey: ['seo', 'report', selectedAuditId],
    queryFn: () => api.get<SeoReportSlice>(`/analyses/${selectedAuditId}/report`),
    enabled: Boolean(selectedAuditId),
  });

  const findingsQuery = useQuery({
    queryKey: ['seo', 'findings', selectedAuditId],
    queryFn: () => api.get<ForensicFinding[]>(`/analyses/${selectedAuditId}/findings`),
    enabled: Boolean(selectedAuditId),
  });

  const seoFindings = useMemo(
    () =>
      (findingsQuery.data ?? []).filter((f) =>
        String(f.pillar ?? f.category ?? '').toLowerCase().includes('seo'),
      ),
    [findingsQuery.data],
  );

  if (analysesQuery.isLoading || reportQuery.isLoading) return <LoadingSkeleton rows={6} />;
  if (reportQuery.error) {
    return <ErrorState error={reportQuery.error} onRetry={() => void reportQuery.refetch()} />;
  }

  const scores = reportQuery.data?.category_scores ?? {};
  const crawl = reportQuery.data?.crawl_summary;
  const perf = reportQuery.data?.google_performance;

  return (
    <div className="space-y-5">
      <PageHeader
        title="SEO Intelligence Workspace"
        description="Technical diagnostics, crawl inventory, on-page signals, and Core Web Vitals. Core Report and SEO Engine remain strictly separate."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <div className="inline-flex rounded-control border border-line-subtle bg-surface p-0.5 text-[12px]">
              {(['Core', 'SEO Engine'] as const).map((eng) => (
                <button
                  key={eng}
                  type="button"
                  onClick={() => setEngineTab(eng)}
                  className={`rounded-[6px] px-2.5 py-1 font-medium ${
                    engineTab === eng ? 'bg-accent-soft text-accent' : 'text-ink-secondary'
                  }`}
                >
                  {eng}
                </button>
              ))}
            </div>
            <EngineChip engine={engineTab} />
            {analyses.length > 0 ? (
              <select
                aria-label="Select audit for SEO"
                value={selectedAuditId ?? ''}
                onChange={(e) => {
                  const next = new URLSearchParams(params);
                  next.set('audit', e.target.value);
                  setParams(next, { replace: true });
                }}
                className="rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 font-mono text-[12px]"
              >
                {analyses.map((a) => (
                  <option key={a.analysis_id} value={a.analysis_id}>
                    {a.domain}
                  </option>
                ))}
              </select>
            ) : null}
          </div>
        }
      />

      <div className="flex flex-wrap gap-1 border-b border-line-subtle pb-2" role="tablist">
        {SEO_TABS.map((t) => (
          <button
            key={t.id}
            role="tab"
            type="button"
            aria-selected={tab === t.id}
            onClick={() => setTab(t.id)}
            className={`rounded-control px-3 py-1.5 text-[12px] font-medium ${
              tab === t.id
                ? 'bg-accent-soft text-accent'
                : 'text-ink-secondary hover:bg-elevated hover:text-ink-primary'
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {engineTab === 'SEO Engine' ? (
        <NotMeasured
          status="NOT_MEASURED"
          reason="No standalone SEO Engine (/seo/audits) run selected for this domain. Switch to Core Report or launch an SEO Engine audit."
        />
      ) : null}

      {tab === 'performance' ? (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <div className="rounded-card border border-line-subtle bg-surface p-5">
            <h2 className="text-[15px] font-semibold text-ink-primary">Lab Performance (Synthetic)</h2>
            {perf?.lab ? (
              <pre className="mt-3 overflow-auto rounded bg-elevated p-3 font-mono text-[12px]">
                {JSON.stringify(perf.lab, null, 2)}
              </pre>
            ) : (
              <div className="mt-3">
                <NotMeasured reason="Lab PageSpeed metrics not returned for this audit." />
              </div>
            )}
          </div>
          <div className="rounded-card border border-line-subtle bg-surface p-5">
            <h2 className="text-[15px] font-semibold text-ink-primary">Field Performance (CrUX Real Users)</h2>
            {perf?.field ? (
              <pre className="mt-3 overflow-auto rounded bg-elevated p-3 font-mono text-[12px]">
                {JSON.stringify(perf.field, null, 2)}
              </pre>
            ) : (
              <div className="mt-3">
                <NotMeasured
                  status="DATA_UNAVAILABLE"
                  reason="CrUX field telemetry unavailable for this origin (never substituted with lab scores)."
                />
              </div>
            )}
          </div>
        </div>
      ) : (
        <div className="space-y-5">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <ScoreRing
              label="Technical SEO"
              value={{ score: typeof scores.technical_seo === 'number' ? scores.technical_seo : null }}
            />
            <ScoreRing
              label="On-Page SEO"
              value={{ score: typeof scores.on_page_seo === 'number' ? scores.on_page_seo : null }}
            />
            <div className="rounded-card border border-line-subtle bg-surface p-5">
              <div className="text-[12px] font-medium uppercase tracking-wider text-ink-muted">
                Crawl Summary
              </div>
              <dl className="mt-3 grid grid-cols-3 gap-2 font-mono text-[13px]">
                <div>
                  <dt className="text-[11px] text-ink-muted">Planned</dt>
                  <dd className="tabular-nums text-ink-primary">{crawl?.pages_planned ?? '—'}</dd>
                </div>
                <div>
                  <dt className="text-[11px] text-ink-muted">Fetched</dt>
                  <dd className="tabular-nums text-ink-primary">{crawl?.pages_fetched ?? '—'}</dd>
                </div>
                <div>
                  <dt className="text-[11px] text-ink-muted">Failed</dt>
                  <dd className="tabular-nums text-ink-primary">{crawl?.pages_failed ?? '—'}</dd>
                </div>
              </dl>
            </div>
          </div>

          <section className="rounded-card border border-line-subtle bg-surface p-5">
            <h2 className="text-[15px] font-semibold text-ink-primary">
              SEO Findings ({seoFindings.length})
            </h2>
            {seoFindings.length === 0 ? (
              <div className="mt-3">
                <EmptyState
                  title="No SEO findings in this audit"
                  description="Run an audit with the SEO pillar enabled to inspect technical and on-page findings."
                />
              </div>
            ) : (
              <ul className="mt-3 divide-y divide-line-subtle">
                {seoFindings.slice(0, 25).map((f, idx) => (
                  <li key={f.finding_id ?? idx}>
                    <button
                      type="button"
                      onClick={() => setSelectedFinding(f)}
                      className="flex w-full items-center justify-between gap-3 py-2.5 text-left hover:bg-elevated/60"
                    >
                      <span className="text-[13px] font-medium text-ink-primary">{f.title}</span>
                      {f.severity ? <SeverityBadge severity={f.severity} /> : null}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      )}

      <FindingDrawer finding={selectedFinding} onClose={() => setSelectedFinding(null)} />
    </div>
  );
}

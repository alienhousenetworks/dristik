import { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useSearchParams } from 'react-router-dom';
import { api } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { ScoreRing } from '@/components/trust/ScoreRing';
import { EngineChip } from '@/components/trust/IntegrityStrip';
import { NotMeasured } from '@/components/trust/NotMeasured';
import { ProvenanceBadge } from '@/components/trust/ProvenanceBadge';
import { extractHonestScoreCards, useAnalysesList, type ReportSummaryPayload } from '@/features/dashboard/api';

type GeoTab = 'overview' | 'readiness' | 'visibility' | 'platforms' | 'prompts' | 'citations' | 'entities' | 'live-citations';

const GEO_TABS: Array<{ id: GeoTab; label: string }> = [
  { id: 'overview', label: 'Overview' },
  { id: 'readiness', label: 'Readiness (On-Page)' },
  { id: 'visibility', label: 'Observed Visibility' },
  { id: 'platforms', label: 'Platforms' },
  { id: 'prompts', label: 'Prompts' },
  { id: 'citations', label: 'Citations & Gaps' },
  { id: 'entities', label: 'Entities' },
  { id: 'live-citations', label: 'Live Citations' },
];

interface GeoReportPayload extends ReportSummaryPayload {
  geo_readiness?: {
    llms_txt_status?: string;
    ai_crawler_access?: string;
    extractability_score?: number | null;
  } | null;
}

export function GeoWorkspacePage({ initialTab = 'overview' }: { initialTab?: GeoTab }) {
  const [params, setParams] = useSearchParams();
  const [tab, setTab] = useState<GeoTab>(initialTab);
  const [liveMode, setLiveMode] = useState<'live' | 'simulated'>('live');

  const analysesQuery = useAnalysesList(30);
  const analyses = useMemo(() => analysesQuery.data ?? [], [analysesQuery.data]);
  const selectedAuditId =
    params.get('audit') ||
    analyses.find((a) => String(a.status).toLowerCase() === 'completed')?.analysis_id ||
    analyses[0]?.analysis_id ||
    null;

  const reportQuery = useQuery({
    queryKey: ['geo', 'report', selectedAuditId],
    queryFn: () => api.get<GeoReportPayload>(`/analyses/${selectedAuditId}/report`),
    enabled: Boolean(selectedAuditId),
  });

  if (analysesQuery.isLoading || reportQuery.isLoading) return <LoadingSkeleton rows={5} />;
  if (reportQuery.error) {
    return <ErrorState error={reportQuery.error} onRetry={() => void reportQuery.refetch()} />;
  }

  const scores = extractHonestScoreCards(reportQuery.data);
  const readiness = reportQuery.data?.geo_readiness;

  return (
    <div className="space-y-5">
      <PageHeader
        title="GEO Intelligence Workspace"
        description="Generative Engine Optimization — deterministic on-page Readiness is strictly separated from Observed Live AI Visibility."
        actions={
          <div className="flex items-center gap-2">
            <EngineChip engine="Core" />
            <EngineChip engine="GEO Enterprise" />
            {analyses.length > 0 ? (
              <select
                aria-label="Select audit for GEO"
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
        {GEO_TABS.map((t) => (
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

      {/* Mandatory Readiness vs Observed Visibility separation */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <div className="space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-[12px] font-semibold text-ink-primary">
              On-Page GEO Readiness (Deterministic)
            </span>
            <ProvenanceBadge epistemicClass="PYTHON_VERIFIED" />
          </div>
          <ScoreRing label="AI Readiness" value={scores.aiReadiness} />
        </div>
        <div className="space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-[12px] font-semibold text-ink-primary">
              Observed AI Visibility (Live Engines)
            </span>
            <ProvenanceBadge epistemicClass="EXTERNALLY_VERIFIED" />
          </div>
          <ScoreRing label="Live AI Citation Visibility" value={scores.aiVisibility} />
        </div>
      </div>

      {tab === 'live-citations' ? (
        <section className="space-y-4 rounded-card border border-line-subtle bg-surface p-5">
          <div className="flex items-center justify-between">
            <h2 className="text-[15px] font-semibold text-ink-primary">Live Citations & Sandbox</h2>
            <div className="inline-flex rounded-control border border-line-subtle bg-elevated p-0.5 text-[12px]">
              <button
                type="button"
                onClick={() => setLiveMode('live')}
                className={`rounded-[6px] px-2.5 py-1 font-medium ${
                  liveMode === 'live' ? 'bg-surface text-accent shadow-sm' : 'text-ink-secondary'
                }`}
              >
                Live Observed
              </button>
              <button
                type="button"
                onClick={() => setLiveMode('simulated')}
                className={`rounded-[6px] px-2.5 py-1 font-medium ${
                  liveMode === 'simulated' ? 'bg-surface text-[var(--prov-ai)] shadow-sm' : 'text-ink-secondary'
                }`}
              >
                Simulated (AI Sandbox)
              </button>
            </div>
          </div>
          <NotMeasured
            status="NOT_MEASURED"
            reason={
              liveMode === 'live'
                ? 'Live AI engine queries are cost-bearing and require explicit quote confirmation before running.'
                : 'Simulated AI search responses are strictly separated from observed citations and require an active LLM provider.'
            }
          />
        </section>
      ) : (
        <section className="rounded-card border border-line-subtle bg-surface p-5">
          <h2 className="text-[15px] font-semibold text-ink-primary">Readiness Signals</h2>
          <dl className="mt-3 grid grid-cols-1 gap-3 text-[13px] sm:grid-cols-3">
            <div className="rounded-control bg-elevated p-3">
              <dt className="text-[11px] text-ink-muted">llms.txt</dt>
              <dd className="mt-1 font-mono text-ink-primary">
                {readiness?.llms_txt_status ?? 'NOT_MEASURED'}
              </dd>
            </div>
            <div className="rounded-control bg-elevated p-3">
              <dt className="text-[11px] text-ink-muted">AI Crawler Access</dt>
              <dd className="mt-1 font-mono text-ink-primary">
                {readiness?.ai_crawler_access ?? 'NOT_MEASURED'}
              </dd>
            </div>
            <div className="rounded-control bg-elevated p-3">
              <dt className="text-[11px] text-ink-muted">Extractability</dt>
              <dd className="mt-1 tabular-nums font-mono text-ink-primary">
                {typeof readiness?.extractability_score === 'number'
                  ? Math.round(readiness.extractability_score)
                  : 'NOT_MEASURED'}
              </dd>
            </div>
          </dl>
        </section>
      )}
    </div>
  );
}

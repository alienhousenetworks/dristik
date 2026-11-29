import { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useSearchParams } from 'react-router-dom';
import { api } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { ScoreRing } from '@/components/trust/ScoreRing';
import { EngineChip } from '@/components/trust/IntegrityStrip';
import { NotMeasured } from '@/components/trust/NotMeasured';
import { VisualSectionPreview } from '@/components/visual/VisualSectionPreview';
import type { ForensicFinding } from '@/components/drawers/FindingDetailContent';
import { useAnalysesList } from '@/features/dashboard/api';

type CroTab = 'overview' | 'pages' | 'funnels' | 'elements' | 'friction' | 'experiments';

const CRO_TABS: Array<{ id: CroTab; label: string }> = [
  { id: 'overview', label: 'Overview' },
  { id: 'pages', label: 'Pages & Copywriting' },
  { id: 'funnels', label: 'Journeys & Funnels' },
  { id: 'elements', label: 'CTAs & Forms' },
  { id: 'friction', label: 'Friction & WCAG' },
  { id: 'experiments', label: 'Experiments' },
];

export function CroWorkspacePage({ initialTab = 'overview' }: { initialTab?: CroTab }) {
  const [params, setParams] = useSearchParams();
  const [tab, setTab] = useState<CroTab>(initialTab);

  const analysesQuery = useAnalysesList(30);
  const analyses = useMemo(() => analysesQuery.data ?? [], [analysesQuery.data]);
  const selectedAuditId =
    params.get('audit') ||
    analyses.find((a) => String(a.status).toLowerCase() === 'completed')?.analysis_id ||
    analyses[0]?.analysis_id ||
    null;

  const selectedRun = analyses.find((a) => a.analysis_id === selectedAuditId);

  const findingsQuery = useQuery({
    queryKey: ['cro', 'findings', selectedAuditId],
    queryFn: () => api.get<ForensicFinding[]>(`/analyses/${selectedAuditId}/findings`),
    enabled: Boolean(selectedAuditId),
  });

  const croFindings = useMemo(
    () =>
      (findingsQuery.data ?? []).filter((f) => {
        const p = String(f.pillar ?? f.category ?? '').toLowerCase();
        return p.includes('cro') || p.includes('ux') || p.includes('conversion') || p.includes('copy');
      }),
    [findingsQuery.data],
  );

  if (analysesQuery.isLoading || findingsQuery.isLoading) return <LoadingSkeleton rows={5} />;
  if (findingsQuery.error) {
    return <ErrorState error={findingsQuery.error} onRetry={() => void findingsQuery.refetch()} />;
  }

  return (
    <div className="space-y-5">
      <PageHeader
        title="CRO & Conversion Intelligence"
        description="Conversion friction, WCAG accessibility, copywriting rewrites, and experiments. Observed analytics and static inference are kept strictly separate."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <EngineChip engine="Core" />
            <EngineChip engine="CRO Enterprise" />
            <EngineChip engine="Behavioural" />
            {analyses.length > 0 ? (
              <select
                aria-label="Select audit for CRO"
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
        {CRO_TABS.map((t) => (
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

      <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
        <ScoreRing
          label="CRO Conversion Score"
          value={{
            score: typeof selectedRun?.score_cro === 'number' ? selectedRun.score_cro : null,
            reason: selectedRun?.cro_score_status === 'UNAVAILABLE' ? 'CRO score unavailable' : 'Not measured',
          }}
        />
        <div className="rounded-card border border-line-subtle bg-surface p-5 md:col-span-2">
          <h2 className="text-[15px] font-semibold text-ink-primary">
            Conversion & Copywriting Findings ({croFindings.length})
          </h2>
          <p className="mt-1 text-[12px] text-ink-secondary">
            Heatmaps and observed funnel drop-offs render only when real behavioral event telemetry is connected.
          </p>
        </div>
      </div>

      {tab === 'pages' ? (
        <div className="space-y-4">
          {croFindings.length === 0 ? (
            <NotMeasured reason="No page conversion or copywriting rewrite records returned for this audit." />
          ) : (
            croFindings.slice(0, 6).map((f, idx) => (
              <VisualSectionPreview
                key={f.finding_id ?? idx}
                title={f.title}
                url={f.url}
                selector={f.selector}
                currentCopy={f.observed_value}
                suggestedRewrite={f.recommended_solution}
                rewriteReason={f.why_it_matters}
              />
            ))
          )}
        </div>
      ) : (
        <NotMeasured
          status="NOT_MEASURED"
          reason="Connect analytics/event ingestion or run a CRO Enterprise audit to populate live funnels, heatmaps, and experiment results."
        />
      )}
    </div>
  );
}

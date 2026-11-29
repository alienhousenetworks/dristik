import { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useSearchParams } from 'react-router-dom';
import { api } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { ScoreRing } from '@/components/trust/ScoreRing';
import { ProvenanceBadge } from '@/components/trust/ProvenanceBadge';
import { NotMeasured } from '@/components/trust/NotMeasured';
import { useAnalysesList } from '@/features/dashboard/api';

type AeoTab = 'overview' | 'readiness' | 'answerability' | 'questions' | 'snippets' | 'content-gaps' | 'exports';

const AEO_TABS: Array<{ id: AeoTab; label: string }> = [
  { id: 'overview', label: 'Overview' },
  { id: 'readiness', label: 'Readiness' },
  { id: 'answerability', label: 'Answerability' },
  { id: 'questions', label: 'Questions & Answers' },
  { id: 'snippets', label: 'Snippets & FAQ' },
  { id: 'content-gaps', label: 'Content Gaps' },
  { id: 'exports', label: 'Exports' },
];

interface AeoReportSlice {
  aeo_intelligence?: {
    aeo_readiness_score?: number | null;
    measurement_mode?: string | null;
    questions?: Array<{ question: string; answered?: boolean; url?: string }>;
    content_gaps?: Array<{ topic: string; reason?: string }>;
  } | null;
}

export function AeoWorkspacePage({ initialTab = 'overview' }: { initialTab?: AeoTab }) {
  const [params, setParams] = useSearchParams();
  const [tab, setTab] = useState<AeoTab>(initialTab);

  const analysesQuery = useAnalysesList(30);
  const analyses = useMemo(() => analysesQuery.data ?? [], [analysesQuery.data]);
  const selectedAuditId =
    params.get('audit') ||
    analyses.find((a) => String(a.status).toLowerCase() === 'completed')?.analysis_id ||
    analyses[0]?.analysis_id ||
    null;

  const reportQuery = useQuery({
    queryKey: ['aeo', 'report', selectedAuditId],
    queryFn: () => api.get<AeoReportSlice>(`/analyses/${selectedAuditId}/report`),
    enabled: Boolean(selectedAuditId),
  });

  if (analysesQuery.isLoading || reportQuery.isLoading) return <LoadingSkeleton rows={5} />;
  if (reportQuery.error) {
    return <ErrorState error={reportQuery.error} onRetry={() => void reportQuery.refetch()} />;
  }

  const aeo = reportQuery.data?.aeo_intelligence;
  const questions = aeo?.questions ?? [];

  return (
    <div className="space-y-5">
      <PageHeader
        title="AEO Intelligence Workspace"
        description="Answer Engine Optimization — answerability, question coverage, and structured FAQ/schema readiness."
        actions={
          <div className="flex items-center gap-2">
            <ProvenanceBadge
              epistemicClass={
                aeo?.measurement_mode === 'observed' ? 'EXTERNALLY_VERIFIED' : 'PYTHON_VERIFIED'
              }
            />
            {analyses.length > 0 ? (
              <select
                aria-label="Select audit for AEO"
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
        {AEO_TABS.map((t) => (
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
          label="AEO Readiness"
          value={{
            score: typeof aeo?.aeo_readiness_score === 'number' ? aeo.aeo_readiness_score : null,
            reason: 'AEO pillar not measured in this audit',
          }}
        />
        <div className="rounded-card border border-line-subtle bg-surface p-5 md:col-span-2">
          <h2 className="text-[15px] font-semibold text-ink-primary">
            Measurement Mode & Question Dataset ({questions.length})
          </h2>
          <p className="mt-1 text-[12px] text-ink-secondary">
            Mode: <span className="font-mono text-ink-primary">{aeo?.measurement_mode ?? 'Not provided'}</span>{' '}
            — modelled metrics are never styled as live observed benchmarks.
          </p>
          {questions.length === 0 ? (
            <div className="mt-3">
              <NotMeasured reason="No AEO question dataset returned for the selected audit." />
            </div>
          ) : (
            <ul className="mt-3 divide-y divide-line-subtle text-[13px]">
              {questions.slice(0, 15).map((qItem, i) => (
                <li key={i} className="flex items-center justify-between gap-2 py-2">
                  <span className="text-ink-primary">{qItem.question}</span>
                  <span className="font-mono text-[11px] text-ink-muted">
                    {qItem.answered ? 'Answered' : 'Gap'}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </div>
  );
}

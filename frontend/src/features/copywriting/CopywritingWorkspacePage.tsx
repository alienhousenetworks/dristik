import { useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useSearchParams } from 'react-router-dom';
import { useLogicalLocation, useNavigate } from '@/lib/projectRouting';
import { api } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { EngineChip } from '@/components/trust/IntegrityStrip';
import { NotMeasured } from '@/components/trust/NotMeasured';
import { useActiveAudit } from '@/lib/useActiveAudit';
import { COPY_SECTIONS, COPY_SECTION_BY_ID, resolveCopySectionFromPath, type CopySectionId } from './copySections';
import type { CopyReportPayload } from './copyTypes';
import {
  CopyAnswer,
  CopyConversion,
  CopyInputs,
  CopyIssues,
  CopyObservations,
  CopyOverview,
  CopySectionRewrites,
  CopySerp,
  CopyVoice,
  type CopyViewProps,
} from './CopySectionsView';

const VIEWS: Record<CopySectionId, (p: CopyViewProps) => JSX.Element> = {
  overview: CopyOverview,
  inputs: CopyInputs,
  sections: CopySectionRewrites,
  serp: CopySerp,
  answer: CopyAnswer,
  conversion: CopyConversion,
  voice: CopyVoice,
  issues: CopyIssues,
  observations: CopyObservations,
};

/** Sections that show every page at once; the rest focus on one selected page. */
const ALL_PAGE_SECTIONS = new Set<CopySectionId>(['overview', 'issues']);

export function CopywritingWorkspacePage() {
  const location = useLogicalLocation();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const sectionId = resolveCopySectionFromPath(location.pathname);
  const section = COPY_SECTION_BY_ID[sectionId];

  const {
    auditId,
    analysesQuery,
    setActiveAuditId,
  } = useActiveAudit(null, 50);

  const reportQuery = useQuery({
    queryKey: ['copywriting', 'report', auditId],
    queryFn: () => api.get<CopyReportPayload>(`/analyses/${auditId}/report`),
    enabled: Boolean(auditId),
  });

  const pages = useMemo(() => {
    const list = reportQuery.data?.page_reports ?? [];
    return [...list].sort((a, b) => Number(Boolean(b.is_homepage)) - Number(Boolean(a.is_homepage)));
  }, [reportQuery.data]);
  const pageIdx = Math.min(Math.max(Number(params.get('page') ?? 0) || 0, 0), Math.max(pages.length - 1, 0));
  const page = pages[pageIdx];

  const setParam = (key: string, value: string) => {
    if (key === 'audit') setActiveAuditId(value);
    const next = new URLSearchParams(params);
    next.set(key, value);
    if (key === 'audit') next.delete('page');
    setParams(next, { replace: true });
  };

  const go = (path: string) => {
    const qs = params.toString();
    navigate(qs ? `${path}?${qs}` : path);
  };

  if (analysesQuery.isLoading || reportQuery.isLoading) return <LoadingSkeleton rows={6} />;
  if (reportQuery.error) return <ErrorState error={reportQuery.error} onRetry={() => void reportQuery.refetch()} />;

  const View = VIEWS[sectionId];

  return (
    <div className="space-y-5">
      <PageHeader
        title="Copywriting Intelligence"
        description="AI copywriting grounded in the full audit. Each page's SEO, AEO, GEO, CRO, trust and competitor findings are read first, then rewritten section by section."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <EngineChip engine="Core" />
                      </div>
        }
      />

      <nav aria-label="Copywriting sections" className="flex flex-wrap gap-1 border-b border-line-subtle pb-3" role="tablist">
        {COPY_SECTIONS.map((s) => {
          const active = s.id === sectionId;
          return (
            <button
              key={s.id}
              role="tab"
              type="button"
              aria-selected={active}
              onClick={() => go(s.path)}
              className={`inline-flex items-center gap-1.5 rounded-control px-2.5 py-1.5 text-[12px] font-medium transition-colors ${
                active ? 'bg-accent-soft text-accent' : 'text-ink-secondary hover:bg-elevated hover:text-ink-primary'
              }`}
            >
              <span className="font-mono text-[10px] opacity-70">{s.number}</span>
              <span>{s.label}</span>
            </button>
          );
        })}
      </nav>

      {!auditId ? (
        <NotMeasured
          status="NOT_CONFIGURED"
          reason="No audit found. Run an audit to generate copywriting analysis."
          actionLabel="New audit"
          onAction={() => navigate('/audits/new')}
        />
      ) : pages.length === 0 ? (
        <NotMeasured
          status="DATA_UNAVAILABLE"
          reason={
            reportQuery.data?.page_reports_unavailable_reason ??
            'This audit predates per-page reason tracking: the stored report has 0 page reports and no recorded cause. Re-run the audit to capture one.'
          }
        />
      ) : (
        <>
          {!ALL_PAGE_SECTIONS.has(sectionId) ? (
            <div className="flex flex-wrap items-center gap-2 rounded-control border border-line-subtle bg-elevated/50 px-4 py-2">
              <span className="text-[12px] text-ink-secondary">Page</span>
              <select
                aria-label="Select page"
                value={pageIdx}
                onChange={(e) => setParam('page', e.target.value)}
                className="max-w-full flex-1 rounded-control border border-line-subtle bg-surface px-2.5 py-1 font-mono text-[12px]"
              >
                {pages.map((p, i) => (
                  <option key={`${p.url}-${i}`} value={i}>
                    {p.is_homepage ? '★ ' : ''}
                    {p.url}
                  </option>
                ))}
              </select>
            </div>
          ) : null}
          <View section={section} pages={pages} page={page} />
        </>
      )}
    </div>
  );
}

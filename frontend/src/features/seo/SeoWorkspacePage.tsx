import { RankTrackingPanel } from './RankTrackingPanel';
import { ScopedToolsPanel } from '@/features/explore/ScopedToolsPanel';
import { PageSpeedPanel } from './PageSpeedPanel';
import { SeoReportsPanel } from './SeoReportsPanel';
import { useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useLogicalLocation, useNavigate } from '@/lib/projectRouting';
import { PageHeader } from '@/components/shell/PageHeader';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { EngineChip } from '@/components/trust/IntegrityStrip';
import { NotMeasured } from '@/components/trust/NotMeasured';
import { FindingDrawer } from '@/components/drawers/FindingDrawer';
import type { ForensicFinding } from '@/components/drawers/FindingDetailContent';
import { useActiveAudit } from '@/lib/useActiveAudit';
import { extractExactError } from '@/lib/exactReason';
import { API_BASE } from '@/api/client';
import {
  SEO_SECTIONS,
  SEO_SECTION_BY_ID,
  resolveSeoSectionFromPath,
  type SeoSectionId,
} from './seoSections';
import { useSeoWorkspaceData, type UrlFilterParams } from './useSeoWorkspaceData';
import { filterFindingsForSection } from './SeoSectionLayout';
import { SeoCoreSections } from './SeoCoreSections';
import { SeoExtendedSections } from './SeoExtendedSections';
import { SeoSectionCharts } from './SeoSectionCharts';
import { CategoryRegisterPanel } from '@/features/findings-evidence/issueRegister';

const CORE_SECTION_IDS = new Set<SeoSectionId>([
  'overview',
  'technical',
  'crawl',
  'indexation',
  'on-page',
  'keywords',
  'content-intent',
  'links',
  'website-map',
  'performance',
  'schema',
]);

export function SeoWorkspacePage({ initialTab = 'overview' }: { initialTab?: SeoSectionId }) {
  const location = useLogicalLocation();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const [engineMode, setEngineMode] = useState<'Core' | 'SEO Engine'>('Core');
  const [selectedFinding, setSelectedFinding] = useState<ForensicFinding | null>(null);
  const [urlFilters, setUrlFilters] = useState<UrlFilterParams>({ sort_by: 'url' });

  const activeSectionId = resolveSeoSectionFromPath(location.pathname, initialTab);
  const activeSection = SEO_SECTION_BY_ID[activeSectionId];

  const {
    auditId: selectedAuditId,
    audit: selectedRun,
    analysesQuery,
    setActiveAuditId,
  } = useActiveAudit(null, 50);
  const selectedDomain = selectedRun?.domain ?? null;

  const data = useSeoWorkspaceData({
    auditId: selectedAuditId,
    domain: selectedDomain,
    engineMode,
    section: activeSectionId,
    urlFilters,
  });

  const allSeoFindings = useMemo(() => {
    if (engineMode === 'SEO Engine' && data.engineFindingsQuery.data?.findings) {
      return data.engineFindingsQuery.data.findings;
    }
    return (data.coreFindingsQuery.data ?? []).filter((f) =>
      String(f.pillar ?? f.category ?? '').toLowerCase().includes('seo'),
    );
  }, [engineMode, data.engineFindingsQuery.data, data.coreFindingsQuery.data]);

  const sectionFindings = useMemo(
    () => filterFindingsForSection(allSeoFindings, activeSection),
    [allSeoFindings, activeSection],
  );

  const navigatePreservingAudit = (targetPath: string) => {
    const qs = params.toString();
    navigate(qs ? `${targetPath}?${qs}` : targetPath);
  };

  const selectAuditId = (nextAuditId: string) => {
    setActiveAuditId(nextAuditId);
    const next = new URLSearchParams(params);
    next.set('audit', nextAuditId);
    setParams(next, { replace: true });
  };

  if (analysesQuery.isLoading || data.reportQuery.isLoading) {
    return <LoadingSkeleton rows={6} />;
  }
  if (analysesQuery.error) {
    return (
      <ErrorState
        error={analysesQuery.error}
        onRetry={() => void analysesQuery.refetch()}
      />
    );
  }
  if (data.reportQuery.error) {
    return (
      <ErrorState
        error={data.reportQuery.error}
        onRetry={() => void data.reportQuery.refetch()}
      />
    );
  }

  return (
    <div className="space-y-5">
      <PageHeader
        title="SEO Intelligence Workspace"
        description="Enterprise organic search intelligence across 21 diagnostic domains. Core Report and SEO Engine remain strictly separate."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <div className="inline-flex rounded-control border border-line-subtle bg-surface p-0.5 text-[12px]">
              {(['Core', 'SEO Engine'] as const).map((eng) => (
                <button
                  key={eng}
                  type="button"
                  onClick={() => setEngineMode(eng)}
                  className={`rounded-[6px] px-2.5 py-1 font-medium ${
                    engineMode === eng ? 'bg-accent-soft text-accent' : 'text-ink-secondary'
                  }`}
                >
                  {eng}
                </button>
              ))}
            </div>
            <EngineChip engine={engineMode} />
            {selectedAuditId ? (
              <a
                href={`${API_BASE}/reports/${selectedAuditId}/seo-report?format=pdf&download=true`}
                className="rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 text-[12px] font-medium text-accent hover:bg-elevated"
              >
                SEO PDF
              </a>
            ) : null}
                      </div>
        }
      />

      {/* 20-Section Navigation Architecture */}
      <nav
        aria-label="SEO Engine sections"
        className="flex flex-wrap gap-1 border-b border-line-subtle pb-3"
        role="tablist"
      >
        {SEO_SECTIONS.map((s) => {
          const active = s.id === activeSectionId;
          return (
            <button
              key={s.id}
              role="tab"
              type="button"
              aria-selected={active}
              onClick={() => navigatePreservingAudit(s.path)}
              className={`inline-flex items-center gap-1.5 rounded-control px-2.5 py-1.5 text-[12px] font-medium transition-colors ${
                active
                  ? 'bg-accent-soft text-accent'
                  : 'text-ink-secondary hover:bg-elevated hover:text-ink-primary'
              }`}
            >
              <span className="font-mono text-[10px] opacity-70">{s.number}</span>
              <span>{s.label}</span>
            </button>
          );
        })}
      </nav>

      {engineMode === 'SEO Engine' && data.engineOverviewQuery.error ? (
        <NotMeasured
          status="DATA_UNAVAILABLE"
          reason={extractExactError(data.engineOverviewQuery.error)}
        />
      ) : null}

      {(activeSectionId === 'overview' ||
        activeSectionId === 'keywords' ||
        activeSectionId === 'performance' ||
        activeSectionId === 'indexation') &&
      (data.connectorsQuery.data?.length ?? 0) > 0 ? (
        <section className="rounded-card border border-line-subtle bg-surface p-4">
          <div className="mb-2.5 flex items-center justify-between gap-2">
            <h2 className="text-[13px] font-semibold text-ink-primary">
              SEO Data Connectors (GSC, SERP, PageSpeed, Authority)
            </h2>
            <button
              type="button"
              onClick={() => navigate('/integrations')}
              className="text-[12px] font-medium text-accent hover:underline"
            >
              Manage Integrations →
            </button>
          </div>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-4">
            {data.connectorsQuery.data!.map((c) => {
              const isConn = c.connected || String(c.status ?? '').toUpperCase() === 'CONNECTED';
              return (
                <div
                  key={c.provider_id}
                  className="rounded-control border border-line-subtle bg-elevated px-3 py-2 text-[12px]"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="truncate font-medium text-ink-primary">
                      {c.label ?? c.display_name ?? c.provider_id}
                    </span>
                    <span
                      className={`shrink-0 rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold ${
                        isConn
                          ? 'bg-[var(--status-ok)]/15 text-[var(--status-ok)]'
                          : 'bg-[var(--sev-medium-bg)] text-[var(--sev-medium)]'
                      }`}
                    >
                      {isConn ? 'CONNECTED' : c.status ?? 'NOT_CONFIGURED'}
                    </span>
                  </div>
                  {c.health_message ? (
                    <div className="mt-1 truncate text-[11px] text-ink-muted" title={c.health_message}>
                      {c.health_message}
                    </div>
                  ) : null}
                </div>
              );
            })}
          </div>
        </section>
      ) : null}

      <SeoSectionCharts
        sectionId={activeSectionId}
        report={data.reportQuery.data}
        scorecard={data.engineScoresQuery.data ?? data.engineOverviewQuery.data?.scorecard}
        findings={sectionFindings}
        urlsData={data.urlsQuery.data}
        linkGraph={data.linkGraphQuery.data}
        keywords={data.keywordsQuery.data}
        keywordMovement={data.keywordMovementQuery.data}
        externalAuthority={data.externalAuthorityQuery.data}
        history={data.historyQuery.data}
        compareData={data.compareQuery.data}
      />

      {CORE_SECTION_IDS.has(activeSectionId) ? (
        <SeoCoreSections
          section={activeSection}
          engineMode={engineMode}
          report={data.reportQuery.data}
          engineOverview={data.engineOverviewQuery.data}
          engineScorecard={data.engineScoresQuery.data}
          findings={sectionFindings}
          onSelectFinding={setSelectedFinding}
          urlsData={data.urlsQuery.data}
          urlFilters={urlFilters}
          onUrlFiltersChange={setUrlFilters}
          linkGraph={data.linkGraphQuery.data}
          keywords={data.keywordsQuery.data}
          keywordMovement={data.keywordMovementQuery.data}
          history={data.historyQuery.data}
          onNavigateSection={navigatePreservingAudit}
        />
      ) : (
        <SeoExtendedSections
          section={activeSection}
          engineMode={engineMode}
          report={data.reportQuery.data}
          findings={sectionFindings}
          onSelectFinding={setSelectedFinding}
          tasks={data.recommendationsQuery.data?.tasks ?? []}
          externalAuthority={data.externalAuthorityQuery.data}
          connectors={data.connectorsQuery.data}
          history={data.historyQuery.data}
          compareData={data.compareQuery.data}
          onNavigate={navigatePreservingAudit}
          onSelectAudit={selectAuditId}
        />
      )}

      {activeSectionId === 'performance' ? (
        <PageSpeedPanel defaultUrl={data.reportQuery.data?.domain ? `https://${data.reportQuery.data.domain}/` : null} />
      ) : null}

      {activeSectionId === 'history' && selectedAuditId ? (
        <SeoReportsPanel auditId={selectedAuditId} domain={data.reportQuery.data?.domain ?? null} />
      ) : null}

      {activeSectionId === 'keywords' ? (
        <RankTrackingPanel domain={data.historyQuery.data?.domain || data.reportQuery.data?.domain || null} />
      ) : null}

      <CategoryRegisterPanel auditId={selectedAuditId} pillar="SEO" sectionId={activeSectionId} />
      <ScopedToolsPanel
        title="Advanced SEO Engine Operations"
        description="Generate content briefs, compare SEO drift, fetch monthly reports, connect SEO providers, and run orchestrator audits."
        prefixes={['/seo/']}
      />

      <FindingDrawer finding={selectedFinding} onClose={() => setSelectedFinding(null)} />
    </div>
  );
}

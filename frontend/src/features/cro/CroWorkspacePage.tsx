import { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useLocation, useSearchParams } from 'react-router-dom';
import { useNavigate } from '@/lib/projectRouting';
import { api } from '@/api/client';
import { CROExperimentsPanel } from '@/features/remediation/CROExperimentsPanel';
import { PageHeader } from '@/components/shell/PageHeader';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { EngineChip } from '@/components/trust/IntegrityStrip';
import { FindingDrawer } from '@/components/drawers/FindingDrawer';
import type { ForensicFinding } from '@/components/drawers/FindingDetailContent';
import { useActiveAudit } from '@/lib/useActiveAudit';
import { CategoryRegisterPanel } from '@/features/findings-evidence/issueRegister';
import {
  CRO_SECTIONS,
  CRO_SECTION_BY_ID,
  resolveCroSectionFromPath,
  type CroSectionId,
} from './croSections';
import { useCroWorkspaceData } from './useCroWorkspaceData';
import { CroCoreSections } from './CroCoreSections';
import { CroExtendedSections } from './CroExtendedSections';
import { CroSectionCharts } from './CroSectionCharts';

const CORE_CRO_SECTION_IDS = new Set<CroSectionId>([
  'overview',
  'pages',
  'funnels',
  'elements',
  'friction',
  'wcag',
  'behavioural',
  'experiments',
]);

export function CroWorkspacePage({ initialTab = 'overview' }: { initialTab?: CroSectionId }) {
  const location = useLocation();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const [engineMode, setEngineMode] = useState<'Core' | 'CRO Enterprise'>('CRO Enterprise');
  const [selectedFinding, setSelectedFinding] = useState<ForensicFinding | null>(null);

  const activeSectionId = resolveCroSectionFromPath(location.pathname, initialTab);
  const activeSection = CRO_SECTION_BY_ID[activeSectionId];

  const {
    auditId: selectedAuditId,
    audit: selectedRun,
    analyses,
    analysesQuery,
    setActiveAuditId,
  } = useActiveAudit(null, 50);
  const selectedDomain = selectedRun?.domain ?? null;

  const data = useCroWorkspaceData({
    auditId: selectedAuditId,
    domain: selectedDomain,
    section: activeSectionId,
  });

  const behavioralAgentsQ = useQuery({
    queryKey: ['cro-behavioral-agents', selectedDomain],
    enabled: Boolean(selectedDomain && activeSectionId === 'behavioural'),
    queryFn: () => api.get<Record<string, unknown>>(`/enterprise/cro/behavioral-agents/${encodeURIComponent(selectedDomain!)}`),
    retry: false,
  });

  const heatmapsQ = useQuery({
    queryKey: ['cro-heatmaps', selectedDomain],
    enabled: Boolean(selectedDomain && activeSectionId === 'behavioural'),
    queryFn: () => api.get<Record<string, unknown>>(`/enterprise/cro/heatmaps/${encodeURIComponent(selectedDomain!)}`),
    retry: false,
  });

  const croFindings = useMemo(() => {
    const all = data.findingsQuery.data ?? [];
    if (activeSection.findingKeywords.length === 0) return [];
    return all.filter((f) => {
      const hay = [f.pillar, f.category, f.title, f.rule_id, f.description]
        .filter(Boolean)
        .join(' ')
        .toLowerCase();
      return activeSection.findingKeywords.some((kw) => hay.includes(kw));
    });
  }, [data.findingsQuery.data, activeSection]);

  const coreDomainRuns = useMemo(
    () =>
      selectedDomain
        ? analyses.filter((a) => a.domain.toLowerCase() === selectedDomain.toLowerCase())
        : [],
    [analyses, selectedDomain],
  );

  const connectors =
    data.connectorsQuery.data?.connectors ?? data.connectorsQuery.data?.items ?? [];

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
        title="CRO & Conversion Intelligence"
        description="Conversion Rate Optimization & Behavioural Intelligence — static inspection, WCAG accessibility, experiments, and observed behaviour remain strictly separate."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <div className="inline-flex rounded-control border border-line-subtle bg-surface p-0.5 text-[12px]">
              {(['Core', 'CRO Enterprise'] as const).map((eng) => (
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
            <EngineChip engine="Behavioural" />
                      </div>
        }
      />

      {/* 16-Section + Exports Navigation Architecture */}
      <nav
        aria-label="CRO Enterprise sections"
        className="flex flex-wrap gap-1 border-b border-line-subtle pb-3"
        role="tablist"
      >
        {CRO_SECTIONS.map((s) => {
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
              {s.number ? <span className="font-mono text-[10px] opacity-70">{s.number}</span> : null}
              <span>{s.label}</span>
            </button>
          );
        })}
      </nav>

      <CroSectionCharts
        sectionId={activeSectionId}
        report={data.reportQuery.data}
        findings={croFindings}
        experiments={data.experimentsQuery.data?.items ?? []}
        tasks={data.tasksQuery.data?.items ?? []}
        croAudits={data.croAuditsQuery.data?.items ?? []}
      />

      {CORE_CRO_SECTION_IDS.has(activeSectionId) ? (
        <CroCoreSections
          section={activeSection}
          engineMode={engineMode}
          croScore={typeof selectedRun?.score_cro === 'number' ? selectedRun.score_cro : null}
          croScoreStatus={selectedRun?.cro_score_status}
          report={data.reportQuery.data}
          findings={croFindings}
          onSelectFinding={setSelectedFinding}
          connectors={connectors}
          funnels={data.funnelsQuery.data?.items ?? []}
          events={data.eventsQuery.data?.items ?? []}
          experiments={data.experimentsQuery.data?.items ?? []}
          onNavigate={navigatePreservingAudit}
          auditId={selectedAuditId}
        />
      ) : (
        <CroExtendedSections
          section={activeSection}
          engineMode={engineMode}
          auditId={selectedAuditId}
          domain={selectedDomain}
          report={data.reportQuery.data}
          findings={croFindings}
          onSelectFinding={setSelectedFinding}
          tasks={data.tasksQuery.data?.items ?? []}
          croAudits={data.croAuditsQuery.data?.items ?? []}
          coreDomainRuns={coreDomainRuns}
          onNavigate={navigatePreservingAudit}
          onSelectAudit={selectAuditId}
        />
      )}

      {activeSectionId === 'experiments' && selectedAuditId && (
        <div className="rounded-xl border border-line-subtle bg-surface p-4">
          <CROExperimentsPanel auditId={selectedAuditId} />
        </div>
      )}

      {activeSectionId === 'behavioural' && selectedDomain && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <div className="rounded-xl border border-line-subtle bg-surface p-4 space-y-2">
            <h3 className="text-sm font-semibold text-ink-primary">Enterprise Behavioral Agent Telemetry</h3>
            {behavioralAgentsQ.isLoading && <div className="text-xs text-ink-secondary">Loading behavioral telemetry…</div>}
            {behavioralAgentsQ.isError && <div className="text-xs text-ink-secondary">No behavioral agent runs recorded for {selectedDomain} yet.</div>}
            {behavioralAgentsQ.data && (
              <pre className="text-[11px] text-ink-secondary bg-elevated rounded-lg p-3 overflow-x-auto max-h-60">
                {JSON.stringify(behavioralAgentsQ.data, null, 2)}
              </pre>
            )}
          </div>
          <div className="rounded-xl border border-line-subtle bg-surface p-4 space-y-2">
            <h3 className="text-sm font-semibold text-ink-primary">First-Party Click &amp; Scroll Heatmaps</h3>
            {heatmapsQ.isLoading && <div className="text-xs text-ink-secondary">Loading heatmap summaries…</div>}
            {heatmapsQ.isError && <div className="text-xs text-ink-secondary">No heatmap data collected for {selectedDomain} yet.</div>}
            {heatmapsQ.data && (
              <pre className="text-[11px] text-ink-secondary bg-elevated rounded-lg p-3 overflow-x-auto max-h-60">
                {JSON.stringify(heatmapsQ.data, null, 2)}
              </pre>
            )}
          </div>
        </div>
      )}

      <CategoryRegisterPanel auditId={selectedAuditId} pillar="CRO" sectionId={activeSectionId} />

      <FindingDrawer finding={selectedFinding} onClose={() => setSelectedFinding(null)} />
    </div>
  );
}

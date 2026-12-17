import { useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useLogicalLocation, useNavigate } from '@/lib/projectRouting';
import { PageHeader } from '@/components/shell/PageHeader';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { EngineChip } from '@/components/trust/IntegrityStrip';
import { ProvenanceBadge } from '@/components/trust/ProvenanceBadge';
import { FindingDrawer } from '@/components/drawers/FindingDrawer';
import type { ForensicFinding } from '@/components/drawers/FindingDetailContent';
import { useActiveAudit } from '@/lib/useActiveAudit';
import { CategoryRegisterPanel } from '@/features/findings-evidence/issueRegister';
import {
  AEO_SECTIONS,
  AEO_SECTION_BY_ID,
  resolveAeoSectionFromPath,
  type AeoSectionId,
} from './aeoSections';
import { useAeoWorkspaceData } from './useAeoWorkspaceData';
import { AeoCoreSections } from './AeoCoreSections';
import { AeoExtendedSections } from './AeoExtendedSections';
import { AeoSectionCharts } from './AeoSectionCharts';
import { AeoAiStatusPanel } from './AeoAiStatusPanel';

const CORE_AEO_SECTION_IDS = new Set<AeoSectionId>([
  'overview',
  'readiness',
  'answerability',
  'questions',
  'snippets',
  'content-gaps',
  'answer-library',
  'structure',
]);

export function AeoWorkspacePage({ initialTab = 'overview' }: { initialTab?: AeoSectionId }) {
  const location = useLogicalLocation();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const [engineMode, setEngineMode] = useState<'Core' | 'AEO Enterprise'>('AEO Enterprise');
  const [selectedFinding, setSelectedFinding] = useState<ForensicFinding | null>(null);

  const activeSectionId = resolveAeoSectionFromPath(location.pathname, initialTab);
  const activeSection = AEO_SECTION_BY_ID[activeSectionId];

  const {
    auditId: selectedAuditId,
    analysesQuery,
    setActiveAuditId,
  } = useActiveAudit(null, 50);

  const data = useAeoWorkspaceData({
    auditId: selectedAuditId,
    section: activeSectionId,
  });

  const CORE_SECTION_IDS = new Set<string>([
    'overview',
    'questions',
    'extractability',
    'answerability',
    'recommendations',
    'exports',
  ]);
  const visibleSections = useMemo(
    () => (engineMode === 'Core' ? AEO_SECTIONS.filter((s) => CORE_SECTION_IDS.has(s.id)) : AEO_SECTIONS),
    [engineMode]
  );

  const aeoFindings = useMemo(() => {
    const all = data.findingsQuery.data ?? [];
    if (activeSection.findingKeywords.length === 0) return [];
    return all.filter((f) => {
      // Prefer explicit backend section_id / specialist_id / category match before keyword fallback
      const explicitTag = String((f as Record<string, unknown>).section_id || (f as Record<string, unknown>).specialist_id || '').toLowerCase();
      if (explicitTag && explicitTag === activeSection.id.toLowerCase()) return true;
      const hay = [f.pillar, f.category, f.title, f.rule_id, f.description]
        .filter(Boolean)
        .join(' ')
        .toLowerCase();
      return activeSection.findingKeywords.some((kw) => hay.includes(kw));
    });
  }, [data.findingsQuery.data, activeSection]);

  const workspaceEpistemicClass = useMemo(() => {
    const aiRows = (data.reportQuery.data?.dynamic_sandbox_evaluations ?? []).length;
    if (aiRows > 0) return 'AI_INFERRED';
    return 'PYTHON_VERIFIED';
  }, [data.reportQuery.data]);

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
        title="AEO Intelligence Workspace"
        description="Answer Engine Optimization — deterministic answerability, question coverage, and passage extractability. Observed AI citations remain strictly separate in GEO."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <div className="inline-flex rounded-control border border-line-subtle bg-surface p-0.5 text-[12px]">
              {(['Core', 'AEO Enterprise'] as const).map((eng) => (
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
            <ProvenanceBadge epistemicClass={workspaceEpistemicClass} />
                      </div>
        }
      />

      {/* 15-Section + Exports Navigation Architecture */}
      <nav
        aria-label="AEO Enterprise sections"
        className="flex flex-wrap gap-1 border-b border-line-subtle pb-3"
        role="tablist"
      >
        {visibleSections.map((s) => {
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

      <AeoAiStatusPanel evaluations={data.reportQuery.data?.dynamic_sandbox_evaluations} />

      {data.analyticsQuery.error ? (
        <ErrorState error={data.analyticsQuery.error} onRetry={() => void data.analyticsQuery.refetch()} />
      ) : null}
      {data.intelligenceQuery.error ? (
        <ErrorState error={data.intelligenceQuery.error} onRetry={() => void data.intelligenceQuery.refetch()} />
      ) : null}

      <AeoSectionCharts
        sectionId={activeSectionId}
        report={data.reportQuery.data}
        analytics={data.analyticsQuery.data}
        intelligence={data.intelligenceQuery.data}
        history={data.historyQuery.data}
        findings={aeoFindings}
      />

      {CORE_AEO_SECTION_IDS.has(activeSectionId) ? (
        <AeoCoreSections
          section={activeSection}
          engineMode={engineMode}
          report={data.reportQuery.data}
          analytics={data.analyticsQuery.data}
          intelligence={data.intelligenceQuery.data}
          history={data.historyQuery.data}
          findings={aeoFindings}
          onSelectFinding={setSelectedFinding}
          onNavigate={navigatePreservingAudit}
        />
      ) : (
        <AeoExtendedSections
          section={activeSection}
          engineMode={engineMode}
          auditId={selectedAuditId}
          report={data.reportQuery.data}
          analytics={data.analyticsQuery.data}
          intelligence={data.intelligenceQuery.data}
          history={data.historyQuery.data}
          remediations={data.remediationsQuery.data}
          findings={aeoFindings}
          onSelectFinding={setSelectedFinding}
          onNavigate={navigatePreservingAudit}
          onSelectAudit={selectAuditId}
        />
      )}

      <CategoryRegisterPanel auditId={selectedAuditId} pillar="AEO" sectionId={activeSectionId} />

      <FindingDrawer finding={selectedFinding} onClose={() => setSelectedFinding(null)} />
    </div>
  );
}

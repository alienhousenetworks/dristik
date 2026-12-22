import { useMemo } from 'react';
import { ScopedToolsPanel } from '@/features/explore/ScopedToolsPanel';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useSearchParams } from 'react-router-dom';
import { useLogicalLocation, useNavigate } from '@/lib/projectRouting';
import { PageHeader } from '@/components/shell/PageHeader';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { EngineChip } from '@/components/trust/IntegrityStrip';
import { NotMeasured } from '@/components/trust/NotMeasured';
import { useActiveAudit } from '@/lib/useActiveAudit';
import { CategoryRegisterPanel } from '@/features/findings-evidence/issueRegister';
import { API_BASE, api } from '@/api/client';
import { GEO_SECTIONS, GEO_SECTION_BY_ID, resolveGeoSectionFromPath, type GeoSectionId } from './geoSections';
import { useGeoAuditList, useGeoWorkspaceData } from './useGeoWorkspaceData';
import { Pill, fmtDate } from './GeoSectionLayout';
import {
  CitationGapsSection,
  CitationsSection,
  CompetitorsSection,
  ContentInfluenceSection,
  PlatformComparisonSection,
  PlatformsSection,
  PromptsSection,
  SentimentSection,
  ShareOfVoiceSection,
  SourceAuthoritySection,
  VisibilitySection,
  type GeoSectionProps,
} from './GeoObservedSections';
import {
  ChangesSection,
  CrawlerAccessSection,
  EntitiesSection,
  HistorySection,
  KnowledgeGraphSection,
  OverviewSection,
  ReadinessSection,
  RecommendationsSection,
} from './GeoReadinessSections';
import { GeoSectionCharts } from './GeoSectionCharts';
import { GeoAiStatusPanel } from './GeoAiStatusPanel';
import { GeoExperimentsSection } from './GeoExperimentsSection';
import { GeoPromptSuitePanel } from './GeoPromptSuitePanel';
import { GeoCancelAudit, GeoReportsPanel } from './GeoReportsPanel';
import { GeoTrackingPanel } from './GeoTrackingPanel';
import { GeoPlatformConnectionsPanel } from './GeoPlatformConnectionsPanel';

const SECTION_COMPONENTS: Record<Exclude<GeoSectionId, 'history'>, (p: GeoSectionProps) => JSX.Element> = {
  overview: OverviewSection,
  readiness: ReadinessSection,
  visibility: VisibilitySection,
  platforms: PlatformsSection,
  prompts: PromptsSection,
  citations: CitationsSection,
  'citation-gaps': CitationGapsSection,
  entities: EntitiesSection,
  'knowledge-graph': KnowledgeGraphSection,
  competitors: CompetitorsSection,
  'content-influence': ContentInfluenceSection,
  'crawler-access': CrawlerAccessSection,
  'source-authority': SourceAuthoritySection,
  sentiment: SentimentSection,
  'share-of-voice': ShareOfVoiceSection,
  'platform-comparison': PlatformComparisonSection,
  recommendations: RecommendationsSection,
  changes: ChangesSection,
  experiments: GeoExperimentsSection,
};

const normalizeDomain = (d?: string | null) =>
  String(d ?? '').toLowerCase().replace(/^https?:\/\//, '').replace(/^www\./, '').replace(/\/.*$/, '');

export function GeoWorkspacePage({ initialTab = 'overview' }: { initialTab?: GeoSectionId }) {
  const location = useLogicalLocation();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();

  const activeSectionId = resolveGeoSectionFromPath(location.pathname, initialTab);
  const activeSection = GEO_SECTION_BY_ID[activeSectionId];

  const { auditId: activeCoreAuditId, audit: activeCoreAudit } = useActiveAudit(null, 50);
  const activeDomain = activeCoreAudit?.domain ?? null;

  const auditsQuery = useGeoAuditList();
  const audits = useMemo(() => auditsQuery.data?.audits ?? [], [auditsQuery.data]);
  const selectedAudit =
    audits.find((a) => a.audit_id === params.get('geo_audit')) ??
    (activeDomain
      ? audits.find((a) => normalizeDomain(a.domain) === normalizeDomain(activeDomain))
      : undefined) ??
    audits.find((a) => ['completed', 'partial'].includes(String(a.status).toLowerCase())) ??
    audits[0] ??
    null;
  const domain = selectedAudit?.domain ?? activeDomain ?? null;
  const coreAnalysisId = activeCoreAuditId;

  const queryClient = useQueryClient();
  const launchGeo = useMutation({
    mutationFn: (d: string) =>
      api.post<{ audit?: { audit_id?: string } }>('/geo/audits', {
        target_url: `https://${d}`,
        brand_name: d.replace(/^www\./, '').split('.')[0],
        mode: 'standard',
        run_async: true,
      }),
    onSuccess: (res) => {
      void queryClient.invalidateQueries({ queryKey: ['geo'] });
      const id = res.audit?.audit_id;
      if (id) {
        const next = new URLSearchParams(params);
        next.set('geo_audit', id);
        setParams(next, { replace: true });
      }
    },
  });

  const data = useGeoWorkspaceData({
    auditId: selectedAudit?.audit_id ?? null,
    domain,
    coreAnalysisId,
    section: activeSectionId,
  });

  const navigatePreservingAudit = (path: string) => {
    const qs = params.toString();
    navigate(qs ? `${path}?${qs}` : path);
  };

  const selectAudit = (id: string) => {
    const next = new URLSearchParams(params);
    next.set('geo_audit', id);
    setParams(next, { replace: true });
  };

  if (auditsQuery.isLoading) return <LoadingSkeleton rows={6} />;
  if (auditsQuery.error) {
    return <ErrorState error={auditsQuery.error} onRetry={() => void auditsQuery.refetch()} />;
  }

  const SectionBody = activeSectionId === 'history' ? null : SECTION_COMPONENTS[activeSectionId];
  const simulated = selectedAudit?.data_quality_state === 'SIMULATION_ONLY';

  return (
    <div className="space-y-5">
      <PageHeader
        title="GEO Intelligence Workspace"
        description="Generative Engine Optimization: on-page readiness and observed AI visibility are measured by two separate systems."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <EngineChip engine="Core" />
            <EngineChip engine="GEO Enterprise" />
            {coreAnalysisId ? (
              <a
                href={`${API_BASE}/reports/${coreAnalysisId}/geo-report?format=pdf&download=true`}
                download
                className="rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 text-[12px] font-medium text-accent hover:bg-elevated"
              >
                GEO PDF
              </a>
            ) : null}
            {audits.length > 0 ? (
              <select
                aria-label="Select GEO audit"
                value={selectedAudit?.audit_id ?? ''}
                onChange={(e) => selectAudit(e.target.value)}
                className="rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 font-mono text-[12px]"
              >
                {audits.map((a) => (
                  <option key={a.audit_id} value={a.audit_id}>
                    {a.domain} · {fmtDate(a.created_at)?.split(',')[0] ?? a.audit_id}
                  </option>
                ))}
              </select>
            ) : null}
          </div>
        }
      />

      <nav aria-label="GEO Engine sections" className="flex flex-wrap gap-1 border-b border-line-subtle pb-3" role="tablist">
        {GEO_SECTIONS.map((s) => {
          const active = s.id === activeSectionId;
          return (
            <button
              key={s.id}
              role="tab"
              type="button"
              aria-selected={active}
              onClick={() => navigatePreservingAudit(s.path)}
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

      {!selectedAudit ? (
        <div className="space-y-3">
          <NotMeasured
            status="NOT_CONFIGURED"
            reason={
              activeDomain
                ? `No Enterprise GEO audit exists for ${activeDomain}. The core audit does not create one; launch it here to capture readiness and live AI answer observations.`
                : 'No Enterprise GEO audit exists for this workspace yet, and no core audit is selected to launch one from.'
            }
            actionLabel={
              launchGeo.isPending ? 'Launching…' : activeDomain ? `Run GEO audit for ${activeDomain}` : 'Select an audit first'
            }
            onAction={() => {
              if (activeDomain && !launchGeo.isPending) launchGeo.mutate(activeDomain);
              else if (!activeDomain) navigate('/audits');
            }}
          />
          {launchGeo.error ? <ErrorState error={launchGeo.error} /> : null}
          {activeSectionId === 'platforms' ? <GeoPlatformConnectionsPanel /> : null}
        </div>
      ) : (
        <>
          {/* Observation window strip */}
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 rounded-control border border-line-subtle bg-elevated/50 px-4 py-2 font-mono text-[11.5px] text-ink-secondary">
            <span className="text-ink-primary">{selectedAudit.brand_name || selectedAudit.domain}</span>
            <span>status: {selectedAudit.status ?? '—'}</span>
            <GeoCancelAudit audit={selectedAudit} onDone={() => void queryClient.invalidateQueries({ queryKey: ['geo'] })} />
            <span>mode: {selectedAudit.mode ?? '—'}</span>
            <span>
              prompts: {selectedAudit.prompts_succeeded ?? 0}/{selectedAudit.prompts_planned ?? 0}
            </span>
            <span>platforms: {(selectedAudit.platforms_tested ?? []).join(', ') || 'none tested'}</span>
            <span>
              window: {fmtDate(selectedAudit.started_at) ?? '—'} → {fmtDate(selectedAudit.completed_at) ?? '—'}
            </span>
            {simulated ? <Pill tone="ai">Simulated, not observed</Pill> : null}
          </div>

          <GeoAiStatusPanel data={data} audit={selectedAudit} />

          <GeoSectionCharts sectionId={activeSectionId} data={data} />

          {activeSectionId === 'history' ? (
            <>
              <HistorySection section={activeSection} data={data} audit={selectedAudit} onSelectAudit={selectAudit} />
              <GeoReportsPanel audit={selectedAudit} />
            </>
          ) : SectionBody ? (
            <>
              <SectionBody section={activeSection} data={data} audit={selectedAudit} />
              {activeSectionId === 'prompts' ? <GeoPromptSuitePanel audit={selectedAudit} /> : null}
              {activeSectionId === 'platforms' ? <GeoPlatformConnectionsPanel /> : null}
              {activeSectionId === 'changes' && domain ? <GeoTrackingPanel domain={domain} brand={selectedAudit.brand_name ?? null} /> : null}
            </>
          ) : null}
        </>
      )}

      <CategoryRegisterPanel auditId={coreAnalysisId} pillar="GEO" sectionId={activeSectionId} />
      <ScopedToolsPanel
        title="Advanced GEO & Pipeline Tools"
        description="Run citation-gap, share-of-model, crawler-log, demand-mining, SRO, rank-signal, entity-approval, and remediation-pack operations directly for this project."
        prefixes={['/geo-pipeline/', '/geo/', '/geo-analytics']}
      />
    </div>
  );
}

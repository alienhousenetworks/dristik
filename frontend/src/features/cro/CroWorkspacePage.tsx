import { useMemo, useState } from 'react';
import { ScopedToolsPanel } from '@/features/explore/ScopedToolsPanel';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useSearchParams } from 'react-router-dom';
import { useLogicalLocation, useNavigate } from '@/lib/projectRouting';
import { api } from '@/api/client';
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
import { FormattedData } from '@/components/data/DataView';
import { StartCroAudit } from './StartCroAudit';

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
  const location = useLogicalLocation();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const [engineMode, setEngineMode] = useState<'Core' | 'CRO Enterprise'>('CRO Enterprise');
  const [selectedFinding, setSelectedFinding] = useState<ForensicFinding | null>(null);
  const [heatmapPageUrl, setHeatmapPageUrl] = useState('');
  const [heatmapDevice, setHeatmapDevice] = useState<'desktop' | 'mobile'>('desktop');
  const [veName, setVeName] = useState('');
  const [veSelector, setVeSelector] = useState('');
  const [veType, setVeType] = useState<'click' | 'submit' | 'scroll' | 'view'>('click');
  const [vePageUrl, setVePageUrl] = useState('');
  const [veFunnelStep, setVeFunnelStep] = useState('');
  const [veError, setVeError] = useState<string | null>(null);
  const queryClient = useQueryClient();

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
    queryKey: ['cro-heatmaps', selectedDomain, heatmapPageUrl, heatmapDevice],
    enabled: Boolean(selectedDomain && activeSectionId === 'behavioural'),
    queryFn: () => {
      const qs = new URLSearchParams({ device: heatmapDevice });
      if (heatmapPageUrl.trim()) qs.set('page_url', heatmapPageUrl.trim());
      return api.get<Record<string, unknown>>(
        `/enterprise/cro/heatmaps/${encodeURIComponent(selectedDomain!)}?${qs.toString()}`,
      );
    },
    retry: false,
  });

  const visualEventsQ = useQuery({
    queryKey: ['cro-visual-events'],
    enabled: activeSectionId === 'behavioural',
    queryFn: () =>
      api.get<{
        items: Array<{
          event_id: string;
          name: string;
          selector: string;
          event_type: 'click' | 'submit' | 'scroll' | 'view';
          page_url: string;
          funnel_step: string;
          active: boolean;
          created_at: string;
        }>;
        count: number;
      }>('/cro/visual-events'),
    retry: false,
  });

  const createVisualEventM = useMutation({
    mutationFn: () =>
      api.post('/cro/visual-events', {
        name: veName.trim(),
        selector: veSelector.trim(),
        event_type: veType,
        page_url: vePageUrl.trim(),
        funnel_step: veFunnelStep.trim(),
        active: true,
      }),
    onSuccess: () => {
      setVeName('');
      setVeSelector('');
      setVePageUrl('');
      setVeFunnelStep('');
      setVeError(null);
      void queryClient.invalidateQueries({ queryKey: ['cro-visual-events'] });
    },
    onError: (err: unknown) => setVeError(err instanceof Error ? err.message : 'Failed to create visual event.'),
  });

  const toggleVisualEventM = useMutation({
    mutationFn: (ev: { event_id: string; active: boolean }) =>
      api.patch(`/cro/visual-events/${encodeURIComponent(ev.event_id)}`, { active: !ev.active }),
    onSuccess: () => {
      setVeError(null);
      void queryClient.invalidateQueries({ queryKey: ['cro-visual-events'] });
    },
    onError: (err: unknown) => setVeError(err instanceof Error ? err.message : 'Failed to update visual event.'),
  });

  const deleteVisualEventM = useMutation({
    mutationFn: (eventId: string) => api.delete(`/cro/visual-events/${encodeURIComponent(eventId)}`),
    onSuccess: () => {
      setVeError(null);
      void queryClient.invalidateQueries({ queryKey: ['cro-visual-events'] });
    },
    onError: (err: unknown) => setVeError(err instanceof Error ? err.message : 'Failed to delete visual event.'),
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

      {activeSectionId === 'history' ? <StartCroAudit defaultUrl={selectedDomain ? `https://${selectedDomain}` : undefined} /> : null}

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

      {activeSectionId === 'behavioural' && selectedDomain && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <div className="rounded-xl border border-line-subtle bg-surface p-4 space-y-2">
            <h3 className="text-sm font-semibold text-ink-primary">Enterprise Behavioral Agent Telemetry</h3>
            {behavioralAgentsQ.isLoading && <div className="text-xs text-ink-secondary">Loading behavioral telemetry…</div>}
            {behavioralAgentsQ.isError && <div className="text-xs text-ink-secondary">No behavioral agent runs recorded for {selectedDomain} yet.</div>}
            {behavioralAgentsQ.data && (
              <FormattedData data={behavioralAgentsQ.data} />
            )}
          </div>
          <div className="rounded-xl border border-line-subtle bg-surface p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-semibold text-ink-primary">First-Party Click &amp; Scroll Heatmaps</h3>
              <div className="flex items-center gap-1.5">
                {(['desktop', 'mobile'] as const).map((dev) => (
                  <button
                    key={dev}
                    type="button"
                    onClick={() => setHeatmapDevice(dev)}
                    className={`rounded-control px-2 py-0.5 text-[11px] font-medium capitalize ${
                      heatmapDevice === dev
                        ? 'bg-accent-soft text-accent'
                        : 'border border-line-subtle text-ink-secondary'
                    }`}
                  >
                    {dev}
                  </button>
                ))}
              </div>
            </div>
            <input
              type="text"
              value={heatmapPageUrl}
              onChange={(e) => setHeatmapPageUrl(e.target.value)}
              placeholder={`Filter page URL (e.g. https://${selectedDomain}/pricing)`}
              className="w-full rounded-control border border-line-subtle bg-canvas px-2.5 py-1.5 text-[12px] text-ink-primary"
            />
            {heatmapsQ.isLoading && <div className="text-xs text-ink-secondary">Loading heatmap summaries…</div>}
            {heatmapsQ.isError && <div className="text-xs text-ink-secondary">No heatmap data collected for {selectedDomain} yet.</div>}
            {heatmapsQ.data && (
              <FormattedData data={heatmapsQ.data} />
            )}
          </div>
        </div>
      )}

      {activeSectionId === 'behavioural' && (
        <div className="rounded-xl border border-line-subtle bg-surface p-4 space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-ink-primary">Visual Events</h3>
            <span className="font-mono text-[11px] text-ink-muted">
              {visualEventsQ.data?.count ?? 0} configured
            </span>
          </div>
          {veError ? (
            <div className="rounded-control border border-red-500/30 bg-red-500/10 px-3 py-1.5 text-[12px] text-red-400">
              {veError}
            </div>
          ) : null}
          <div className="grid grid-cols-1 md:grid-cols-6 gap-2">
            <input
              type="text"
              value={veName}
              onChange={(e) => setVeName(e.target.value)}
              placeholder="Event name"
              className="rounded-control border border-line-subtle bg-canvas px-2.5 py-1.5 text-[12px] text-ink-primary"
            />
            <input
              type="text"
              value={veSelector}
              onChange={(e) => setVeSelector(e.target.value)}
              placeholder="CSS selector (e.g. #cta-signup)"
              className="rounded-control border border-line-subtle bg-canvas px-2.5 py-1.5 font-mono text-[12px] text-ink-primary"
            />
            <select
              value={veType}
              onChange={(e) => setVeType(e.target.value as 'click' | 'submit' | 'scroll' | 'view')}
              className="rounded-control border border-line-subtle bg-canvas px-2.5 py-1.5 text-[12px] text-ink-primary"
            >
              <option value="click">click</option>
              <option value="submit">submit</option>
              <option value="scroll">scroll</option>
              <option value="view">view</option>
            </select>
            <input
              type="text"
              value={vePageUrl}
              onChange={(e) => setVePageUrl(e.target.value)}
              placeholder="Page URL (optional)"
              className="rounded-control border border-line-subtle bg-canvas px-2.5 py-1.5 text-[12px] text-ink-primary"
            />
            <input
              type="text"
              value={veFunnelStep}
              onChange={(e) => setVeFunnelStep(e.target.value)}
              placeholder="Funnel step (optional)"
              className="rounded-control border border-line-subtle bg-canvas px-2.5 py-1.5 text-[12px] text-ink-primary"
            />
            <button
              type="button"
              disabled={!veName.trim() || !veSelector.trim() || createVisualEventM.isPending}
              onClick={() => createVisualEventM.mutate()}
              className="rounded-control bg-accent px-3 py-1.5 text-[12px] font-medium text-white disabled:opacity-40"
            >
              Add Event
            </button>
          </div>
          {(visualEventsQ.data?.items ?? []).length === 0 ? (
            <div className="text-xs text-ink-secondary">
              No DOM visual events configured yet. Add a CSS selector above to track clicks, submits, scrolls, or views.
            </div>
          ) : (
            <div className="divide-y divide-line-subtle border-t border-line-subtle">
              {(visualEventsQ.data?.items ?? []).map((ev) => (
                <div key={ev.event_id} className="flex flex-wrap items-center justify-between gap-2 py-2 text-[12px]">
                  <div className="space-y-0.5">
                    <div className="font-medium text-ink-primary">
                      {ev.name}{' '}
                      <span className="ml-1 rounded bg-elevated px-1.5 py-0.5 font-mono text-[10px] text-ink-secondary">
                        {ev.event_type}
                      </span>
                      {ev.funnel_step ? (
                        <span className="ml-1 font-mono text-[10px] text-ink-muted">· {ev.funnel_step}</span>
                      ) : null}
                    </div>
                    <div className="font-mono text-[11px] text-ink-muted">
                      {ev.selector}
                      {ev.page_url ? ` @ ${ev.page_url}` : ''}
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      disabled={toggleVisualEventM.isPending}
                      onClick={() => toggleVisualEventM.mutate({ event_id: ev.event_id, active: ev.active })}
                      className={`rounded-control border px-2 py-0.5 text-[11px] font-medium ${
                        ev.active
                          ? 'border-emerald-500/40 text-emerald-400'
                          : 'border-line-subtle text-ink-muted'
                      }`}
                    >
                      {ev.active ? 'Active' : 'Inactive'}
                    </button>
                    <button
                      type="button"
                      disabled={deleteVisualEventM.isPending}
                      onClick={() => deleteVisualEventM.mutate(ev.event_id)}
                      className="rounded-control border border-line-subtle px-2 py-0.5 text-[11px] text-red-400 hover:bg-red-500/10"
                    >
                      Delete
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      <CategoryRegisterPanel auditId={selectedAuditId} pillar="CRO" sectionId={activeSectionId} />
      <ScopedToolsPanel
        title="Advanced CRO Operations"
        description="Create business profiles and deploy or verify CRO remediation packs."
        prefixes={['/cro/']}
      />

      <FindingDrawer finding={selectedFinding} onClose={() => setSelectedFinding(null)} />
    </div>
  );
}

import { useMemo, useState } from 'react';
import { ScopedToolsPanel } from '@/features/explore/ScopedToolsPanel';
import { useSearchParams } from 'react-router-dom';
import { useNavigate } from '@/lib/projectRouting';
import { Play, RefreshCw, Settings2 } from 'lucide-react';
import { ModuleReportButton } from '@/components/reports/ModuleReportButton';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { relativeTime } from '@/components/measurement/types';
import { cn } from '@/lib/cn';
import { useActiveProject } from '@/stores/projectStore';
import { useEngines, usePrompts, useRunNow, useRuns, type Filters } from './api';
import { FilterBar, locationLabel } from './components';
import { CitationsView, CompetitorsView, EnginesView, OverviewView, TrendsView } from './views/AnalyticsViews';
import { PromptExplorerView, PromptPerformanceView } from './views/PromptViews';
import { AlertsView, EvidenceDrawer, EvidenceView } from './views/EvidenceViews';
import { SettingsPanel } from './views/SettingsPanel';
import {
  AttributeHeatmapView, CompetitorPerceptionView, NarrativeAlertsView, ObjectionsView, PerceptionDashboardView, PerceptionEnginesView,
  PerceptionEvidenceView, SentimentTrendsView,
} from './views/PerceptionViews';
import {
  CityComparisonView, CountryComparisonView, GeoMapView, GeoOpportunitiesView, LocalRankingsView, RegionalCitationHistoryView,
  RegionalPromptExplorerView,
} from './views/GeoViews';
import {
  CitationFlowView, CitationHistoryView, ClassificationReviewView, CompetitorSourcesView, DomainExplorerView, OpportunitiesView, OwnershipView,
  PositionTimelineView, RetrievalView, SourceDashboardView,
} from './views/SourceViews';

export const VIEWS = [
  ['overview', 'Overview'],
  ['engines', 'Engine Comparison'],
  ['competitors', 'Brand vs Competitors'],
  ['prompts', 'Prompt Explorer'],
  ['performance', 'Prompt Performance'],
  ['trends', 'Historical Trends'],
  ['citations', 'Citation Analytics'],
  ['alerts', 'Visibility Alerts'],
  ['evidence', 'Response Evidence'],
] as const;
/** Citation & source intelligence screens (second navigation row). */
export const SOURCE_VIEWS = [
  ['src-dashboard', 'Source Intelligence'],
  ['src-flow', 'Citation Flow (Sankey)'],
  ['src-history', 'Citation History'],
  ['src-timeline', 'Position Timeline'],
  ['src-retrieval', 'Retrieved vs Cited'],
  ['src-domains', 'Domain Explorer'],
  ['src-competitors', 'Competitor Sources'],
  ['src-opportunities', 'Citation Opportunities'],
  ['src-review', 'Classification Review'],
  ['src-ownership', 'Domain Ownership'],
] as const;
/** City-level and regional observation screens (third navigation row). */
export const GEO_VIEWS = [
  ['geo', 'Visibility Map'],
  ['geo-countries', 'Country Comparison'],
  ['geo-cities', 'City Comparison'],
  ['geo-prompts', 'Regional Prompt Explorer'],
  ['geo-rankings', 'Local Competitor Rankings'],
  ['geo-history', 'Regional Citation History'],
  ['geo-opportunities', 'Geographic Opportunities'],
] as const;
/** Sentiment and attribute perception screens (fourth navigation row). */
export const PERCEPTION_VIEWS = [
  ['perc-dashboard', 'Brand Perception'],
  ['perc-trends', 'Sentiment Trends'],
  ['perc-heatmap', 'Attribute Heatmap'],
  ['perc-competitors', 'Competitor Perception'],
  ['perc-objections', 'Recurring Objections'],
  ['perc-engines', 'Engine Comparison'],
  ['perc-alerts', 'Narrative Alerts'],
  ['perc-evidence', 'Supporting Evidence'],
] as const;
export type ViewId = (typeof VIEWS)[number][0] | (typeof SOURCE_VIEWS)[number][0] | (typeof GEO_VIEWS)[number][0] | (typeof PERCEPTION_VIEWS)[number][0];
const NO_FILTER_VIEWS: string[] = ['prompts', 'alerts', 'src-review', 'src-ownership'];

export interface ViewProps {
  pid: string;
  filters: Filters;
  engineOrder: string[];
  competitorOrder: string[];
  openEvidence: (observationId: string) => void;
  goTo: (view: ViewId, extra?: Partial<Filters>) => void;
}

/** The PDF that matches the screen group being viewed. */
export function reportModule(view: string): 'ai_visibility' | 'regional' | 'sources' | 'perception' {
  if (view.startsWith('src-')) return 'sources';
  if (view.startsWith('perc-')) return 'perception';
  if (view === 'geo' || view.startsWith('geo-')) return 'regional';
  return 'ai_visibility';
}

export function AiVisibilityPage() {
  const navigate = useNavigate();
  const { project, isLoading } = useActiveProject();
  const [params, setParams] = useSearchParams();
  const view = (params.get('view') as ViewId) || 'overview';
  const [filters, setFilters] = useState<Filters>({ days: 30 });
  const [evidenceId, setEvidenceId] = useState<string | null>(null);
  const [showSettings, setShowSettings] = useState(false);
  const pid = project?.project_id ?? '';
  const enginesQ = useEngines(pid || undefined);
  const promptsQ = usePrompts(pid || undefined);
  const runsQ = useRuns(pid || undefined);
  const run = useRunNow(pid);

  const engineOrder = useMemo(() => (enginesQ.data?.engines ?? []).map((e) => e.key), [enginesQ.data]);
  const competitorOrder = useMemo(() => (project?.competitors ?? []).map((c: { hostname: string }) => c.hostname), [project]);
  const locations = useMemo(() => {
    const keys = new Set<string>();
    for (const p of promptsQ.data?.prompts ?? []) for (const l of p.locations) keys.add(`${l.country}|${(l.city || '').toLowerCase()}|${l.language}`);
    return Array.from(keys).sort().map((k) => ({ key: k, label: locationLabel(k) }));
  }, [promptsQ.data]);

  if (isLoading) return <LoadingSkeleton rows={6} />;
  if (!project) {
    return <EmptyState title="No project yet" description="Create a project to monitor AI visibility." actionLabel="Create project" onAction={() => navigate('/projects?new=1')} />;
  }
  if (enginesQ.error) return <ErrorState error={enginesQ.error} />;

  const setView = (v: ViewId) => setParams((p) => { p.set('view', v); return p; });
  const goTo: ViewProps['goTo'] = (v, extra) => {
    if (extra) setFilters((f) => ({ ...f, ...extra }));
    setView(v);
  };
  const settings = enginesQ.data?.settings;
  const lastRun = runsQ.data?.runs[0];
  const running = lastRun?.status === 'RUNNING';
  const props: ViewProps = { pid, filters, engineOrder, competitorOrder, openEvidence: setEvidenceId, goTo };
  const p = promptsQ.data;

  return (
    <div className="space-y-4">
      <PageHeader
        title="AI Visibility Monitoring"
        description={`How AI engines mention, recommend and cite ${project.brand?.brand_name || project.primary_domain}, tracked over time`}
        actions={
          <div className="flex items-center gap-2 text-[12px]">
            <ModuleReportButton pid={pid} module={reportModule(view)} />
            <span className="text-ink-muted">
              {settings?.enabled ? 'Scheduled monitoring on' : 'Scheduled monitoring off'}
              {lastRun ? ` · last run ${relativeTime(lastRun.started_at)}` : ''}
            </span>
            <button type="button" onClick={() => setShowSettings(true)} className="inline-flex items-center gap-1 rounded-control border border-line-subtle bg-surface px-3 py-1.5 font-medium hover:bg-elevated">
              <Settings2 className="h-3.5 w-3.5" /> Monitoring settings
            </button>
            <button type="button" disabled={run.isPending || running || !p?.prompts.length} onClick={() => run.mutate({})}
              className="inline-flex items-center gap-1 rounded-control bg-accent px-3 py-1.5 font-medium text-white hover:bg-accent-hover disabled:opacity-50">
              {running ? <RefreshCw className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
              {running ? 'Running…' : 'Run all prompts now'}
            </button>
          </div>
        }
      />
      {run.data && (
        <p className="rounded-control bg-accent-soft px-3 py-2 text-[12px] text-ink-primary" role="status">
          {run.data.status === 'QUEUED' ? `Queued ${run.data.planned} observations. Results appear as each engine answers.` : run.data.detail}
        </p>
      )}

      <div className="space-y-1 border-b border-line-subtle pb-2">
        {([['AI visibility screens', VIEWS, ''], ['Citation and source intelligence screens', SOURCE_VIEWS, 'Sources'], ['Regional observation screens', GEO_VIEWS, 'Regions'], ['Perception screens', PERCEPTION_VIEWS, 'Perception']] as const).map(([label, items, heading]) => (
          <nav key={label} className="flex flex-wrap items-center gap-1" aria-label={label}>
            {heading && <span className="mr-1 text-[12px] font-medium text-ink-muted">{heading}</span>}
            {items.map(([id, text]) => (
              <button key={id} type="button" onClick={() => setView(id)} aria-current={view === id ? 'page' : undefined}
                className={cn('rounded-control px-3 py-1.5 text-[12px] font-medium', view === id ? 'bg-accent text-white' : 'text-ink-secondary hover:bg-elevated hover:text-ink-primary')}>
                {text}
              </button>
            ))}
          </nav>
        ))}
      </div>

      {!NO_FILTER_VIEWS.includes(view) && (
        <FilterBar filters={filters} onChange={setFilters}
          engines={(enginesQ.data?.engines ?? []).filter((e) => e.supported).map((e) => ({ key: e.key, name: e.name }))}
          locations={locations} categories={p?.categories} campaigns={p?.campaigns} tags={p?.tags}
          sourceFilters={view.startsWith('src-')}
          competitors={(project.competitors ?? []).map((c: { hostname: string; name?: string }) => ({ key: c.hostname, name: c.name || c.hostname }))} />
      )}

      {view === 'overview' && <OverviewView {...props} />}
      {view === 'engines' && <EnginesView {...props} />}
      {view === 'competitors' && <CompetitorsView {...props} />}
      {view === 'prompts' && <PromptExplorerView {...props} />}
      {view === 'performance' && <PromptPerformanceView {...props} />}
      {view === 'trends' && <TrendsView {...props} />}
      {view === 'geo' && <GeoMapView {...props} />}
      {view === 'geo-countries' && <CountryComparisonView {...props} />}
      {view === 'geo-cities' && <CityComparisonView {...props} />}
      {view === 'geo-prompts' && <RegionalPromptExplorerView {...props} />}
      {view === 'geo-rankings' && <LocalRankingsView {...props} />}
      {view === 'geo-history' && <RegionalCitationHistoryView {...props} />}
      {view === 'geo-opportunities' && <GeoOpportunitiesView {...props} />}
      {view === 'perc-dashboard' && <PerceptionDashboardView {...props} />}
      {view === 'perc-trends' && <SentimentTrendsView {...props} />}
      {view === 'perc-heatmap' && <AttributeHeatmapView {...props} />}
      {view === 'perc-competitors' && <CompetitorPerceptionView {...props} />}
      {view === 'perc-objections' && <ObjectionsView {...props} />}
      {view === 'perc-engines' && <PerceptionEnginesView {...props} />}
      {view === 'perc-alerts' && <NarrativeAlertsView {...props} />}
      {view === 'perc-evidence' && <PerceptionEvidenceView {...props} />}
      {view === 'citations' && <CitationsView {...props} />}
      {view === 'alerts' && <AlertsView {...props} />}
      {view === 'evidence' && <EvidenceView {...props} />}
      {view === 'src-dashboard' && <SourceDashboardView {...props} />}
      {view === 'src-flow' && <CitationFlowView {...props} />}
      {view === 'src-history' && <CitationHistoryView {...props} />}
      {view === 'src-timeline' && <PositionTimelineView {...props} />}
      {view === 'src-retrieval' && <RetrievalView {...props} />}
      {view === 'src-domains' && <DomainExplorerView {...props} />}
      {view === 'src-competitors' && <CompetitorSourcesView {...props} />}
      {view === 'src-opportunities' && <OpportunitiesView {...props} />}
      {view === 'src-review' && <ClassificationReviewView {...props} />}
      {view === 'src-ownership' && <OwnershipView {...props} />}

      <EvidenceDrawer pid={pid} observationId={evidenceId} onClose={() => setEvidenceId(null)} />
      {showSettings && <SettingsPanel pid={pid} onClose={() => setShowSettings(false)} />}
      <ScopedToolsPanel
        title="Advanced AI Citations & Benchmark Tools"
        description="Run live AI citation queries, query-bank sandboxes, GEO benchmarks, and inspect the project GEO registry."
        prefixes={['/intelligence/', '/projects/{project_id}/ai-visibility/geo/registry']}
      />
    </div>
  );
}

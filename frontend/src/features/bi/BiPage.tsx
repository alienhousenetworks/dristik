import { useState } from 'react';
import { ScopedToolsPanel } from '@/features/explore/ScopedToolsPanel';
import { useSearchParams } from 'react-router-dom';
import { PageHeader } from '@/components/shell/PageHeader';
import { Empty } from '@/features/brand-vault/ui';
import { Tabs } from '@/features/geo-studio/ui';
import { useActiveProject } from '@/stores/projectStore';
import { emptyPlan, type Plan, type Widget } from './api';
import { AnalystView, BuilderView, ChartBuilderView, ExplorerView, ExportsView, HistoryView, ReportsView, SharingView, type BiProps } from './BiViews';

export const BI_VIEWS = [
  ['explorer', 'Data Explorer'],
  ['analyst', 'Conversational Analyst'],
  ['builder', 'Query Builder'],
  ['charts', 'Chart Builder'],
  ['reports', 'Saved Reports'],
  ['sharing', 'Report Sharing'],
  ['exports', 'Export Center'],
  ['history', 'Query History'],
] as const;
type View = (typeof BI_VIEWS)[number][0];

export function BiPage() {
  const [params, setParams] = useSearchParams();
  const view = (BI_VIEWS.some(([k]) => k === params.get('view')) ? params.get('view') : 'explorer') as View;
  const { project, isLoading } = useActiveProject();
  const [draft, setDraft] = useState<Plan>(emptyPlan());
  const [widgets, setWidgets] = useState<Widget[]>([]);
  const go = (v: string) => setParams((p) => { p.set('view', v); return p; });
  const header = (
    <PageHeader title="BI Explorer & Analyst"
      description="Explore AI visibility, SEO, GEO and revenue data with approved metrics, ask questions in plain language, and build, save, share and export reports. Every answer shows its numbers, date range, data coverage, sources, warnings and how it was calculated — computed from this project's data only, within your role's permissions." />
  );
  if (!project) return <div className="space-y-4">{header}<Empty>{isLoading ? 'Loading projects…' : 'Create or select a project to explore its data.'}</Empty></div>;
  const props: BiProps = { pid: project.project_id, draft, setDraft, widgets, setWidgets, go };
  return (
    <div className="space-y-4">
      {header}
      <Tabs aria="BI screens" items={BI_VIEWS} value={view} onChange={go} counts={{ charts: widgets.length || undefined }} />
      {view === 'explorer' && <ExplorerView {...props} />}
      {view === 'analyst' && <AnalystView {...props} />}
      {view === 'builder' && <BuilderView {...props} />}
      {view === 'charts' && <ChartBuilderView {...props} />}
      {view === 'reports' && <ReportsView {...props} />}
      {view === 'sharing' && <SharingView {...props} />}
      {view === 'exports' && <ExportsView {...props} />}
      {view === 'history' && <HistoryView {...props} />}
      <ScopedToolsPanel
        title="BI & OData Feed Endpoints"
        description="Inspect and test live BI datasets, OData metadata, projects, and identity endpoints for PowerBI, Tableau, and Looker."
        prefixes={['/bi-feeds/']}
      />
    </div>
  );
}

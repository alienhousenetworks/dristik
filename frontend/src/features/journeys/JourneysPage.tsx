import { useSearchParams } from 'react-router-dom';
import { useNavigate } from '@/lib/projectRouting';
import { ModuleReportButton } from '@/components/reports/ModuleReportButton';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, LoadingSkeleton } from '@/components/states/DataStates';
import { cn } from '@/lib/cn';
import { useActiveProject } from '@/stores/projectStore';
import { ConversationExplorerView, TimelineView } from './ConversationViews';
import { CompetitorFanoutView, DemandExplorerView, FanoutGraphView, ParentChildView, TopicMapView } from './FanoutViews';

export const J_VIEWS = [
  ['conversations', 'Conversation Explorer'],
  ['timeline', 'Turn-by-Turn Timeline'],
  ['graph', 'Query Fanout Graph'],
  ['explorer', 'Parent/Child Prompt Explorer'],
  ['demand', 'Demand Explorer'],
  ['competitors', 'Competitor Fanout Comparison'],
  ['topics', 'Topic Opportunity Map'],
] as const;
export type JViewId = (typeof J_VIEWS)[number][0];

export interface JViewProps {
  pid: string;
  focus: string | null;
  goTo: (view: JViewId, focus?: string) => void;
}

export function JourneysPage() {
  const navigate = useNavigate();
  const { project, isLoading } = useActiveProject();
  const [params, setParams] = useSearchParams();
  const view = (params.get('view') as JViewId) || 'conversations';
  if (isLoading) return <LoadingSkeleton rows={6} />;
  if (!project) {
    return <EmptyState title="No project yet" description="Create a project to explore conversations and query fanout." actionLabel="Create project" onAction={() => navigate('/projects?new=1')} />;
  }
  const goTo: JViewProps['goTo'] = (v, focus) => setParams((p) => {
    p.set('view', v);
    if (focus) p.set('focus', focus); else p.delete('focus');
    return p;
  });
  const props: JViewProps = { pid: project.project_id, focus: params.get('focus'), goTo };
  return (
    <div className="space-y-4">
      <PageHeader title="Conversations & Query Fanout" actions={<ModuleReportButton pid={project.project_id} module="journeys" />}
        description="How people research a subject across several questions, how AI engines expand one question into searches, and where demand and content gaps are. Engine-reported, observed and inferred queries are always labelled." />
      <nav className="flex flex-wrap items-center gap-1 border-b border-line-subtle pb-2" aria-label="Conversation and fanout screens">
        {J_VIEWS.map(([id, text]) => (
          <button key={id} type="button" onClick={() => goTo(id)} aria-current={view === id ? 'page' : undefined}
            className={cn('rounded-control px-3 py-1.5 text-[12px] font-medium', view === id ? 'bg-accent text-white' : 'text-ink-secondary hover:bg-elevated hover:text-ink-primary')}>
            {text}
          </button>
        ))}
      </nav>
      {view === 'conversations' && <ConversationExplorerView {...props} />}
      {view === 'timeline' && <TimelineView {...props} />}
      {view === 'graph' && <FanoutGraphView {...props} />}
      {view === 'explorer' && <ParentChildView {...props} />}
      {view === 'demand' && <DemandExplorerView {...props} />}
      {view === 'competitors' && <CompetitorFanoutView {...props} />}
      {view === 'topics' && <TopicMapView {...props} />}
    </div>
  );
}

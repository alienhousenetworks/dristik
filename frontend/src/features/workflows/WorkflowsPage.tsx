import { useSearchParams } from 'react-router-dom';
import { useNavigate } from '@/lib/projectRouting';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, LoadingSkeleton } from '@/components/states/DataStates';
import { cn } from '@/lib/cn';
import { useActiveProject } from '@/stores/projectStore';
import { useApprovals } from './api';
import { BuilderView } from './Builder';
import { AgentsView, GalleryView, TemplatesView } from './LibraryViews';
import { ApprovalsView, CostsView, HistoryView, InspectorView, MonitorView } from './RunViews';
import { WorkflowInbox } from './WorkflowExtras';

export const W_VIEWS = [
  ['gallery', 'Workflow Gallery'],
  ['builder', 'Visual Workflow Builder'],
  ['agents', 'Agent Configuration'],
  ['monitor', 'Execution Monitor'],
  ['inspector', 'Node Inspector'],
  ['history', 'Workflow History'],
  ['approvals', 'Approval Inbox'],
  ['costs', 'Cost Dashboard'],
  ['templates', 'Template Manager'],
] as const;
export type WViewId = (typeof W_VIEWS)[number][0];

export interface WViewProps {
  pid: string;
  focus: string | null;
  goTo: (view: WViewId, focus?: string | null) => void;
}

export function WorkflowsPage() {
  const navigate = useNavigate();
  const { project, isLoading } = useActiveProject();
  const [params, setParams] = useSearchParams();
  const view = (params.get('view') as WViewId) || 'gallery';
  const pending = useApprovals(project?.project_id, 'pending');
  if (isLoading) return <LoadingSkeleton rows={6} />;
  if (!project) {
    return <EmptyState title="No project yet" description="Create a project to build workflows." actionLabel="Create project" onAction={() => navigate('/projects?new=1')} />;
  }
  const goTo: WViewProps['goTo'] = (v, f) => setParams((p) => {
    p.set('view', v);
    if (f) p.set('focus', f); else p.delete('focus');
    return p;
  });
  const props: WViewProps = { pid: project.project_id, focus: params.get('focus'), goTo };
  const waiting = pending.data?.approvals.length ?? 0;
  return (
    <div className="space-y-4">
      <PageHeader title="Workflows & Agents"
        description="Build marketing workflows without code: start them on a schedule, by hand or when something changes; combine Dristik data, analyses and AI agents with permitted tools; branch, run in parallel, ask a person to approve, and deliver reports and alerts. Every run is checkpointed, resumable and fully logged." />
      <nav className="flex flex-wrap items-center gap-1 border-b border-line-subtle pb-2" aria-label="Workflow screens">
        {W_VIEWS.map(([id, text]) => (
          <button key={id} type="button" onClick={() => goTo(id, id === view ? props.focus : null)} aria-current={view === id ? 'page' : undefined}
            className={cn('rounded-control px-3 py-1.5 text-[12px] font-medium', view === id ? 'bg-accent text-white' : 'text-ink-secondary hover:bg-elevated hover:text-ink-primary')}>
            {text}{id === 'approvals' && waiting > 0 ? ` (${waiting})` : ''}
          </button>
        ))}
      </nav>
      {view === 'gallery' && <GalleryView {...props} />}
      {view === 'builder' && <BuilderView {...props} />}
      {view === 'agents' && <AgentsView {...props} />}
      {view === 'monitor' && <MonitorView {...props} />}
      {view === 'inspector' && <InspectorView {...props} />}
      {view === 'history' && <HistoryView {...props} />}
      {view === 'approvals' && (
        <div className="space-y-4">
          <ApprovalsView {...props} />
          <WorkflowInbox pid={props.pid} onOpenRun={(rid) => props.goTo('inspector', rid)} />
        </div>
      )}
      {view === 'costs' && <CostsView {...props} />}
      {view === 'templates' && <TemplatesView {...props} />}
    </div>
  );
}

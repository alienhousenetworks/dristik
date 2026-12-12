import { useSearchParams } from 'react-router-dom';
import { useNavigate } from '@/lib/projectRouting';
import { PageHeader } from '@/components/shell/PageHeader';
import { ModuleReportButton } from '@/components/reports/ModuleReportButton';
import { EmptyState, LoadingSkeleton } from '@/components/states/DataStates';
import { cn } from '@/lib/cn';
import { useActiveProject } from '@/stores/projectStore';
import { DeployView } from './DeployViews';
import { GeneratorView, PreviewView } from './GeneratorViews';
import { MatrixView, PolicyView } from './PolicyViews';
import { DiffView, OverviewView, RollbackView, ValidationView } from './ReleaseViews';

export const F_VIEWS = [
  ['overview', 'Overview'],
  ['generator', 'llms.txt Generator'],
  ['preview', 'Full llms.txt Preview'],
  ['policy', 'AI Robots Policy Editor'],
  ['matrix', 'Crawler Permission Matrix'],
  ['deploy', 'Deployment Manager'],
  ['validation', 'Validation History'],
  ['diff', 'Policy Diff'],
  ['rollback', 'Releases & Rollback'],
] as const;
export type FViewId = (typeof F_VIEWS)[number][0];

export interface FViewProps {
  pid: string;
  domain: string;
  focus: string | null;
  goTo: (view: FViewId, focus?: string | null) => void;
}

export function AiFilesPage() {
  const navigate = useNavigate();
  const { project, isLoading } = useActiveProject();
  const [params, setParams] = useSearchParams();
  const view = (params.get('view') as FViewId) || 'overview';
  if (isLoading) return <LoadingSkeleton rows={6} />;
  if (!project) {
    return <EmptyState title="No project yet" description="Create a project to manage its robots.txt and llms.txt." actionLabel="Create project" onAction={() => navigate('/projects?new=1')} />;
  }
  const goTo: FViewProps['goTo'] = (v, f) => setParams((p) => {
    p.set('view', v);
    if (f) p.set('focus', f); else p.delete('focus');
    return p;
  });
  const props: FViewProps = { pid: project.project_id, domain: project.primary_domain, focus: params.get('focus'), goTo };
  return (
    <div className="space-y-4">
      <PageHeader title="llms.txt & AI Robots Manager" actions={<ModuleReportButton pid={project.project_id} module="ai_files" />}
        description="Generate and review /llms.txt and /llms-full.txt from your best pages, set which AI crawlers may read the site, then deploy, validate and roll back without editing server files." />
      <nav className="flex flex-wrap items-center gap-1 border-b border-line-subtle pb-2" aria-label="AI files screens">
        {F_VIEWS.map(([id, text]) => (
          <button key={id} type="button" onClick={() => goTo(id)} aria-current={view === id ? 'page' : undefined}
            className={cn('rounded-control px-3 py-1.5 text-[12px] font-medium', view === id ? 'bg-accent text-white' : 'text-ink-secondary hover:bg-elevated hover:text-ink-primary')}>
            {text}
          </button>
        ))}
      </nav>
      {view === 'overview' && <OverviewView {...props} />}
      {view === 'generator' && <GeneratorView {...props} />}
      {view === 'preview' && <PreviewView {...props} />}
      {view === 'policy' && <PolicyView {...props} />}
      {view === 'matrix' && <MatrixView {...props} />}
      {view === 'deploy' && <DeployView {...props} />}
      {view === 'validation' && <ValidationView {...props} />}
      {view === 'diff' && <DiffView {...props} />}
      {view === 'rollback' && <RollbackView {...props} />}
    </div>
  );
}

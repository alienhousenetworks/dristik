import { useSearchParams } from 'react-router-dom';
import { useNavigate } from '@/lib/projectRouting';
import { ModuleReportButton } from '@/components/reports/ModuleReportButton';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, LoadingSkeleton } from '@/components/states/DataStates';
import { cn } from '@/lib/cn';
import { useActiveProject } from '@/stores/projectStore';
import { BotsView, CacheView, EdgeView, TokensView } from './DeliveryViews';
import { CompareView, CompilerView, OverviewView, RollbackView, VersionHistoryView } from './PageViews';

export const A_VIEWS = [
  ['overview', 'Agent Pages Overview'],
  ['compiler', 'Page Compiler'],
  ['compare', 'Original vs Optimised'],
  ['tokens', 'Token Reduction'],
  ['edge', 'Edge Deployment'],
  ['cache', 'Cache Health'],
  ['bots', 'Bot Accessibility'],
  ['versions', 'Version History'],
  ['rollback', 'Rollback Manager'],
] as const;
export type AViewId = (typeof A_VIEWS)[number][0];

export interface AViewProps {
  pid: string;
  focus: string | null;
  goTo: (view: AViewId, focus?: string | null) => void;
}

export function AgentPagesPage() {
  const navigate = useNavigate();
  const { project, isLoading } = useActiveProject();
  const [params, setParams] = useSearchParams();
  const view = (params.get('view') as AViewId) || 'overview';
  if (isLoading) return <LoadingSkeleton rows={6} />;
  if (!project) {
    return <EmptyState title="No project yet" description="Create a project to compile Agent Pages." actionLabel="Create project" onAction={() => navigate('/projects?new=1')} />;
  }
  const focus = params.get('focus');
  const goTo: AViewProps['goTo'] = (v, f) => setParams((p) => {
    p.set('view', v);
    // Page-scoped screens keep the chosen page when switching between them.
    const next = f === undefined ? (v === 'compare' || view === 'compare' ? null : focus) : f;
    if (next) p.set('focus', next); else p.delete('focus');
    return p;
  });
  const props: AViewProps = { pid: project.project_id, focus: view === 'compare' || ['compiler', 'versions', 'rollback', 'edge'].includes(view) ? focus : null, goTo };
  return (
    <div className="space-y-4">
      <PageHeader title="Agent Pages" actions={<ModuleReportButton pid={project.project_id} module="agent_pages" />}
        description="Clean, fact-preserving versions of your pages for verified AI crawlers, delivered at your CDN edge. People and unverified crawlers always get your normal page; nothing is served unless it still matches it." />
      <nav className="flex flex-wrap items-center gap-1 border-b border-line-subtle pb-2" aria-label="Agent Pages screens">
        {A_VIEWS.map(([id, text]) => (
          <button key={id} type="button" onClick={() => goTo(id)} aria-current={view === id ? 'page' : undefined}
            className={cn('rounded-control px-3 py-1.5 text-[12px] font-medium', view === id ? 'bg-accent text-white' : 'text-ink-secondary hover:bg-elevated hover:text-ink-primary')}>
            {text}
          </button>
        ))}
      </nav>
      {view === 'overview' && <OverviewView {...props} />}
      {view === 'compiler' && <CompilerView {...props} />}
      {view === 'compare' && <CompareView {...props} />}
      {view === 'tokens' && <TokensView {...props} />}
      {view === 'edge' && <EdgeView {...props} />}
      {view === 'cache' && <CacheView {...props} />}
      {view === 'bots' && <BotsView {...props} />}
      {view === 'versions' && <VersionHistoryView {...props} />}
      {view === 'rollback' && <RollbackView {...props} />}
    </div>
  );
}

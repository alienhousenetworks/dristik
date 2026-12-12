import { useSearchParams } from 'react-router-dom';
import { useNavigate } from '@/lib/projectRouting';
import { PageHeader } from '@/components/shell/PageHeader';
import { ModuleReportButton } from '@/components/reports/ModuleReportButton';
import { EmptyState, LoadingSkeleton } from '@/components/states/DataStates';
import { cn } from '@/lib/cn';
import { useActiveProject } from '@/stores/projectStore';
import { CitationView, CompareView } from './CitationViews';
import { BreakdownView, BulkView, DraftView, OverviewView, UrlGraderView } from './GradeViews';
import { EvidenceView, QueueView, TrendsView } from './InsightViews';

export const R_VIEWS = [
  ['overview', 'AI Readiness Overview'],
  ['url', 'URL Grader'],
  ['bulk', 'Bulk Site Grader'],
  ['citation', 'Citation Readiness'],
  ['breakdown', 'Score Breakdown'],
  ['draft', 'Draft Evaluation'],
  ['compare', 'Competitor Comparison'],
  ['trends', 'Score Trends'],
  ['evidence', 'Evidence Viewer'],
  ['queue', 'Improvement Queue'],
] as const;
export type RViewId = (typeof R_VIEWS)[number][0];

export interface RViewProps {
  pid: string;
  domain: string;
  focus: string | null;
  prefill: string | null;
  goTo: (view: RViewId, focus?: string | null, prefill?: string | null) => void;
}

export function ReadinessPage() {
  const navigate = useNavigate();
  const { project, isLoading } = useActiveProject();
  const [params, setParams] = useSearchParams();
  const view = (params.get('view') as RViewId) || 'overview';
  if (isLoading) return <LoadingSkeleton rows={6} />;
  if (!project) {
    return <EmptyState title="No project yet" description="Create a project to grade its pages." actionLabel="Create project" onAction={() => navigate('/projects?new=1')} />;
  }
  const goTo: RViewProps['goTo'] = (v, f, pre) => setParams((p) => {
    p.set('view', v);
    if (f) p.set('focus', f); else p.delete('focus');
    if (pre) p.set('prompt', pre); else p.delete('prompt');
    return p;
  });
  const props: RViewProps = { pid: project.project_id, domain: project.primary_domain, focus: params.get('focus'), prefill: params.get('prompt'), goTo };
  return (
    <div className="space-y-4">
      <PageHeader title="AI Readiness & Citation Readiness" actions={<ModuleReportButton pid={project.project_id} module="readiness" />}
        description="Grade real pages for AI crawlers and answer engines on six dimensions, assess how well a page answers each prompt against the pages engines actually cited, and work the fixes through a verified queue. Readiness scores are deterministic, not probabilities." />
      <nav className="flex flex-wrap items-center gap-1 border-b border-line-subtle pb-2" aria-label="AI readiness screens">
        {R_VIEWS.map(([id, text]) => (
          <button key={id} type="button" onClick={() => goTo(id)} aria-current={view === id ? 'page' : undefined}
            className={cn('rounded-control px-3 py-1.5 text-[12px] font-medium', view === id ? 'bg-accent text-white' : 'text-ink-secondary hover:bg-elevated hover:text-ink-primary')}>
            {text}
          </button>
        ))}
      </nav>
      {view === 'overview' && <OverviewView {...props} />}
      {view === 'url' && <UrlGraderView {...props} />}
      {view === 'bulk' && <BulkView {...props} />}
      {view === 'citation' && <CitationView {...props} />}
      {view === 'breakdown' && <BreakdownView {...props} />}
      {view === 'draft' && <DraftView {...props} />}
      {view === 'compare' && <CompareView key={props.prefill ?? ''} {...props} />}
      {view === 'trends' && <TrendsView {...props} />}
      {view === 'evidence' && <EvidenceView {...props} />}
      {view === 'queue' && <QueueView {...props} />}
    </div>
  );
}

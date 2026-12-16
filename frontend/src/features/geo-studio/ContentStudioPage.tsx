import { useSearchParams } from 'react-router-dom';
import { useNavigate } from '@/lib/projectRouting';
import { PageHeader } from '@/components/shell/PageHeader';
import { ModuleReportButton } from '@/components/reports/ModuleReportButton';
import { EmptyState, LoadingSkeleton } from '@/components/states/DataStates';
import { useActiveProject } from '@/stores/projectStore';
import { useReviewQueue } from './api';
import {
  ApprovalQueueView, BrandComplianceView, CitationView, EditorView, EvidenceView, PerformanceView, PublishingView, ResearchView, type SViewProps,
} from './StudioViews';
import { Tabs } from './ui';
import { StudioActivityView } from './StudioActivityView';

export const STUDIO_VIEWS = [
  ['research', 'Research'],
  ['editor', 'Content Editor'],
  ['brand', 'Brand Compliance'],
  ['evidence', 'Evidence Panel'],
  ['citation', 'Citation Readiness'],
  ['approvals', 'Approval Queue'],
  ['publishing', 'Publishing Manager'],
  ['performance', 'Content Performance'],
  ['activity', 'Summary and activity'],
] as const;
type View = (typeof STUDIO_VIEWS)[number][0];

export function ContentStudioPage() {
  const navigate = useNavigate();
  const { project, isLoading } = useActiveProject();
  const [params, setParams] = useSearchParams();
  const view = (params.get('view') as View) || 'research';
  const queue = useReviewQueue(project?.project_id);
  if (isLoading) return <LoadingSkeleton rows={6} />;
  if (!project) return <EmptyState title="No project yet" description="Create a project to write content." actionLabel="Create project" onAction={() => navigate('/projects?new=1')} />;
  const open: SViewProps['open'] = (id, v) => setParams((p) => {
    if (v) p.set('view', v);
    if (id) p.set('content', id); else p.delete('content');
    return p;
  });
  const props: SViewProps = { pid: project.project_id, focus: params.get('content'), open };
  const waiting = queue.data?.filter((q) => q.status === 'IN_REVIEW').length ?? 0;
  return (
    <div className="space-y-4">
      <PageHeader title="GEO Content Studio" actions={<ModuleReportButton pid={project.project_id} module="geo_studio" />}
        description="Research first, then write brand-safe content AI engines can cite. Every factual statement is tied to an approved brand claim or a research source; ten quality gates run on every version; people approve the exact version that is published, and results are tracked afterwards." />
      <Tabs aria="Content Studio screens" items={STUDIO_VIEWS} value={view} onChange={(v) => open(props.focus, v)} counts={{ approvals: waiting }} />
      {view === 'research' && <ResearchView {...props} />}
      {view === 'editor' && <EditorView {...props} />}
      {view === 'brand' && <BrandComplianceView {...props} />}
      {view === 'evidence' && <EvidenceView {...props} />}
      {view === 'citation' && <CitationView {...props} />}
      {view === 'approvals' && <ApprovalQueueView {...props} />}
      {view === 'publishing' && <PublishingView {...props} />}
      {view === 'performance' && <PerformanceView {...props} />}
      {view === 'activity' && <StudioActivityView pid={props.pid} open={(id, v) => open(id, v as View | undefined)} />}
    </div>
  );
}

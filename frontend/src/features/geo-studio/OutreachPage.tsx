import { useSearchParams } from 'react-router-dom';
import { useNavigate } from '@/lib/projectRouting';
import { PageHeader } from '@/components/shell/PageHeader';
import { ModuleReportButton } from '@/components/reports/ModuleReportButton';
import { EmptyState, LoadingSkeleton } from '@/components/states/DataStates';
import { useActiveProject } from '@/stores/projectStore';
import { useOutreachApprovals } from './api';
import {
  CampaignsView, DiscoveryView, DraftsView, HistoryView, OpportunitiesView, OutreachApprovalsView, ResultsView, type OViewProps,
} from './OutreachViews';
import { Tabs } from './ui';

export const OUTREACH_VIEWS = [
  ['discovery', 'Prospect Discovery'],
  ['opportunities', 'Citation Opportunities'],
  ['drafts', 'Draft Editor'],
  ['campaigns', 'Campaign Manager'],
  ['history', 'Contact History'],
  ['approvals', 'Approval Queue'],
  ['results', 'Outreach Results'],
] as const;
type View = (typeof OUTREACH_VIEWS)[number][0];

export function OutreachPage() {
  const navigate = useNavigate();
  const { project, isLoading } = useActiveProject();
  const [params, setParams] = useSearchParams();
  const view = (params.get('view') as View) || 'discovery';
  const approvals = useOutreachApprovals(project?.project_id);
  if (isLoading) return <LoadingSkeleton rows={6} />;
  if (!project) return <EmptyState title="No project yet" description="Create a project to run outreach." actionLabel="Create project" onAction={() => navigate('/projects?new=1')} />;
  const open: OViewProps['open'] = (id, v) => setParams((p) => {
    if (v) p.set('view', v);
    if (id) p.set('prospect', id); else p.delete('prospect');
    return p;
  });
  const props: OViewProps = { pid: project.project_id, focus: params.get('prospect'), open };
  const waiting = approvals.data?.filter((m) => m.status === 'AWAITING_APPROVAL' || m.status === 'APPROVED').length ?? 0;
  return (
    <div className="space-y-4">
      <PageHeader title="Citation & PR Outreach" actions={<ModuleReportButton pid={project.project_id} module="geo_studio" />}
        description="Find the sites AI engines cite instead of you, score them on documented factors, and contact them with drafts that only use verified brand information. Nothing is sent without your recorded authorisation and approval of each message; replies, placements, links and AI citations are tracked." />
      <Tabs aria="Outreach screens" items={OUTREACH_VIEWS} value={view} onChange={(v) => open(props.focus, v)} counts={{ approvals: waiting }} />
      {view === 'discovery' && <DiscoveryView {...props} />}
      {view === 'opportunities' && <OpportunitiesView {...props} />}
      {view === 'drafts' && <DraftsView {...props} />}
      {view === 'campaigns' && <CampaignsView {...props} />}
      {view === 'history' && <HistoryView {...props} />}
      {view === 'approvals' && <OutreachApprovalsView {...props} />}
      {view === 'results' && <ResultsView {...props} />}
    </div>
  );
}

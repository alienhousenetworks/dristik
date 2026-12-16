import { useSearchParams } from 'react-router-dom';
import { useNavigate } from '@/lib/projectRouting';
import { ModuleReportButton } from '@/components/reports/ModuleReportButton';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, LoadingSkeleton } from '@/components/states/DataStates';
import { cn } from '@/lib/cn';
import { useActiveProject } from '@/stores/projectStore';
import {
  BrandOverviewView, ClaimHistoryView, ClaimsRegistryView, DocumentManagerView, EvidenceReviewView, ProductKnowledgeView,
  ProfileEditorView,
} from './KnowledgeViews';
import { FactAlertsView, FactCheckDashboardView, ImpersonationView } from './FactCheckViews';
import { BrandToolsView } from './BrandToolsView';

export const BV_VIEWS = [
  ['overview', 'Brand Overview'],
  ['profile', 'Profile Editor'],
  ['documents', 'Knowledge Documents'],
  ['products', 'Product Knowledge'],
  ['claims', 'Verified Claims Registry'],
  ['history', 'Claim Version History'],
  ['factcheck', 'FactCheck Dashboard'],
  ['contradictions', 'Contradiction Alerts'],
  ['outdated', 'Outdated Information Alerts'],
  ['impersonation', 'Impersonation Monitoring'],
  ['review', 'Evidence Review & Approval'],
  ['tools', 'Check Text & AI Briefing'],
] as const;
export type BvViewId = (typeof BV_VIEWS)[number][0];

export interface BvViewProps {
  pid: string;
  days: number;
  focus: string | null;
  goTo: (view: BvViewId, focus?: string) => void;
}

export function BrandVaultPage() {
  const navigate = useNavigate();
  const { project, isLoading } = useActiveProject();
  const [params, setParams] = useSearchParams();
  const view = (params.get('view') as BvViewId) || 'overview';
  const days = Number(params.get('days')) || 30;
  if (isLoading) return <LoadingSkeleton rows={6} />;
  if (!project) {
    return <EmptyState title="No project yet" description="Create a project to set up its brand knowledge." actionLabel="Create project" onAction={() => navigate('/projects?new=1')} />;
  }
  const goTo: BvViewProps['goTo'] = (v, focus) => setParams((p) => {
    p.set('view', v);
    if (focus) p.set('focus', focus); else p.delete('focus');
    return p;
  });
  const props: BvViewProps = { pid: project.project_id, days, focus: params.get('focus'), goTo };
  const usesDays = ['factcheck', 'contradictions', 'outdated', 'impersonation'].includes(view);

  return (
    <div className="space-y-4">
      <PageHeader title="Brand Knowledge Vault" actions={<ModuleReportButton pid={project.project_id} module="brand_vault" />}
        description={`Approved facts about ${project.brand?.brand_name || project.primary_domain}, checked against every AI answer. Only approved knowledge reaches Dristik's other tools.`} />
      <nav className="flex flex-wrap items-center gap-1 border-b border-line-subtle pb-2" aria-label="Brand vault screens">
        {BV_VIEWS.map(([id, text]) => (
          <button key={id} type="button" onClick={() => goTo(id)} aria-current={view === id ? 'page' : undefined}
            className={cn('rounded-control px-3 py-1.5 text-[12px] font-medium', view === id ? 'bg-accent text-white' : 'text-ink-secondary hover:bg-elevated hover:text-ink-primary')}>
            {text}
          </button>
        ))}
      </nav>
      {usesDays && (
        <label className="flex items-center gap-2 text-[12px] text-ink-secondary">Period
          <select className="rounded-control border border-line-subtle bg-surface px-2 py-1 text-[12px]" value={days}
            onChange={(e) => setParams((p) => { p.set('days', e.target.value); return p; })}>
            {[7, 30, 90, 180, 365].map((d) => <option key={d} value={d}>Last {d} days</option>)}
          </select>
        </label>
      )}
      {view === 'overview' && <BrandOverviewView {...props} />}
      {view === 'profile' && <ProfileEditorView {...props} />}
      {view === 'documents' && <DocumentManagerView {...props} />}
      {view === 'products' && <ProductKnowledgeView {...props} />}
      {view === 'claims' && <ClaimsRegistryView {...props} />}
      {view === 'history' && <ClaimHistoryView {...props} />}
      {view === 'factcheck' && <FactCheckDashboardView {...props} />}
      {view === 'contradictions' && <FactAlertsView {...props} kind="contradictions" />}
      {view === 'outdated' && <FactAlertsView {...props} kind="outdated" />}
      {view === 'impersonation' && <ImpersonationView {...props} />}
      {view === 'review' && <EvidenceReviewView {...props} />}
      {view === 'tools' && <BrandToolsView pid={props.pid} />}
    </div>
  );
}

import { useSearchParams } from 'react-router-dom';
import { useNavigate } from '@/lib/projectRouting';
import { ModuleReportButton } from '@/components/reports/ModuleReportButton';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, LoadingSkeleton } from '@/components/states/DataStates';
import { cn } from '@/lib/cn';
import { useActiveProject } from '@/stores/projectStore';
import { CatalogueView, HistoryView, OverviewView, PromptMonitorView } from './MonitorViews';
import { AmazonView, CompetitorProductsView, HealthView, MerchantComparisonView, ProductComparisonView, SkuVisibilityView } from './ProductViews';

export const S_VIEWS = [
  ['overview', 'AI Shopping Overview'],
  ['skus', 'SKU Visibility'],
  ['monitor', 'Shopping Prompt Monitor'],
  ['compare', 'Product Comparison'],
  ['merchants', 'Merchant Comparison'],
  ['health', 'Product Data Health'],
  ['history', 'Shopping Observation History'],
  ['competitors', 'Competitor Product Intelligence'],
  ['amazon', 'Amazon Listing Optimizer'],
  ['catalogue', 'Product Catalogue'],
] as const;
export type SViewId = (typeof S_VIEWS)[number][0];

export interface SViewProps {
  pid: string;
  focus: string | null;
  goTo: (view: SViewId, focus?: string) => void;
}

export function ShoppingPage() {
  const navigate = useNavigate();
  const { project, isLoading } = useActiveProject();
  const [params, setParams] = useSearchParams();
  const view = (params.get('view') as SViewId) || 'overview';
  if (isLoading) return <LoadingSkeleton rows={6} />;
  if (!project) {
    return <EmptyState title="No project yet" description="Create a project to track AI shopping visibility." actionLabel="Create project" onAction={() => navigate('/projects?new=1')} />;
  }
  const goTo: SViewProps['goTo'] = (v, focus) => setParams((p) => {
    p.set('view', v);
    if (focus) p.set('focus', focus); else p.delete('focus');
    return p;
  });
  const props: SViewProps = { pid: project.project_id, focus: params.get('focus'), goTo };
  return (
    <div className="space-y-4">
      <PageHeader title="AI Shopping" actions={<ModuleReportButton pid={project.project_id} module="shopping" />}
        description="Whether AI shopping surfaces discover, show, recommend and link to your actual products. Every displayed product is linked to a SKU where possible and keeps its evidence; what a surface does not expose is shown as UNOBSERVABLE." />
      <nav className="flex flex-wrap items-center gap-1 border-b border-line-subtle pb-2" aria-label="AI shopping screens">
        {S_VIEWS.map(([id, text]) => (
          <button key={id} type="button" onClick={() => goTo(id)} aria-current={view === id ? 'page' : undefined}
            className={cn('rounded-control px-3 py-1.5 text-[12px] font-medium', view === id ? 'bg-accent text-white' : 'text-ink-secondary hover:bg-elevated hover:text-ink-primary')}>
            {text}
          </button>
        ))}
      </nav>
      {view === 'overview' && <OverviewView {...props} />}
      {view === 'skus' && <SkuVisibilityView {...props} />}
      {view === 'monitor' && <PromptMonitorView {...props} />}
      {view === 'compare' && <ProductComparisonView {...props} />}
      {view === 'merchants' && <MerchantComparisonView {...props} />}
      {view === 'health' && <HealthView {...props} />}
      {view === 'history' && <HistoryView {...props} />}
      {view === 'competitors' && <CompetitorProductsView {...props} />}
      {view === 'amazon' && <AmazonView {...props} />}
      {view === 'catalogue' && <CatalogueView {...props} />}
    </div>
  );
}

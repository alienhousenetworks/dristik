import { useSearchParams } from 'react-router-dom';
import { ScopedToolsPanel } from '@/features/explore/ScopedToolsPanel';
import { PageHeader } from '@/components/shell/PageHeader';
import { Tabs } from '@/features/geo-studio/ui';
import { CapabilitiesView } from './CapabilitiesView';
import { EntitiesView, EvidenceView, ExecutionsView, HealthView, UsageView } from './Views';

export const PLATFORM_VIEWS = [
  ['capabilities', 'Capabilities'],
  ['usage', 'AI Usage & Cost'],
  ['executions', 'Executions'],
  ['evidence', 'Evidence Explorer'],
  ['health', 'Data Health'],
  ['entities', 'Entities'],
] as const;
type View = (typeof PLATFORM_VIEWS)[number][0];

export function PlatformPage() {
  const [params, setParams] = useSearchParams();
  const view = (PLATFORM_VIEWS.some(([k]) => k === params.get('view')) ? params.get('view') : 'usage') as View;
  const go = (v: string, extra?: Record<string, string>) => setParams(() => {
    const p = new URLSearchParams({ view: v });
    Object.entries(extra ?? {}).forEach(([k, val]) => p.set(k, val));
    return p;
  });
  return (
    <div className="space-y-4">
      <PageHeader title="Platform: Usage, Executions & Evidence"
        description="What every feature costs in AI usage, every background run and its status, where each number comes from, and whether your data is consistent. Costs are provider-billed where the provider reports them and marked as estimates otherwise." />
      <Tabs aria="Platform screens" items={PLATFORM_VIEWS} value={view} onChange={(v) => go(v)} />
      {view === 'capabilities' && <CapabilitiesView />}
      {view === 'usage' && <UsageView />}
      {view === 'executions' && <ExecutionsView go={go} />}
      {view === 'evidence' && <EvidenceView kind={params.get('kind') ?? ''} id={params.get('id') ?? ''} go={go} />}
      {view === 'health' && <HealthView go={go} />}
      {view === 'entities' && <EntitiesView />}
      <ScopedToolsPanel
        title="Enterprise Ops, DLQ & Readiness Operations"
        description="Replay DLQ jobs, check connector health, ops metrics, readiness-34, history comparisons, reconciliation, and canonical URL helper."
        prefixes={['/enterprise/', '/platform/canonical-url', '/deep-crawls/']}
        scope="workspace"
      />
    </div>
  );
}

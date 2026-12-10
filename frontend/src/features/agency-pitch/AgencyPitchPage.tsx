import { useSearchParams } from 'react-router-dom';
import { PageHeader } from '@/components/shell/PageHeader';
import { Tabs } from '@/features/geo-studio/ui';
import { usePitches } from './api';
import { ConversionView, CreateView, DashboardView, ProspectsView, SharingView, UsageView, WhiteLabelView, type AViewProps } from './AgencyViews';

export const AGENCY_VIEWS = [
  ['dashboard', 'Agency Dashboard'],
  ['create', 'New Pitch Workspace'],
  ['prospects', 'Prospect Manager'],
  ['usage', 'Usage & Quota'],
  ['white-label', 'White-Label Settings'],
  ['sharing', 'Report Sharing'],
  ['conversions', 'Conversion Tracking'],
] as const;
type View = (typeof AGENCY_VIEWS)[number][0];

export function AgencyPitchPage() {
  const [params, setParams] = useSearchParams();
  const view = (params.get('view') as View) || 'dashboard';
  const pitches = usePitches();
  const open: AViewProps['open'] = (id, v) => setParams((p) => {
    if (v) p.set('view', v);
    if (id) p.set('pitch', id); else p.delete('pitch');
    return p;
  });
  const props: AViewProps = { focus: params.get('pitch'), open };
  const active = pitches.data?.filter((p) => p.status === 'ACTIVE').length ?? 0;
  return (
    <div className="space-y-4">
      <PageHeader title="Agency Pitch Workspaces"
        description="Free seven-day prospect workspaces: run only the analyses you permit, within page, prompt, engine and cost limits enforced on the server, then share a white-label report that separates measured, derived and unavailable data. Workspaces expire automatically, share links are revoked, and prospects can be converted to customers without losing history." />
      <Tabs aria="Agency screens" items={AGENCY_VIEWS} value={view} onChange={(v) => open(props.focus, v)} counts={{ prospects: active }} />
      {view === 'dashboard' && <DashboardView {...props} />}
      {view === 'create' && <CreateView {...props} />}
      {view === 'prospects' && <ProspectsView {...props} />}
      {view === 'usage' && <UsageView {...props} />}
      {view === 'white-label' && <WhiteLabelView {...props} />}
      {view === 'sharing' && <SharingView {...props} />}
      {view === 'conversions' && <ConversionView {...props} />}
    </div>
  );
}

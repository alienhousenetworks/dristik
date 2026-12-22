import { useSearchParams } from 'react-router-dom';
import { ScopedToolsPanel } from '@/features/explore/ScopedToolsPanel';
import { PageHeader } from '@/components/shell/PageHeader';
import { ModuleReportButton } from '@/components/reports/ModuleReportButton';
import { Tabs } from '@/features/geo-studio/ui';
import { useActiveProject } from '@/stores/projectStore';
import { useOverview } from './api';
import { AlertsView, BiView, ConnectionsView, McpView, PermissionsView, SecurityView, SetupView, SyncView } from './Views';

export const IG_VIEWS = [
  ['connections', 'Integrations'],
  ['setup', 'Connection Setup'],
  ['sync', 'Sync Status & History'],
  ['alerts', 'Alerts & Tasks'],
  ['bi', 'BI Integrations & Export Logs'],
  ['mcp', 'MCP & Connected Clients'],
  ['permissions', 'Credentials & Permissions'],
  ['security', 'Security Logs'],
] as const;
type View = (typeof IG_VIEWS)[number][0];

export function IntegrationsCenterPage() {
  const [params, setParams] = useSearchParams();
  const view = (IG_VIEWS.some(([k]) => k === params.get('view')) ? params.get('view') : 'connections') as View;
  const { project } = useActiveProject();
  const ov = useOverview();
  const go = (v: string, extra?: Record<string, string>) => setParams(() => {
    const p = new URLSearchParams({ view: v });
    Object.entries(extra ?? {}).forEach(([k, val]) => p.set(k, val));
    return p;
  });
  const oauthError = params.get('oauth_error');
  const connected = params.get('connected');
  const failing = (ov.data?.connections ?? []).filter((c) => c.status === 'FAILED' || c.status === 'DEGRADED').length;
  return (
    <div className="space-y-4">
      <PageHeader title="Enterprise Integrations Center" actions={project ? <ModuleReportButton pid={project.project_id} module="attribution" /> : undefined}
        description="Connect analytics, CRM, collaboration and BI tools, and give AI assistants read-only access over MCP. A connection is marked operational only after Dristik has signed in, checked each permission it needs and read real data; credentials are encrypted per organisation and can be revoked at any time." />
      {oauthError && <div role="alert" className="rounded-card border border-status-failed bg-status-failed-bg px-3 py-2 text-[12px] text-status-failed">Sign-in did not complete: {oauthError}</div>}
      {connected && <div role="status" className="rounded-card border border-status-ok bg-status-ok-bg px-3 py-2 text-[12px] text-status-ok">
        Signed in. Verification result: <b>{params.get('status')}</b>.</div>}
      <Tabs aria="Integrations Center screens" items={IG_VIEWS} value={view} onChange={(v) => go(v)} counts={{ connections: failing || undefined }} />
      {view === 'connections' && <ConnectionsView ov={ov} go={go} />}
      {view === 'setup' && <SetupView ov={ov} pid={project?.project_id} go={go} focus={params.get('provider')} />}
      {view === 'sync' && <SyncView ov={ov} focus={params.get('connection')} />}
      {view === 'alerts' && <AlertsView ov={ov} pid={project?.project_id} />}
      {view === 'bi' && <BiView pid={project?.project_id} />}
      {view === 'mcp' && <McpView />}
      {view === 'permissions' && <PermissionsView pid={project?.project_id} />}
      {view === 'security' && <SecurityView />}
      <ScopedToolsPanel
        title="Integrations Center API Operations"
        description="Browse raw integration connections, synced records by entity, and usage metrics."
        prefixes={['/integrations-center/']}
        scope="workspace"
      />
    </div>
  );
}

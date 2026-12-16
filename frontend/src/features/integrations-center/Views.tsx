import { useState, type ReactNode } from 'react';
import type { UseQueryResult } from '@tanstack/react-query';
import { API_BASE } from '@/api/client';
import { Card, Empty, Loading, Td, Th, Tile, btn, input, primary, sel } from '@/features/brand-vault/ui';
import { useReports } from '@/features/bi/api';
import { when } from '@/features/bi/ui';
import {
  actions, errText, STATUS_TONE, useAct, useAlerts, useAttribution, useBi, useBoards, useClients, useDeliveries, useExportLog, useGrants, useKeys, useMcp, useRuns,
  useSecurityLog, useSubscriptions, useTasks, type ApiKey, type Connection, type OAuthClient, type Overview, type Provider,
} from './api';

type Ov = UseQueryResult<Overview>;
type Go = (v: string, extra?: Record<string, string>) => void;

export function StatusPill({ status }: { status: string }) {
  return <span className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${STATUS_TONE[status] ?? 'bg-elevated text-ink-secondary'}`}>{status.replace('_', ' ')}</span>;
}

function Err({ e }: { e: unknown }) {
  return e ? <div role="alert" className="text-[11px] text-status-failed">{errText(e)}</div> : null;
}

function Code({ children }: { children: ReactNode }) {
  return <code className="break-all rounded bg-elevated px-1 py-0.5 font-mono text-[11px]">{children}</code>;
}

function Secret({ label, value }: { label: string; value: string }) {
  return (
    <div role="status" className="space-y-1 rounded-card border border-status-degraded bg-status-degraded-bg p-2 text-[12px]">
      <div className="font-medium">{label} — copy it now; it is shown only once.</div>
      <div className="flex items-center gap-2"><Code>{value}</Code>
        <button type="button" className={btn} onClick={() => void navigator.clipboard?.writeText(value)}>Copy</button></div>
    </div>
  );
}

const CATEGORIES: [string, string][] = [['analytics', 'Analytics'], ['crm', 'CRM'], ['collaboration', 'Collaboration'], ['bi', 'BI'],
  ['ai_connectivity', 'AI Connectivity'], ['commerce', 'Commerce']];

// ------------------------------------------------------------------------------ Integrations (overview)
export function ConnectionsView({ ov, go }: { ov: Ov; go: Go }) {
  if (!ov.data) return <Loading q={ov} />;
  const d = ov.data;
  const by = d.health.by_status;
  return (
    <div className="space-y-4">
      {!d.credentials_encryption.ready && (
        <div role="alert" className="rounded-card border border-status-failed bg-status-failed-bg px-3 py-2 text-[12px] text-status-failed">
          Credentials cannot be stored: {d.credentials_encryption.reason}</div>
      )}
      <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
        <Tile label="Connections" value={d.health.connections} />
        <Tile label="Operational" value={by.OPERATIONAL ?? 0} />
        <Tile label="Degraded" value={by.DEGRADED ?? 0} sub="Working with gaps" />
        <Tile label="Failed" value={by.FAILED ?? 0} sub="Needs attention" />
        <Tile label="Unmeasured" value={by.UNMEASURED ?? 0} sub="Provider unreachable" />
      </div>
      {CATEGORIES.map(([cat, label]) => {
        const providers = d.providers.filter((p) => p.category === cat);
        const conns = d.connections.filter((c) => c.category === cat);
        return (
          <Card key={cat} title={label}>
            {cat === 'bi' && <BiTiles go={go} />}
            {cat === 'ai_connectivity' && (
              <div className="flex items-center justify-between text-[12px]">
                <div><b>MCP server</b> — read-only tools and resources for Claude, ChatGPT, Cursor and other MCP clients.</div>
                <button type="button" className={btn} onClick={() => go('mcp')}>MCP settings</button>
              </div>
            )}
            {cat === 'commerce' && <Empty>No commerce connector is available yet. Store revenue reaches Dristik through the conversion snippet and connected analytics.</Empty>}
            {providers.length > 0 && (
              <div className="space-y-2">
                {conns.map((c) => <ConnectionRow key={c.connection_id} c={c} go={go} />)}
                <div className="flex flex-wrap gap-2">
                  {providers.map((p) => (
                    <button key={p.key} type="button" className={btn} onClick={() => go('setup', { provider: p.key })}>Connect {p.label}</button>
                  ))}
                </div>
              </div>
            )}
          </Card>
        );
      })}
    </div>
  );
}

function BiTiles({ go }: { go: Go }) {
  const tools: [string, string][] = [['Looker Studio', 'Community Connector (deploy the source to your Google account)'],
    ['Power BI', 'OData feed with incremental refresh'], ['Tableau', 'OData connector (not a native Tableau connector)']];
  return (
    <div className="grid gap-2 md:grid-cols-3">
      {tools.map(([name, how]) => (
        <button key={name} type="button" onClick={() => go('bi')} className="rounded-card border border-line-subtle p-2 text-left text-[12px] hover:bg-elevated">
          <div className="font-medium">{name}</div><div className="text-ink-muted">{how}</div>
        </button>
      ))}
    </div>
  );
}

function ConnectionRow({ c, go }: { c: Connection; go: Go }) {
  const verify = useAct(actions.verify);
  const sync = useAct(actions.sync);
  const refresh = useAct(actions.refresh);
  const disconnect = useAct(actions.disconnect);
  const [confirm, setConfirm] = useState(false);
  const [purge, setPurge] = useState(false);
  const live = c.status !== 'DISCONNECTED';
  const acct = c.account ? String(c.account.name ?? c.account.id ?? '') : '';
  return (
    <div className="rounded-card border border-line-subtle p-2 text-[12px]" data-testid={`conn-${c.connection_id}`}>
      <div className="flex flex-wrap items-center gap-2">
        <b>{c.label || c.provider_label}</b><StatusPill status={c.status} />
        <span className="text-ink-muted">{c.status_meaning}{acct && ` · ${acct}`}</span>
        <span className="ml-auto flex flex-wrap gap-1">
          <button type="button" className={btn} onClick={() => go('sync', { connection: c.connection_id })}>History</button>
          {live && c.has_credentials && <button type="button" className={btn} disabled={verify.isPending} onClick={() => verify.mutate(c.connection_id)}>Test connection</button>}
          {live && c.has_credentials && c.category !== 'collaboration' &&
            <button type="button" className={btn} disabled={sync.isPending} onClick={() => sync.mutate({ cid: c.connection_id })}>Sync now</button>}
          {live && c.auth_type === 'oauth' && c.has_credentials &&
            <button type="button" className={btn} disabled={refresh.isPending} onClick={() => refresh.mutate(c.connection_id)}>Refresh token</button>}
          {!live || c.status === 'FAILED'
            ? <button type="button" className={btn} onClick={() => go('setup', { provider: c.provider, reconnect: c.connection_id })}>Reconnect</button> : null}
          {live && <button type="button" className={btn} onClick={() => setConfirm(true)}>Disconnect</button>}
        </span>
      </div>
      {c.status_reason && <div className="mt-1 text-ink-muted">{c.status_reason}</div>}
      <div className="mt-1 flex flex-wrap gap-3 text-[11px] text-ink-muted">
        <span>Last success: {when(c.last_success_at)}</span><span>Last sync: {when(c.last_sync_at)}</span>
        {c.next_sync_at && live && <span>Next sync: {when(c.next_sync_at)}</span>}
        {c.token_expires_at && <span>Token expires: {when(c.token_expires_at)}</span>}
        {c.consecutive_failures > 0 && <span className="text-status-failed">{c.consecutive_failures} failed attempt(s)</span>}
      </div>
      {(c.checks ?? []).length > 0 && (
        <ul className="mt-1 flex flex-wrap gap-x-3 text-[11px]">
          {(c.checks ?? []).map((k) => <li key={k.check} title={k.detail} className={k.passed ? 'text-status-ok' : k.required ? 'text-status-failed' : 'text-status-degraded'}>
            {k.passed ? '✓' : '✗'} {k.check}{!k.required && ' (optional)'}</li>)}
        </ul>
      )}
      <Err e={verify.error || sync.error || refresh.error || disconnect.error} />
      {confirm && (
        <div role="dialog" aria-label="Confirm disconnect" className="mt-2 space-y-1 rounded-card border border-status-failed bg-status-failed-bg p-2">
          <div>Disconnecting revokes Dristik's access at {c.provider_label}, deletes the stored credentials and stops syncing.</div>
          <label className="flex items-center gap-1"><input type="checkbox" checked={purge} onChange={(e) => setPurge(e.target.checked)} />
            Also delete data already synchronised from this connection</label>
          <div className="flex gap-2">
            <button type="button" className={primary} onClick={() => { disconnect.mutate({ cid: c.connection_id, purge }); setConfirm(false); }}>Disconnect</button>
            <button type="button" className={btn} onClick={() => setConfirm(false)}>Cancel</button>
          </div>
        </div>
      )}
    </div>
  );
}

// ------------------------------------------------------------------------------ Connection setup, credentials and dataset selection
export function SetupView({ ov, pid, go, focus }: { ov: Ov; pid?: string; go: Go; focus: string | null }) {
  if (!ov.data) return <Loading q={ov} />;
  const providers = ov.data.providers;
  const p = providers.find((x) => x.key === focus) ?? providers[0];
  return (
    <div className="grid gap-4 md:grid-cols-[220px_1fr]">
      <nav aria-label="Providers" className="space-y-1">
        {providers.map((x) => (
          <button key={x.key} type="button" onClick={() => go('setup', { provider: x.key })}
            className={`block w-full rounded-control px-2 py-1 text-left text-[12px] ${x.key === p?.key ? 'bg-elevated font-medium' : 'hover:bg-elevated'}`}>{x.label}</button>
        ))}
      </nav>
      {p ? <ProviderSetup key={p.key} p={p} ov={ov.data} pid={pid} /> : <Empty>No providers are available.</Empty>}
    </div>
  );
}

function ProviderSetup({ p, ov, pid }: { p: Provider; ov: Overview; pid?: string }) {
  const [scope, setScope] = useState<'project' | 'org'>(p.category === 'collaboration' ? 'org' : 'project');
  const [fields, setFields] = useState<Record<string, string>>({});
  const [sandbox, setSandbox] = useState(false);
  const reconnect = new URLSearchParams(window.location.search).get('reconnect') ?? undefined;
  const start = useAct(actions.oauthStart);
  const creds = useAct(actions.credentials);
  const projectId = scope === 'project' ? pid ?? null : null;
  const conns = ov.connections.filter((c) => c.provider === p.key);
  const begin = () => start.mutate({ provider: p.key, project_id: projectId, settings: p.key === 'salesforce' ? { sandbox } : {}, reconnect },
    { onSuccess: (r) => { window.location.assign(r.authorize_url); } });
  return (
    <div className="space-y-4">
      <Card title={`Connect ${p.label}`}>
        <div className="space-y-3 text-[12px]">
          <p>{p.description}</p>
          <div>
            <div className="font-medium">What Dristik verifies before marking it operational</div>
            <ul className="list-disc pl-5">{p.operations.map((o) => <li key={o.operation}><b>{o.operation.replace(/_/g, ' ')}</b>: {o.description}</li>)}</ul>
          </div>
          {p.category !== 'collaboration' && (
            <label>Data belongs to <select aria-label="Connection scope" className={sel} value={scope} onChange={(e) => setScope(e.target.value as 'project' | 'org')}>
              <option value="project" disabled={!pid}>the active project</option><option value="org">the whole organisation</option></select></label>
          )}
          {p.key === 'salesforce' && <label className="ml-3 inline-flex items-center gap-1"><input type="checkbox" checked={sandbox} onChange={(e) => setSandbox(e.target.checked)} /> Sandbox org</label>}
          {p.auth_types.includes('oauth') && (
            <div className="space-y-1 rounded-card border border-line-subtle p-2">
              <div className="font-medium">Sign in with {p.label} (OAuth 2.0)</div>
              {p.oauth_configured
                ? <button type="button" className={primary} disabled={start.isPending} onClick={begin}>{reconnect ? 'Reconnect' : 'Sign in'} with {p.label}</button>
                : <div className="text-status-degraded">Sign-in is not configured on this server. An administrator must create a {p.label} app with the redirect URI
                  {' '}<Code>{ov.oauth_redirect_uri}</Code> and set {p.oauth_env.map((e) => <Code key={e}>{e}</Code>)}.</div>}
              {p.oauth_configured && <div className="text-ink-muted">Redirect URI registered with {p.label}: <Code>{ov.oauth_redirect_uri}</Code></div>}
              <Err e={start.error} />
            </div>
          )}
          {p.credential_fields.length > 0 && (
            <form className="space-y-2 rounded-card border border-line-subtle p-2" onSubmit={(e) => {
              e.preventDefault();
              creds.mutate({ provider: p.key, project_id: projectId, fields, connection_id: reconnect });
            }}>
              <div className="font-medium">Or connect with credentials</div>
              {p.credential_fields.map((f) => (
                <label key={f.key} className="block">{f.label}{f.required && ' *'}
                  <input className={input} type={f.secret ? 'password' : 'text'} autoComplete="off" aria-label={f.label} value={fields[f.key] ?? ''}
                    onChange={(e) => setFields({ ...fields, [f.key]: e.target.value })} />
                  {f.help && <span className="text-[11px] text-ink-muted">{f.help}</span>}
                </label>
              ))}
              <button type="submit" className={primary} disabled={creds.isPending}>Save and verify</button>
              <div className="text-[11px] text-ink-muted">Credentials are encrypted for your organisation. Saving does not make the connection operational: Dristik first signs in,
                checks each permission and reads a sample.</div>
              {creds.data && <div role="status">Result: <StatusPill status={creds.data.connection.status} /> {creds.data.connection.status_reason}</div>}
              <Err e={creds.error} />
            </form>
          )}
        </div>
      </Card>
      {conns.filter((c) => c.status !== 'DISCONNECTED').map((c) => <ConnectionSettings key={c.connection_id} c={c} />)}
    </div>
  );
}

function ConnectionSettings({ c }: { c: Connection }) {
  const upd = useAct(actions.update);
  const disc = (c.discovery ?? {}) as Record<string, unknown>;
  const s = (c.settings ?? {}) as Record<string, unknown>;
  const [draft, setDraft] = useState<Record<string, unknown>>({});
  const [interval, setInterval_] = useState(String(c.sync_interval_minutes ?? ''));
  const val = (k: string) => String(draft[k] ?? s[k] ?? '');
  const set = (k: string, v: unknown) => setDraft({ ...draft, [k]: v });
  const suites = (disc.report_suites as { rsid: string; name: string }[] | undefined) ?? [];
  const ops = (disc.operations as Record<string, { verified: boolean; detail: string }> | undefined) ?? null;
  return (
    <Card title={`Dataset selection and sync: ${c.label || c.provider_label}`}>
      <div className="space-y-2 text-[12px]">
        <div>Status <StatusPill status={c.status} /> — {c.status_reason}</div>
        {c.provider === 'adobe_analytics' && (
          <div className="grid gap-2 md:grid-cols-3">
            <label>Report suite<select aria-label="Report suite" className={`${sel} block w-full`} value={val('rsid')} onChange={(e) => set('rsid', e.target.value)}>
              <option value="">Choose…</option>{suites.map((r) => <option key={r.rsid} value={r.rsid}>{r.name} ({r.rsid})</option>)}</select></label>
            <label>Conversion metric<input className={input} aria-label="Conversion metric" placeholder="metrics/orders" value={val('conversion_metric')}
              onChange={(e) => set('conversion_metric', e.target.value)} /></label>
            <label>History to import (days)<input className={input} type="number" min={1} max={730} aria-label="History days" value={val('history_days')}
              onChange={(e) => set('history_days', Number(e.target.value))} /></label>
          </div>
        )}
        {c.provider === 'salesforce' && (
          <div className="grid gap-2 md:grid-cols-2">
            {(['lead_landing_page_field', 'lead_referrer_field', 'contact_landing_page_field', 'contact_referrer_field'] as const).map((k) => (
              <label key={k}>{k.replace(/_/g, ' ')}<input className={input} aria-label={k} placeholder="Custom_Field__c" value={val(k)} onChange={(e) => set(k, e.target.value)} /></label>
            ))}
          </div>
        )}
        {ops && (
          <table className="w-full text-[11px]"><thead><tr><Th>Operation</Th><Th>Verified</Th><Th>Detail</Th></tr></thead>
            <tbody>{Object.entries(ops).map(([k, o]) => <tr key={k}><Td>{k.replace(/_/g, ' ')}</Td><Td>{o.verified ? '✓ Yes' : '✗ No'}</Td><Td>{o.detail}</Td></tr>)}</tbody></table>
        )}
        <label>Sync every (minutes)<input className={`${input} w-32`} type="number" min={15} max={10080} aria-label="Sync interval" value={interval}
          onChange={(e) => setInterval_(e.target.value)} /></label>
        <div><button type="button" className={primary} disabled={upd.isPending} onClick={() => upd.mutate({ cid: c.connection_id,
          settings: Object.keys(draft).length ? draft : undefined, sync_interval_minutes: interval ? Number(interval) : undefined })}>Save and re-verify</button></div>
        <Err e={upd.error} />
      </div>
    </Card>
  );
}

// ------------------------------------------------------------------------------ Sync status and refresh history
export function SyncView({ ov, focus }: { ov: Ov; focus: string | null }) {
  const [cid, setCid] = useState<string>(focus ?? '');
  const runs = useRuns(cid || undefined);
  const conns = ov.data?.connections ?? [];
  const c = conns.find((x) => x.connection_id === cid);
  return (
    <div className="space-y-4">
      <label className="text-[12px]">Connection <select aria-label="Connection" className={sel} value={cid} onChange={(e) => setCid(e.target.value)}>
        <option value="">All connections</option>{conns.map((x) => <option key={x.connection_id} value={x.connection_id}>{x.label || x.provider_label}</option>)}</select></label>
      {c && <ConnectionRow c={c} go={() => undefined} />}
      <Card title="Sync and refresh history">
        {!runs.data ? <Loading q={runs} /> : runs.data.runs.length === 0 ? <Empty>No syncs have run yet.</Empty> : (
          <table className="w-full text-[11px]">
            <thead><tr><Th>Started</Th><Th>Connection</Th><Th>Kind</Th><Th>Trigger</Th><Th>Status</Th><Th>Records</Th><Th>Detail</Th></tr></thead>
            <tbody>{runs.data.runs.map((r) => (
              <tr key={r.run_id}>
                <Td>{when(r.started_at)}</Td><Td>{conns.find((x) => x.connection_id === r.connection_id)?.provider_label ?? r.connection_id}</Td><Td>{r.kind}</Td>
                <Td>{r.trigger}</Td><Td><span className={r.status === 'failed' ? 'text-status-failed' : r.status === 'succeeded' ? 'text-status-ok' : ''}>{r.status}</span>
                  {r.attempt > 1 && ` (attempt ${r.attempt})`}</Td>
                <Td>{r.records_stored ?? '—'}{r.by_entity && <div className="text-ink-muted">{Object.entries(r.by_entity).map(([k, v]) => `${k}: ${v}`).join(', ')}</div>}</Td>
                <Td>{r.error}{r.rate_limited ? ' Rate-limited by the provider.' : ''}{r.retry_at && ` Retry ${when(r.retry_at)}.`}</Td>
              </tr>
            ))}</tbody>
          </table>
        )}
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------ Alerts (Slack) and tasks (monday.com)
export function AlertsView({ ov, pid }: { ov: Ov; pid?: string }) {
  const subs = useSubscriptions();
  const deliveries = useDeliveries();
  const alerts = useAlerts();
  const tasks = useTasks();
  const slack = (ov.data?.connections ?? []).filter((c) => c.provider === 'slack' && (c.status === 'OPERATIONAL' || c.status === 'DEGRADED'));
  const monday = (ov.data?.connections ?? []).filter((c) => c.provider === 'monday' && (c.status === 'OPERATIONAL' || c.status === 'DEGRADED'));
  const toggle = useAct(actions.toggleSub);
  const del = useAct(actions.deleteSub);
  const test = useAct(actions.testSub);
  const [taskFor, setTaskFor] = useState<{ kind: string; id: string; title: string; link?: string } | null>(null);
  const events = subs.data?.events ?? {};
  return (
    <div className="space-y-4">
      {!pid ? <Empty>Select a project to set up alerts.</Empty> : slack.length === 0
        ? <Empty>Connect Slack (Connection Setup) to send alerts, approvals and scheduled reports to a channel.</Empty>
        : <SubscribeForm pid={pid} slack={slack} events={events} />}
      <Card title="Alert subscriptions">
        {!subs.data ? <Loading q={subs} /> : subs.data.subscriptions.length === 0 ? <Empty>No subscriptions yet.</Empty> : (
          <table className="w-full text-[11px]"><thead><tr><Th>Channel</Th><Th>Events</Th><Th>Report</Th><Th>Enabled</Th><Th /></tr></thead>
            <tbody>{subs.data.subscriptions.map((s) => (
              <tr key={s.subscription_id}>
                <Td>#{s.channel_name ?? s.channel_id}</Td><Td>{s.events.map((e) => events[e] ?? e).join(', ') || '—'}</Td>
                <Td>{s.report_schedule ? `${s.report_schedule} (last ${when(s.last_report_at)})` : '—'}</Td>
                <Td><input type="checkbox" aria-label={`Enable ${s.channel_name ?? s.channel_id}`} checked={!!s.enabled}
                  onChange={(e) => toggle.mutate({ id: s.subscription_id, enabled: e.target.checked })} /></Td>
                <Td><button type="button" className={btn} onClick={() => test.mutate(s.subscription_id)}>Send test</button>{' '}
                  <button type="button" className={btn} onClick={() => del.mutate(s.subscription_id)}>Delete</button></Td>
              </tr>
            ))}</tbody></table>
        )}
        {test.data && <div role="status" className="text-[12px]">{test.data.delivered ? 'Test message delivered.' : `Not delivered: ${test.data.error ?? test.data.status}`}</div>}
        <Err e={test.error || toggle.error || del.error} />
      </Card>
      <Card title="Recent alerts">
        {!alerts.data ? <Loading q={alerts} /> : alerts.data.alerts.length === 0 ? <Empty>No alerts have fired.</Empty> : (
          <table className="w-full text-[11px]"><thead><tr><Th>When</Th><Th>Event</Th><Th>Alert</Th><Th /></tr></thead>
            <tbody>{alerts.data.alerts.map((a) => (
              <tr key={a.alert_id}><Td>{when(a.created_at)}</Td><Td>{events[a.event] ?? a.event}</Td><Td>{a.title}</Td>
                <Td>{monday.length > 0 && <button type="button" className={btn} onClick={() => setTaskFor({ kind: 'alert', id: a.alert_id, title: a.title,
                  link: typeof a.detail.link === 'string' ? a.detail.link : undefined })}>Create monday.com task</button>}</Td></tr>
            ))}</tbody></table>
        )}
      </Card>
      {taskFor && pid && monday[0] && <TaskForm pid={pid} conns={monday} source={taskFor} onDone={() => setTaskFor(null)} />}
      <Card title="Slack deliveries">
        {!deliveries.data ? <Loading q={deliveries} /> : deliveries.data.deliveries.length === 0 ? <Empty>Nothing has been sent.</Empty> : (
          <table className="w-full text-[11px]"><thead><tr><Th>Queued</Th><Th>Channel</Th><Th>Kind</Th><Th>Status</Th><Th>Attempts</Th><Th>Error</Th></tr></thead>
            <tbody>{deliveries.data.deliveries.map((d) => (
              <tr key={d.delivery_id}><Td>{when(d.created_at)}</Td><Td>#{d.channel_name ?? d.target}</Td><Td>{d.kind}</Td>
                <Td className={d.status === 'failed' ? 'text-status-failed' : ''}>{d.status}{d.status === 'delivered' && ` ${when(d.delivered_at)}`}</Td><Td>{d.attempts}</Td><Td>{d.error}</Td></tr>
            ))}</tbody></table>
        )}
      </Card>
      <TasksCard tasks={tasks} />
    </div>
  );
}

function SubscribeForm({ pid, slack, events }: { pid: string; slack: Connection[]; events: Record<string, string> }) {
  const [cid, setCid] = useState(slack[0]?.connection_id ?? '');
  const conn = slack.find((c) => c.connection_id === cid);
  const channels = ((conn?.discovery ?? {}).channels as { id: string; name: string; is_private?: boolean }[] | undefined) ?? [];
  const [channel, setChannel] = useState('');
  const [picked, setPicked] = useState<string[]>(['ai_visibility_dropped', 'factcheck_contradiction', 'workflow_failed']);
  const [drop, setDrop] = useState(10);
  const [schedule, setSchedule] = useState('');
  const [report, setReport] = useState('');
  const reports = useReports(pid);
  const sub = useAct(actions.subscribe);
  return (
    <Card title="Send alerts to Slack">
      <form className="space-y-2 text-[12px]" onSubmit={(e) => {
        e.preventDefault();
        sub.mutate({ project_id: pid, connection_id: cid, channel_id: channel, events: picked, thresholds: { visibility_drop_pts: drop },
          report_schedule: schedule || null, report_id: schedule ? report : null });
      }}>
        <div className="flex flex-wrap gap-2">
          <select aria-label="Slack workspace" className={sel} value={cid} onChange={(e) => setCid(e.target.value)}>
            {slack.map((c) => <option key={c.connection_id} value={c.connection_id}>{String(c.account?.name ?? c.label)}</option>)}</select>
          <select aria-label="Channel" className={sel} value={channel} onChange={(e) => setChannel(e.target.value)}>
            <option value="">Choose a channel…</option>{channels.map((ch) => <option key={ch.id} value={ch.id}>#{ch.name}{ch.is_private ? ' (private)' : ''}</option>)}</select>
        </div>
        <fieldset className="flex flex-wrap gap-3"><legend className="font-medium">Events</legend>
          {Object.entries(events).map(([k, label]) => (
            <label key={k} className="flex items-center gap-1"><input type="checkbox" checked={picked.includes(k)}
              onChange={(e) => setPicked(e.target.checked ? [...picked, k] : picked.filter((x) => x !== k))} />{label}</label>
          ))}
        </fieldset>
        <label>Alert when AI visibility drops by at least <input type="number" aria-label="Visibility drop threshold" className={`${input} inline w-16`} min={1} max={100}
          value={drop} onChange={(e) => setDrop(Number(e.target.value))} /> points (week over week)</label>
        <div className="flex flex-wrap items-center gap-2">Scheduled report
          <select aria-label="Report schedule" className={sel} value={schedule} onChange={(e) => setSchedule(e.target.value)}>
            <option value="">None</option><option value="daily">Daily</option><option value="weekly">Weekly</option></select>
          {schedule && <select aria-label="Report" className={sel} value={report} onChange={(e) => setReport(e.target.value)}>
            <option value="">Choose a saved BI report…</option>{(reports.data ?? []).map((r) => <option key={r.report_id} value={r.report_id}>{r.title}</option>)}</select>}
        </div>
        <button type="submit" className={primary} disabled={!channel || sub.isPending}>Subscribe channel</button>
        {sub.isSuccess && <span role="status" className="ml-2">Subscribed.</span>}
        <Err e={sub.error} />
      </form>
    </Card>
  );
}

function TaskForm({ pid, conns, source, onDone }: { pid: string; conns: Connection[]; source: { kind: string; id: string; title: string; link?: string }; onDone: () => void }) {
  const [cid, setCid] = useState(conns[0]?.connection_id ?? '');
  const boards = useBoards(cid);
  const [board, setBoard] = useState('');
  const [group, setGroup] = useState('');
  const [title, setTitle] = useState(source.title);
  const [assignee, setAssignee] = useState('');
  const [due, setDue] = useState('');
  const create = useAct(actions.createTask);
  const b = boards.data?.boards.find((x) => x.id === board);
  return (
    <Card title="Create a monday.com task">
      <form className="space-y-2 text-[12px]" onSubmit={(e) => {
        e.preventDefault();
        create.mutate({ connection_id: cid, project_id: pid, board_id: board, group_id: group || null, title, source_kind: source.kind, source_id: source.id,
          assignee_id: assignee || null, due_date: due || null, link: source.link ?? null, status: 'Working on it' });
      }}>
        <div className="flex flex-wrap gap-2">
          <select aria-label="monday.com account" className={sel} value={cid} onChange={(e) => setCid(e.target.value)}>
            {conns.map((c) => <option key={c.connection_id} value={c.connection_id}>{String(c.account?.name ?? c.label)}</option>)}</select>
          <select aria-label="Board" className={sel} value={board} onChange={(e) => setBoard(e.target.value)}>
            <option value="">Board…</option>{(boards.data?.boards ?? []).map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</select>
          {b && <select aria-label="Group" className={sel} value={group} onChange={(e) => setGroup(e.target.value)}>
            <option value="">Top group</option>{b.groups.map((g) => <option key={g.id} value={g.id}>{g.title}</option>)}</select>}
          <select aria-label="Assignee" className={sel} value={assignee} onChange={(e) => setAssignee(e.target.value)}>
            <option value="">Unassigned</option>{(boards.data?.users ?? []).map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}</select>
          <input aria-label="Due date" type="date" className={sel} value={due} onChange={(e) => setDue(e.target.value)} />
        </div>
        <input aria-label="Task title" className={input} maxLength={255} value={title} onChange={(e) => setTitle(e.target.value)} />
        {b && Object.entries(b.mapping).some(([, v]) => v === null) && (
          <div className="text-[11px] text-status-degraded">This board has no {Object.entries(b.mapping).filter(([, v]) => v === null).map(([k]) => k).join(', ')} column; those values will not be set.</div>
        )}
        <div className="flex gap-2"><button type="submit" className={primary} disabled={!board || create.isPending}>Create task</button>
          <button type="button" className={btn} onClick={onDone}>Close</button></div>
        {create.data && <div role="status">{create.data.task.created ? `Created item ${create.data.task.item_id}.` : 'A task already exists for this item.'}</div>}
        <Err e={create.error} />
      </form>
    </Card>
  );
}

function TasksCard({ tasks }: { tasks: ReturnType<typeof useTasks> }) {
  const upd = useAct(actions.updateTask);
  return (
    <Card title="monday.com tasks">
      {!tasks.data ? <Loading q={tasks} /> : tasks.data.tasks.length === 0 ? <Empty>No tasks have been created from Dristik.</Empty> : (
        <table className="w-full text-[11px]"><thead><tr><Th>Task</Th><Th>From</Th><Th>Status</Th><Th>Due</Th><Th>Synced</Th></tr></thead>
          <tbody>{tasks.data.tasks.map((t) => (
            <tr key={t.link_id}><Td>{t.title} <span className="text-ink-muted">#{t.item_id}</span></Td><Td>{t.source_kind.replace(/_/g, ' ')}</Td>
              <Td><select aria-label={`Status of ${t.title}`} className={sel} value={t.status ?? ''} onChange={(e) => upd.mutate({ id: t.link_id, status: e.target.value })}>
                {['', 'Working on it', 'Stuck', 'Done'].map((s) => <option key={s} value={s}>{s || '—'}</option>)}</select></Td>
              <Td>{t.due_date ?? '—'}</Td><Td>{when(t.last_synced_at)}</Td></tr>
          ))}</tbody></table>
      )}
      <Err e={upd.error} />
    </Card>
  );
}

// ------------------------------------------------------------------------------ BI integrations and export logs
export function BiView({ pid }: { pid?: string }) {
  const bi = useBi();
  const log = useExportLog();
  const attr = useAttribution(pid);
  if (!bi.data) return <Loading q={bi} />;
  const d = bi.data;
  const odata = pid ? d.odata.replace('{project_id}', pid) : d.odata;
  return (
    <div className="space-y-4">
      <Card title="Connect a BI tool">
        <div className="space-y-3 text-[12px]">
          <p>All tools read the same versioned datasets (schema v1) with a Dristik API key that has the <Code>bi:read</Code> scope (create one under Credentials & Permissions).
            Ranges cover at most {d.limits.max_days} days per request; dates are UTC days.</p>
          <div>
            <div className="font-medium">Looker Studio — Community Connector</div>
            <div>{d.tools.looker_studio?.type}. Download the source and follow the README:{' '}
              {d.looker_files.map((f) => <a key={f} className="mr-2 text-accent hover:underline" href={`${API_BASE}/integrations-center/bi/looker-connector/${f}`}>{f}</a>)}</div>
          </div>
          <div>
            <div className="font-medium">Power BI</div>
            <div>Get Data → OData feed → <Code>{odata}</Code>. Authentication: Basic, any user name, the API key as password. {d.tools.power_bi?.incremental_refresh}</div>
          </div>
          <div>
            <div className="font-medium">Tableau</div>
            <div>Connect → OData → <Code>{odata}</Code>, user name and password (the API key as password). {d.tools.tableau?.type}</div>
          </div>
          <div>
            <div className="font-medium">REST</div>
            <div><Code>{d.rest}/projects/{'{project_id}'}/datasets/{'{dataset}'}/rows?start=YYYY-MM-DD&amp;end=YYYY-MM-DD&amp;page_size=1000</Code> with
              {' '}<Code>Authorization: Bearer dak_…</Code>; follow <Code>next_page_token</Code>. ETags allow cheap refresh checks.</div>
          </div>
        </div>
      </Card>
      <Card title="Datasets (schema v1)">
        <table className="w-full text-[11px]"><thead><tr><Th>Dataset</Th><Th>Group</Th><Th>Description</Th><Th>Access</Th></tr></thead>
          <tbody>{d.datasets.map((x) => <tr key={x.key}><Td><b>{x.label}</b> <span className="text-ink-muted">{x.key}</span></Td><Td>{x.group}</Td><Td>{x.description}</Td>
            <Td>{x.sensitive ? 'Revenue roles only' : 'All roles'}</Td></tr>)}</tbody></table>
      </Card>
      {pid && (
        <Card title="CRM attribution (first touch, last 90 days)">
          {!attr.data ? <Loading q={attr} /> : attr.data.status !== 'MEASURED' ? <Empty>{attr.data.reason ?? 'No CRM data yet.'}</Empty> : (
            <div className="space-y-2">
              <table className="w-full text-[11px]"><thead><tr><Th>Channel</Th><Th>Leads</Th><Th>Won deals</Th><Th>Revenue</Th></tr></thead>
                <tbody>{attr.data.by_channel.map((r) => <tr key={r.channel}><Td>{r.channel}</Td><Td>{r.leads}</Td><Td>{r.won_deals}</Td>
                  <Td>{r.revenue.toLocaleString()}</Td></tr>)}</tbody></table>
              {attr.data.notes.map((n) => <div key={n} className="text-[11px] text-status-degraded">{n}</div>)}
            </div>
          )}
        </Card>
      )}
      <Card title="Export logs">
        {!log.data ? <Loading q={log} /> : log.data.exports.length === 0 ? <Empty>No BI tool has read data yet.</Empty> : (
          <table className="w-full text-[11px]"><thead><tr><Th>When</Th><Th>Credential</Th><Th>Client</Th><Th>Protocol</Th><Th>Dataset</Th><Th>Status</Th><Th>Rows</Th><Th>Error</Th></tr></thead>
            <tbody>{log.data.exports.map((x) => (
              <tr key={x.log_id}><Td>{when(x.created_at)}</Td><Td>{x.token_name ?? 'Signed-in user'} {x.token_prefix && <span className="text-ink-muted">{x.token_prefix}…</span>}</Td>
                <Td>{x.client}</Td><Td>{x.protocol}</Td><Td>{x.dataset}</Td><Td className={x.status >= 400 ? 'text-status-failed' : ''}>{x.status}</Td><Td>{x.rows}</Td><Td>{x.error}</Td></tr>
            ))}</tbody></table>
        )}
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------ MCP settings and connected clients
export function McpView() {
  const m = useMcp();
  const grants = useGrants();
  const revoke = useAct(actions.revokeGrant);
  if (!m.data) return <Loading q={m} />;
  const d = m.data;
  return (
    <div className="space-y-4">
      <Card title="MCP server (read-only)">
        <div className="space-y-2 text-[12px]">
          <div>Endpoint: <Code>{d.endpoint}</Code> · protocol {d.protocol} · {d.transport}</div>
          <div>Authentication: {d.auth.methods.join('; ')}. Metadata: <Code>{d.auth.oauth_metadata}</Code></div>
          <div className="text-ink-muted">The organisation is always taken from the credential. Tools never write, start work or send anything, and report a real
            &quot;not connected&quot; or &quot;not measured&quot; status instead of estimates.</div>
          {Object.entries(d.clients).map(([name, cfg]) => (
            <details key={name}><summary className="cursor-pointer font-medium">{name.replace(/_/g, ' ')}</summary>
              <pre className="overflow-x-auto rounded bg-elevated p-2 text-[11px]">{JSON.stringify(cfg, null, 2)}</pre></details>
          ))}
        </div>
      </Card>
      <Card title={`Tools (${d.tools.length})`}>
        <ul className="space-y-1 text-[12px]">{d.tools.map((t) => <li key={t.name}><Code>{t.name}</Code> {t.description}</li>)}</ul>
      </Card>
      <Card title="Resources">
        <ul className="space-y-1 text-[12px]">{d.resources.map((r) => <li key={r.uriTemplate}><b>{r.name}</b> <Code>{r.uriTemplate}</Code> {r.description}</li>)}</ul>
      </Card>
      <Card title="Connected clients">
        {!grants.data ? <Loading q={grants} /> : grants.data.clients.length === 0 ? <Empty>No AI client has signed in with OAuth yet.</Empty> : (
          <table className="w-full text-[11px]"><thead><tr><Th>Client</Th><Th>Authorised by</Th><Th>Scopes</Th><Th>Projects</Th><Th>Last used</Th><Th>Uses</Th><Th /></tr></thead>
            <tbody>{grants.data.clients.map((g) => (
              <tr key={g.family_id}><Td>{g.client_name ?? g.client_id}</Td><Td>{g.email}</Td><Td>{g.scopes.join(' ')}</Td><Td>{g.project_ids.length ? g.project_ids.length : 'All'}</Td>
                <Td>{when(g.last_used_at)}</Td><Td>{g.uses}</Td>
                <Td>{g.active ? <button type="button" className={btn} onClick={() => revoke.mutate(g.family_id)}>Revoke access</button> : 'Revoked or expired'}</Td></tr>
            ))}</tbody></table>
        )}
        <Err e={revoke.error} />
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------ credentials (API keys, OAuth clients) and permissions
export function PermissionsView({ pid }: { pid?: string }) {
  const keys = useKeys();
  const clients = useClients();
  const create = useAct(actions.createKey);
  const revoke = useAct(actions.revokeKey);
  const mkClient = useAct(actions.createClient);
  const disable = useAct(actions.disableClient);
  const [name, setName] = useState('');
  const [scopes, setScopes] = useState<string[]>(['bi:read']);
  const [onlyProject, setOnlyProject] = useState(true);
  const [role, setRole] = useState('');
  const [days, setDays] = useState(90);
  const [rate, setRate] = useState(120);
  const [cname, setCname] = useState('');
  const [uri, setUri] = useState('');
  const [cscope, setCscope] = useState('bi:read');
  const created: ApiKey | undefined = create.data;
  const newClient: OAuthClient | undefined = mkClient.data;
  return (
    <div className="space-y-4">
      <Card title="Create an API key">
        <form className="space-y-2 text-[12px]" onSubmit={(e) => {
          e.preventDefault();
          create.mutate({ name, scopes, project_ids: onlyProject && pid ? [pid] : [], role: role || undefined, expires_days: days, rate_per_minute: rate, daily_rows: 1_000_000 });
        }}>
          <input aria-label="Key name" className={input} placeholder="Name it after the tool, e.g. Power BI finance workspace" value={name} onChange={(e) => setName(e.target.value)} />
          <fieldset className="flex gap-3"><legend className="font-medium">Scopes</legend>
            {(keys.data?.scopes ?? ['bi:read', 'mcp:read']).map((s) => (
              <label key={s} className="flex items-center gap-1"><input type="checkbox" checked={scopes.includes(s)}
                onChange={(e) => setScopes(e.target.checked ? [...scopes, s] : scopes.filter((x) => x !== s))} />{s}</label>
            ))}
          </fieldset>
          <div className="flex flex-wrap items-center gap-3">
            <label className="flex items-center gap-1"><input type="checkbox" checked={onlyProject} disabled={!pid} onChange={(e) => setOnlyProject(e.target.checked)} />
              Only the active project</label>
            <label>Role ceiling <select aria-label="Role ceiling" className={sel} value={role} onChange={(e) => setRole(e.target.value)}>
              <option value="">Same as mine</option>{['viewer', 'analyst', 'admin'].map((r) => <option key={r} value={r}>{r}</option>)}</select></label>
            <label>Expires in <input aria-label="Expiry days" type="number" min={1} max={365} className={`${input} inline w-16`} value={days}
              onChange={(e) => setDays(Number(e.target.value))} /> days</label>
            <label>Limit <input aria-label="Requests per minute" type="number" min={10} max={600} className={`${input} inline w-16`} value={rate}
              onChange={(e) => setRate(Number(e.target.value))} /> requests/minute</label>
          </div>
          <button type="submit" className={primary} disabled={!name.trim() || scopes.length === 0 || create.isPending}>Create key</button>
          <Err e={create.error} />
        </form>
        {created?.token && <Secret label={`API key “${created.name}”`} value={created.token} />}
      </Card>
      <Card title="API keys">
        {!keys.data ? <Loading q={keys} /> : keys.data.keys.length === 0 ? <Empty>No keys.</Empty> : (
          <table className="w-full text-[11px]"><thead><tr><Th>Name</Th><Th>Key</Th><Th>Scopes</Th><Th>Projects</Th><Th>Role</Th><Th>Expires</Th><Th>Last used</Th><Th /></tr></thead>
            <tbody>{keys.data.keys.map((k) => (
              <tr key={k.token_id}><Td>{k.name}</Td><Td><Code>{k.prefix}…</Code></Td><Td>{k.scopes.join(' ')}</Td><Td>{k.project_ids.length || 'All'}</Td><Td>{k.role}</Td>
                <Td>{when(k.expires_at)}</Td><Td>{when(k.last_used_at)}{k.last_ip && ` from ${k.last_ip}`}</Td>
                <Td>{k.revoked_at ? `Revoked ${when(k.revoked_at)}` : <button type="button" className={btn} onClick={() => revoke.mutate(k.token_id)}>Revoke</button>}</Td></tr>
            ))}</tbody></table>
        )}
        <Err e={revoke.error} />
      </Card>
      <Card title="OAuth clients (for Looker Studio OAuth or your own apps)">
        <form className="flex flex-wrap items-end gap-2 text-[12px]" onSubmit={(e) => {
          e.preventDefault();
          mkClient.mutate({ client_name: cname, redirect_uris: [uri], scope: cscope });
        }}>
          <input aria-label="Client name" className={`${input} w-48`} placeholder="Client name" value={cname} onChange={(e) => setCname(e.target.value)} />
          <input aria-label="Redirect URI" className={`${input} w-80`} placeholder="https://script.google.com/macros/d/…/usercallback" value={uri} onChange={(e) => setUri(e.target.value)} />
          <select aria-label="Client scope" className={sel} value={cscope} onChange={(e) => setCscope(e.target.value)}><option>bi:read</option><option>mcp:read</option></select>
          <button type="submit" className={primary} disabled={!cname || !uri || mkClient.isPending}>Create client</button>
        </form>
        <Err e={mkClient.error} />
        {newClient?.client_secret && <Secret label={`Client secret for ${newClient.client_id}`} value={newClient.client_secret} />}
        {clients.data && clients.data.clients.length > 0 && (
          <table className="mt-2 w-full text-[11px]"><thead><tr><Th>Name</Th><Th>Client ID</Th><Th>Redirect URIs</Th><Th>Scopes</Th><Th /></tr></thead>
            <tbody>{clients.data.clients.map((c) => (
              <tr key={c.client_id}><Td>{c.name}</Td><Td><Code>{c.client_id}</Code></Td><Td>{c.redirect_uris.join(', ')}</Td><Td>{c.scopes.join(' ')}</Td>
                <Td>{c.disabled_at ? 'Disabled' : <button type="button" className={btn} onClick={() => disable.mutate(c.client_id)}>Disable</button>}</Td></tr>
            ))}</tbody></table>
        )}
      </Card>
      <Card title="Permission model">
        <ul className="list-disc space-y-1 pl-5 text-[12px]">
          <li>Owners and admins connect providers, manage credentials, keys and clients, and revoke access. Analysts and viewers can see status and history.</li>
          <li>A key or OAuth grant can never exceed the role of the person who created it, and stops working when that person leaves the organisation.</li>
          <li>Revenue and conversion datasets are readable only by roles allowed in BI settings, through every channel (Explorer, feeds and MCP).</li>
          <li>Scopes: <Code>bi:read</Code> for BI feeds, <Code>mcp:read</Code> for MCP. Both are read-only.</li>
        </ul>
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------ security logs
export function SecurityView() {
  const [cat, setCat] = useState('');
  const log = useSecurityLog(cat || undefined);
  return (
    <Card title="Security log" actions={
      <select aria-label="Category" className={sel} value={cat} onChange={(e) => setCat(e.target.value)}>
        <option value="">All events</option>{['credential', 'connection', 'access', 'client', 'mcp', 'notification', 'task'].map((c) => <option key={c} value={c}>{c}</option>)}
      </select>}>
      {!log.data ? <Loading q={log} /> : log.data.events.length === 0 ? <Empty>No events.</Empty> : (
        <table className="w-full text-[11px]"><thead><tr><Th>When</Th><Th>Category</Th><Th>Action</Th><Th>Actor</Th><Th>Subject</Th><Th>Outcome</Th><Th>IP</Th></tr></thead>
          <tbody>{log.data.events.map((e) => (
            <tr key={e.event_id}><Td>{when(e.created_at)}</Td><Td>{e.category}</Td><Td>{e.action}</Td><Td>{e.actor}</Td><Td>{e.subject}</Td>
              <Td className={e.outcome !== 'ok' ? 'text-status-failed' : ''}>{e.outcome}</Td><Td>{e.ip}</Td></tr>
          ))}</tbody></table>
      )}
    </Card>
  );
}

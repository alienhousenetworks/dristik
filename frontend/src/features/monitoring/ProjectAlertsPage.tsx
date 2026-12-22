import { useMemo, useState } from 'react';
import { ScopedToolsPanel } from '@/features/explore/ScopedToolsPanel';
import { useNavigate } from '@/lib/projectRouting';
import { BellRing, Check, RefreshCw } from 'lucide-react';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { relativeTime } from '@/components/measurement/types';
import { cn } from '@/lib/cn';
import { useActiveProject } from '@/stores/projectStore';
import {
  useAcknowledgeAlert,
  useEvaluateAlerts,
  useHistoryCompare,
  useMonitorSettings,
  useProjectAlerts,
  useProjectTrend,
  useSaveMonitorSettings,
  useTestWebhook,
  type AlertRule,
  type ProjectAlert,
} from '@/features/projects/api';

const SEVERITY_TONE: Record<string, string> = {
  high: 'text-status-failed',
  critical: 'text-status-failed',
  medium: 'text-status-degraded',
  low: 'text-ink-muted',
};
const THRESHOLD_UNIT: Record<string, string> = {
  site_health_drop: 'points',
  ai_visibility_drop: 'points',
  search_clicks_drop: '%',
  ai_traffic_drop: '%',
  rank_drop: 'positions',
};

function AlertRow({ alert, onAck, busy }: { alert: ProjectAlert; onAck: () => void; busy: boolean }) {
  return (
    <li className={cn('flex items-start justify-between gap-3 px-4 py-3', alert.acknowledged_at && 'opacity-60')}>
      <div className="min-w-0">
        <div className="flex items-center gap-2">
          <span className={cn('text-[12px] font-medium', SEVERITY_TONE[alert.severity] ?? 'text-ink-muted')}>{alert.severity}</span>
          <span className="text-[13px] font-medium text-ink-primary">{alert.title}</span>
        </div>
        <p className="mt-0.5 text-[12px] text-ink-secondary">{alert.detail}</p>
        <p className="mt-0.5 text-[11px] text-ink-muted">
          {relativeTime(alert.created_at)} · webhook: {alert.delivery_status.toLowerCase().replace('_', ' ')}
          {alert.delivery_error ? ` (${alert.delivery_error})` : ''}
          {alert.acknowledged_at ? ` · acknowledged ${relativeTime(alert.acknowledged_at)}` : ''}
        </p>
      </div>
      {!alert.acknowledged_at ? (
        <button
          type="button"
          disabled={busy}
          onClick={onAck}
          className="inline-flex shrink-0 items-center gap-1 rounded-control border border-line-subtle px-2 py-1 text-[12px] hover:bg-elevated disabled:opacity-50"
        >
          <Check className="h-3 w-3" /> Acknowledge
        </button>
      ) : null}
    </li>
  );
}

function RulesPanel({ projectId }: { projectId: string }) {
  const settings = useMonitorSettings(projectId);
  const save = useSaveMonitorSettings(projectId);
  const test = useTestWebhook(projectId);
  const [url, setUrl] = useState<string | null>(null);
  const [secret, setSecret] = useState<string | null>(null);
  if (settings.isLoading) return <LoadingSkeleton rows={3} />;
  if (settings.error) return <ErrorState error={settings.error} />;
  const data = settings.data!;
  const labels = data.rule_labels ?? {};
  const update = (rule: string, patch: Partial<AlertRule>) => save.mutate({ rules: { [rule]: patch } });

  return (
    <section aria-label="Alert rules" className="space-y-4 rounded-card border border-line-subtle bg-surface p-4">
      <div>
        <h2 className="text-[14px] font-semibold text-ink-primary">Rules</h2>
        <p className="text-[12px] text-ink-muted">Each rule compares two stored observations. A rule without two observations is skipped, never treated as a drop.</p>
      </div>
      <ul className="space-y-2">
        {Object.entries(data.rules).map(([rule, cfg]) => (
          <li key={rule} className="flex flex-wrap items-center justify-between gap-2 text-[13px]">
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={cfg.enabled} onChange={(e) => update(rule, { enabled: e.target.checked })} />
              {labels[rule] ?? rule}
            </label>
            {cfg.threshold !== undefined ? (
              <label className="flex items-center gap-1 text-[12px] text-ink-muted">
                by at least
                <input
                  type="number"
                  min={1}
                  defaultValue={cfg.threshold}
                  aria-label={`${labels[rule] ?? rule} threshold`}
                  onBlur={(e) => {
                    const v = Number(e.target.value);
                    if (v > 0 && v !== cfg.threshold) update(rule, { threshold: v });
                  }}
                  className="w-16 rounded-control border border-line-subtle bg-surface px-1.5 py-0.5 text-right"
                />
                {THRESHOLD_UNIT[rule]}
              </label>
            ) : null}
          </li>
        ))}
      </ul>
      {save.error ? <ErrorState error={save.error} /> : null}

      <div className="border-t border-line-subtle pt-3">
        <h3 className="text-[13px] font-semibold text-ink-primary">Webhook</h3>
        <p className="text-[12px] text-ink-muted">
          New alerts are POSTed as signed JSON. Verify <code>X-Dristik-Signature</code> = HMAC-SHA256 of <code>timestamp + &quot;.&quot; + body</code>.
        </p>
        <form
          className="mt-2 flex gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (url === null) return;
            save.mutate({ webhook_url: url }, { onSuccess: (res) => setSecret(res.webhook_secret ?? null) });
          }}
        >
          <input
            type="url"
            placeholder="https://hooks.example.com/dristik"
            value={url ?? data.webhook_url ?? ''}
            onChange={(e) => setUrl(e.target.value)}
            className="flex-1 rounded-control border border-line-subtle bg-surface px-2 py-1.5 text-[13px]"
          />
          <button type="submit" className="rounded-control bg-accent px-3 py-1.5 text-[12px] font-medium text-white hover:bg-accent-hover">
            Save
          </button>
          {data.webhook_url ? (
            <>
              <button type="button" onClick={() => test.mutate()} className="rounded-control border border-line-subtle px-3 py-1.5 text-[12px] hover:bg-elevated">
                Send test
              </button>
              <button
                type="button"
                onClick={() => {
                  setUrl(null);
                  setSecret(null);
                  save.mutate({ clear_webhook: true });
                }}
                className="rounded-control border border-line-subtle px-3 py-1.5 text-[12px] text-ink-muted hover:bg-elevated"
              >
                Remove
              </button>
            </>
          ) : null}
        </form>
        {secret ? (
          <p className="mt-2 rounded bg-elevated p-2 text-[12px]">
            Signing secret (shown once): <code className="break-all">{secret}</code>
          </p>
        ) : null}
        {test.data ? <p className="mt-1 text-[12px] text-ink-muted">Test delivery: {test.data.status.toLowerCase()} {test.data.error ?? ''}</p> : null}
      </div>
    </section>
  );
}

function ComparePanel({ projectId }: { projectId: string }) {
  const trend = useProjectTrend(projectId, 365);
  const audits = useMemo(() => {
    const pts = trend.data?.series.find((s) => s.source === 'dristik')?.metrics.site_health ?? [];
    return [...pts].reverse().map((p) => ({ id: String(p.observation_id ?? ''), label: `${new Date(String(p.t)).toLocaleDateString()} · ${p.v}` })).filter((a) => a.id);
  }, [trend.data]);
  const [baseline, setBaseline] = useState<string | null>(null);
  const [current, setCurrent] = useState<string | null>(null);
  const b = baseline ?? audits[1]?.id ?? null;
  const c = current ?? audits[0]?.id ?? null;
  const cmp = useHistoryCompare(projectId, b, c);

  if (audits.length < 2) return <p className="text-[12px] text-ink-muted">Compare needs two completed audits of this project.</p>;
  return (
    <section aria-label="Compare audits" className="rounded-card border border-line-subtle bg-surface p-4">
      <div className="flex flex-wrap items-center gap-2 text-[13px]">
        <h2 className="mr-2 text-[14px] font-semibold text-ink-primary">Compare audits</h2>
        <select aria-label="Baseline audit" value={b ?? ''} onChange={(e) => setBaseline(e.target.value)} className="rounded-control border border-line-subtle bg-surface px-2 py-1">
          {audits.map((a) => (
            <option key={a.id} value={a.id}>{a.label}</option>
          ))}
        </select>
        →
        <select aria-label="Current audit" value={c ?? ''} onChange={(e) => setCurrent(e.target.value)} className="rounded-control border border-line-subtle bg-surface px-2 py-1">
          {audits.map((a) => (
            <option key={a.id} value={a.id}>{a.label}</option>
          ))}
        </select>
      </div>
      {cmp.isLoading ? <LoadingSkeleton rows={2} /> : null}
      {cmp.error ? <ErrorState error={cmp.error} /> : null}
      {cmp.data ? (
        <div className="mt-3 grid gap-4 lg:grid-cols-2">
          <table className="w-full text-[12px]">
            <tbody>
              {cmp.data.scores.map((s) => (
                <tr key={s.key} className="border-t border-line-subtle first:border-0">
                  <td className="py-1 text-ink-primary">{s.label}</td>
                  <td className="py-1 text-right text-ink-muted">{s.baseline ?? '—'}</td>
                  <td className="py-1 text-right">{s.current ?? '—'}</td>
                  <td className={cn('py-1 text-right font-medium', (s.change ?? 0) > 0 ? 'text-status-ok' : (s.change ?? 0) < 0 ? 'text-status-failed' : 'text-ink-muted')}>
                    {s.change === null ? '—' : `${s.change > 0 ? '+' : ''}${s.change}`}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="text-[12px]">
            {cmp.data.findings.status !== 'MEASURED' ? (
              <p className="text-ink-muted">{cmp.data.findings.reason}</p>
            ) : (
              <>
                <p className="text-ink-muted">
                  {cmp.data.findings.new.length} new · {cmp.data.findings.resolved.length} resolved · {cmp.data.findings.persisting} unchanged
                </p>
                {cmp.data.findings.new.slice(0, 8).map((f) => (
                  <div key={`n-${f.rule_id ?? f.title}`} className="mt-1"><span className="text-status-failed">new</span> {f.title}</div>
                ))}
                {cmp.data.findings.resolved.slice(0, 8).map((f) => (
                  <div key={`r-${f.rule_id ?? f.title}`} className="mt-1"><span className="text-status-ok">resolved</span> {f.title}</div>
                ))}
              </>
            )}
            {cmp.data.notes.map((n) => (
              <p key={n} className="mt-2 text-[11px] text-ink-muted">{n}</p>
            ))}
          </div>
        </div>
      ) : null}
    </section>
  );
}

export function ProjectAlertsPage() {
  const navigate = useNavigate();
  const { project, isLoading } = useActiveProject();
  const [showAll, setShowAll] = useState(false);
  const alerts = useProjectAlerts(project?.project_id, showAll);
  const evaluate = useEvaluateAlerts(project?.project_id ?? '');
  const ack = useAcknowledgeAlert(project?.project_id ?? '');

  if (isLoading) return <LoadingSkeleton rows={5} />;
  if (!project) return <EmptyState title="No project yet" description="Create a project to monitor it." actionLabel="Create project" onAction={() => navigate('/projects?new=1')} />;

  const list = alerts.data?.alerts ?? [];
  return (
    <div className="space-y-5">
      <PageHeader
        title="Alerts & Monitoring"
        description={`Changes detected for ${project.primary_domain} between stored audits, AI answers, Search Console and site traffic. Checked hourly.`}
        actions={
          <button
            type="button"
            disabled={evaluate.isPending}
            onClick={() => evaluate.mutate()}
            className="inline-flex items-center gap-1.5 rounded-control border border-line-subtle px-3 py-2 text-[13px] hover:bg-elevated disabled:opacity-50"
          >
            <RefreshCw className={cn('h-4 w-4', evaluate.isPending && 'animate-spin')} /> Check now
          </button>
        }
      />
      {evaluate.data ? (
        <details className="rounded-card border border-line-subtle bg-surface px-4 py-2 text-[12px]">
          <summary className="cursor-pointer text-ink-secondary">
            Last check: {evaluate.data.created.length} new alert(s) · {evaluate.data.checks.length} rule(s) checked
          </summary>
          <ul className="mt-1 space-y-0.5 text-ink-muted">
            {evaluate.data.checks.map((c) => (
              <li key={c.rule}>
                <span className="font-medium">{alerts.data?.rule_labels[c.rule] ?? c.rule}</span>: {c.status.toLowerCase().replace('_', ' ')} — {c.reason}
              </li>
            ))}
          </ul>
        </details>
      ) : null}

      <section aria-label="Alerts" className="rounded-card border border-line-subtle bg-surface">
        <div className="flex items-center justify-between border-b border-line-subtle px-4 py-2">
          <h2 className="flex items-center gap-2 text-[14px] font-semibold text-ink-primary">
            <BellRing className="h-4 w-4" /> Alerts
          </h2>
          <label className="flex items-center gap-1.5 text-[12px] text-ink-muted">
            <input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} /> Show acknowledged
          </label>
        </div>
        {alerts.isLoading ? <LoadingSkeleton rows={3} /> : null}
        {alerts.error ? <ErrorState error={alerts.error} /> : null}
        {alerts.data && list.length === 0 ? (
          <p className="px-4 py-4 text-[13px] text-ink-secondary">
            No {showAll ? '' : 'open '}alerts. Last checked {relativeTime(alerts.data.last_evaluated_at)}.
          </p>
        ) : (
          <ul className="divide-y divide-line-subtle">
            {list.map((a) => (
              <AlertRow key={a.alert_id} alert={a} busy={ack.isPending} onAck={() => ack.mutate(a.alert_id)} />
            ))}
          </ul>
        )}
      </section>

      <ComparePanel projectId={project.project_id} />
      <RulesPanel projectId={project.project_id} />
      <ScopedToolsPanel
        title="Continuous Intelligence & Radar Operations"
        description="Inspect continuous intelligence entitlements, profiles, runs, and Radar subscriptions."
        prefixes={['/continuous-intelligence/', '/radar/']}
      />
    </div>
  );
}

import { useState } from 'react';
import { useNavigate } from '@/lib/projectRouting';
import { Check, Copy, KeyRound, Trash2 } from 'lucide-react';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { MeasurementBadge } from '@/components/measurement/MetricCard';
import { relativeTime, type MeasurementStatus } from '@/components/measurement/types';
import { cn } from '@/lib/cn';
import { useActiveProject } from '@/stores/projectStore';
import {
  useAiTraffic,
  useCreateSiteKey,
  useRevokeSiteKey,
  useSiteKeys,
  type AiTrafficPayload,
  type TrafficKpi,
} from '@/features/projects/api';

const PERIODS = [7, 28, 90] as const;
const DETECTION_LABEL: Record<string, string> = {
  OBSERVED_REFERRER: 'referrer',
  OBSERVED_UTM: 'UTM tag',
  OBSERVED_AIO_FRAGMENT: 'AI Overview link',
};

function money(value: number | null | undefined, currency: string) {
  if (value === null || value === undefined) return '—';
  try {
    return new Intl.NumberFormat(undefined, { style: 'currency', currency, maximumFractionDigits: 2 }).format(value);
  } catch {
    return `${value.toFixed(2)} ${currency}`;
  }
}

function Change({ kpi, unit }: { kpi: TrafficKpi; unit?: 'pts' }) {
  const v = unit === 'pts' ? kpi.change_pts : kpi.change_pct;
  if (v === null || v === undefined) return <span className="text-[11px] text-ink-muted">no prior data</span>;
  const tone = v > 0 ? 'text-status-ok' : v < 0 ? 'text-status-failed' : 'text-ink-muted';
  return (
    <span className={cn('text-[11px] font-medium', tone)}>
      {v > 0 ? '+' : ''}
      {v}
      {unit === 'pts' ? ' pts' : '%'} vs previous
    </span>
  );
}

function Kpi({ label, value, kpi, unit }: { label: string; value: string; kpi: TrafficKpi; unit?: 'pts' }) {
  return (
    <div className="rounded-card border border-line-subtle bg-surface p-4">
      <div className="text-[12px] text-ink-muted">{label}</div>
      <div className="mt-1 text-[22px] font-semibold text-ink-primary">{value}</div>
      <Change kpi={kpi} unit={unit} />
    </div>
  );
}

function CopyButton({ text }: { text: string }) {
  const [done, setDone] = useState(false);
  return (
    <button
      type="button"
      onClick={() => {
        void navigator.clipboard?.writeText(text).then(() => {
          setDone(true);
          window.setTimeout(() => setDone(false), 1500);
        });
      }}
      className="inline-flex items-center gap-1 rounded-control border border-line-subtle px-2 py-1 text-[12px] hover:bg-elevated"
    >
      {done ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />} {done ? 'Copied' : 'Copy'}
    </button>
  );
}

function InstallPanel({ projectId }: { projectId: string }) {
  const keys = useSiteKeys(projectId);
  const create = useCreateSiteKey(projectId);
  const revoke = useRevokeSiteKey(projectId);
  const active = (keys.data?.keys ?? []).filter((k) => !k.revoked_at);
  return (
    <section aria-label="Tracking snippet" className="rounded-card border border-line-subtle bg-surface p-4">
      <div className="flex items-center justify-between">
        <h2 className="text-[14px] font-semibold text-ink-primary">Tracking snippet</h2>
        <button
          type="button"
          disabled={create.isPending}
          onClick={() => create.mutate(active.length ? 'Additional site' : 'Main site')}
          className="inline-flex items-center gap-1.5 rounded-control bg-accent px-3 py-1.5 text-[12px] font-medium text-white hover:bg-accent-hover disabled:opacity-50"
        >
          <KeyRound className="h-3.5 w-3.5" /> {active.length ? 'New key' : 'Create site key'}
        </button>
      </div>
      <p className="mt-1 text-[12px] text-ink-secondary">
        Paste into the &lt;head&gt; of every page. Events are accepted only from this project&apos;s domains, and only after the visitor grants analytics
        consent. Record a sale with <code className="rounded bg-elevated px-1">DristikSDK.track(&apos;purchase&apos;, {'{'} value: 49, currency: &apos;USD&apos;, order_id: &apos;A-1&apos; {'}'})</code>.
      </p>
      {create.error ? <ErrorState error={create.error} /> : null}
      {keys.isLoading ? <LoadingSkeleton rows={1} /> : null}
      <ul className="mt-3 space-y-3">
        {active.map((k) => (
          <li key={k.site_key} className="rounded-control border border-line-subtle p-3">
            <div className="flex items-center justify-between text-[12px]">
              <span className="text-ink-secondary">
                <span className="font-medium text-ink-primary">{k.label || 'Site key'}</span> ·{' '}
                {k.last_seen_at ? `last event ${relativeTime(k.last_seen_at)}` : 'no events yet'}
              </span>
              <span className="flex gap-1.5">
                {k.snippet ? <CopyButton text={k.snippet} /> : null}
                <button
                  type="button"
                  aria-label="Revoke key"
                  onClick={() => {
                    if (window.confirm('Revoke this key? Sites using it stop sending data immediately.')) revoke.mutate(k.site_key);
                  }}
                  className="rounded-control border border-line-subtle px-2 py-1 text-ink-muted hover:bg-elevated"
                >
                  <Trash2 className="h-3 w-3" />
                </button>
              </span>
            </div>
            {k.snippet ? <pre className="mt-2 overflow-x-auto rounded bg-elevated p-2 text-[11px] text-ink-primary">{k.snippet}</pre> : null}
          </li>
        ))}
      </ul>
    </section>
  );
}

function Dashboard({ data }: { data: AiTrafficPayload }) {
  const k = data.kpis!;
  const maxDaily = Math.max(1, ...(data.daily ?? []).map((d) => d.sessions));
  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Kpi label="AI-referred sessions" value={String(k.ai_sessions.value ?? 0)} kpi={k.ai_sessions} />
        <Kpi label="Share of all sessions" value={k.ai_share_pct.value === null ? '—' : `${k.ai_share_pct.value}%`} kpi={k.ai_share_pct} unit="pts" />
        <Kpi label="AI conversions" value={String(k.ai_conversions.value ?? 0)} kpi={k.ai_conversions} />
        <Kpi label="AI revenue" value={money(k.ai_revenue.value, data.currency)} kpi={k.ai_revenue} />
      </div>
      <p className="text-[12px] text-ink-muted">
        {data.not_attributable_sessions} of {k.sessions.value} sessions had no AI referrer or tag and are not attributable. {data.reconciled_conversions} conversion(s)
        reconciled against recorded orders. Last event {relativeTime(data.observed_at ?? null)}.
      </p>

      <section className="rounded-card border border-line-subtle bg-surface">
        <h3 className="border-b border-line-subtle px-4 py-2 text-[13px] font-semibold text-ink-primary">By AI assistant</h3>
        {data.by_platform?.length ? (
          <table className="w-full text-[13px]">
            <thead className="text-left text-[11px] uppercase tracking-wide text-ink-muted">
              <tr>
                <th className="px-4 py-2 font-medium">Assistant</th>
                <th className="px-4 py-2 text-right font-medium">Sessions</th>
                <th className="px-4 py-2 text-right font-medium">Conversions</th>
                <th className="px-4 py-2 text-right font-medium">Assisted</th>
                <th className="px-4 py-2 text-right font-medium">Conv. rate</th>
                <th className="px-4 py-2 text-right font-medium">Revenue</th>
                <th className="px-4 py-2 text-right font-medium">Per session</th>
              </tr>
            </thead>
            <tbody>
              {data.by_platform.map((p) => (
                <tr key={p.platform} className="border-t border-line-subtle">
                  <td className="px-4 py-2">
                    <div className="font-medium text-ink-primary">{p.platform}</div>
                    <div className="text-[11px] text-ink-muted">
                      via {Object.entries(p.detected_by).map(([how, n]) => `${DETECTION_LABEL[how] ?? how} (${n})`).join(', ') || '—'}
                    </div>
                  </td>
                  <td className="px-4 py-2 text-right">{p.sessions}</td>
                  <td className="px-4 py-2 text-right">{p.conversions}</td>
                  <td className="px-4 py-2 text-right">{p.assisted_conversions}</td>
                  <td className="px-4 py-2 text-right">{p.conversion_rate_pct === null ? '—' : `${p.conversion_rate_pct}%`}</td>
                  <td className="px-4 py-2 text-right">{money(p.revenue, data.currency)}</td>
                  <td className="px-4 py-2 text-right">{money(p.revenue_per_session, data.currency)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p className="px-4 py-3 text-[13px] text-ink-secondary">No AI-referred sessions in this period. Events are arriving, so this is a measured zero.</p>
        )}
      </section>

      <div className="grid gap-4 lg:grid-cols-2">
        <section className="rounded-card border border-line-subtle bg-surface p-4">
          <h3 className="mb-2 text-[13px] font-semibold text-ink-primary">Landing pages from AI assistants</h3>
          {data.top_pages?.length ? (
            <ul className="space-y-1 text-[12px]">
              {data.top_pages.map((p) => (
                <li key={p.landing_page} className="flex justify-between gap-2 border-t border-line-subtle pt-1 first:border-0 first:pt-0">
                  <span className="truncate text-ink-primary" title={p.landing_page}>{p.landing_page}</span>
                  <span className="shrink-0 text-ink-muted">{p.ai_sessions}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-[12px] text-ink-muted">None in this period.</p>
          )}
        </section>
        <section className="rounded-card border border-line-subtle bg-surface p-4">
          <h3 className="mb-2 text-[13px] font-semibold text-ink-primary">Daily sessions (AI in accent)</h3>
          <div className="flex h-28 items-end gap-[2px]" role="img" aria-label="Daily sessions chart">
            {(data.daily ?? []).map((d) => (
              <div key={d.date} className="flex flex-1 flex-col justify-end" title={`${d.date}: ${d.ai_sessions} AI of ${d.sessions}`}>
                <div className="bg-elevated" style={{ height: `${((d.sessions - d.ai_sessions) / maxDaily) * 100}%` }} />
                <div className="bg-accent" style={{ height: `${(d.ai_sessions / maxDaily) * 100}%` }} />
              </div>
            ))}
          </div>
        </section>
      </div>
      <p className="text-[11px] text-ink-muted">{data.disclosure}</p>
    </div>
  );
}

export function AiTrafficPage() {
  const navigate = useNavigate();
  const { project, isLoading } = useActiveProject();
  const [period, setPeriod] = useState<number>(28);
  const [model, setModel] = useState<'last_touch' | 'first_touch'>('last_touch');
  const traffic = useAiTraffic(project?.project_id, period, model);

  if (isLoading) return <LoadingSkeleton rows={5} />;
  if (!project)
    return <EmptyState title="No project yet" description="Create a project to measure visits and revenue from AI assistants." actionLabel="Create project" onAction={() => navigate('/projects?new=1')} />;

  const data = traffic.data;
  return (
    <div className="space-y-5">
      <PageHeader
        title="AI Traffic & Revenue"
        description={`Visits and revenue that AI assistants sent to ${project.primary_domain}, measured on your site.`}
        actions={
          <div className="flex gap-2">
            <select
              aria-label="Attribution model"
              value={model}
              onChange={(e) => setModel(e.target.value as 'last_touch' | 'first_touch')}
              className="rounded-control border border-line-subtle bg-surface px-2 py-1.5 text-[12px]"
            >
              <option value="last_touch">Last touch</option>
              <option value="first_touch">First touch</option>
            </select>
            <div role="radiogroup" aria-label="Period" className="inline-flex rounded-control border border-line-subtle p-0.5">
              {PERIODS.map((p) => (
                <button
                  key={p}
                  type="button"
                  role="radio"
                  aria-checked={period === p}
                  onClick={() => setPeriod(p)}
                  className={cn('rounded-[6px] px-2.5 py-1 text-[12px]', period === p ? 'bg-elevated text-ink-primary' : 'text-ink-muted')}
                >
                  {p}d
                </button>
              ))}
            </div>
          </div>
        }
      />

      {traffic.isLoading ? <LoadingSkeleton rows={4} /> : null}
      {traffic.error ? <ErrorState error={traffic.error} /> : null}
      {data && data.status !== 'MEASURED' ? (
        <div className="surface-hatched rounded-card border border-line-subtle p-5">
          <MeasurementBadge status={data.status as MeasurementStatus} />
          <p className="mt-2 text-[13px] text-ink-secondary">{data.reason}</p>
          {data.status === 'NOT_MEASURED' ? <p className="mt-1 text-[11px] text-ink-muted">Checking for the first event every 15 seconds.</p> : null}
        </div>
      ) : null}
      {data && data.status === 'MEASURED' ? <Dashboard data={data} /> : null}

      <InstallPanel projectId={project.project_id} />
    </div>
  );
}

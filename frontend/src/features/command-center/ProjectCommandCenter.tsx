import { useMemo, useState } from 'react';
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { CheckCircle2, Circle, CircleDot, Eye, EyeOff, LayoutGrid, Loader2, Settings2 } from 'lucide-react';
import { Link } from '@/lib/projectRouting';
import { cn } from '@/lib/cn';
import { ErrorState } from '@/components/states/DataStates';
import { MetricCard, actionLink } from '@/components/measurement/MetricCard';
import { ScoreTrendChart, type TrendPoint } from '@/components/charts/Charts';
import { STATUS_LABEL, type MeasurementStatus } from '@/components/measurement/types';
import {
  useProjectDashboard,
  useProjectTrend,
  useSaveLayout,
  type DashboardPayload,
  type LayoutWidget,
  type OnboardingStatus,
  type TrendSeriesApi,
} from '@/features/projects/api';
import { useActiveProject } from '@/stores/projectStore';
import { CreateProjectForm } from '@/features/projects/CreateProjectForm';

const KPI_SKELETONS = [
  'kpi.organic_clicks',
  'kpi.ai_visibility',
  'kpi.referring_domains',
  'kpi.site_health',
  'kpi.ai_referrals',
  'kpi.conversions',
];

function OnboardingChecklist({ status }: { status: OnboardingStatus }) {
  const core = status.steps.filter((s) => s.group === 'core');
  const data = status.steps.filter((s) => s.group === 'data');
  const Row = ({ step }: { step: OnboardingStatus['steps'][number] }) => {
    const link = actionLink(step.action);
    return (
      <li className="flex items-start gap-2.5 py-1.5">
        {step.done ? (
          <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-status-ok" />
        ) : step.state === 'IN_PROGRESS' ? (
          <CircleDot className="mt-0.5 h-4 w-4 shrink-0 text-status-degraded" />
        ) : (
          <Circle className="mt-0.5 h-4 w-4 shrink-0 text-ink-muted" />
        )}
        <div className="min-w-0 flex-1">
          <div className={cn('text-[13px] font-medium', step.done ? 'text-ink-secondary' : 'text-ink-primary')}>{step.label}</div>
          <div className="text-[11px] text-ink-muted">{step.evidence}</div>
        </div>
        {link ? (
          <Link to={link.to} className="shrink-0 text-[12px] font-medium text-accent hover:text-accent-hover">
            {link.label}
          </Link>
        ) : null}
      </li>
    );
  };
  return (
    <section className="rounded-card border border-line-subtle bg-surface p-4" aria-label="Project setup">
      <div className="mb-2 flex items-center justify-between">
        <h2 className="text-[14px] font-semibold text-ink-primary">Set up this project</h2>
        <span className="text-[12px] text-ink-muted">
          {status.completed}/{status.total} done
        </span>
      </div>
      <div className="mb-3 h-1.5 overflow-hidden rounded-full bg-elevated">
        <div className="h-full rounded-full bg-accent transition-[width] duration-page" style={{ width: `${status.percent}%` }} />
      </div>
      <div className="grid gap-x-6 md:grid-cols-2">
        <div>
          <div className="text-[12px] font-medium text-ink-muted">Core setup</div>
          <ul>{core.map((s) => <Row key={s.key} step={s} />)}</ul>
        </div>
        <div>
          <div className="text-[12px] font-medium text-ink-muted">Data connections</div>
          <ul>{data.map((s) => <Row key={s.key} step={s} />)}</ul>
        </div>
      </div>
    </section>
  );
}

const SERIES_METRICS: Record<string, { key: string; name: string; color: string; scale: 'score' | 'count' }[]> = {
  dristik: [
    { key: 'site_health', name: 'Site health', color: 'var(--accent-primary)', scale: 'score' },
    { key: 'ai_visibility', name: 'AI visibility %', color: 'var(--prov-ai)', scale: 'score' },
  ],
  google_search_console: [
    { key: 'clicks', name: 'Clicks (28d)', color: 'var(--accent-primary)', scale: 'count' },
    { key: 'impressions', name: 'Impressions (28d)', color: 'var(--prov-external)', scale: 'count' },
  ],
  google_analytics_4: [
    { key: 'organic_sessions', name: 'Organic sessions (28d)', color: 'var(--accent-primary)', scale: 'count' },
    { key: 'organic_conversions', name: 'Organic conversions (28d)', color: 'var(--status-ok)', scale: 'count' },
  ],
};

function seriesToPoints(series: TrendSeriesApi): TrendPoint[] {
  const byT = new Map<string, TrendPoint>();
  for (const [metric, points] of Object.entries(series.metrics)) {
    for (const p of points) {
      const label = new Date(p.t).toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
      const row = byT.get(p.t) ?? { label };
      row[metric] = p.v;
      byT.set(p.t, row);
    }
  }
  return [...byT.entries()].sort(([a], [b]) => a.localeCompare(b)).map(([, v]) => v);
}

function TrendPanel({ projectId }: { projectId: string }) {
  const { data, isLoading, error } = useProjectTrend(projectId);
  const [tab, setTab] = useState('dristik');
  const current = data?.series.find((s) => s.source === tab);
  const points = useMemo(() => (current ? seriesToPoints(current) : []), [current]);
  const defs = SERIES_METRICS[tab] ?? [];
  const isCount = defs.some((d) => d.scale === 'count');

  return (
    <section className="rounded-card border border-line-subtle bg-surface p-4" aria-label="Performance trend">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-[14px] font-semibold text-ink-primary">Performance trend</h2>
        <div role="tablist" className="inline-flex rounded-control border border-line-subtle p-0.5">
          {(data?.series ?? []).map((s) => (
            <button
              key={s.source}
              role="tab"
              aria-selected={tab === s.source}
              onClick={() => setTab(s.source)}
              className={cn(
                'rounded-[6px] px-2.5 py-1 text-[12px] font-medium',
                tab === s.source ? 'bg-elevated text-ink-primary' : 'text-ink-muted hover:text-ink-secondary',
              )}
            >
              {s.source === 'dristik' ? 'Dristik' : s.label}
            </button>
          ))}
        </div>
      </div>
      {isLoading ? (
        <div className="flex h-[240px] items-center justify-center text-ink-muted">
          <Loader2 className="h-5 w-5 animate-spin" />
        </div>
      ) : error ? (
        <ErrorState error={error} />
      ) : points.length === 0 ? (
        <div className="border-dashed bg-elevated flex h-[240px] flex-col items-center justify-center rounded-card border border-line-subtle px-6 text-center">
          <div className="text-[13px] font-medium text-ink-primary">
            {STATUS_LABEL[(current?.status as MeasurementStatus) ?? 'NOT_MEASURED'] ?? current?.status}
          </div>
          <p className="mt-1 max-w-sm text-[12px] text-ink-secondary">
            {current?.status === 'NOT_CONNECTED'
              ? `Connect ${current.label} to chart it here.`
              : tab === 'dristik'
                ? 'Completed audits will appear here as points; nothing is drawn between missing runs.'
                : `${current?.label ?? 'This source'} is connected, but no sync has been stored yet.`}
          </p>
        </div>
      ) : isCount ? (
        <CountTrend points={points} defs={defs} />
      ) : (
        <ScoreTrendChart data={points} series={defs.map(({ key, name, color }) => ({ key, name, color }))} />
      )}
      {current?.granularity && points.length > 0 ? (
        <p className="mt-2 text-[11px] text-ink-muted">Each point is one stored sync: {current.granularity}.</p>
      ) : null}
    </section>
  );
}

function CountTrend({ points, defs }: { points: TrendPoint[]; defs: { key: string; name: string; color: string }[] }) {
  return (
    <div className="space-y-3">
      <div className="h-[220px] w-full">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={points} margin={{ top: 8, right: 16, left: 0, bottom: 4 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="var(--border-subtle)" />
            <XAxis dataKey="label" tick={{ fontSize: 11 }} />
            <YAxis tick={{ fontSize: 11 }} />
            <Tooltip />
            <Legend />
            {defs.map((d) => (
              <Line key={d.key} type="monotone" dataKey={d.key} name={d.name} stroke={d.color} strokeWidth={2} dot={{ r: 2.5 }} />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
      <details className="text-[12px]">
        <summary className="cursor-pointer text-ink-secondary">Table view ({points.length} syncs)</summary>
        <div className="mt-2 overflow-x-auto">
          <table className="w-full text-[12px]">
            <thead>
              <tr className="text-left text-ink-muted">
                <th className="py-1 pr-4 font-medium">Sync</th>
                {defs.map((d) => (
                  <th key={d.key} className="py-1 pr-4 font-medium">{d.name}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {points.map((p) => (
                <tr key={String(p.label)} className="border-t border-line-subtle">
                  <td className="py-1.5 pr-4 text-ink-secondary">{p.label}</td>
                  {defs.map((d) => (
                    <td key={d.key} className="py-1.5 pr-4 font-medium text-ink-primary">
                      {typeof p[d.key] === 'number' ? Number(p[d.key]).toLocaleString() : '—'}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </div>
  );
}

function LayoutEditor({ dash, onClose }: { dash: DashboardPayload; onClose: () => void }) {
  const save = useSaveLayout(dash.project.project_id);
  const [widgets, setWidgets] = useState<LayoutWidget[]>(() => {
    const present = new Map(dash.layout.map((w) => [w.widget_id, w]));
    return dash.widget_catalogue.map((m) => present.get(m.widget_id) ?? { widget_id: m.widget_id, size: 'md', hidden: true });
  });
  const labels = new Map(dash.widget_catalogue.map((m) => [m.widget_id, m]));
  return (
    <section className="rounded-card border border-line-strong bg-surface p-4">
      <div className="mb-3 flex items-center justify-between">
        <h2 className="text-[14px] font-semibold text-ink-primary">Customize Command Center</h2>
        <div className="flex gap-2">
          <button type="button" onClick={onClose} className="rounded-control border border-line-subtle px-3 py-1.5 text-[12px]">
            Cancel
          </button>
          <button
            type="button"
            disabled={save.isPending}
            onClick={() => save.mutate(widgets, { onSuccess: onClose })}
            className="rounded-control bg-accent px-3 py-1.5 text-[12px] font-medium text-white hover:bg-accent-hover disabled:opacity-60"
          >
            {save.isPending ? 'Saving…' : 'Save layout'}
          </button>
        </div>
      </div>
      {save.error ? <ErrorState error={save.error} /> : null}
      <ul className="grid gap-1.5 sm:grid-cols-2">
        {widgets.map((w) => (
          <li key={w.widget_id} className="flex items-center justify-between rounded-control border border-line-subtle px-3 py-2">
            <span>
              <span className="block text-[13px] text-ink-primary">{labels.get(w.widget_id)?.label}</span>
              <span className="block text-[11px] text-ink-muted">{labels.get(w.widget_id)?.source}</span>
            </span>
            <button
              type="button"
              aria-label={w.hidden ? 'Show widget' : 'Hide widget'}
              onClick={() => setWidgets((ws) => ws.map((x) => (x.widget_id === w.widget_id ? { ...x, hidden: !x.hidden } : x)))}
              className="rounded-control p-1.5 text-ink-secondary hover:bg-elevated"
            >
              {w.hidden ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

export function ProjectCommandCenter() {
  const { project, projects, isLoading, error } = useActiveProject();
  const dash = useProjectDashboard(project?.project_id);
  const [editing, setEditing] = useState(false);

  if (isLoading) return null;
  if (error) return <ErrorState error={error} />;
  if (!project || projects.length === 0) {
    return (
      <section className="rounded-card border border-line-subtle bg-surface p-5">
        <h2 className="text-[16px] font-semibold text-ink-primary">Add your first project</h2>
        <p className="mt-1 text-[13px] text-ink-secondary">
          A project holds your domain, competitors and market. Every workspace (SEO, AI visibility, content, traffic) uses it.
        </p>
        <div className="mt-4 max-w-xl">
          <CreateProjectForm />
        </div>
      </section>
    );
  }

  const visible = new Set((dash.data?.layout ?? []).filter((w) => !w.hidden).map((w) => w.widget_id));
  const market = project.markets.find((m) => m.is_default);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <div className="text-[12px] text-ink-muted">Project</div>
          <div className="flex items-center gap-2">
            <h2 className="truncate text-[18px] font-semibold text-ink-primary">{project.primary_domain}</h2>
            {market ? (
              <span className="rounded border border-line-subtle px-1.5 py-0.5 text-[11px] text-ink-secondary">
                {market.country} · {market.language} · {market.device}
              </span>
            ) : null}
          </div>
        </div>
        <div className="flex gap-2">
          <button
            type="button"
            onClick={() => setEditing((v) => !v)}
            className="inline-flex items-center gap-1.5 rounded-control border border-line-subtle px-2.5 py-1.5 text-[12px] text-ink-secondary hover:bg-elevated"
          >
            <LayoutGrid className="h-3.5 w-3.5" /> Customize
          </button>
          <Link
            to={`/projects/${project.project_id}`}
            className="inline-flex items-center gap-1.5 rounded-control border border-line-subtle px-2.5 py-1.5 text-[12px] text-ink-secondary hover:bg-elevated"
          >
            <Settings2 className="h-3.5 w-3.5" /> Settings
          </Link>
        </div>
      </div>

      {dash.isLoading ? (
        <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
          {KPI_SKELETONS.map((k) => (
            <div key={k} className="h-[132px] animate-pulse rounded-card border border-line-subtle bg-surface" />
          ))}
        </div>
      ) : dash.error ? (
        <ErrorState error={dash.error} onRetry={() => void dash.refetch()} />
      ) : dash.data ? (
        <>
          {editing ? <LayoutEditor dash={dash.data} onClose={() => setEditing(false)} /> : null}
          {visible.has('list.onboarding') && dash.data.onboarding && dash.data.onboarding.completed < dash.data.onboarding.total ? (
            <OnboardingChecklist status={dash.data.onboarding} />
          ) : null}
          <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
            {dash.data.layout
              .filter((w) => !w.hidden)
              .map((w) => {
                const env = dash.data.kpis[w.widget_id];
                return env ? <MetricCard key={w.widget_id} env={env} /> : null;
              })}
          </div>
          {visible.has('chart.trend') ? <TrendPanel projectId={project.project_id} /> : null}
        </>
      ) : null}
    </div>
  );
}

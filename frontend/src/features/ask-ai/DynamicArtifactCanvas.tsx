import { useMemo, useState } from 'react';
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { CheckCircle2, Download, FileSpreadsheet, HelpCircle, Maximize2, Minimize2, Printer, RefreshCw, Save, ShieldAlert } from 'lucide-react';
import { Link } from '@/lib/projectRouting';
import { cn } from '@/lib/cn';
import type { ArtifactSpec, ChartWidget, MetricContract } from './api';

const PALETTE = ['#6366f1', '#10b981', '#f59e0b', '#06b6d4', '#ef4444', '#8b5cf6'];
const SEV_COLOR: Record<string, string> = {
  CRITICAL: '#ef4444',
  HIGH: '#f97316',
  MEDIUM: '#f59e0b',
  LOW: '#3b82f6',
  INFO: '#64748b',
};

function statusTone(status: MetricContract['status']) {
  if (status === 'good') return 'border-emerald-500/30 bg-emerald-500/5 text-emerald-600 dark:text-emerald-400';
  if (status === 'warn') return 'border-amber-500/30 bg-amber-500/5 text-amber-600 dark:text-amber-400';
  if (status === 'critical') return 'border-rose-500/30 bg-rose-500/5 text-rose-600 dark:text-rose-400';
  return 'border-line-subtle bg-elevated text-ink-secondary';
}

function ChartCard({ chart }: { chart: ChartWidget }) {
  const [hidden, setHidden] = useState<Record<string, boolean>>({});
  const toggleSeries = (key: string) => setHidden((prev) => ({ ...prev, [key]: !prev[key] }));

  return (
    <div className="rounded-card border border-line-subtle bg-surface p-4">
      <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="text-[14px] font-semibold text-ink-primary">{chart.title}</h3>
          {chart.description ? <p className="text-[12px] text-ink-muted">{chart.description}</p> : null}
        </div>
        {chart.series.length > 1 ? (
          <div className="flex flex-wrap gap-1.5">
            {chart.series.map((s, idx) => (
              <button
                key={s.key}
                type="button"
                onClick={() => toggleSeries(s.key)}
                className={cn(
                  'rounded-full border px-2 py-0.5 text-[11px] transition',
                  hidden[s.key] ? 'border-line-subtle text-ink-muted line-through opacity-50' : 'border-accent/40 bg-accent/10 text-ink-primary',
                )}
              >
                <span
                  className="mr-1 inline-block h-2 w-2 rounded-full"
                  style={{ backgroundColor: s.color || PALETTE[idx % PALETTE.length] }}
                />
                {s.label}
              </button>
            ))}
          </div>
        ) : null}
      </div>

      <div className="h-[240px] w-full">
        <ResponsiveContainer width="100%" height="100%">
          {chart.type === 'donut' ? (
            <PieChart>
              <Pie
                data={chart.data}
                dataKey="value"
                nameKey="name"
                innerRadius={52}
                outerRadius={82}
                paddingAngle={3}
              >
                {chart.data.map((entry, idx) => {
                  const name = String(entry.name ?? '');
                  return <Cell key={name || idx} fill={SEV_COLOR[name] ?? PALETTE[idx % PALETTE.length]} />;
                })}
              </Pie>
              <Tooltip />
              <Legend />
            </PieChart>
          ) : chart.type === 'line' ? (
            <LineChart data={chart.data}>
              <CartesianGrid strokeDasharray="3 3" opacity={0.18} />
              <XAxis dataKey={chart.x_key || 'label'} tick={{ fontSize: 11 }} />
              <YAxis domain={[0, 100]} tick={{ fontSize: 11 }} />
              <Tooltip />
              <Legend />
              {chart.series.filter((s) => !hidden[s.key]).map((s, idx) => (
                <Line
                  key={s.key}
                  type="monotone"
                  dataKey={s.key}
                  name={s.label}
                  stroke={s.color || PALETTE[idx % PALETTE.length]}
                  strokeWidth={2}
                  dot={{ r: 3 }}
                  connectNulls
                />
              ))}
            </LineChart>
          ) : chart.type === 'area' ? (
            <AreaChart data={chart.data}>
              <CartesianGrid strokeDasharray="3 3" opacity={0.18} />
              <XAxis dataKey={chart.x_key || 'label'} tick={{ fontSize: 11 }} />
              <YAxis tick={{ fontSize: 11 }} />
              <Tooltip />
              {chart.series.filter((s) => !hidden[s.key]).map((s, idx) => (
                <Area
                  key={s.key}
                  type="monotone"
                  dataKey={s.key}
                  name={s.label}
                  stroke={s.color || PALETTE[idx % PALETTE.length]}
                  fill={s.color || PALETTE[idx % PALETTE.length]}
                  fillOpacity={0.15}
                />
              ))}
            </AreaChart>
          ) : (
            <BarChart data={chart.data}>
              <CartesianGrid strokeDasharray="3 3" opacity={0.18} />
              <XAxis dataKey={chart.x_key || 'label'} tick={{ fontSize: 11 }} />
              <YAxis tick={{ fontSize: 11 }} />
              <Tooltip />
              {chart.series.filter((s) => !hidden[s.key]).map((s, idx) => (
                <Bar
                  key={s.key}
                  dataKey={s.key}
                  name={s.label}
                  fill={s.color || PALETTE[idx % PALETTE.length]}
                  radius={[4, 4, 0, 0]}
                />
              ))}
            </BarChart>
          )}
        </ResponsiveContainer>
      </div>
    </div>
  );
}

export function DynamicArtifactCanvas({
  artifact,
  onSave,
  onRefresh,
  isSaving,
  isRefreshing,
  expanded,
  onToggleExpand,
}: {
  artifact: ArtifactSpec;
  onSave?: () => void;
  onRefresh?: () => void;
  isSaving?: boolean;
  isRefreshing?: boolean;
  expanded?: boolean;
  onToggleExpand?: () => void;
}) {
  const [selectedKpi, setSelectedKpi] = useState<string | null>(null);
  const [sevFilter, setSevFilter] = useState<string>('ALL');

  const exportJson = () => {
    const blob = new Blob([JSON.stringify(artifact, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${artifact.title.toLowerCase().replace(/[^a-z0-9]+/g, '-')}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const exportCsv = () => {
    const rows: string[] = ['Section,Metric/Issue,Value/Severity,Detail'];
    for (const k of artifact.kpis) {
      rows.push(`KPI,"${k.label.replace(/"/g, '""')}","${k.value ?? 'NOT_MEASURED'}${k.unit}","${(k.explanation || '').replace(/"/g, '""')}"`);
    }
    for (const a of artifact.actions) {
      rows.push(`Action,"${a.title.replace(/"/g, '""')}","${a.priority} (${a.impact})","${(a.plain_explanation || '').replace(/"/g, '""')}"`);
    }
    const blob = new Blob([rows.join('\n')], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `${artifact.title.toLowerCase().replace(/[^a-z0-9]+/g, '-')}.csv`;
    link.click();
    URL.revokeObjectURL(url);
  };

  const filteredTables = useMemo(() => {
    if (sevFilter === 'ALL') return artifact.tables;
    return artifact.tables.map((t) => ({
      ...t,
      rows: t.rows.filter((r) => !r.severity || String(r.severity).toUpperCase() === sevFilter),
    }));
  }, [artifact.tables, sevFilter]);

  return (
    <div className="space-y-4">
      {/* Header & Executive Summary */}
      <div className="rounded-card border border-line-subtle bg-surface p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <span className="rounded-full bg-accent/10 px-2.5 py-0.5 text-[11px] font-medium uppercase tracking-wide text-accent">
                {artifact.type} · v{artifact.version}
              </span>
              <span className="text-[11px] text-ink-muted">{artifact.audience}</span>
            </div>
            <h2 className="mt-1.5 text-[18px] font-semibold text-ink-primary">{artifact.title}</h2>
            {artifact.subtitle ? <p className="text-[12px] text-ink-muted">{artifact.subtitle}</p> : null}
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            {onSave ? (
              <button
                type="button"
                onClick={onSave}
                disabled={isSaving}
                className="inline-flex items-center gap-1.5 rounded-control bg-accent px-3 py-1.5 text-[12px] font-medium text-white hover:bg-accent-hover disabled:opacity-60"
              >
                <Save className="h-3.5 w-3.5" /> {isSaving ? 'Saving…' : 'Save'}
              </button>
            ) : null}
            {onRefresh && artifact.artifact_id ? (
              <button
                type="button"
                onClick={onRefresh}
                disabled={isRefreshing}
                className="inline-flex items-center gap-1.5 rounded-control border border-line-subtle px-2.5 py-1.5 text-[12px] text-ink-secondary hover:bg-elevated"
              >
                <RefreshCw className={cn('h-3.5 w-3.5', isRefreshing && 'animate-spin')} /> Refresh
              </button>
            ) : null}
            <button
              type="button"
              onClick={exportCsv}
              className="inline-flex items-center gap-1.5 rounded-control border border-line-subtle px-2.5 py-1.5 text-[12px] text-ink-secondary hover:bg-elevated"
            >
              <FileSpreadsheet className="h-3.5 w-3.5" /> CSV
            </button>
            <button
              type="button"
              onClick={exportJson}
              className="inline-flex items-center gap-1.5 rounded-control border border-line-subtle px-2.5 py-1.5 text-[12px] text-ink-secondary hover:bg-elevated"
            >
              <Download className="h-3.5 w-3.5" /> JSON
            </button>
            <button
              type="button"
              onClick={() => window.print()}
              className="inline-flex items-center gap-1.5 rounded-control border border-line-subtle px-2.5 py-1.5 text-[12px] text-ink-secondary hover:bg-elevated"
            >
              <Printer className="h-3.5 w-3.5" /> PDF
            </button>
            {onToggleExpand ? (
              <button
                type="button"
                onClick={onToggleExpand}
                className="inline-flex items-center gap-1 rounded-control border border-line-subtle px-2.5 py-1.5 text-[12px] text-ink-secondary hover:bg-elevated"
                title={expanded ? 'Exit full view' : 'Expand dashboard'}
              >
                {expanded ? <Minimize2 className="h-3.5 w-3.5" /> : <Maximize2 className="h-3.5 w-3.5" />}
              </button>
            ) : null}
          </div>
        </div>

        {artifact.executive_summary ? (
          <p className="mt-3 rounded-control bg-elevated px-3.5 py-2.5 text-[13px] leading-relaxed text-ink-primary">
            {artifact.executive_summary}
          </p>
        ) : null}

        {/* Data Coverage Strip */}
        {artifact.data_coverage.length > 0 ? (
          <div className="mt-3 flex flex-wrap gap-2">
            {artifact.data_coverage.map((c) => (
              <span
                key={c.source}
                title={c.detail}
                className="inline-flex items-center gap-1.5 rounded-full border border-line-subtle bg-elevated px-2.5 py-0.5 text-[11px] text-ink-secondary"
              >
                <span className="font-medium text-ink-primary">{c.source}:</span>
                <span className={c.status === 'MEASURED' ? 'text-emerald-600 dark:text-emerald-400' : 'text-amber-600 dark:text-amber-400'}>
                  {c.status}
                </span>
              </span>
            ))}
          </div>
        ) : null}
      </div>

      {/* Interactive KPI Grid */}
      {artifact.kpis.length > 0 ? (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {artifact.kpis.map((kpi) => {
            const isOpen = selectedKpi === kpi.id;
            return (
              <button
                key={kpi.id}
                type="button"
                onClick={() => setSelectedKpi(isOpen ? null : kpi.id)}
                className={cn(
                  'rounded-card border p-4 text-left transition hover:border-accent/50',
                  statusTone(kpi.status),
                )}
              >
                <div className="flex items-center justify-between text-[11px] font-medium uppercase tracking-wide opacity-80">
                  <span>{kpi.label}</span>
                  <span className="rounded bg-surface/70 px-1.5 py-0.5 text-[10px]">{kpi.data_state}</span>
                </div>
                <div className="mt-2 flex items-baseline gap-1.5">
                  <span className="text-[26px] font-bold text-ink-primary">
                    {kpi.value !== null && kpi.value !== undefined ? kpi.value : '—'}
                  </span>
                  {kpi.unit ? <span className="text-[12px] text-ink-muted">{kpi.unit}</span> : null}
                  {kpi.delta ? <span className="ml-auto text-[12px] font-semibold">{kpi.delta}</span> : null}
                </div>
                {kpi.explanation ? (
                  <p className={cn('mt-2 text-[12px] text-ink-secondary', !isOpen && 'line-clamp-2')}>
                    {kpi.explanation}
                  </p>
                ) : null}
              </button>
            );
          })}
        </div>
      ) : null}

      {/* Working vs. Not Working */}
      {(artifact.working_breakdown.working_well.length > 0 || artifact.working_breakdown.not_working.length > 0) ? (
        <div className="grid gap-3 md:grid-cols-3">
          <div className="rounded-card border border-emerald-500/25 bg-surface p-4">
            <div className="flex items-center gap-1.5 text-[12px] font-semibold text-emerald-600 dark:text-emerald-400">
              <CheckCircle2 className="h-4 w-4" /> What&apos;s Working
            </div>
            <ul className="mt-2 space-y-1.5 text-[12px] text-ink-secondary">
              {artifact.working_breakdown.working_well.length > 0
                ? artifact.working_breakdown.working_well.map((item, i) => <li key={i}>• {item}</li>)
                : <li className="text-ink-muted">No verified improvements yet.</li>}
            </ul>
          </div>
          <div className="rounded-card border border-rose-500/25 bg-surface p-4">
            <div className="flex items-center gap-1.5 text-[12px] font-semibold text-rose-600 dark:text-rose-400">
              <ShieldAlert className="h-4 w-4" /> Needs Attention
            </div>
            <ul className="mt-2 space-y-1.5 text-[12px] text-ink-secondary">
              {artifact.working_breakdown.not_working.length > 0
                ? artifact.working_breakdown.not_working.map((item, i) => <li key={i}>• {item}</li>)
                : <li className="text-ink-muted">No major regressions detected.</li>}
            </ul>
          </div>
          <div className="rounded-card border border-amber-500/25 bg-surface p-4">
            <div className="flex items-center gap-1.5 text-[12px] font-semibold text-amber-600 dark:text-amber-400">
              <HelpCircle className="h-4 w-4" /> Uncertain / Defer
            </div>
            <ul className="mt-2 space-y-1.5 text-[12px] text-ink-secondary">
              {[...artifact.working_breakdown.uncertain, ...artifact.working_breakdown.not_important_now].slice(0, 4).map((item, i) => (
                <li key={i}>• {item}</li>
              ))}
            </ul>
          </div>
        </div>
      ) : null}

      {/* Dynamic Charts */}
      {artifact.charts.length > 0 ? (
        <div className="grid gap-4 lg:grid-cols-2">
          {artifact.charts.map((chart) => (
            <ChartCard key={chart.id} chart={chart} />
          ))}
        </div>
      ) : null}

      {/* Priority Actions */}
      {artifact.actions.length > 0 ? (
        <div className="rounded-card border border-line-subtle bg-surface p-4">
          <h3 className="text-[14px] font-semibold text-ink-primary">Prioritized Actions</h3>
          <div className="mt-3 grid gap-2.5 md:grid-cols-2">
            {artifact.actions.map((act) => (
              <div key={act.id} className="rounded-control border border-line-subtle bg-elevated p-3">
                <div className="flex items-center justify-between gap-2">
                  <span className="rounded bg-accent/15 px-1.5 py-0.5 text-[11px] font-semibold text-accent">
                    {act.priority}
                  </span>
                  <span className="text-[11px] text-ink-muted">
                    {act.timeframe ? `${act.timeframe} · ` : ''}{act.impact} impact · {act.effort} effort
                  </span>
                </div>
                <div className="mt-1.5 text-[13px] font-medium text-ink-primary">{act.title}</div>
                <p className="mt-1 text-[12px] text-ink-secondary">{act.plain_explanation}</p>
                {act.finding_id ? (
                  <Link to={`/findings/${act.finding_id}`} className="mt-2 inline-block text-[11px] font-medium text-accent hover:underline">
                    Inspect finding & evidence →
                  </Link>
                ) : null}
              </div>
            ))}
          </div>
        </div>
      ) : null}

      {/* Filterable Tables */}
      {filteredTables.map((table) => (
        <div key={table.id} className="rounded-card border border-line-subtle bg-surface p-4">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-[14px] font-semibold text-ink-primary">{table.title}</h3>
              {table.description ? <p className="text-[12px] text-ink-muted">{table.description}</p> : null}
            </div>
            <div className="flex gap-1">
              {(['ALL', 'CRITICAL', 'HIGH', 'MEDIUM', 'LOW'] as const).map((lvl) => (
                <button
                  key={lvl}
                  type="button"
                  onClick={() => setSevFilter(lvl)}
                  className={cn(
                    'rounded-control px-2 py-1 text-[11px] font-medium',
                    sevFilter === lvl ? 'bg-accent text-white' : 'border border-line-subtle text-ink-secondary hover:bg-elevated',
                  )}
                >
                  {lvl}
                </button>
              ))}
            </div>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-[12px]">
              <thead className="border-b border-line-subtle text-[11px] uppercase tracking-wide text-ink-muted">
                <tr>
                  {table.columns.map((col) => (
                    <th key={col.key} className="px-3 py-2 font-medium">{col.label}</th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-line-subtle">
                {table.rows.map((row, rIdx) => (
                  <tr key={rIdx} className="hover:bg-elevated/50">
                    {table.columns.map((col) => (
                      <td key={col.key} className="px-3 py-2 text-ink-primary">
                        {String(row[col.key] ?? '—')}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ))}
    </div>
  );
}

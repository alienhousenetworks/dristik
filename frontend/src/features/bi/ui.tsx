import { useState, type ReactNode } from 'react';
import { Bar, BarChart, CartesianGrid, Cell, Legend, Line, LineChart, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { AlertTriangle, CheckCircle2, ExternalLink, XCircle } from 'lucide-react';
import { cn } from '@/lib/cn';
import { Th, Td, btn } from '@/features/brand-vault/ui';
import type { Chart, ChartType, Column, Coverage, Metric, QueryResult, Reference, Row, Source } from './api';

export const PALETTE = ['#0f766e', '#2563eb', '#d97706', '#7c3aed', '#db2777', '#059669', '#64748b', '#dc2626'];
export const PRESET_LABELS: Record<string, string> = {
  last_7_days: 'Last 7 days', last_28_days: 'Last 28 days', last_30_days: 'Last 30 days', last_90_days: 'Last 90 days', this_week: 'This week',
  last_week: 'Last week', this_month: 'This month', last_month: 'Last month', this_quarter: 'This quarter', last_quarter: 'Last quarter',
  year_to_date: 'Year to date', last_365_days: 'Last 365 days', custom: 'Custom range',
};
export const CHART_LABELS: Record<ChartType, string> = { auto: 'Automatic', kpi: 'Number', line: 'Line', bar: 'Bar', stacked_bar: 'Stacked bar', pie: 'Pie', table: 'Table only' };

export function fmt(v: unknown, unit = ''): string {
  if (v === null || v === undefined || v === '') return '—';
  if (typeof v !== 'number') return String(v);
  if (unit === '%') return `${Number(v.toFixed(1))}%`;
  if (unit === 'pts') return `${v > 0 ? '+' : ''}${Number(v.toFixed(1))} pts`;
  if (unit === 'USD') return `$${v.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  if (unit === 'currency') return v.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return Number.isInteger(v) ? v.toLocaleString() : Number(v.toFixed(2)).toLocaleString();
}
export const when = (s: string | null | undefined) => (s ? new Date(s).toLocaleString() : '—');

const STATUS_TONE: Record<string, string> = {
  MEASURED: 'bg-status-ok-bg text-status-ok', NOT_CONNECTED: 'bg-status-degraded-bg text-status-degraded', NOT_CONFIGURED: 'bg-status-degraded-bg text-status-degraded',
  NOT_MEASURED: 'bg-elevated text-ink-secondary', UNAVAILABLE: 'bg-status-failed-bg text-status-failed', RESTRICTED: 'bg-elevated text-ink-muted',
  ESTIMATED: 'bg-status-degraded-bg text-status-degraded', DERIVED: 'bg-status-info-bg text-status-info', ready: 'bg-status-ok-bg text-status-ok',
  failed: 'bg-status-failed-bg text-status-failed', ok: 'bg-status-ok-bg text-status-ok', invalid: 'bg-status-failed-bg text-status-failed', denied: 'bg-status-failed-bg text-status-failed',
  clarify: 'bg-status-degraded-bg text-status-degraded', active: 'bg-status-ok-bg text-status-ok', inactive: 'bg-elevated text-ink-muted',
};
export function Pill({ value, text }: { value: string; text?: string }) {
  return <span className={cn('inline-block whitespace-nowrap rounded px-1.5 py-0.5 text-[10px] font-semibold', STATUS_TONE[value] ?? 'bg-elevated text-ink-secondary')}>
    {text ?? value.replace(/_/g, ' ').toLowerCase()}</span>;
}

/** Renders **bold** markers from the analyst's deterministic templates without using HTML. */
export function Rich({ text }: { text: string }) {
  const parts = text.split('**');
  return <>{parts.map((p, i) => (i % 2 ? <strong key={i} className="font-semibold text-ink-primary">{p}</strong> : <span key={i}>{p}</span>))}</>;
}

function label(r: Row, keys: string[]) {
  return keys.map((k) => String(r[k] ?? '—')).join(' · ');
}

/** Pivot long rows (x, series, value) into one row per x with a key per series. */
function pivot(rows: Row[], x: string, series: string, y: string) {
  const names: string[] = [];
  const byX = new Map<string, Row>();
  for (const r of rows) {
    const s = String(r[series] ?? '—');
    if (!names.includes(s)) names.push(s);
    const k = String(r[x] ?? '—');
    const row = byX.get(k) ?? { [x]: k };
    row[s] = r[y];
    byX.set(k, row);
  }
  const data = [...byX.values()];
  if (x === 'date') data.sort((a, b) => String(a[x]).localeCompare(String(b[x])));
  return { data, names: names.slice(0, 8) };
}

export function ChartView({ chart, rows, columns, totals, height = 280 }: { chart: Chart; rows: Row[]; columns: Column[]; totals?: Row; height?: number }) {
  const metricCols = columns.filter((c) => c.kind === 'metric');
  const unitOf = (k: string) => chart.units?.[k] ?? columns.find((c) => c.key === k)?.unit ?? '';
  const nameOf = (k: string) => columns.find((c) => c.key === k)?.label ?? k;
  if (chart.type === 'table') return null;
  if (chart.type === 'kpi' || !chart.x) {
    return (
      <div className="grid grid-cols-2 gap-2 md:grid-cols-4" data-testid="kpi">
        {metricCols.map((c) => (
          <div key={c.key} className="rounded-card border border-line-subtle p-3">
            <div className="text-[12px] text-ink-muted">{c.label}</div>
            <div className="mt-1 text-[22px] font-semibold text-ink-primary">{fmt(totals?.[c.key], c.unit)}</div>
            {totals?.[`${c.key}__change`] !== undefined && totals?.[`${c.key}__change`] !== null && (
              <div className="text-[11px] text-ink-secondary">{fmt(totals[`${c.key}__change`], c.unit === '%' ? 'pts' : c.unit)} vs {fmt(totals[`${c.key}__prev`], c.unit)}</div>
            )}
          </div>
        ))}
      </div>
    );
  }
  const x = chart.x;
  const y0 = chart.y[0] ?? '';
  const plotted = rows.filter((r) => chart.y.some((k) => r[k] !== null && r[k] !== undefined));
  if (!plotted.length) return <p className="text-[12px] text-ink-muted">Nothing to chart: no measured values.</p>;
  const tip = (v: unknown, n: unknown) => {
    const key = chart.series ? y0 : String(n);
    return [fmt(v as number, unitOf(key)), chart.series ? String(n) : nameOf(key)] as [string, string];
  };
  if (chart.type === 'pie') {
    const y = y0;
    const data = plotted.map((r) => ({ name: String(r[x]), value: Number(r[y]) }));
    return (
      <div style={{ height }} role="img" aria-label={`Pie chart of ${nameOf(y)}`}>
        <ResponsiveContainer>
          <PieChart>
            <Pie data={data} dataKey="value" nameKey="name" outerRadius="80%" label={(p: { name?: string; value?: number }) => `${p.name}: ${fmt(p.value, unitOf(y))}`}>
              {data.map((_, i) => <Cell key={i} fill={PALETTE[i % PALETTE.length]} />)}
            </Pie>
            <Tooltip formatter={(v) => fmt(v as number, unitOf(y))} />
          </PieChart>
        </ResponsiveContainer>
      </div>
    );
  }
  let data: Row[];
  let keys: string[];
  if (chart.series) {
    const p = pivot(plotted, x, chart.series, y0);
    data = p.data;
    keys = p.names;
  } else {
    data = (x === 'date' ? [...plotted].sort((a, b) => String(a[x]).localeCompare(String(b[x]))) : plotted).map((r) => ({ ...r, [x]: label(r, [x]) }));
    keys = chart.y.flatMap((k) => (chart.compare && chart.y.length === 1 ? [`${k}__prev`, k] : [k]));
  }
  const name = (k: string) => (chart.series ? k : k.endsWith('__prev') ? `${nameOf(k.replace('__prev', ''))} (previous)` : nameOf(k));
  const color = (i: number, k: string) => (k.endsWith('__prev') ? '#94a3b8' : PALETTE[i % PALETTE.length]);
  const axisUnit = unitOf(y0);
  return (
    <div style={{ height }} role="img" aria-label={`${chart.type} chart of ${chart.y.map(nameOf).join(', ')} by ${x}`}>
      <ResponsiveContainer>
        {chart.type === 'line' ? (
          <LineChart data={data} margin={{ left: 4, right: 12, top: 8 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
            <XAxis dataKey={x} tick={{ fontSize: 10 }} />
            <YAxis tick={{ fontSize: 10 }} tickFormatter={(v) => fmt(v, axisUnit)} width={56} />
            <Tooltip formatter={tip} />
            <Legend wrapperStyle={{ fontSize: 11 }} />
            {keys.map((k, i) => <Line key={k} dataKey={k} name={name(k)} stroke={color(i, k)} strokeWidth={2} dot={{ r: 2 }} connectNulls={false} />)}
          </LineChart>
        ) : (
          <BarChart data={data} margin={{ left: 4, right: 12, top: 8 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
            <XAxis dataKey={x} tick={{ fontSize: 10 }} interval={0} angle={data.length > 6 ? -25 : 0} textAnchor={data.length > 6 ? 'end' : 'middle'} height={data.length > 6 ? 60 : 30} />
            <YAxis tick={{ fontSize: 10 }} tickFormatter={(v) => fmt(v, axisUnit)} width={56} />
            <Tooltip formatter={tip} />
            <Legend wrapperStyle={{ fontSize: 11 }} />
            {keys.map((k, i) => <Bar key={k} dataKey={k} name={name(k)} fill={color(i, k)} stackId={chart.type === 'stacked_bar' ? 's' : undefined} />)}
          </BarChart>
        )}
      </ResponsiveContainer>
    </div>
  );
}

export function ResultTable({ columns, rows, onRow, max = 200 }: { columns: Column[]; rows: Row[]; onRow?: (r: Row) => void; max?: number }) {
  if (!rows.length) return <p className="text-[12px] text-ink-muted">No rows.</p>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-[12px]">
        <thead><tr>{columns.map((c) => <Th key={c.key} className={c.kind !== 'dimension' ? 'text-right' : undefined}>{c.label}</Th>)}{onRow && <Th />}</tr></thead>
        <tbody>
          {rows.slice(0, max).map((r, i) => (
            <tr key={i} className="border-t border-line-subtle">
              {columns.map((c) => {
                const v = r[c.key];
                const tone = c.kind === 'change' && typeof v === 'number' && v !== 0
                  ? ((v > 0) !== !!columns.find((m) => m.key === c.key.replace('__change', ''))?.lower_is_better ? 'text-status-ok' : 'text-status-failed') : '';
                return <Td key={c.key} className={cn(c.kind !== 'dimension' && 'text-right tabular-nums', tone)}>{fmt(v, c.unit)}</Td>;
              })}
              {onRow && <Td><button type="button" className={btn} onClick={() => onRow(r)}>Evidence</button></Td>}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Records({ records }: { records: Row[] }) {
  if (!records.length) return <p className="text-[12px] text-ink-muted">No record-level observations.</p>;
  const keys = [...new Set(records.flatMap((r) => Object.keys(r)))].filter((k) => !['observation_id'].includes(k)).slice(0, 9);
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-[11px]">
        <thead><tr>{keys.map((k) => <Th key={k}>{k.replace(/_/g, ' ')}</Th>)}</tr></thead>
        <tbody>
          {records.map((r, i) => (
            <tr key={i} className="border-t border-line-subtle">
              {keys.map((k) => {
                const v = r[k];
                const s = v === null || v === undefined ? '—' : typeof v === 'boolean' ? (v ? 'yes' : 'no') : String(v);
                return <Td key={k}>{k === 'url' && typeof v === 'string' && /^https?:\/\//.test(v)
                  ? <a href={v} target="_blank" rel="noreferrer noopener" className="text-accent hover:underline">{s}</a>
                  : k.endsWith('_at') && typeof v === 'string' ? when(v) : s}</Td>;
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Section({ title, children, open = false }: { title: string; children: ReactNode; open?: boolean }) {
  const [o, setO] = useState(open);
  return (
    <div className="border-t border-line-subtle pt-2">
      <button type="button" className="text-[12px] font-medium text-ink-muted hover:text-ink-primary" aria-expanded={o} onClick={() => setO(!o)}>
        {o ? '▾' : '▸'} {title}
      </button>
      {o && <div className="mt-1.5">{children}</div>}
    </div>
  );
}

export function Warnings({ items }: { items?: string[] }) {
  if (!items?.length) return null;
  return (
    <ul className="space-y-1" aria-label="Missing-data warnings">
      {items.map((w, i) => <li key={i} className="flex gap-1.5 text-[12px] text-status-degraded"><AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />{w}</li>)}
    </ul>
  );
}

export function CoverageList({ items }: { items: Coverage[] }) {
  return (
    <ul className="space-y-1 text-[12px]">
      {items.map((c) => (
        <li key={c.dataset} className="flex flex-wrap items-center gap-2">
          <Pill value={c.status} /> <span className="font-medium">{c.label}</span>
          <span className="text-ink-muted">{c.rows_scanned ?? 0} rows read{c.last_data_at ? ` · newest ${String(c.last_data_at).slice(0, 10)}` : ''}
            {c.observations ? ` · ${c.observations.valid} of ${c.observations.scheduled} AI answers valid` : ''}{c.fresh === false ? ' · stale' : ''}</span>
          {c.reason && c.status !== 'MEASURED' && <span className="text-ink-secondary">— {c.reason}</span>}
        </li>
      ))}
    </ul>
  );
}

export function Sources({ items }: { items: Source[] }) {
  return (
    <ul className="space-y-1 text-[12px]">
      {items.map((s) => (
        <li key={s.dataset}><Pill value={s.evidence} /> <span className="font-medium">{s.label}</span> — {s.source}
          {s.link && <a href={s.link} className="ml-1 inline-flex items-center gap-0.5 text-accent hover:underline">open<ExternalLink className="h-3 w-3" /></a>}</li>
      ))}
    </ul>
  );
}

export function MetricDefs({ items }: { items: Metric[] }) {
  return (
    <dl className="space-y-1.5 text-[12px]">
      {items.map((m) => (
        <div key={m.key}><dt className="font-medium text-ink-primary">{m.label} <span className="font-normal text-ink-muted">({m.aggregation}{m.unit ? `, ${m.unit}` : ''}{m.lower_is_better ? ', lower is better' : ''})</span></dt>
          <dd className="text-ink-secondary">{m.definition}</dd></div>
      ))}
    </dl>
  );
}

export function ReferencesView({ items }: { items: Reference[] }) {
  if (!items.length) return <p className="text-[12px] text-ink-muted">No record-level references (first-party traffic, conversions and Search Console are aggregate-only).</p>;
  return <div className="space-y-2">{items.map((r, i) => (
    <div key={i}><div className="text-[11px] text-ink-muted">{Object.entries(r.row).map(([k, v]) => `${k}: ${v}`).join(' · ') || 'All rows'}</div><Records records={r.records} /></div>
  ))}</div>;
}

/** Every element an answer must carry: interpretation, metrics, dates, coverage, table, chart, sources, warnings and the calculation. */
export function ResultDetails({ res, onRow }: { res: Pick<QueryResult, 'interpretation' | 'date_range' | 'columns' | 'rows' | 'totals' | 'chart' | 'metrics' | 'coverage' | 'warnings'
  | 'explanations' | 'sources'> & Partial<Pick<QueryResult, 'references' | 'validation' | 'rows_total' | 'truncated'>>; onRow?: (r: Row) => void }) {
  const dr = res.date_range;
  return (
    <div className="space-y-3">
      <p className="text-[12px] text-ink-secondary" data-testid="interpretation">{res.interpretation}</p>
      <div className="flex flex-wrap gap-3 text-[11px] text-ink-muted">
        <span>Dates: {dr.start} to {dr.end}{dr.compare ? ` · compared with ${dr.compare.start} to ${dr.compare.end}` : ''}</span>
        {res.rows_total !== undefined && <span>{res.rows_total} row(s){res.truncated ? ' (truncated)' : ''}</span>}
        {res.validation && (
          <span className={cn('inline-flex items-center gap-1', res.validation.passed ? 'text-status-ok' : 'text-status-failed')}>
            {res.validation.passed ? <CheckCircle2 className="h-3 w-3" /> : <XCircle className="h-3 w-3" />}Validation {res.validation.passed ? 'passed' : 'failed'}
          </span>
        )}
      </div>
      <Warnings items={res.warnings} />
      <ChartView chart={res.chart} rows={res.rows} columns={res.columns} totals={res.totals} />
      {res.chart.x && <ResultTable columns={res.columns} rows={res.rows} onRow={onRow} />}
      <Section title="How it was calculated" open>
        <ul className="list-disc space-y-0.5 pl-4 text-[12px] text-ink-secondary">{res.explanations.map((x, i) => <li key={i}>{x}</li>)}</ul>
      </Section>
      <Section title="Metrics used"><MetricDefs items={res.metrics} /></Section>
      <Section title="Data coverage"><CoverageList items={res.coverage} /></Section>
      <Section title="Sources"><Sources items={res.sources} /></Section>
      {res.references && <Section title="Source references"><ReferencesView items={res.references} /></Section>}
      {res.validation && <Section title="Validation checks">
        <ul className="text-[12px]">{res.validation.checks.map((c, i) => <li key={i} className={c.passed ? 'text-ink-secondary' : 'text-status-failed'}>{c.passed ? '✓' : '✗'} {c.check}{c.detail ? ` — ${c.detail}` : ''}</li>)}</ul>
      </Section>}
    </div>
  );
}

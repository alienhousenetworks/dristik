import { useState, type ReactNode } from 'react';
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { AlertTriangle, ArrowDown, ArrowUp, CheckCircle2, CircleSlash, MinusCircle, XCircle } from 'lucide-react';
import { cn } from '@/lib/cn';
import { SOURCE_CATEGORIES, type Filters, type Mean, type Rate, type Trend, type TrendPointData } from './api';

/** Categorical slots in fixed order (tokens.css --series-N). Colour follows the entity, never its rank. */
export const SERIES = Array.from({ length: 8 }, (_, i) => `var(--series-${i + 1})`);
export const OTHER_COLOR = 'var(--sev-info)';
export const BRAND_COLOR = 'var(--series-1)';

export function colorFor(key: string, order: string[]): string {
  const i = order.indexOf(key);
  return (i >= 0 && SERIES[i]) || OTHER_COLOR;
}

export function fmtPct(v: number | null | undefined): string {
  return v === null || v === undefined ? '—' : `${v}%`;
}

export function RateText({ rate, compact = false }: { rate?: Rate | null; compact?: boolean }) {
  if (!rate || rate.value === null) {
    return (
      <span className="text-ink-muted" title="Not measured: no valid observations in this selection">
        —{!compact && <span className="ml-1 text-[11px]">not measured</span>}
      </span>
    );
  }
  return (
    <span title={`${rate.numerator} of ${rate.denominator} valid observations`}>
      <span className="font-medium text-ink-primary">{rate.value}%</span>
      {!compact && <span className="ml-1 text-[11px] text-ink-muted">{rate.numerator}/{rate.denominator}</span>}
    </span>
  );
}

export function MeanText({ mean, prefix = '' }: { mean?: Mean | null; prefix?: string }) {
  if (!mean || mean.value === null) return <span className="text-ink-muted">—</span>;
  return <span title={`Average of ${mean.n} observations`}>{prefix}{mean.value}</span>;
}

export function Delta({ pts, invert = false, unit = 'pts' }: { pts: number | null | undefined; invert?: boolean; unit?: string }) {
  if (pts === null || pts === undefined) return <span className="text-[11px] text-ink-muted">no comparison</span>;
  if (pts === 0) return <span className="text-[11px] text-ink-muted">no change</span>;
  const good = invert ? pts < 0 : pts > 0;
  return (
    <span className={cn('inline-flex items-center gap-0.5 text-[11px] font-medium', good ? 'text-status-ok' : 'text-status-failed')}>
      {pts > 0 ? <ArrowUp className="h-3 w-3" aria-hidden /> : <ArrowDown className="h-3 w-3" aria-hidden />}
      {Math.abs(pts)} {unit}
      <span className="sr-only">{good ? 'improved' : 'worsened'}</span>
    </span>
  );
}

export function MetricTile({ label, children, sub, footer }: { label: string; children: ReactNode; sub?: ReactNode; footer?: ReactNode }) {
  return (
    <div className="rounded-card border border-line-subtle bg-surface p-4">
      <div className="text-[12px] font-medium text-ink-secondary">{label}</div>
      <div className="mt-1 text-[24px] leading-tight text-ink-primary">{children}</div>
      {sub && <div className="mt-1 text-[11px] text-ink-muted">{sub}</div>}
      {footer && <div className="mt-2">{footer}</div>}
    </div>
  );
}

export function Card({ title, actions, children, className }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={cn('rounded-card border border-line-subtle bg-surface p-4', className)}>
      {(title || actions) && (
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          {title && <h2 className="text-[14px] font-semibold text-ink-primary">{title}</h2>}
          {actions}
        </div>
      )}
      {children}
    </section>
  );
}

const STATUS_META: Record<string, { label: string; icon: typeof CheckCircle2; tone: string }> = {
  SUCCESS: { label: 'Observed', icon: CheckCircle2, tone: 'text-status-ok' },
  FAILED: { label: 'Failed', icon: XCircle, tone: 'text-status-failed' },
  UNAVAILABLE: { label: 'Unavailable', icon: CircleSlash, tone: 'text-status-unknown' },
  EMPTY: { label: 'Empty answer', icon: MinusCircle, tone: 'text-status-degraded' },
};

export function ObsStatus({ status }: { status: string }) {
  const m = STATUS_META[status] ?? { label: status, icon: AlertTriangle, tone: 'text-status-unknown' };
  const Icon = m.icon;
  return (
    <span className={cn('inline-flex items-center gap-1 text-[12px]', m.tone)}>
      <Icon className="h-3.5 w-3.5" aria-hidden /> {m.label}
    </span>
  );
}

/** Yes / no / not measured, never colour alone. */
export function Flag({ value, yes = 'Yes', no = 'No' }: { value: boolean | null | undefined; yes?: string; no?: string }) {
  if (value === null || value === undefined) return <span className="text-[12px] text-ink-muted">n/a</span>;
  return value ? (
    <span className="inline-flex items-center gap-1 text-[12px] text-status-ok"><CheckCircle2 className="h-3.5 w-3.5" aria-hidden />{yes}</span>
  ) : (
    <span className="inline-flex items-center gap-1 text-[12px] text-ink-secondary"><MinusCircle className="h-3.5 w-3.5" aria-hidden />{no}</span>
  );
}

export const METRIC_LABELS: Record<string, string> = {
  brand_mention_rate: 'Brand mention rate',
  share_of_voice: 'Share of voice',
  citation_frequency: 'Citation frequency',
  citation_share: 'Citation share',
  recommendation_rate: 'Recommendation rate',
  response_coverage: 'Response coverage',
};

type Metric = keyof Pick<TrendPointData, 'brand_mention_rate' | 'share_of_voice' | 'citation_frequency' | 'citation_share' | 'recommendation_rate' | 'response_coverage'>;

const TOOLTIP_STYLE = { backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-subtle)', borderRadius: 8, fontSize: 12, color: 'var(--text-primary)' };
const AXIS_TICK = { fill: 'var(--text-muted)', fontSize: 11 };

export interface ChartSeries {
  key: string;
  label: string;
  color: string;
  values: Record<string, number | null>;
}

/** Percentage lines on one 0–100 axis, with a table view of the same numbers. */
export function PercentLines({ series, height = 240, emptyText = 'No observations in this period yet.', unit = '%' }: { series: ChartSeries[]; height?: number; emptyText?: string; unit?: string }) {
  const [table, setTable] = useState(false);
  const buckets = Array.from(new Set(series.flatMap((s) => Object.keys(s.values)))).sort();
  if (!buckets.length) return <p className="py-8 text-center text-[13px] text-ink-muted">{emptyText}</p>;
  const data = buckets.map((b) => ({ bucket: b, ...Object.fromEntries(series.map((s) => [s.key, s.values[b] ?? null])) }));
  const single = series.length === 1;
  return (
    <div>
      <div className="mb-1 flex justify-end">
        <button type="button" onClick={() => setTable((t) => !t)} className="text-[11px] text-accent hover:underline">
          {table ? 'Show chart' : 'Show table'}
        </button>
      </div>
      {table ? (
        <div className="max-h-[320px] overflow-auto">
          <table className="w-full text-[12px]">
            <thead className="text-left text-ink-secondary">
              <tr><th className="py-1 pr-3">Period</th>{series.map((s) => <th key={s.key} className="py-1 pr-3">{s.label}</th>)}</tr>
            </thead>
            <tbody>
              {data.map((row) => (
                <tr key={row.bucket} className="border-t border-line-subtle">
                  <td className="py-1 pr-3">{row.bucket}</td>
                  {series.map((s) => <td key={s.key} className="py-1 pr-3">{((v) => (v === null || v === undefined ? '—' : `${v}${unit}`))((row as unknown as Record<string, number | null>)[s.key])}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div style={{ width: '100%', height }}>
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={data} margin={{ top: 8, right: 16, left: -16, bottom: 4 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--border-subtle)" vertical={false} />
              <XAxis dataKey="bucket" tick={AXIS_TICK} stroke="var(--border-subtle)" />
              <YAxis domain={[0, 100]} tick={AXIS_TICK} stroke="var(--border-subtle)" unit={unit} />
              <Tooltip contentStyle={TOOLTIP_STYLE} formatter={(v) => (v === null || v === undefined ? 'not measured' : `${v}${unit}`)} />
              {!single && <Legend wrapperStyle={{ fontSize: 12 }} />}
              {series.map((s) => (
                <Line key={s.key} type="monotone" dataKey={s.key} name={s.label} stroke={s.color} strokeWidth={2}
                  dot={{ r: 4, strokeWidth: 2, stroke: 'var(--bg-surface)', fill: s.color }} activeDot={{ r: 6 }} connectNulls={false}
                  isAnimationActive={false} />
              ))}
            </LineChart>
          </ResponsiveContainer>
        </div>
      )}
    </div>
  );
}

export function trendSeries(trend: Trend | undefined, metric: Metric, order: string[]): ChartSeries[] {
  return (trend?.series ?? []).map((s) => ({
    key: s.key,
    label: s.label === 'all' ? (METRIC_LABELS[metric] ?? metric) : s.label,
    color: trend?.by ? colorFor(s.key, order) : BRAND_COLOR,
    values: Object.fromEntries(s.points.map((p) => [p.bucket, p[metric]])),
  }));
}

export function MetricSelect({ value, onChange }: { value: string; onChange: (v: Metric) => void }) {
  return (
    <select aria-label="Metric" value={value} onChange={(e) => onChange(e.target.value as Metric)}
      className="rounded-control border border-line-subtle bg-surface px-2 py-1 text-[12px]">
      {Object.entries(METRIC_LABELS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
    </select>
  );
}
export type { Metric };

export const DAY_OPTIONS = [7, 30, 90, 180, 365];

const SOURCE_CATEGORY_LABEL: Record<string, string> = {
  OWNED: 'Owned', COMPETITOR: 'Competitor', EDITORIAL: 'Editorial', UGC: 'User-generated', REFERENCE: 'Reference',
  OTHER: 'Other', UNKNOWN: 'Unknown',
};

export function FilterBar({ filters, onChange, engines, locations, categories, campaigns, tags, sourceFilters = false, competitors }: {
  filters: Filters;
  onChange: (f: Filters) => void;
  engines: { key: string; name: string }[];
  locations?: { key: string; label: string }[];
  categories?: Record<string, string>;
  campaigns?: string[];
  tags?: string[];
  /** Citation & source screens: competitor, source category and a date range. */
  sourceFilters?: boolean;
  competitors?: { key: string; name: string }[];
}) {
  const sel = 'rounded-control border border-line-subtle bg-surface px-2 py-1 text-[12px]';
  return (
    <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Filters">
      <select aria-label="Period" className={sel} value={filters.days} onChange={(e) => onChange({ ...filters, days: Number(e.target.value) })}>
        {DAY_OPTIONS.map((d) => <option key={d} value={d}>Last {d} days</option>)}
      </select>
      <select aria-label="Engine" className={sel} value={filters.engines?.[0] ?? ''}
        onChange={(e) => onChange({ ...filters, engines: e.target.value ? [e.target.value] : undefined })}>
        <option value="">All engines</option>
        {engines.map((e) => <option key={e.key} value={e.key}>{e.name}</option>)}
      </select>
      {locations && locations.length > 1 && (
        <select aria-label="Location" className={sel} value={filters.locations?.[0] ?? ''}
          onChange={(e) => onChange({ ...filters, locations: e.target.value ? [e.target.value] : undefined })}>
          <option value="">All locations</option>
          {locations.map((l) => <option key={l.key} value={l.key}>{l.label}</option>)}
        </select>
      )}
      {categories && (
        <select aria-label="Category" className={sel} value={filters.category ?? ''} onChange={(e) => onChange({ ...filters, category: e.target.value || undefined })}>
          <option value="">All categories</option>
          {Object.entries(categories).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
      )}
      {campaigns && campaigns.length > 0 && (
        <select aria-label="Campaign" className={sel} value={filters.campaign ?? ''} onChange={(e) => onChange({ ...filters, campaign: e.target.value || undefined })}>
          <option value="">All campaigns</option>
          {campaigns.map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
      )}
      {tags && tags.length > 0 && (
        <select aria-label="Tag" className={sel} value={filters.tag ?? ''} onChange={(e) => onChange({ ...filters, tag: e.target.value || undefined })}>
          <option value="">All tags</option>
          {tags.map((t) => <option key={t} value={t}>#{t}</option>)}
        </select>
      )}
      {sourceFilters && competitors && competitors.length > 0 && (
        <select aria-label="Competitor" className={sel} value={filters.competitor ?? ''} onChange={(e) => onChange({ ...filters, competitor: e.target.value || undefined })}>
          <option value="">All competitors</option>
          {competitors.map((c) => <option key={c.key} value={c.key}>{c.name}</option>)}
        </select>
      )}
      {sourceFilters && (
        <select aria-label="Source category" className={sel} value={filters.source_category ?? ''} onChange={(e) => onChange({ ...filters, source_category: e.target.value || undefined })}>
          <option value="">All source types</option>
          {SOURCE_CATEGORIES.map((c) => <option key={c} value={c}>{SOURCE_CATEGORY_LABEL[c]}</option>)}
        </select>
      )}
      {sourceFilters && (
        <span className="inline-flex items-center gap-1 text-[12px] text-ink-secondary">
          <input type="date" aria-label="From date" className={sel} value={filters.date_from ?? ''} onChange={(e) => onChange({ ...filters, date_from: e.target.value || undefined })} />
          to
          <input type="date" aria-label="To date" className={sel} value={filters.date_to ?? ''} onChange={(e) => onChange({ ...filters, date_to: e.target.value || undefined })} />
          {(filters.date_from || filters.date_to) && (
            <button type="button" className="text-[11px] text-accent hover:underline" onClick={() => onChange({ ...filters, date_from: undefined, date_to: undefined })}>clear dates</button>
          )}
        </span>
      )}
    </div>
  );
}

export function locationLabel(key: string): string {
  const [country, place, lang] = key.split('|');
  const title = (t: string) => t.replace(/\b\w/g, (c) => c.toUpperCase());
  const where = place ? `${title(place.replace(/^@/, ''))}, ${country}` : country;
  return `${where} (${lang || 'en'})`;
}

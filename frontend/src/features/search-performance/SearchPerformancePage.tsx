import { useMemo, useState } from 'react';
import { ArrowDown, ArrowUp, ExternalLink, Loader2, RefreshCw, Search } from 'lucide-react';
import { Link, useNavigate } from '@/lib/projectRouting';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { MeasurementBadge, MetricCard, actionLink } from '@/components/measurement/MetricCard';
import { relativeTime, type MeasurementStatus } from '@/components/measurement/types';
import { cn } from '@/lib/cn';
import { useActiveProject } from '@/stores/projectStore';
import {
  useBindProperty,
  useSearchPerformance,
  useSyncSearchPerformance,
  type DimensionRow,
  type Opportunity,
  type PageRow,
  type PerformanceKpi,
  type PerformanceSource,
  type Project,
  type QueryRow,
  type SearchPerformancePayload,
} from '@/features/projects/api';

const fmt = (v: number | null | undefined, digits = 0) =>
  v === null || v === undefined ? '—' : v.toLocaleString(undefined, { maximumFractionDigits: digits, minimumFractionDigits: 0 });

function ChangeChip({ change, pct, higherIsBetter, unit }: { change: number | null; pct: number | null; higherIsBetter: boolean; unit?: string }) {
  if (change === null || change === 0) return null;
  const good = higherIsBetter ? change > 0 : change < 0;
  const Icon = change > 0 ? ArrowUp : ArrowDown;
  const label = pct !== null ? `${Math.abs(pct).toFixed(1)}%` : `${Math.abs(change).toFixed(unit === 'position' ? 1 : 0)}`;
  return (
    <span
      className={cn('inline-flex items-center gap-0.5 text-[11px] font-medium', good ? 'text-status-ok' : 'text-status-failed')}
      title={`Change versus the previous window of the same length`}
    >
      <Icon className="h-3 w-3" />
      {label}
    </span>
  );
}

function KpiCard({ kpi }: { kpi: PerformanceKpi }) {
  return (
    <div className="relative">
      <MetricCard env={kpi.envelope} />
      {kpi.change !== null ? (
        <div className="absolute bottom-3 right-4 flex flex-col items-end">
          <ChangeChip change={kpi.change} pct={kpi.change_pct} higherIsBetter={kpi.higher_is_better} unit={kpi.envelope.unit} />
          <span className="text-[10px] text-ink-muted">prev {fmt(kpi.previous, kpi.envelope.unit === 'position' || kpi.envelope.unit === 'percent' ? 1 : 0)}</span>
        </div>
      ) : null}
    </div>
  );
}

function SourceCard({ source, project }: { source: PerformanceSource; project: Project }) {
  const bind = useBindProperty(project.project_id);
  const link = actionLink(source.action ?? null);
  const snap = source.snapshot;
  return (
    <div className="rounded-card border border-line-subtle bg-surface p-4">
      <div className="flex items-start justify-between gap-2">
        <div>
          <div className="text-[13px] font-semibold text-ink-primary">{source.label}</div>
          <div className="text-[11px] text-ink-muted">
            {source.connection.linked
              ? `Connected via ${source.connection.source === 'integrations_catalog' ? 'Integrations' : 'SEO workspace'}`
              : 'Not connected'}
          </div>
        </div>
        <MeasurementBadge status={source.status as MeasurementStatus} />
      </div>
      {snap ? (
        <dl className="mt-3 grid grid-cols-2 gap-x-3 gap-y-1 text-[11px]">
          <dt className="text-ink-muted">Last sync</dt>
          <dd className="text-ink-secondary" title={snap.collected_at}>{relativeTime(snap.collected_at)}</dd>
          <dt className="text-ink-muted">Window</dt>
          <dd className="text-ink-secondary">{snap.period_start} → {snap.period_end}</dd>
          <dt className="text-ink-muted">Property</dt>
          <dd className="truncate text-ink-secondary" title={snap.property_id ?? ''}>{snap.property_id ?? '—'}</dd>
        </dl>
      ) : null}
      {source.reason ? <p className="mt-2 text-[12px] text-ink-secondary">{source.reason}</p> : null}
      {snap?.partial_errors.length ? (
        <details className="mt-2 text-[11px] text-status-degraded">
          <summary className="cursor-pointer">{snap.partial_errors.length} partial issue(s)</summary>
          <ul className="mt-1 list-disc pl-4">
            {snap.partial_errors.map((e) => (
              <li key={e}>{e}</li>
            ))}
          </ul>
        </details>
      ) : null}
      {source.available_properties.length > 0 ? (
        <label className="mt-3 block text-[11px] text-ink-muted">
          Property for this project
          <select
            value={source.bound_property ?? ''}
            disabled={bind.isPending}
            onChange={(e) => {
              const chosen = source.available_properties.find((p) => p.property_id === e.target.value);
              bind.mutate({ provider: source.provider, property_id: e.target.value || null, label: chosen?.label });
            }}
            className="mt-1 w-full rounded-control border border-line-subtle bg-surface px-2 py-1.5 text-[12px] text-ink-primary"
          >
            <option value="">Match by domain automatically</option>
            {source.available_properties.map((p) => (
              <option key={p.property_id} value={p.property_id}>
                {p.label}
              </option>
            ))}
          </select>
        </label>
      ) : null}
      {bind.error ? <p className="mt-1 text-[11px] text-status-failed">{(bind.error as Error).message}</p> : null}
      {link && !source.connection.linked ? (
        <Link to={link.to} className="mt-3 inline-block text-[12px] font-medium text-accent hover:text-accent-hover">
          {link.label} →
        </Link>
      ) : null}
    </div>
  );
}

type SortDir = 'asc' | 'desc';
function useSorted<T>(rows: T[], initial: keyof T, filter: (r: T) => boolean) {
  const [key, setKey] = useState<keyof T>(initial);
  const [dir, setDir] = useState<SortDir>('desc');
  const sorted = useMemo(() => {
    const out = rows.filter(filter);
    out.sort((a, b) => {
      const av = a[key] as unknown;
      const bv = b[key] as unknown;
      if (av === null || av === undefined) return 1;
      if (bv === null || bv === undefined) return -1;
      const cmp = typeof av === 'number' && typeof bv === 'number' ? av - bv : String(av).localeCompare(String(bv));
      return dir === 'asc' ? cmp : -cmp;
    });
    return out;
  }, [rows, key, dir, filter]);
  const header = (k: keyof T, label: string, align: 'left' | 'right' = 'right') => (
    <th className={cn('px-3 py-2 font-medium', align === 'right' ? 'text-right' : 'text-left')}>
      <button
        type="button"
        onClick={() => {
          if (k === key) setDir(dir === 'asc' ? 'desc' : 'asc');
          else {
            setKey(k);
            setDir('desc');
          }
        }}
        className="inline-flex items-center gap-0.5 hover:text-ink-primary"
      >
        {label}
        {k === key ? dir === 'asc' ? <ArrowUp className="h-3 w-3" /> : <ArrowDown className="h-3 w-3" /> : null}
      </button>
    </th>
  );
  return { sorted, header };
}

function TableShell({ children, footer }: { children: React.ReactNode; footer?: React.ReactNode }) {
  return (
    <div className="overflow-hidden rounded-card border border-line-subtle bg-surface">
      <div className="max-h-[560px] overflow-auto">
        <table className="w-full text-[12px]">{children}</table>
      </div>
      {footer ? <div className="border-t border-line-subtle bg-elevated px-3 py-2 text-[11px] text-ink-muted">{footer}</div> : null}
    </div>
  );
}

function QueriesTable({ data }: { data: SearchPerformancePayload }) {
  const [q, setQ] = useState('');
  const filter = useMemo(() => (r: QueryRow) => !q || r.query.toLowerCase().includes(q.toLowerCase()), [q]);
  const { sorted, header } = useSorted<QueryRow>(data.queries.rows, 'clicks', filter);
  if (data.queries.rows.length === 0)
    return <EmptyState variant="not_measured" title="No query rows" description={data.sources.google_search_console.reason ?? 'Sync Search Console to see queries.'} />;
  return (
    <div className="space-y-2">
      <FilterBox value={q} onChange={setQ} placeholder="Filter queries" />
      <TableShell
        footer={`Top ${data.queries.row_count} queries by clicks${data.queries.cap_reached ? ' (collection cap reached; lower-volume queries are not listed)' : ''}. Google omits anonymised queries.`}
      >
        <thead className="sticky top-0 bg-elevated text-ink-muted">
          <tr>
            {header('query', 'Query', 'left')}
            {header('clicks', 'Clicks')}
            {header('clicks_change', 'Δ clicks')}
            {header('impressions', 'Impressions')}
            {header('ctr', 'CTR %')}
            {header('position', 'Position')}
          </tr>
        </thead>
        <tbody>
          {sorted.map((r) => (
            <tr key={r.query} className="border-t border-line-subtle">
              <td className="max-w-[360px] truncate px-3 py-1.5 text-ink-primary" title={r.query}>{r.query}</td>
              <td className="px-3 py-1.5 text-right font-medium">{fmt(r.clicks)}</td>
              <td className="px-3 py-1.5 text-right">
                {r.clicks_change === null ? <span className="text-ink-muted">new</span> : <ChangeChip change={r.clicks_change} pct={null} higherIsBetter />}
              </td>
              <td className="px-3 py-1.5 text-right">{fmt(r.impressions)}</td>
              <td className="px-3 py-1.5 text-right">{fmt(r.ctr, 2)}</td>
              <td className="px-3 py-1.5 text-right">{fmt(r.position, 1)}</td>
            </tr>
          ))}
        </tbody>
      </TableShell>
    </div>
  );
}

function PagesTable({ data }: { data: SearchPerformancePayload }) {
  const [q, setQ] = useState('');
  const filter = useMemo(() => (r: PageRow) => !q || r.page.toLowerCase().includes(q.toLowerCase()), [q]);
  const { sorted, header } = useSorted<PageRow>(data.pages.rows, 'clicks', filter);
  if (data.pages.rows.length === 0)
    return <EmptyState variant="not_measured" title="No page rows" description="Sync Search Console or GA4 to see pages." />;
  return (
    <div className="space-y-2">
      <FilterBox value={q} onChange={setQ} placeholder="Filter pages" />
      <TableShell
        footer={`${data.pages.row_count} pages · ${data.pages.joined_rows} matched in both sources. Join rule: ${data.pages.join_rule}${data.pages.cap_reached ? ' Search Console page cap reached.' : ''}`}
      >
        <thead className="sticky top-0 bg-elevated text-ink-muted">
          <tr>
            {header('path', 'Page', 'left')}
            {header('clicks', 'Clicks')}
            {header('clicks_change', 'Δ clicks')}
            {header('impressions', 'Impr.')}
            {header('position', 'Pos.')}
            {header('sessions', 'Sessions')}
            {header('engagement_rate', 'Engaged %')}
            {header('conversions', 'Conv.')}
            {header('revenue', 'Revenue')}
          </tr>
        </thead>
        <tbody>
          {sorted.map((r) => (
            <tr key={`${r.host}${r.path}`} className="border-t border-line-subtle">
              <td className="max-w-[320px] px-3 py-1.5">
                <a href={r.page} target="_blank" rel="noreferrer noopener" className="inline-flex max-w-full items-center gap-1 truncate text-ink-primary hover:text-accent" title={r.page}>
                  <span className="truncate">{r.host && r.host !== data.domain ? `${r.host}${r.path}` : r.path}</span>
                  <ExternalLink className="h-3 w-3 shrink-0 text-ink-muted" />
                </a>
                {r.sources.length === 1 ? (
                  <span className="ml-1 text-[10px] text-ink-muted">{r.sources[0] === 'google_analytics_4' ? 'GA4 only' : 'GSC only'}</span>
                ) : null}
              </td>
              <td className="px-3 py-1.5 text-right font-medium">{fmt(r.clicks)}</td>
              <td className="px-3 py-1.5 text-right">{r.clicks_change === null ? '—' : <ChangeChip change={r.clicks_change} pct={null} higherIsBetter />}</td>
              <td className="px-3 py-1.5 text-right">{fmt(r.impressions)}</td>
              <td className="px-3 py-1.5 text-right">{fmt(r.position, 1)}</td>
              <td className="px-3 py-1.5 text-right">{fmt(r.sessions)}</td>
              <td className="px-3 py-1.5 text-right">{fmt(r.engagement_rate, 1)}</td>
              <td className="px-3 py-1.5 text-right">{fmt(r.conversions)}</td>
              <td className="px-3 py-1.5 text-right">{fmt(r.revenue)}</td>
            </tr>
          ))}
        </tbody>
      </TableShell>
    </div>
  );
}

const OPP_LABEL: Record<Opportunity['type'], string> = {
  striking_distance: 'Striking distance',
  low_ctr: 'Low CTR',
  declining_page: 'Declining page',
  no_conversions: 'No conversions',
  cannibalization: 'Cannibalization',
};

function Opportunities({ data }: { data: SearchPerformancePayload }) {
  const [type, setType] = useState<Opportunity['type'] | 'all'>('all');
  const counts = data.opportunities.reduce<Record<string, number>>((acc, o) => ({ ...acc, [o.type]: (acc[o.type] ?? 0) + 1 }), {});
  const rows = data.opportunities.filter((o) => type === 'all' || o.type === type);
  if (data.opportunities.length === 0)
    return (
      <EmptyState
        variant="not_measured"
        title="No opportunities found"
        description="Opportunities are derived from stored Search Console and GA4 rows. Sync both sources, or wait for more data."
      />
    );
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-1.5">
        {(['all', ...Object.keys(OPP_LABEL)] as const).map((t) => (
          <button
            key={t}
            type="button"
            onClick={() => setType(t as Opportunity['type'] | 'all')}
            className={cn(
              'rounded-full border px-2.5 py-1 text-[12px]',
              type === t ? 'border-accent bg-accent-soft text-accent' : 'border-line-subtle text-ink-secondary hover:bg-elevated',
            )}
          >
            {t === 'all' ? `All (${data.opportunities.length})` : `${OPP_LABEL[t as Opportunity['type']]} (${counts[t] ?? 0})`}
          </button>
        ))}
      </div>
      <ul className="space-y-2">
        {rows.map((o) => (
          <li key={o.id} className="rounded-card border border-line-subtle bg-surface p-3">
            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <span className="rounded border border-line-subtle px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-ink-muted">
                    {OPP_LABEL[o.type]}
                  </span>
                  <span className="truncate text-[13px] font-medium text-ink-primary">{o.title}</span>
                </div>
                <p className="mt-1 text-[12px] text-ink-secondary">{o.detail}</p>
                <p className="mt-1 text-[11px] text-ink-muted">Rule: {o.rule}</p>
              </div>
              {o.page ? (
                <Link
                  to={`/audits/new?url=${encodeURIComponent(o.page)}`}
                  className="shrink-0 rounded-control border border-line-subtle px-2.5 py-1 text-[12px] text-ink-secondary hover:bg-elevated"
                >
                  Audit page
                </Link>
              ) : null}
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}

function DimensionTable({ rows, dim, title }: { rows: DimensionRow[]; dim: keyof DimensionRow; title: string }) {
  if (rows.length === 0) return null;
  return (
    <div>
      <h3 className="mb-1.5 text-[13px] font-semibold text-ink-primary">{title}</h3>
      <TableShell>
        <thead className="bg-elevated text-ink-muted">
          <tr>
            <th className="px-3 py-2 text-left font-medium">{title}</th>
            <th className="px-3 py-2 text-right font-medium">Clicks</th>
            <th className="px-3 py-2 text-right font-medium">Impressions</th>
            <th className="px-3 py-2 text-right font-medium">CTR %</th>
            <th className="px-3 py-2 text-right font-medium">Position</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={String(r[dim])} className="border-t border-line-subtle">
              <td className="px-3 py-1.5 uppercase text-ink-primary">{String(r[dim] ?? '—')}</td>
              <td className="px-3 py-1.5 text-right">{fmt(r.clicks)}</td>
              <td className="px-3 py-1.5 text-right">{fmt(r.impressions)}</td>
              <td className="px-3 py-1.5 text-right">{fmt(r.ctr, 2)}</td>
              <td className="px-3 py-1.5 text-right">{fmt(r.position, 1)}</td>
            </tr>
          ))}
        </tbody>
      </TableShell>
    </div>
  );
}

function FilterBox({ value, onChange, placeholder }: { value: string; onChange: (v: string) => void; placeholder: string }) {
  return (
    <label className="flex max-w-xs items-center gap-2 rounded-control border border-line-subtle bg-surface px-2.5 py-1.5">
      <Search className="h-3.5 w-3.5 text-ink-muted" />
      <input value={value} onChange={(e) => onChange(e.target.value)} placeholder={placeholder} className="w-full bg-transparent text-[12px] focus:outline-none" />
    </label>
  );
}

function BrandedSplit({ data }: { data: SearchPerformancePayload }) {
  const b = data.branded;
  return (
    <div className="rounded-card border border-line-subtle bg-surface p-4">
      <div className="flex items-center justify-between">
        <h3 className="text-[13px] font-semibold text-ink-primary">Branded vs non-branded</h3>
        <MeasurementBadge status={b.status as MeasurementStatus} />
      </div>
      {b.status === 'DERIVED' ? (
        <>
          <div className="mt-3 flex h-2 overflow-hidden rounded-full bg-elevated">
            <div className="bg-accent" style={{ width: `${b.branded_click_share ?? 0}%` }} />
          </div>
          <div className="mt-2 flex justify-between text-[12px]">
            <span className="text-ink-primary">Branded {fmt(b.branded_clicks)} clicks ({fmt(b.branded_click_share, 1)}%)</span>
            <span className="text-ink-secondary">Non-branded {fmt(b.non_branded_clicks)}</span>
          </div>
          <p className="mt-1 text-[11px] text-ink-muted">
            {b.basis} Brand terms: {b.terms.join(', ')}.
          </p>
        </>
      ) : (
        <p className="mt-2 text-[12px] text-ink-secondary">{b.reason}</p>
      )}
    </div>
  );
}

const TABS = ['opportunities', 'pages', 'queries', 'markets', 'sitemaps'] as const;
type Tab = (typeof TABS)[number];
const TAB_LABEL: Record<Tab, string> = {
  opportunities: 'Opportunities',
  pages: 'Pages',
  queries: 'Queries',
  markets: 'Countries & devices',
  sitemaps: 'Sitemaps',
};

export function SearchPerformancePage() {
  const navigate = useNavigate();
  const { project, isLoading: projectLoading } = useActiveProject();
  const [period, setPeriod] = useState(28);
  const [tab, setTab] = useState<Tab>('opportunities');
  const perf = useSearchPerformance(project?.project_id, period);
  const sync = useSyncSearchPerformance(project?.project_id ?? '');

  if (projectLoading) return <LoadingSkeleton rows={6} />;
  if (!project)
    return (
      <EmptyState title="No project yet" description="Create a project to see its Search Console and GA4 data." actionLabel="Create project" onAction={() => navigate('/projects?new=1')} />
    );

  const data = perf.data;
  const anyLinked = data ? Object.values(data.sources).some((s) => s.connection.linked) : false;

  return (
    <div className="space-y-5">
      <PageHeader
        title="Search Performance"
        description={`Search Console and GA4 for ${project.primary_domain}, joined page by page.`}
        actions={
          <>
            <div role="radiogroup" aria-label="Period" className="inline-flex rounded-control border border-line-subtle p-0.5">
              {(data?.periods ?? [7, 28, 90]).map((d) => (
                <button
                  key={d}
                  role="radio"
                  aria-checked={period === d}
                  type="button"
                  onClick={() => setPeriod(d)}
                  className={cn('rounded-[6px] px-2.5 py-1 text-[12px] font-medium', period === d ? 'bg-elevated text-ink-primary' : 'text-ink-muted')}
                >
                  {d} days
                </button>
              ))}
            </div>
            <button
              type="button"
              disabled={sync.isPending || !anyLinked || project.status !== 'ACTIVE'}
              onClick={() => sync.mutate({ period_days: period })}
              title={anyLinked ? 'Collect now from Google' : 'Connect Search Console or GA4 first'}
              className="inline-flex items-center gap-1.5 rounded-control bg-accent px-3 py-2 text-[13px] font-medium text-white hover:bg-accent-hover disabled:opacity-60"
            >
              {sync.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : <RefreshCw className="h-4 w-4" />}
              Sync now
            </button>
          </>
        }
      />

      {sync.data ? (
        <div className="rounded-card border border-line-subtle bg-surface px-4 py-2.5 text-[12px]" role="status">
          {sync.data.results.map((r) => (
            <div key={r.provider} className={r.ok ? 'text-ink-secondary' : 'text-status-failed'}>
              <strong>{r.provider === 'google_search_console' ? 'Search Console' : 'GA4'}:</strong>{' '}
              {r.ok ? (r.outcome === 'cached' ? 'synced less than 15 minutes ago; kept the stored data.' : `collected (${r.data_state?.toLowerCase().replace('_', ' ')}).`) : r.message}
            </div>
          ))}
        </div>
      ) : null}
      {sync.error ? <ErrorState error={sync.error} /> : null}

      {perf.isLoading ? (
        <LoadingSkeleton rows={6} />
      ) : perf.error ? (
        <ErrorState error={perf.error} onRetry={() => void perf.refetch()} />
      ) : data ? (
        <>
          <div className="grid gap-3 md:grid-cols-2">
            <SourceCard source={data.sources.google_search_console} project={project} />
            <SourceCard source={data.sources.google_analytics_4} project={project} />
          </div>

          <section aria-label="Search Console totals">
            <h2 className="mb-2 text-[13px] font-semibold text-ink-secondary">Google Search</h2>
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              {data.kpis.search.map((k) => (
                <KpiCard key={k.envelope.metric_id} kpi={k} />
              ))}
            </div>
          </section>
          <section aria-label="GA4 organic totals">
            <h2 className="mb-2 text-[13px] font-semibold text-ink-secondary">Organic traffic (GA4)</h2>
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
              {data.kpis.analytics.map((k) => (
                <KpiCard key={k.envelope.metric_id} kpi={k} />
              ))}
            </div>
          </section>

          <BrandedSplit data={data} />

          <div>
            <div role="tablist" className="mb-3 flex flex-wrap gap-1 border-b border-line-subtle">
              {TABS.map((t) => (
                <button
                  key={t}
                  role="tab"
                  aria-selected={tab === t}
                  type="button"
                  onClick={() => setTab(t)}
                  className={cn(
                    '-mb-px border-b-2 px-3 py-2 text-[13px] font-medium',
                    tab === t ? 'border-accent text-ink-primary' : 'border-transparent text-ink-muted hover:text-ink-secondary',
                  )}
                >
                  {TAB_LABEL[t]}
                  {t === 'opportunities' && data.opportunities.length ? ` (${data.opportunities.length})` : ''}
                </button>
              ))}
            </div>
            {tab === 'opportunities' ? <Opportunities data={data} /> : null}
            {tab === 'pages' ? <PagesTable data={data} /> : null}
            {tab === 'queries' ? <QueriesTable data={data} /> : null}
            {tab === 'markets' ? (
              data.countries.length || data.devices.length ? (
                <div className="grid gap-4 lg:grid-cols-2">
                  <DimensionTable rows={data.countries} dim="country" title="Country" />
                  <div className="space-y-4">
                    <DimensionTable rows={data.devices} dim="device" title="Device" />
                    <DimensionTable rows={data.search_appearance} dim="search_appearance" title="Search appearance" />
                  </div>
                </div>
              ) : (
                <EmptyState variant="not_measured" title="No country or device rows" description="Sync Search Console to see them." />
              )
            ) : null}
            {tab === 'sitemaps' ? (
              data.sitemaps.length ? (
                <TableShell>
                  <thead className="bg-elevated text-ink-muted">
                    <tr>
                      <th className="px-3 py-2 text-left font-medium">Sitemap</th>
                      <th className="px-3 py-2 text-right font-medium">Errors</th>
                      <th className="px-3 py-2 text-right font-medium">Warnings</th>
                      <th className="px-3 py-2 text-right font-medium">Last submitted</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.sitemaps.map((s) => (
                      <tr key={s.path} className="border-t border-line-subtle">
                        <td className="px-3 py-1.5 text-ink-primary">{s.path}</td>
                        <td className="px-3 py-1.5 text-right">{s.errors ?? '—'}</td>
                        <td className="px-3 py-1.5 text-right">{s.warnings ?? '—'}</td>
                        <td className="px-3 py-1.5 text-right">{s.last_submitted ? new Date(s.last_submitted).toLocaleDateString() : '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </TableShell>
              ) : (
                <EmptyState variant="not_measured" title="No sitemaps reported" description="Search Console returned no submitted sitemaps, or it has not been synced." />
              )
            ) : null}
          </div>

          <ul className="list-disc space-y-0.5 pl-5 text-[11px] text-ink-muted">
            {data.notes.map((n) => (
              <li key={n}>{n}</li>
            ))}
          </ul>
        </>
      ) : null}
    </div>
  );
}

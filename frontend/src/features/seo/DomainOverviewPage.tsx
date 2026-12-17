import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { useSearchParams } from 'react-router-dom';
import { Globe, Search, CheckCircle2, AlertTriangle, RefreshCw, ExternalLink, BarChart3 } from 'lucide-react';
import { api, ApiError } from '@/api/client';
import { useProjectStore } from '@/stores/projectStore';
import { useProject } from '@/features/projects/api';
import { MeasurementBadge as StatusBadge } from '@/components/measurement/MetricCard';
import { ErrorState } from '@/components/states/DataStates';
import type { MeasurementStatus } from '@/components/measurement/types';

type Tab = 'overview' | 'organic' | 'competitors' | 'on-page';

/** `meta` envelope of research responses (app/research/client.py envelope_meta). */
interface ResearchMeta {
  status: string;
  reason?: string | null;
  action?: string | null;
  method?: string;
  fetched_at?: string | null;
  cached?: boolean;
  cost_usd?: number | null;
}

/** GET /projects/{id}/seo/domain-overview (app/research/domain_overview.py). */
interface DomainOverview {
  domain: string;
  meta: ResearchMeta;
  organic: {
    estimated_traffic: number | null;
    keywords_count: number | null;
    estimated_traffic_value_usd: number | null;
    new_keywords?: number | null;
    improved_keywords?: number | null;
    declined_keywords?: number | null;
    lost_keywords?: number | null;
  } | null;
  paid: { estimated_traffic: number | null; keywords_count: number | null; estimated_spend_usd: number | null } | null;
  position_distribution: Record<string, number | null>;
}

interface OrganicKeyword {
  keyword: string;
  position: number;
  previous_position: number | null;
  position_change: number | null;
  url: string | null;
  search_volume: number | null;
  etv: number | null;
  cpc_usd: number | null;
  keyword_difficulty: number | null;
  intent: string | null;
}

/** GET /projects/{id}/seo/organic-research. */
interface OrganicResearch {
  domain: string;
  meta: ResearchMeta;
  total_count: number;
  limit: number;
  offset: number;
  keywords: OrganicKeyword[];
}

/** GET /projects/{id}/seo/competitor-traffic: one domain overview per domain. */
interface CompetitorTraffic {
  evidence_class: string;
  method?: string;
  domains: DomainOverview[];
}

/** POST /projects/{id}/seo/on-page-check (app/research/on_page_checker.py). */
interface OnPageCheck {
  url: string;
  http_status: number;
  target_keyword: string;
  on_page_score: number;
  passed_checks: number;
  total_checks: number;
  signals: { word_count?: number; keyword_density_pct?: number } & Record<string, unknown>;
  checks: { id: string; category: string; status: string; passed: boolean; title: string; detail: string }[];
  serp_benchmark: {
    meta: ResearchMeta;
    current_rank: number | null;
    top_results: { rank: number; url: string; domain: string | null; title: string; description: string }[];
    missing_serp_terms: { term: string; serp_frequency: number }[];
  };
}

export function DomainOverviewPage() {
  const [params] = useSearchParams();
  const activeProjectId = useProjectStore((s) => s.activeProjectId);
  const { data: project } = useProject(activeProjectId);
  const initialDomain = params.get('domain') || project?.primary_domain || '';
  const [domainInput, setDomainInput] = useState(initialDomain);
  const [submittedDomain, setSubmittedDomain] = useState(initialDomain);
  const [tab, setTab] = useState<Tab>('overview');
  const [orgOffset, setOrgOffset] = useState(0);
  const [orgSearch, setOrgSearch] = useState('');
  const [onPageUrl, setOnPageUrl] = useState(project?.primary_domain ? `https://${project.primary_domain}/` : '');
  const [onPageKw, setOnPageKw] = useState('');

  const targetDomain = submittedDomain || project?.primary_domain || '';

  const overviewQ = useQuery({
    queryKey: ['seo-domain-overview', activeProjectId, targetDomain],
    enabled: Boolean(activeProjectId && targetDomain && tab === 'overview'),
    queryFn: () =>
      api.get<DomainOverview>(`/projects/${activeProjectId}/seo/domain-overview`, { domain: targetDomain }),
  });

  const organicQ = useQuery({
    queryKey: ['seo-organic-research', activeProjectId, targetDomain, orgOffset, orgSearch],
    enabled: Boolean(activeProjectId && targetDomain && tab === 'organic'),
    queryFn: () =>
      api.get<OrganicResearch>(`/projects/${activeProjectId}/seo/organic-research`, {
        domain: targetDomain,
        limit: 50,
        offset: orgOffset,
        search: orgSearch || undefined,
      }),
  });

  const compTrafficQ = useQuery({
    queryKey: ['seo-competitor-traffic', activeProjectId],
    enabled: Boolean(activeProjectId && tab === 'competitors'),
    queryFn: () => api.get<CompetitorTraffic>(`/projects/${activeProjectId}/seo/competitor-traffic`),
  });

  const onPageMut = useMutation({
    mutationFn: () =>
      api.post<OnPageCheck>(`/projects/${activeProjectId}/seo/on-page-check`, {
        url: onPageUrl.trim(),
        target_keyword: onPageKw.trim(),
      }),
  });

  if (!activeProjectId) {
    return (
      <div className="p-6 text-sm text-ink-secondary">
        Select or create a project from the top project bar to inspect Domain Overview &amp; Organic Research.
      </div>
    );
  }

  return (
    <div className="space-y-6 p-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold text-ink-primary flex items-center gap-2">
            <Globe className="h-5 w-5 text-accent" /> Domain Overview &amp; Organic Research
          </h1>
          <p className="text-xs text-ink-secondary mt-1">
            Third-party search estimates (DataForSEO Labs) + live deterministic On-Page SEO Checker. Clearly separated from first-party GSC/GA4 data.
          </p>
        </div>
        <form
          className="flex items-center gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            setOrgOffset(0);
            setSubmittedDomain(domainInput.trim());
          }}
        >
          <input
            value={domainInput}
            onChange={(e) => setDomainInput(e.target.value)}
            placeholder={project?.primary_domain || 'example.com'}
            className="rounded-lg border border-line-subtle bg-surface px-3 py-1.5 text-sm text-ink-primary w-64"
          />
          <button
            type="submit"
            className="rounded-lg bg-accent px-3 py-1.5 text-sm font-medium text-white hover:opacity-90 flex items-center gap-1.5"
          >
            <Search className="h-4 w-4" /> Inspect
          </button>
        </form>
      </div>

      <div className="flex flex-wrap gap-2 border-b border-line-subtle pb-2">
        {([
          ['overview', 'Domain Overview'],
          ['organic', 'Organic Research'],
          ['competitors', 'Competitor Traffic Estimates'],
          ['on-page', 'On-Page SEO Checker'],
        ] as [Tab, string][]).map(([id, label]) => (
          <button
            key={id}
            onClick={() => setTab(id)}
            className={`rounded-md px-3 py-1.5 text-xs font-medium transition ${
              tab === id ? 'bg-accent text-white' : 'bg-elevated text-ink-secondary hover:text-ink-primary'
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {tab === 'overview' && (
        <div className="space-y-4">
          {overviewQ.isLoading && <div className="text-sm text-ink-secondary">Loading domain overview…</div>}
          {overviewQ.isError && <ErrorState error={overviewQ.error} onRetry={() => void overviewQ.refetch()} />}
          {overviewQ.data && (
            <>
              <div className="flex items-center gap-2">
                <StatusBadge status={(overviewQ.data.meta?.status || 'NOT_MEASURED') as MeasurementStatus} />
                <span className="text-xs text-ink-secondary">
                  {overviewQ.data.meta?.reason || `Source: ${overviewQ.data.meta?.method || 'DataForSEO Labs'} (ESTIMATED_THIRD_PARTY)`}
                </span>
              </div>
              {overviewQ.data.organic && (
                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
                  <div className="rounded-xl border border-line-subtle bg-surface p-4">
                    <div className="text-xs text-ink-secondary">Est. Monthly Organic Traffic</div>
                    <div className="text-2xl font-semibold text-ink-primary mt-1">
                      {overviewQ.data.organic.estimated_traffic != null ? Math.round(overviewQ.data.organic.estimated_traffic).toLocaleString() : '—'}
                    </div>
                  </div>
                  <div className="rounded-xl border border-line-subtle bg-surface p-4">
                    <div className="text-xs text-ink-secondary">Organic Keywords</div>
                    <div className="text-2xl font-semibold text-ink-primary mt-1">
                      {overviewQ.data.organic.keywords_count != null ? overviewQ.data.organic.keywords_count.toLocaleString() : '—'}
                    </div>
                  </div>
                  <div className="rounded-xl border border-line-subtle bg-surface p-4">
                    <div className="text-xs text-ink-secondary">Est. Traffic Value (USD)</div>
                    <div className="text-2xl font-semibold text-ink-primary mt-1">
                      {overviewQ.data.organic.estimated_traffic_value_usd != null
                        ? `$${Math.round(overviewQ.data.organic.estimated_traffic_value_usd).toLocaleString()}`
                        : '—'}
                    </div>
                  </div>
                  <div className="rounded-xl border border-line-subtle bg-surface p-4">
                    <div className="text-xs text-ink-secondary">Paid Keywords</div>
                    <div className="text-2xl font-semibold text-ink-primary mt-1">
                      {overviewQ.data.paid?.keywords_count != null ? overviewQ.data.paid.keywords_count.toLocaleString() : '—'}
                    </div>
                  </div>
                </div>
              )}
              {overviewQ.data.position_distribution && Object.keys(overviewQ.data.position_distribution).length > 0 && (
                <div className="rounded-xl border border-line-subtle bg-surface p-4">
                  <h2 className="text-sm font-medium text-ink-primary mb-3 flex items-center gap-2">
                    <BarChart3 className="h-4 w-4 text-accent" /> Organic Position Distribution
                  </h2>
                  <div className="grid grid-cols-3 sm:grid-cols-6 gap-3 text-center">
                    {Object.entries(overviewQ.data.position_distribution).map(([bucket, val]) => (
                      <div key={bucket} className="rounded-lg bg-elevated p-3">
                        <div className="text-[12px] capitalize text-ink-secondary">{bucket.replace(/_/g, ' ')}</div>
                        <div className="text-lg font-semibold text-ink-primary mt-0.5">
                          {typeof val === 'number' ? val.toLocaleString() : '—'}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      )}

      {tab === 'organic' && (
        <div className="space-y-4">
          <div className="flex items-center justify-between gap-2">
            <input
              value={orgSearch}
              onChange={(e) => {
                setOrgOffset(0);
                setOrgSearch(e.target.value);
              }}
              placeholder="Filter ranking keywords…"
              className="rounded-lg border border-line-subtle bg-surface px-3 py-1.5 text-sm text-ink-primary w-64"
            />
            {organicQ.data && (
              <div className="flex items-center gap-2 text-xs text-ink-secondary">
                <span>Total: {(organicQ.data.total_count || 0).toLocaleString()}</span>
                <button
                  disabled={orgOffset === 0}
                  onClick={() => setOrgOffset(Math.max(0, orgOffset - 50))}
                  className="rounded border border-line-subtle px-2 py-1 disabled:opacity-40"
                >
                  Prev
                </button>
                <button
                  disabled={(organicQ.data.keywords?.length || 0) < 50}
                  onClick={() => setOrgOffset(orgOffset + 50)}
                  className="rounded border border-line-subtle px-2 py-1 disabled:opacity-40"
                >
                  Next
                </button>
              </div>
            )}
          </div>
          {organicQ.isLoading && <div className="text-sm text-ink-secondary">Loading organic keywords…</div>}
          {organicQ.isError && <ErrorState error={organicQ.error} onRetry={() => void organicQ.refetch()} />}
          {organicQ.data && (
            <>
              {organicQ.data.meta?.status !== 'ESTIMATED' && (
                <div className="rounded-lg border border-line-subtle bg-surface p-4 text-xs text-ink-secondary flex items-center gap-2">
                  <StatusBadge status={(organicQ.data.meta?.status || 'NOT_MEASURED') as MeasurementStatus} />
                  <span>{organicQ.data.meta?.reason}</span>
                </div>
              )}
              {organicQ.data.keywords?.length > 0 && (
                <div className="overflow-x-auto rounded-xl border border-line-subtle bg-surface">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-line-subtle bg-elevated text-ink-secondary">
                      <tr>
                        <th className="px-3 py-2">Keyword</th>
                        <th className="px-3 py-2">Pos</th>
                        <th className="px-3 py-2">Volume</th>
                        <th className="px-3 py-2">Est. Traffic</th>
                        <th className="px-3 py-2">KD</th>
                        <th className="px-3 py-2">Intent</th>
                        <th className="px-3 py-2">Ranking URL</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-line-subtle">
                      {organicQ.data.keywords.map((row, idx) => (
                        <tr key={`${row.keyword}-${idx}`} className="hover:bg-elevated/50">
                          <td className="px-3 py-2 font-medium text-ink-primary">{row.keyword}</td>
                          <td className="px-3 py-2">{row.position}</td>
                          <td className="px-3 py-2">{row.search_volume?.toLocaleString() ?? '—'}</td>
                          <td className="px-3 py-2">{row.etv != null ? Math.round(row.etv).toLocaleString() : '—'}</td>
                          <td className="px-3 py-2">{row.keyword_difficulty ?? '—'}</td>
                          <td className="px-3 py-2 capitalize">{row.intent ?? '—'}</td>
                          <td className="px-3 py-2 max-w-xs truncate text-ink-secondary">
                            {row.url ? (
                              <a href={row.url} target="_blank" rel="noreferrer" className="hover:underline inline-flex items-center gap-1">
                                {row.url} <ExternalLink className="h-3 w-3" />
                              </a>
                            ) : '—'}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          )}
        </div>
      )}

      {tab === 'competitors' && (
        <div className="space-y-4">
          {compTrafficQ.isLoading && <div className="text-sm text-ink-secondary">Loading competitor traffic estimates…</div>}
          {compTrafficQ.isError && <ErrorState error={compTrafficQ.error} onRetry={() => void compTrafficQ.refetch()} />}
          {compTrafficQ.data && (
            <div className="overflow-x-auto rounded-xl border border-line-subtle bg-surface">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-line-subtle bg-elevated text-ink-secondary">
                  <tr>
                    <th className="px-3 py-2">Domain</th>
                    <th className="px-3 py-2">Status</th>
                    <th className="px-3 py-2">Est. Organic Traffic</th>
                    <th className="px-3 py-2">Organic Keywords</th>
                    <th className="px-3 py-2">Est. Traffic Value</th>
                    <th className="px-3 py-2">Paid Keywords</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line-subtle">
                  {(compTrafficQ.data.domains || []).map((d) => (
                    <tr key={d.domain}>
                      <td className="px-3 py-2 font-medium text-ink-primary">{d.domain}</td>
                      <td className="px-3 py-2"><StatusBadge status={(d.meta?.status || 'NOT_MEASURED') as MeasurementStatus} /></td>
                      <td className="px-3 py-2">{d.organic?.estimated_traffic != null ? Math.round(d.organic.estimated_traffic).toLocaleString() : '—'}</td>
                      <td className="px-3 py-2">{d.organic?.keywords_count != null ? d.organic.keywords_count.toLocaleString() : '—'}</td>
                      <td className="px-3 py-2">{d.organic?.estimated_traffic_value_usd != null ? `$${Math.round(d.organic.estimated_traffic_value_usd).toLocaleString()}` : '—'}</td>
                      <td className="px-3 py-2">{d.paid?.keywords_count != null ? d.paid.keywords_count.toLocaleString() : '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {tab === 'on-page' && (
        <div className="space-y-4">
          <form
            className="flex flex-wrap items-end gap-3 rounded-xl border border-line-subtle bg-surface p-4"
            onSubmit={(e) => {
              e.preventDefault();
              onPageMut.mutate();
            }}
          >
            <div className="flex-1 min-w-[240px]">
              <label className="block text-xs text-ink-secondary mb-1">Target URL</label>
              <input
                value={onPageUrl}
                onChange={(e) => setOnPageUrl(e.target.value)}
                placeholder="https://example.com/page"
                required
                className="w-full rounded-lg border border-line-subtle bg-elevated px-3 py-1.5 text-sm text-ink-primary"
              />
            </div>
            <div className="w-64">
              <label className="block text-xs text-ink-secondary mb-1">Target Keyword</label>
              <input
                value={onPageKw}
                onChange={(e) => setOnPageKw(e.target.value)}
                placeholder="enterprise seo platform"
                required
                className="w-full rounded-lg border border-line-subtle bg-elevated px-3 py-1.5 text-sm text-ink-primary"
              />
            </div>
            <button
              type="submit"
              disabled={onPageMut.isPending}
              className="rounded-lg bg-accent px-4 py-1.5 text-sm font-medium text-white hover:opacity-90 disabled:opacity-50 flex items-center gap-1.5"
            >
              <RefreshCw className={`h-4 w-4 ${onPageMut.isPending ? 'animate-spin' : ''}`} /> Run On-Page Check
            </button>
          </form>

          {onPageMut.isError && (
            <div className="rounded-lg border border-status-failed bg-status-failed-bg p-3 text-xs text-status-failed">
              {onPageMut.error instanceof ApiError && onPageMut.error.detail ? onPageMut.error.detail : 'On-page check failed.'}
            </div>
          )}

          {onPageMut.data && (
            <div className="space-y-4">
              <div className="grid grid-cols-1 sm:grid-cols-4 gap-4">
                <div className="rounded-xl border border-line-subtle bg-surface p-4">
                  <div className="text-xs text-ink-secondary">On-Page Score</div>
                  <div className="text-2xl font-semibold text-ink-primary mt-1">{onPageMut.data.on_page_score}%</div>
                  <div className="text-[11px] text-ink-secondary">{onPageMut.data.passed_checks}/{onPageMut.data.total_checks} checks passed</div>
                </div>
                <div className="rounded-xl border border-line-subtle bg-surface p-4">
                  <div className="text-xs text-ink-secondary">Word Count</div>
                  <div className="text-2xl font-semibold text-ink-primary mt-1">{onPageMut.data.signals?.word_count?.toLocaleString()}</div>
                </div>
                <div className="rounded-xl border border-line-subtle bg-surface p-4">
                  <div className="text-xs text-ink-secondary">Keyword Density</div>
                  <div className="text-2xl font-semibold text-ink-primary mt-1">{onPageMut.data.signals?.keyword_density_pct}%</div>
                </div>
                <div className="rounded-xl border border-line-subtle bg-surface p-4">
                  <div className="text-xs text-ink-secondary">SERP Rank</div>
                  <div className="text-2xl font-semibold text-ink-primary mt-1">
                    {onPageMut.data.serp_benchmark?.current_rank ? `#${onPageMut.data.serp_benchmark.current_rank}` : '—'}
                  </div>
                </div>
              </div>

              <div className="rounded-xl border border-line-subtle bg-surface divide-y divide-line-subtle">
                {(onPageMut.data.checks || []).map((c) => (
                  <div key={c.id} className="p-3 flex items-start justify-between gap-4">
                    <div className="flex items-start gap-2.5">
                      {c.passed ? (
                        <CheckCircle2 className="h-4 w-4 text-status-ok mt-0.5 shrink-0" />
                      ) : (
                        <AlertTriangle className="h-4 w-4 text-status-degraded mt-0.5 shrink-0" />
                      )}
                      <div>
                        <div className="text-xs font-medium text-ink-primary">{c.title}</div>
                        <div className="text-xs text-ink-secondary">{c.detail}</div>
                      </div>
                    </div>
                    <span className="text-[11px] font-mono px-2 py-0.5 rounded bg-elevated text-ink-secondary">{c.status}</span>
                  </div>
                ))}
              </div>

              {onPageMut.data.serp_benchmark?.missing_serp_terms?.length > 0 && (
                <div className="rounded-xl border border-line-subtle bg-surface p-4">
                  <h3 className="text-xs font-semibold text-ink-primary mb-2">High-Frequency SERP Terms Missing from Page</h3>
                  <div className="flex flex-wrap gap-2">
                    {onPageMut.data.serp_benchmark.missing_serp_terms.map((t) => (
                      <span key={t.term} className="rounded-full border border-line-subtle bg-elevated px-2.5 py-1 text-xs text-ink-primary">
                        {t.term} <span className="text-ink-secondary">({t.serp_frequency}/10)</span>
                      </span>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

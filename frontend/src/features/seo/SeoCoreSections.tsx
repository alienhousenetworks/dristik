import { ScoreRing } from '@/components/trust/ScoreRing';
import { NotMeasured } from '@/components/trust/NotMeasured';
import { SeverityBadge } from '@/components/trust/SeverityBadge';
import type { ForensicFinding } from '@/components/drawers/FindingDetailContent';
import { DataTableCard, KpiGrid, SeoSectionLayout, normalizeSeverity } from './SeoSectionLayout';
import { SeoWebsiteMap } from './SeoWebsiteMap';
import type { SeoSectionMeta } from './seoSections';
import type {
  KeywordMovementSummary,
  LinkGraphPayload,
  SeoEngineOverview,
  SeoHistoryResponse,
  SeoReportPayload,
  SeoScorecard,
  SeoUrlsResponse,
  TrackedKeywordItem,
} from './seoTypes';
import type { UrlFilterParams } from './useSeoWorkspaceData';

export interface CoreSectionsProps {
  section: SeoSectionMeta;
  engineMode: 'Core' | 'SEO Engine';
  report: SeoReportPayload | undefined;
  engineOverview: SeoEngineOverview | undefined;
  engineScorecard: SeoScorecard | undefined;
  findings: ForensicFinding[];
  onSelectFinding: (f: ForensicFinding) => void;
  urlsData: SeoUrlsResponse | undefined;
  urlFilters: UrlFilterParams;
  onUrlFiltersChange: (next: UrlFilterParams) => void;
  linkGraph: LinkGraphPayload | undefined;
  keywords: TrackedKeywordItem[] | undefined;
  keywordMovement: KeywordMovementSummary | undefined;
  history: SeoHistoryResponse | undefined;
  onNavigateSection: (path: string) => void;
}

function fmtPct(v: number | null | undefined): string {
  return typeof v === 'number' ? `${Math.round(v)}%` : '—';
}

function fmtMs(v: number | null | undefined): string {
  return typeof v === 'number' ? `${Math.round(v)} ms` : '—';
}

function readCategoryScore(
  scores: Record<string, unknown> | undefined,
  key: string,
): number | null {
  if (!scores) return null;
  const target = key.toLowerCase();
  for (const [k, raw] of Object.entries(scores)) {
    if (k.toLowerCase() !== target) continue;
    if (typeof raw === 'number' && Number.isFinite(raw)) return raw;
    if (raw && typeof raw === 'object' && 'score' in raw) {
      const nested = (raw as { score?: unknown }).score;
      if (typeof nested === 'number' && Number.isFinite(nested)) return nested;
    }
  }
  return null;
}

export function SeoCoreSections(props: CoreSectionsProps) {
  const {
    section,
    engineMode,
    report,
    engineOverview,
    engineScorecard,
    findings,
    onSelectFinding,
    urlsData,
    urlFilters,
    onUrlFiltersChange,
    linkGraph,
    keywords,
    keywordMovement,
    history,
    onNavigateSection,
  } = props;

  const scores = report?.category_scores ?? report?.scores?.category_scores ?? {};
  const crawl = report?.crawl_summary;
  const manifest = report?.crawl_manifest;
  const navHistory = () => onNavigateSection('/seo/history');

  if (section.id === 'overview') {
    const sc = engineScorecard ?? engineOverview?.scorecard;
    const dims = sc?.dimensions ?? [];
    return (
      <SeoSectionLayout
        section={section}
        engineMode={engineMode}
        findings={findings}
        onSelectFinding={onSelectFinding}
        history={history}
        onNavigateHistory={navHistory}
        summary={
          <div className="space-y-4">
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
              {engineMode === 'SEO Engine' ? (
                <ScoreRing
                  label="SEO Engine Health"
                  value={{
                    score:
                      typeof sc?.overall_health_score === 'number'
                        ? sc.overall_health_score
                        : typeof sc?.measured_subset_score === 'number'
                          ? sc.measured_subset_score
                          : null,
                    reason:
                      sc?.score_status === 'PARTIAL'
                        ? 'Partial measurement (unmeasured dimensions excluded)'
                        : 'Not measured',
                  }}
                />
              ) : (
                <ScoreRing
                  label="Technical SEO"
                  value={{
                    score: readCategoryScore(scores as Record<string, unknown>, 'technical_seo'),
                  }}
                />
              )}
              <ScoreRing
                label="On-Page SEO"
                value={{
                  score: readCategoryScore(scores as Record<string, unknown>, 'on_page_seo'),
                }}
              />
              <div className="rounded-card border border-line-subtle bg-surface p-5">
                <div className="text-[12px] font-medium uppercase tracking-wider text-ink-muted">
                  Crawl Summary
                </div>
                <dl className="mt-3 grid grid-cols-3 gap-2 font-mono text-[13px]">
                  <div>
                    <dt className="text-[11px] text-ink-muted">Discovered</dt>
                    <dd className="tabular-nums text-ink-primary">
                      {manifest?.total_pages_discovered ?? crawl?.pages_planned ?? '—'}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[11px] text-ink-muted">Crawled</dt>
                    <dd className="tabular-nums text-ink-primary">
                      {manifest?.total_pages_crawled ?? crawl?.pages_fetched ?? '—'}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[11px] text-ink-muted">Failed</dt>
                    <dd className="tabular-nums text-ink-primary">
                      {crawl?.pages_failed ??
                        (typeof (manifest?.total_pages_crawled ?? crawl?.pages_fetched) === 'number'
                          ? 0
                          : '—')}
                    </dd>
                  </div>
                </dl>
                {sc?.confidence_vectors ? (
                  <div className="mt-3 border-t border-line-subtle pt-2 text-[11px] text-ink-secondary">
                    Coverage {fmtPct(sc.confidence_vectors.audit_coverage_pct)} · Evidence confidence{' '}
                    {fmtPct(sc.confidence_vectors.evidence_confidence_pct)}
                  </div>
                ) : null}
              </div>
            </div>

            {engineMode === 'SEO Engine' && dims.length > 0 ? (
              <DataTableCard
                title="SEO Engine 9-Dimension Mathematical Scorecard"
                count={dims.length}
                columns={['Dimension', 'Weight', 'Score', 'Checks', 'Status']}
                rows={dims.map((d) => [
                  <span key="n" className="font-medium">
                    {d.name}
                  </span>,
                  <span key="w" className="font-mono tabular-nums">
                    {Math.round(d.configured_weight * 100)}%
                  </span>,
                  <span key="s" className="font-mono font-semibold tabular-nums">
                    {typeof d.score === 'number' ? Math.round(d.score) : '—'}
                  </span>,
                  <span key="c" className="font-mono tabular-nums text-ink-secondary">
                    {d.passed_checks_count ?? 0}/{d.executed_checks_count ?? 0}
                  </span>,
                  <span key="i" className="text-ink-secondary">
                    {d.is_measured === false ? 'Unmeasured' : (d.interpretation ?? 'Measured')}
                  </span>,
                ])}
                emptyTitle="No scorecard dimensions"
                emptyDescription="Scorecard dimensions appear once SEO Engine scoring finishes."
              />
            ) : null}
          </div>
        }
        dataTable={
          report?.what_site_gets_right?.length || report?.what_is_holding_it_back?.length ? (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              <section className="rounded-card border border-line-subtle bg-surface p-5">
                <h3 className="text-[14px] font-semibold text-ink-primary">Observed Strengths</h3>
                <ul className="mt-2 list-disc space-y-1 pl-4 text-[12px] text-ink-secondary">
                  {(report?.what_site_gets_right ?? []).slice(0, 6).map((item, i) => (
                    <li key={i}>{item}</li>
                  ))}
                </ul>
              </section>
              <section className="rounded-card border border-line-subtle bg-surface p-5">
                <h3 className="text-[14px] font-semibold text-ink-primary">Primary Blockers</h3>
                <ul className="mt-2 list-disc space-y-1 pl-4 text-[12px] text-ink-secondary">
                  {(report?.what_is_holding_it_back ?? []).slice(0, 6).map((item, i) => (
                    <li key={i}>{item}</li>
                  ))}
                </ul>
              </section>
            </div>
          ) : null
        }
      />
    );
  }

  if (section.id === 'technical') {
    const http = report?.http_status_breakdown;
    const redir = report?.host_and_redirects;
    const brokenRows = (http?.broken_links ?? []).slice(0, 25).map((b) => [
      <span key="s" className="font-mono text-[11px] break-all">{b.source_url}</span>,
      <span key="t" className="font-mono text-[11px] break-all">{b.target_url}</span>,
      <span key="c" className="font-mono font-semibold">{b.status_code}</span>,
      <span key="a" className="text-ink-secondary">{b.anchor_text || '—'}</span>,
    ]);
    const errorRows = [...(http?.pages_4xx ?? []), ...(http?.pages_5xx ?? [])].slice(0, 25).map((p) => [
      <span key="u" className="font-mono text-[11px] break-all">{p.url}</span>,
      <span key="c" className="font-mono font-semibold">{p.status_code}</span>,
      <span key="t" className="text-ink-secondary">{p.status_text ?? '—'}</span>,
      <span key="i" className="font-mono tabular-nums">{p.inlinks_count ?? 0}</span>,
    ]);

    return (
      <SeoSectionLayout
        section={section}
        engineMode={engineMode}
        findings={findings}
        onSelectFinding={onSelectFinding}
        history={history}
        onNavigateHistory={navHistory}
        impactNote={http?.summary || redir?.summary}
        summary={
          <KpiGrid
            stats={[
              { label: '2xx OK', value: http?.count_2xx },
              { label: '3xx Redirects', value: http?.count_3xx },
              { label: '4xx Errors', value: http?.count_4xx },
              { label: '5xx Server Errors', value: http?.count_5xx },
            ]}
          />
        }
        dataTable={
          brokenRows.length > 0 ? (
            <DataTableCard
              title="Broken Internal Links"
              count={http?.broken_links?.length}
              columns={['Source URL', 'Broken Target', 'HTTP', 'Anchor']}
              rows={brokenRows}
              emptyTitle="No broken links"
              emptyDescription="No 4xx/5xx internal link targets were detected."
            />
          ) : (
            <DataTableCard
              title="HTTP Error URLs (4xx / 5xx)"
              count={errorRows.length}
              columns={['URL', 'Status', 'Reason', 'Inlinks']}
              rows={errorRows}
              emptyTitle="No 4xx or 5xx URLs detected"
              emptyDescription="All crawled URLs returned 2xx or 3xx responses."
            />
          )
        }
      />
    );
  }

  if (section.id === 'crawl') {
    const pages = urlsData?.urls ?? manifest?.pages ?? [];
    return (
      <SeoSectionLayout
        section={section}
        engineMode={engineMode}
        findings={findings}
        onSelectFinding={onSelectFinding}
        history={history}
        onNavigateHistory={navHistory}
        summary={
          <KpiGrid
            stats={[
              { label: 'Discovered', value: manifest?.total_pages_discovered ?? crawl?.pages_planned },
              { label: 'Crawled', value: manifest?.total_pages_crawled ?? pages.length },
              { label: 'Coverage', value: fmtPct(manifest?.url_coverage_pct) },
              { label: 'Sampling', value: manifest?.sampling_status ?? '—' },
            ]}
          />
        }
        dataTable={
          <DataTableCard
            title="Crawled URL Inventory"
            count={urlsData?.total ?? pages.length}
            headerAction={
              <div className="flex flex-wrap items-center gap-2">
                <input
                  type="search"
                  aria-label="Filter crawled URLs"
                  placeholder="Filter URL or title…"
                  value={urlFilters.search ?? ''}
                  onChange={(e) => onUrlFiltersChange({ ...urlFilters, search: e.target.value })}
                  className="rounded-control border border-line-subtle bg-elevated px-2.5 py-1 text-[12px]"
                />
                <select
                  aria-label="Filter HTTP status"
                  value={urlFilters.status_filter ?? ''}
                  onChange={(e) =>
                    onUrlFiltersChange({ ...urlFilters, status_filter: e.target.value })
                  }
                  className="rounded-control border border-line-subtle bg-elevated px-2 py-1 text-[12px]"
                >
                  <option value="">All statuses</option>
                  <option value="2xx">2xx</option>
                  <option value="3xx">3xx</option>
                  <option value="4xx">4xx</option>
                  <option value="5xx">5xx</option>
                </select>
                <select
                  aria-label="Filter indexability"
                  value={urlFilters.indexability ?? ''}
                  onChange={(e) =>
                    onUrlFiltersChange({ ...urlFilters, indexability: e.target.value })
                  }
                  className="rounded-control border border-line-subtle bg-elevated px-2 py-1 text-[12px]"
                >
                  <option value="">All indexability</option>
                  <option value="indexable">Indexable</option>
                  <option value="noindex">Noindex</option>
                </select>
              </div>
            }
            columns={['URL', 'HTTP', 'Title', 'Words', 'TTFB', 'Type']}
            rows={pages.slice(0, 50).map((p) => [
              <span key="u" className="font-mono text-[11px] break-all">{p.url}</span>,
              <span key="s" className="font-mono tabular-nums">{p.status_code ?? '—'}</span>,
              <span key="t" className="line-clamp-1 max-w-[260px] text-ink-secondary">
                {p.title || '—'}
              </span>,
              <span key="w" className="font-mono tabular-nums">{p.word_count ?? '—'}</span>,
              <span key="ms" className="font-mono tabular-nums">{fmtMs(p.ttfb_ms)}</span>,
              <span key="pt" className="text-ink-secondary">{p.page_type ?? '—'}</span>,
            ])}
            emptyTitle="No crawled URLs match filters"
            emptyDescription="Adjust filters or run a crawl to populate the URL inventory."
          />
        }
      />
    );
  }

  if (section.id === 'indexation') {
    const idx = report?.indexation_intelligence;
    const can = report?.canonical_audit;
    const rows = (can?.items ?? []).slice(0, 30).map((item) => [
      <span key="u" className="font-mono text-[11px] break-all">{item.url}</span>,
      <span key="st" className="font-mono text-[11px]">{item.status}</span>,
      <span key="c" className="font-mono text-[11px] break-all text-ink-secondary">
        {item.canonical_url || '—'}
      </span>,
      item.is_issue ? <SeverityBadge key="sv" severity={normalizeSeverity(item.severity || 'MEDIUM')} /> : 'OK',
    ]);

    return (
      <SeoSectionLayout
        section={section}
        engineMode={engineMode}
        findings={findings}
        onSelectFinding={onSelectFinding}
        history={history}
        onNavigateHistory={navHistory}
        impactNote={idx?.summary || can?.summary}
        summary={
          <KpiGrid
            stats={[
              { label: 'Indexable', value: idx?.indexable_count },
              { label: 'Noindex', value: idx?.noindex_count },
              { label: 'Canonical Issues', value: (can?.missing_canonical_count ?? 0) + (can?.broken_canonical_count ?? 0) },
              { label: 'Duplicates / Soft 404', value: (idx?.duplicate_count ?? 0) + (idx?.soft_404_count ?? 0) },
            ]}
          />
        }
        dataTable={
          <DataTableCard
            title="Canonical & Indexation Audit"
            count={can?.items?.length ?? idx?.total_pages_evaluated}
            columns={['URL', 'Canonical Status', 'Declared Canonical', 'State']}
            rows={rows}
            emptyTitle="No canonical records available"
            emptyDescription="Canonical and indexation diagnostics will appear after a crawl completes."
          />
        }
      />
    );
  }

  if (section.id === 'on-page') {
    const meta = report?.meta_rollup;
    const h = report?.heading_hierarchy;
    const issueRows = [
      ...(meta?.missing_titles ?? []).map((x) => ({ url: x.url, type: 'Missing title', detail: '—' })),
      ...(meta?.too_long_titles ?? []).map((x) => ({
        url: x.url,
        type: 'Title too long',
        detail: `${x.char_length ? `(${x.char_length} chars) ` : ''}${x.text ?? '—'}`,
      })),
      ...(meta?.too_short_titles ?? []).map((x) => ({
        url: x.url,
        type: 'Title too short',
        detail: `${x.char_length ? `(${x.char_length} chars) ` : ''}${x.text ?? '—'}`,
      })),
      ...(meta?.truncated_pixel_titles ?? []).map((x) => ({
        url: x.url,
        type: 'Title pixel truncated',
        detail: `${x.pixel_length ? `(${Math.round(x.pixel_length)}px > 580px) ` : ''}${x.text ?? '—'}`,
      })),
      ...(meta?.duplicate_titles ?? []).map((x) => ({ url: x.url, type: 'Duplicate title', detail: x.text ?? '—' })),
      ...(meta?.missing_descriptions ?? []).map((x) => ({ url: x.url, type: 'Missing meta description', detail: '—' })),
      ...(meta?.duplicate_descriptions ?? []).map((x) => ({
        url: x.url,
        type: 'Duplicate meta description',
        detail: x.text ?? '—',
      })),
      ...(h?.missing_h1 ?? []).map((x) => ({ url: x.url, type: 'Missing H1', detail: x.detail ?? '—' })),
      ...(h?.multiple_h1 ?? []).map((x) => ({ url: x.url, type: 'Multiple H1', detail: x.detail ?? '—' })),
      ...(h?.duplicate_h1 ?? []).map((x) => ({ url: x.url, type: 'Duplicate H1', detail: x.detail ?? '—' })),
    ];

    return (
      <SeoSectionLayout
        section={section}
        engineMode={engineMode}
        findings={findings}
        onSelectFinding={onSelectFinding}
        history={history}
        onNavigateHistory={navHistory}
        impactNote={meta?.title_summary || meta?.description_summary}
        summary={
          <KpiGrid
            stats={[
              { label: 'Pages Evaluated', value: meta?.total_pages_evaluated },
              { label: 'Title Issues', value: meta?.title_issue_count },
              { label: 'Meta Desc Issues', value: meta?.description_issue_count },
              { label: 'Heading Issues', value: h?.total_heading_issues },
            ]}
          />
        }
        dataTable={
          <DataTableCard
            title="On-Page Metadata & Heading Issues"
            count={issueRows.length}
            columns={['URL', 'Issue Type', 'Observed Value / Detail']}
            rows={issueRows.slice(0, 35).map((r) => [
              <span key="u" className="font-mono text-[11px] break-all">{r.url}</span>,
              <span key="t" className="font-medium">{r.type}</span>,
              <span key="d" className="text-ink-secondary">{r.detail}</span>,
            ])}
            emptyTitle="No on-page metadata issues detected"
            emptyDescription="Titles, descriptions, and H1 headings passed deterministic checks."
          />
        }
      />
    );
  }

  if (section.id === 'keywords') {
    const serp = report?.serp_appearance;
    const kwList = keywords ?? [];
    const trackedCount = keywordMovement?.total_tracked ?? kwList.length;
    const serpRecommendations = [
      ...(serp?.titles_truncated_count
        ? [
            {
              title: `${serp.titles_truncated_count} desktop title(s) exceed 580px SERP width`,
              detail:
                'Shorten primary title tags to under ~55–60 characters (580px) and place core keywords before the brand suffix to prevent ellipsis truncation.',
              priority: 'MEDIUM',
            },
          ]
        : []),
      ...(serp?.descriptions_truncated_count
        ? [
            {
              title: `${serp.descriptions_truncated_count} meta description(s) exceed 960px SERP width`,
              detail:
                'Trim meta descriptions to ~145–155 characters (960px) so the value proposition and CTA remain visible in Google SERPs.',
              priority: 'LOW',
            },
          ]
        : []),
    ];
    return (
      <SeoSectionLayout
        section={section}
        engineMode={engineMode}
        findings={findings}
        onSelectFinding={onSelectFinding}
        history={history}
        onNavigateHistory={navHistory}
        impactNote={serp?.summary}
        recommendations={serpRecommendations}
        summary={
          <div className="space-y-3">
            <KpiGrid
              stats={[
                { label: 'Tracked Keywords', value: trackedCount > 0 ? trackedCount : '—' },
                {
                  label: 'Page 1 / Top 3',
                  value:
                    trackedCount > 0
                      ? `${keywordMovement?.page_1_count ?? 0} / ${keywordMovement?.top_3_count ?? 0}`
                      : '—',
                },
                { label: 'Truncated Titles', value: serp?.titles_truncated_count },
                { label: 'Rich Snippet Ready', value: fmtPct(serp?.rich_snippet_readiness_pct) },
              ]}
            />
            {!report?.search_demand ? (
              <NotMeasured
                status="NOT_CONFIGURED"
                reason="External search demand / GSC query telemetry is not connected for this audit. Showing crawled SERP snippet readiness and org-tracked keywords."
              />
            ) : null}
          </div>
        }
        dataTable={
          kwList.length > 0 ? (
            <DataTableCard
              title="Tracked Keywords & SERP Positions"
              count={kwList.length}
              columns={['Keyword', 'Intent', 'Position', 'Delta', 'Target URL']}
              rows={kwList.slice(0, 30).map((k) => [
                <span key="k" className="font-medium">{k.keyword}</span>,
                <span key="i" className="text-ink-secondary">{k.intent ?? '—'}</span>,
                <span key="p" className="font-mono tabular-nums">{k.current_position ?? '—'}</span>,
                <span key="d" className="font-mono tabular-nums">
                  {typeof k.position_delta === 'number'
                    ? k.position_delta > 0
                      ? `+${k.position_delta}`
                      : String(k.position_delta)
                    : '—'}
                </span>,
                <span key="u" className="font-mono text-[11px] break-all text-ink-secondary">
                  {k.target_url || '—'}
                </span>,
              ])}
              emptyTitle="No tracked keywords"
              emptyDescription="Add tracked keywords to monitor daily SERP rank movements."
            />
          ) : (
            <DataTableCard
              title="SERP Snippet Appearance Audit"
              count={serp?.snippets?.length ?? 0}
              columns={['URL', 'Desktop Title', 'Title Truncated', 'Desc Truncated', 'Rich Snippets']}
              rows={(serp?.snippets ?? []).slice(0, 25).map((s) => [
                <span key="u" className="font-mono text-[11px] break-all">{s.url}</span>,
                <span key="t" className="line-clamp-1 max-w-[260px]">{s.desktop_title || '—'}</span>,
                <span key="tr" className="font-mono text-[11px]">
                  {s.desktop_title_truncated ? 'Truncated' : 'OK'}
                </span>,
                <span key="dr" className="font-mono text-[11px]">
                  {s.meta_description_truncated ? 'Truncated' : 'OK'}
                </span>,
                <span key="rs" className="text-ink-secondary">
                  {s.rich_snippet_types?.length ? s.rich_snippet_types.join(', ') : 'None'}
                </span>,
              ])}
              emptyTitle="No SERP snippet previews available"
              emptyDescription="Run an audit with crawl enabled to evaluate SERP snippet truncation and rich results."
            />
          )
        }
      />
    );
  }

  if (section.id === 'content-intent') {
    const ta = report?.topical_authority;
    const dist = ta?.search_intent_distribution ?? {};
    const distEntries = Object.entries(dist);
    const dedupedClusters = Array.from(
      (ta?.cannibalization_clusters ?? []).reduce((map, c) => {
        const key = (c.primary_topic || 'duplicate').trim().toLowerCase();
        const existing = map.get(key);
        if (!existing) {
          map.set(key, { ...c, urls: [...new Set(c.urls ?? [])] });
        } else {
          existing.urls = [...new Set([...existing.urls, ...(c.urls ?? [])])];
          existing.similarity_score = Math.max(existing.similarity_score, c.similarity_score);
        }
        return map;
      }, new Map<string, NonNullable<typeof ta>['cannibalization_clusters'] extends Array<infer T> | undefined ? T : never>()).values(),
    );

    return (
      <SeoSectionLayout
        section={section}
        engineMode={engineMode}
        findings={findings}
        onSelectFinding={onSelectFinding}
        history={history}
        onNavigateHistory={navHistory}
        impactNote={ta?.summary}
        recommendations={dedupedClusters.map((c) => ({
          title: `Resolve cannibalization: ${c.primary_topic} (${c.urls.length} URLs)`,
          detail: `${c.urls.map((u) => u.replace(/^https?:\/\/[^/]+/, '') || '/').join(', ')} — ${c.recommendation ?? 'Consolidate overlapping pages or differentiate their primary search intent.'}`,
          priority: 'HIGH',
        }))}
        summary={
          <div className="space-y-3">
            <KpiGrid
              stats={[
                { label: 'Topical Coverage', value: typeof ta?.topical_coverage_score === 'number' ? Math.round(ta.topical_coverage_score) : '—' },
                { label: 'Avg Info Gain', value: typeof ta?.avg_information_gain === 'number' ? Math.round(ta.avg_information_gain) : '—' },
                { label: 'Cannibalization Clusters', value: ta?.cannibalization_clusters?.length ?? 0 },
                { label: 'Unbacked Claims', value: ta?.unbacked_claims_total },
              ]}
            />
            {distEntries.length > 0 ? (
              <div className="flex flex-wrap gap-2">
                {distEntries.map(([intent, count]) => (
                  <span
                    key={intent}
                    className="rounded-control border border-line-subtle bg-surface px-2.5 py-1 font-mono text-[11px] text-ink-secondary"
                  >
                    {intent}: <strong className="text-ink-primary">{count}</strong>
                  </span>
                ))}
              </div>
            ) : null}
          </div>
        }
        dataTable={
          <DataTableCard
            title="Page Content Quality & Search Intent"
            count={ta?.pages?.length ?? 0}
            columns={['URL', 'Search Intent', 'Words', 'Info Gain', 'Intent Match']}
            rows={(ta?.pages ?? []).slice(0, 30).map((p) => [
              <span key="u" className="font-mono text-[11px] break-all">{p.url}</span>,
              <span key="i" className="font-mono text-[11px]">{p.search_intent}</span>,
              <span key="w" className="font-mono tabular-nums">{p.word_count}</span>,
              <span key="ig" className="font-mono tabular-nums">{Math.round(p.information_gain_score)}</span>,
              p.intent_mismatch ? <SeverityBadge key="m" severity="MEDIUM" /> : 'Aligned',
            ])}
            emptyTitle="No page-level content intent data"
            emptyDescription="Topical authority and intent alignment metrics appear after content analysis runs."
          />
        }
      />
    );
  }

  if (section.id === 'links') {
    const cd = report?.click_depth;
    const orph = report?.orphan_pages;
    const anchor = report?.anchor_text_audit;
    const gs = linkGraph?.summary;
    const topLinked = [...(linkGraph?.nodes ?? [])]
      .sort((a, b) => (b.in_degree ?? 0) - (a.in_degree ?? 0))
      .filter((n) => (n.in_degree ?? 0) > 0);
    const graphNodes = linkGraph?.nodes ?? [];
    const reachableUrls = new Set(
      graphNodes
        .filter((n) => n.status !== 'orphan' && typeof n.click_depth === 'number')
        .map((n) => n.url),
    );
    const defaultHubUrl =
      linkGraph?.homepage_url ??
      topLinked[0]?.url ??
      graphNodes.find((n) => reachableUrls.has(n.url))?.url ??
      '';
    const validSuggestions = (linkGraph?.suggested_links ?? []).map((l) => {
      if (reachableUrls.size > 0 && !reachableUrls.has(l.source_url) && defaultHubUrl && defaultHubUrl !== l.target_url) {
        return {
          ...l,
          source_url: defaultHubUrl,
          reason: 'Resolve orphan status: add internal link from a reachable hub page.',
        };
      }
      return l;
    });
    const linkImpactNote =
      gs && (gs.orphan_count ?? 0) > 0
        ? `Internal link graph detected ${gs.orphan_count} orphan page(s) with 0 incoming internal links out of ${gs.total_pages ?? graphNodes.length} crawled pages (${gs.total_internal_links ?? 0} total internal links).`
        : orph?.summary || anchor?.summary;

    return (
      <SeoSectionLayout
        section={section}
        engineMode={engineMode}
        findings={findings}
        onSelectFinding={onSelectFinding}
        history={history}
        onNavigateHistory={navHistory}
        impactNote={linkImpactNote}
        recommendations={validSuggestions.slice(0, 6).map((l) => ({
          title: `Add internal link to ${l.target_url.replace(/^https?:\/\/[^/]+/, '') || '/'}`,
          detail: `Link from ${l.source_url.replace(/^https?:\/\/[^/]+/, '') || '/'} using anchor "${l.recommended_anchor ?? 'descriptive anchor'}" — ${l.reason ?? 'improves crawl reachability.'}`,
          priority: 'HIGH',
        }))}
        summary={
          <KpiGrid
            stats={[
              { label: 'Internal Links', value: gs?.total_internal_links ?? cd?.link_graph_edges },
              { label: 'Max Click Depth', value: gs?.max_click_depth ?? cd?.max_click_depth },
              { label: 'Orphan URLs', value: gs?.orphan_count ?? orph?.orphan_count },
              { label: 'Weak / Deep Pages', value: gs ? `${gs.weak_count ?? 0} / ${gs.deep_count ?? 0}` : undefined },
              { label: 'Broken Internal Links', value: gs?.broken_count },
              { label: 'Generic Anchors', value: anchor?.generic_anchor_count },
            ]}
          />
        }
        dataTable={
          topLinked.length > 0 ? (
            <div className="space-y-4">
              <DataTableCard
                title="Top Internally Linked Pages"
                count={topLinked.length}
                columns={['URL', 'Inlinks', 'Outlinks', 'Click Depth', 'Status']}
                rows={topLinked.slice(0, 25).map((n) => [
                  <span key="u" className="font-mono text-[11px] break-all">{n.url}</span>,
                  <span key="in" className="font-mono tabular-nums">{n.in_degree ?? '—'}</span>,
                  <span key="out" className="font-mono tabular-nums">{n.out_degree ?? '—'}</span>,
                  <span key="cd" className="font-mono tabular-nums">{n.click_depth ?? 'unreachable'}</span>,
                  <span key="s" className="font-mono text-[11px]">{n.status ?? '—'}</span>,
                ])}
                emptyTitle="No link graph nodes"
                emptyDescription="Internal link graph requires a multi-page crawl."
              />
              {validSuggestions.length > 0 ? (
                <DataTableCard
                  title="Suggested Internal Links (fix orphan / weak pages)"
                  count={validSuggestions.length}
                  columns={['From', 'To', 'Anchor', 'Why']}
                  rows={validSuggestions.map((l) => [
                    <span key="f" className="font-mono text-[11px] break-all">{l.source_url}</span>,
                    <span key="t" className="font-mono text-[11px] break-all">{l.target_url}</span>,
                    <span key="a">{l.recommended_anchor ?? '—'}</span>,
                    <span key="r" className="text-ink-secondary">{l.reason ?? '—'}</span>,
                  ])}
                  emptyTitle="No suggestions"
                  emptyDescription=""
                />
              ) : null}
            </div>
          ) : (
            <DataTableCard
              title="Orphan & Graph Nodes"
              count={orph?.orphan_urls?.length ?? graphNodes.length}
              columns={['URL', 'Status']}
              rows={(orph?.orphan_urls ?? []).slice(0, 25).map((u) => [
                <span key="u" className="font-mono text-[11px] break-all">{u}</span>,
                <span key="s" className="text-ink-secondary">Orphan (0 internal inlinks)</span>,
              ])}
              emptyTitle={graphNodes.length === 0 ? 'No link graph returned' : 'No internally linked pages'}
              emptyDescription={
                graphNodes.length === 0
                  ? 'Backend returned 0 nodes: the crawl stored no pages for this audit.'
                  : 'Crawled pages carry no internal_links, so no inlink edges could be derived.'
              }
            />
          )
        }
      />
    );
  }

  if (section.id === 'website-map') {
    return (
      <SeoSectionLayout
        section={section}
        engineMode={engineMode}
        findings={findings}
        onSelectFinding={onSelectFinding}
        history={history}
        onNavigateHistory={navHistory}
        summary={
          <KpiGrid
            stats={[
              { label: 'Pages Mapped', value: linkGraph?.summary?.total_pages ?? linkGraph?.nodes?.length },
              { label: 'Max Click Depth', value: linkGraph?.summary?.max_click_depth },
              { label: 'Orphan Pages', value: linkGraph?.summary?.orphan_count },
              { label: 'Topic Clusters', value: linkGraph?.clusters?.length },
            ]}
          />
        }
        dataTable={<SeoWebsiteMap graph={linkGraph} />}
      />
    );
  }

  if (section.id === 'performance') {
    const perf = report?.google_performance;
    const ttfb = manifest?.ttfb_stats;
    const slowestPages = [...(manifest?.pages ?? [])]
      .filter((p) => typeof p.ttfb_ms === 'number')
      .sort((a, b) => (b.ttfb_ms ?? 0) - (a.ttfb_ms ?? 0));
    return (
      <SeoSectionLayout
        section={section}
        engineMode={engineMode}
        findings={findings}
        onSelectFinding={onSelectFinding}
        history={history}
        onNavigateHistory={navHistory}
        summary={
          <KpiGrid
            stats={[
              { label: 'Median TTFB', value: fmtMs(ttfb?.median_ms) },
              { label: 'Mean TTFB', value: fmtMs(ttfb?.mean_ms) },
              { label: 'Max TTFB', value: fmtMs(ttfb?.max_ms) },
              { label: 'CrUX Field Data', value: perf?.field ? 'Available' : 'Unavailable' },
            ]}
          />
        }
        dataTable={
          <div className="space-y-4">
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              <div className="rounded-card border border-line-subtle bg-surface p-5">
                <h3 className="text-[14px] font-semibold text-ink-primary">
                  Lab Performance (Synthetic)
                </h3>
                {perf?.lab ? (
                  <pre className="mt-3 overflow-auto rounded bg-elevated p-3 font-mono text-[12px]">
                    {JSON.stringify(perf.lab, null, 2)}
                  </pre>
                ) : (
                  <div className="mt-3">
                    <NotMeasured reason="Lab PageSpeed metrics were not returned for this audit." />
                  </div>
                )}
              </div>
              <div className="rounded-card border border-line-subtle bg-surface p-5">
                <h3 className="text-[14px] font-semibold text-ink-primary">
                  Field Performance (CrUX Real Users)
                </h3>
                {perf?.field ? (
                  <pre className="mt-3 overflow-auto rounded bg-elevated p-3 font-mono text-[12px]">
                    {JSON.stringify(perf.field, null, 2)}
                  </pre>
                ) : (
                  <div className="mt-3">
                    <NotMeasured
                      status="DATA_UNAVAILABLE"
                      reason="CrUX field telemetry unavailable for this origin (never substituted with lab scores)."
                    />
                  </div>
                )}
              </div>
            </div>
            {slowestPages.length > 0 ? (
              <DataTableCard
                title="Slowest URLs by TTFB"
                count={slowestPages.length}
                columns={['URL', 'HTTP', 'TTFB', 'Status']}
                rows={slowestPages.slice(0, 25).map((p) => {
                  const ms = p.ttfb_ms ?? 0;
                  return [
                    <span key="u" className="font-mono text-[11px] break-all">{p.url}</span>,
                    <span key="c" className="font-mono tabular-nums">{p.status_code ?? '—'}</span>,
                    <span key="t" className="font-mono font-semibold tabular-nums">{fmtMs(ms)}</span>,
                    <span key="s" className="text-ink-secondary">
                      {ms > 1000 ? 'Slow (>1000ms)' : ms > 300 ? 'Needs improvement' : 'Fast (<300ms)'}
                    </span>,
                  ];
                })}
                emptyTitle="No per-URL TTFB timings"
                emptyDescription="TTFB timings appear after a crawl records response latencies."
              />
            ) : null}
          </div>
        }
      />
    );
  }

  // 10. Schema & Structured Data
  const schema = report?.schema_validation;
  return (
    <SeoSectionLayout
      section={section}
      engineMode={engineMode}
      findings={findings}
      onSelectFinding={onSelectFinding}
      history={history}
      onNavigateHistory={navHistory}
      impactNote={schema?.summary}
      summary={
        <div className="space-y-3">
          <KpiGrid
            stats={[
              { label: 'Pages With Schema', value: schema?.total_pages_with_schema },
              { label: 'Entities Detected', value: schema?.total_entities_detected },
              { label: 'JSON-LD / Microdata', value: `${schema?.json_ld_blocks ?? 0} / ${schema?.microdata_blocks ?? 0}` },
              { label: 'Errors / Warnings', value: `${schema?.entities_with_errors_count ?? 0} / ${schema?.entities_with_warnings_count ?? 0}` },
            ]}
          />
          {schema?.detected_types?.length ? (
            <div className="flex flex-wrap gap-1.5">
              {schema.detected_types.map((t) => (
                <span
                  key={t}
                  className="rounded-control border border-line-subtle bg-surface px-2 py-0.5 font-mono text-[11px] text-ink-secondary"
                >
                  {t}
                </span>
              ))}
            </div>
          ) : null}
        </div>
      }
      dataTable={
        <DataTableCard
          title="Structured Data Validation Issues"
          count={schema?.issues?.length ?? 0}
          columns={['URL', 'Schema Type', 'Field', 'Severity', 'Message']}
          rows={(schema?.issues ?? []).slice(0, 30).map((iss) => [
            <span key="u" className="font-mono text-[11px] break-all">{iss.url}</span>,
            <span key="t" className="font-mono text-[11px]">{iss.schema_type}</span>,
            <span key="f" className="font-mono text-[11px]">{iss.field}</span>,
            <SeverityBadge key="s" severity={normalizeSeverity(iss.severity)} />,
            <span key="m" className="text-ink-secondary">{iss.message}</span>,
          ])}
          emptyTitle="No schema validation errors"
          emptyDescription="Detected structured data blocks passed syntax and required-field checks."
        />
      }
    />
  );
}

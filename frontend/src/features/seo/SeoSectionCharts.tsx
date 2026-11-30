import type { ReactNode } from 'react';
import type { ForensicFinding } from '@/components/drawers/FindingDetailContent';
import {
  DivergingDeltaChart,
  DonutBreakdownChart,
  HorizontalScoreBarChart,
  ImpactEffortScatterChart,
  PillarRadarChart,
  ScoreTrendChart,
  SEVERITY_COLORS,
  type ScatterPoint,
} from '@/components/charts/Charts';
import type { SeoSectionId } from './seoSections';
import type {
  AuditComparePayload,
  ExternalAuthorityReport,
  KeywordMovementSummary,
  LinkGraphPayload,
  SeoHistoryResponse,
  SeoReportPayload,
  SeoScorecard,
  SeoUrlsResponse,
  TrackedKeywordItem,
} from './seoTypes';

interface SeoSectionChartsProps {
  sectionId: SeoSectionId;
  report?: SeoReportPayload | null;
  scorecard?: SeoScorecard | null;
  findings: ForensicFinding[];
  urlsData?: SeoUrlsResponse | null;
  linkGraph?: LinkGraphPayload | null;
  keywords?: TrackedKeywordItem[] | null;
  keywordMovement?: KeywordMovementSummary | null;
  externalAuthority?: ExternalAuthorityReport | null;
  history?: SeoHistoryResponse | null;
  compareData?: AuditComparePayload | null;
}

function ChartCard({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="rounded-card border border-line-subtle bg-surface p-4">
      <h3 className="mb-2.5 text-[13px] font-semibold text-ink-primary">{title}</h3>
      {children}
    </section>
  );
}

function ChartGrid({ cards }: { cards: ReactNode[] }) {
  const valid = cards.filter(Boolean);
  if (valid.length === 0) return null;
  const cols =
    valid.length === 1
      ? 'grid-cols-1'
      : valid.length === 2
        ? 'grid-cols-1 lg:grid-cols-2'
        : 'grid-cols-1 md:grid-cols-2 xl:grid-cols-3';
  return <div className={`grid gap-4 ${cols}`}>{valid}</div>;
}

function severitySlicesFromFindings(findings: ForensicFinding[]) {
  const counts: Record<string, number> = { CRITICAL: 0, HIGH: 0, MEDIUM: 0, LOW: 0, INFO: 0 };
  for (const f of findings) {
    const s = String(f.severity ?? 'INFO').toUpperCase();
    counts[s] = (counts[s] ?? 0) + 1;
  }
  return Object.entries(counts)
    .filter(([, v]) => v > 0)
    .map(([name, value]) => ({ name, value, color: SEVERITY_COLORS[name] ?? 'var(--sev-info)' }));
}

export function SeoSectionCharts({
  sectionId,
  report,
  scorecard,
  findings,
  urlsData,
  linkGraph,
  keywords,
  keywordMovement,
  externalAuthority,
  history,
  compareData,
}: SeoSectionChartsProps) {
  const pages = urlsData?.urls ?? report?.crawl_manifest?.pages ?? [];
  const cards: ReactNode[] = [];

  switch (sectionId) {
    case 'overview': {
      const dims = (scorecard?.dimensions ?? [])
        .filter((d) => typeof d.score === 'number')
        .map((d) => ({ name: d.name, value: Math.round(d.score!) }))
        .sort((a, b) => b.value - a.value);
      const catEntries = Object.entries(report?.category_scores ?? report?.scores?.category_scores ?? {})
        .filter(([, v]) => typeof v === 'number')
        .map(([k, v]) => ({ name: k.replace(/_/g, ' '), value: Math.round(v as number) }))
        .sort((a, b) => b.value - a.value);
      const bars = dims.length > 0 ? dims : catEntries;

      if (bars.length > 0) {
        cards.push(
          <ChartCard key="dim-bars" title="SEO Dimension Scores">
            <HorizontalScoreBarChart data={bars.slice(0, 10)} />
          </ChartCard>,
        );
      }
      if (bars.length >= 3) {
        cards.push(
          <ChartCard key="dim-radar" title="SEO Pillar Balance">
            <PillarRadarChart
              data={bars.slice(0, 8).map((b) => ({ subject: b.name, value: b.value }))}
              primaryLabel={report?.domain ?? 'SEO'}
              height={240}
            />
          </ChartCard>,
        );
      }
      const cv = scorecard?.confidence_vectors;
      const confBars = [
        { name: 'Audit Coverage', value: cv?.audit_coverage_pct },
        { name: 'Evidence Confidence', value: cv?.evidence_confidence_pct },
        { name: 'Connector Completeness', value: cv?.connector_completeness_pct },
      ]
        .filter((x): x is { name: string; value: number } => typeof x.value === 'number')
        .map((x) => ({ name: x.name, value: Math.round(x.value) }));
      if (confBars.length > 0) {
        cards.push(
          <ChartCard key="conf" title="Measurement Confidence (%)">
            <HorizontalScoreBarChart data={confBars} unit="%" height={170} />
          </ChartCard>,
        );
      }
      break;
    }

    case 'technical': {
      const http = report?.http_status_breakdown;
      if (http) {
        const slices = [
          { name: '2xx OK', value: http.count_2xx ?? 0, color: 'var(--status-ok)' },
          { name: '3xx Redirect', value: http.count_3xx ?? 0, color: 'var(--accent-primary)' },
          { name: '4xx Client Err', value: http.count_4xx ?? 0, color: 'var(--sev-high)' },
          { name: '5xx Server Err', value: http.count_5xx ?? 0, color: 'var(--sev-critical)' },
        ];
        if (slices.some((s) => s.value > 0)) {
          cards.push(
            <ChartCard key="http" title="HTTP Status Breakdown">
              <DonutBreakdownChart data={slices} centerLabel="URLs" height={175} />
            </ChartCard>,
          );
        }
      }
      const ttfb = report?.crawl_manifest?.ttfb_stats;
      if (ttfb) {
        const bars = [
          { name: 'Min TTFB', value: ttfb.min_ms },
          { name: 'Median TTFB', value: ttfb.median_ms },
          { name: 'Mean TTFB', value: ttfb.mean_ms },
          { name: 'Max TTFB', value: ttfb.max_ms },
        ]
          .filter((x): x is { name: string; value: number } => typeof x.value === 'number')
          .map((x) => ({ name: x.name, value: Math.round(x.value), color: 'var(--accent-primary)' }));
        if (bars.length > 0) {
          cards.push(
            <ChartCard key="ttfb" title="TTFB Latency Profile (ms)">
              <HorizontalScoreBarChart
                data={bars}
                maxValue={Math.max(100, ...bars.map((b) => b.value))}
                unit=" ms"
                height={175}
              />
            </ChartCard>,
          );
        }
      }
      const chains = report?.host_and_redirects?.chains_recorded ?? report?.crawl_manifest?.redirect_chains ?? [];
      if (chains.length > 0) {
        const hopCounts: Record<string, number> = {};
        for (const c of chains) {
          const hopNum = Array.isArray(c.hops)
            ? c.hops.length
            : typeof c.hops === 'number' && Number.isFinite(c.hops)
              ? c.hops
              : 1;
          const k = `${hopNum} hop${hopNum === 1 ? '' : 's'}`;
          hopCounts[k] = (hopCounts[k] ?? 0) + 1;
        }
        const hopBars = Object.entries(hopCounts).map(([name, value]) => ({
          name,
          value,
          color: 'var(--sev-high)',
        }));
        cards.push(
          <ChartCard key="hops" title="Redirect Chains by Hop Count">
            <HorizontalScoreBarChart
              data={hopBars}
              maxValue={Math.max(1, ...hopBars.map((b) => b.value))}
              height={175}
            />
          </ChartCard>,
        );
      }
      break;
    }

    case 'crawl': {
      const cs = report?.crawl_summary;
      if (cs && ((cs.pages_fetched ?? 0) > 0 || (cs.pages_failed ?? 0) > 0)) {
        cards.push(
          <ChartCard key="crawl-cov" title="Crawl Coverage">
            <DonutBreakdownChart
              centerLabel="Pages"
              height={175}
              data={[
                { name: 'Fetched', value: cs.pages_fetched ?? 0, color: 'var(--status-ok)' },
                { name: 'Failed', value: cs.pages_failed ?? 0, color: 'var(--status-failed)' },
              ]}
            />
          </ChartCard>,
        );
      }
      const excl = report?.crawl_manifest?.exclusion_breakdown;
      if (excl && Object.keys(excl).length > 0) {
        const bars = Object.entries(excl)
          .filter(([, v]) => v > 0)
          .map(([k, v]) => ({ name: k.replace(/_/g, ' '), value: v, color: 'var(--sev-medium)' }));
        if (bars.length > 0) {
          cards.push(
            <ChartCard key="excl" title="Crawl Exclusions">
              <HorizontalScoreBarChart data={bars} maxValue={Math.max(1, ...bars.map((b) => b.value))} height={175} />
            </ChartCard>,
          );
        }
      }
      if (pages.length > 0) {
        const typeCounts: Record<string, number> = {};
        for (const p of pages) {
          const t = p.page_type || 'unclassified';
          typeCounts[t] = (typeCounts[t] ?? 0) + 1;
        }
        const typeBars = Object.entries(typeCounts)
          .map(([name, value]) => ({ name, value, color: 'var(--accent-primary)' }))
          .sort((a, b) => b.value - a.value)
          .slice(0, 8);
        cards.push(
          <ChartCard key="ptypes" title="Crawled Page Types">
            <HorizontalScoreBarChart
              data={typeBars}
              maxValue={Math.max(1, ...typeBars.map((b) => b.value))}
              height={175}
            />
          </ChartCard>,
        );
      }
      break;
    }

    case 'indexation': {
      const idx = report?.indexation_intelligence;
      if (idx) {
        const funnel = [
          { name: 'Evaluated', value: idx.total_pages_evaluated ?? 0, color: 'var(--accent-primary)' },
          { name: 'Crawlable', value: idx.crawlable_count ?? 0, color: 'var(--prov-python)' },
          { name: 'Indexable', value: idx.indexable_count ?? 0, color: 'var(--status-ok)' },
          { name: 'Indexed', value: idx.indexed_count ?? 0, color: 'var(--status-ok)' },
        ].filter((b) => b.value > 0);
        if (funnel.length > 0) {
          cards.push(
            <ChartCard key="funnel" title="Indexation Funnel">
              <HorizontalScoreBarChart data={funnel} maxValue={Math.max(1, ...funnel.map((b) => b.value))} height={175} />
            </ChartCard>,
          );
        }
        const blockers = [
          { name: 'Blocked (robots)', value: idx.blocked_by_robots_count ?? 0, color: 'var(--sev-high)' },
          { name: 'Noindex', value: idx.noindex_count ?? 0, color: 'var(--sev-medium)' },
          { name: 'X-Robots-Tag', value: idx.x_robots_tag_count ?? 0, color: 'var(--sev-medium)' },
          { name: 'Soft 404', value: idx.soft_404_count ?? 0, color: 'var(--sev-critical)' },
          { name: 'Duplicate', value: idx.duplicate_count ?? 0, color: 'var(--sev-high)' },
          { name: 'Canonical Mismatch', value: idx.canonical_mismatch_count ?? 0, color: 'var(--sev-high)' },
          { name: 'JS Dependent', value: idx.js_dependent_count ?? 0, color: 'var(--sev-low)' },
        ].filter((b) => b.value > 0);
        if (blockers.length > 0) {
          cards.push(
            <ChartCard key="blockers" title="Non-Indexable & Risk Breakdown">
              <HorizontalScoreBarChart
                data={blockers}
                maxValue={Math.max(1, ...blockers.map((b) => b.value))}
                height={185}
              />
            </ChartCard>,
          );
        }
      }
      const can = report?.canonical_audit;
      if (can) {
        const slices = [
          { name: 'Self-Canonical', value: can.self_canonical_count ?? 0, color: 'var(--status-ok)' },
          { name: 'Canonicalized', value: can.canonicalized_count ?? 0, color: 'var(--accent-primary)' },
          { name: 'Missing', value: can.missing_canonical_count ?? 0, color: 'var(--sev-medium)' },
          { name: 'Broken', value: can.broken_canonical_count ?? 0, color: 'var(--sev-critical)' },
          { name: 'Cross-Domain', value: can.cross_domain_canonical_count ?? 0, color: 'var(--sev-high)' },
        ];
        if (slices.some((s) => s.value > 0)) {
          cards.push(
            <ChartCard key="can" title="Canonical Health">
              <DonutBreakdownChart data={slices} centerLabel="Pages" height={175} />
            </ChartCard>,
          );
        }
      }
      break;
    }

    case 'on-page': {
      const mr = report?.meta_rollup;
      if (mr) {
        const metaBars = [
          { name: 'Missing Titles', value: mr.missing_titles?.length ?? 0, color: 'var(--sev-critical)' },
          { name: 'Duplicate Titles', value: mr.duplicate_titles?.length ?? 0, color: 'var(--sev-high)' },
          { name: 'Too Long Titles', value: mr.too_long_titles?.length ?? 0, color: 'var(--sev-medium)' },
          { name: 'Too Short Titles', value: mr.too_short_titles?.length ?? 0, color: 'var(--sev-medium)' },
          { name: 'Pixel Truncated', value: mr.truncated_pixel_titles?.length ?? 0, color: 'var(--sev-medium)' },
          { name: 'Missing Descriptions', value: mr.missing_descriptions?.length ?? 0, color: 'var(--sev-high)' },
          { name: 'Duplicate Descriptions', value: mr.duplicate_descriptions?.length ?? 0, color: 'var(--sev-medium)' },
        ].filter((b) => b.value > 0);
        if (metaBars.length > 0) {
          cards.push(
            <ChartCard key="meta" title="Title & Meta Description Issues">
              <HorizontalScoreBarChart data={metaBars} maxValue={Math.max(1, ...metaBars.map((b) => b.value))} />
            </ChartCard>,
          );
        }
      }
      const hh = report?.heading_hierarchy;
      if (hh) {
        const hBars = [
          { name: 'Missing H1', value: hh.missing_h1?.length ?? 0, color: 'var(--sev-critical)' },
          { name: 'Multiple H1', value: hh.multiple_h1?.length ?? 0, color: 'var(--sev-high)' },
          { name: 'Duplicate H1', value: hh.duplicate_h1?.length ?? 0, color: 'var(--sev-medium)' },
          { name: 'H1/Title Collisions', value: mr?.h1_title_collision_count ?? 0, color: 'var(--sev-low)' },
        ].filter((b) => b.value > 0);
        if (hBars.length > 0) {
          cards.push(
            <ChartCard key="h1" title="Heading Hierarchy Issues">
              <HorizontalScoreBarChart data={hBars} maxValue={Math.max(1, ...hBars.map((b) => b.value))} height={175} />
            </ChartCard>,
          );
        }
      }
      const wcPages = pages.filter((p) => typeof p.word_count === 'number');
      if (wcPages.length > 0) {
        const buckets = [
          { name: 'Thin (<300w)', value: wcPages.filter((p) => p.word_count! < 300).length, color: 'var(--sev-high)' },
          { name: '300–800w', value: wcPages.filter((p) => p.word_count! >= 300 && p.word_count! < 800).length, color: 'var(--accent-primary)' },
          { name: '800–1500w', value: wcPages.filter((p) => p.word_count! >= 800 && p.word_count! < 1500).length, color: 'var(--status-ok)' },
          { name: '1500+ words', value: wcPages.filter((p) => p.word_count! >= 1500).length, color: 'var(--prov-python)' },
        ].filter((b) => b.value > 0);
        cards.push(
          <ChartCard key="wc" title="Page Word Count Distribution">
            <HorizontalScoreBarChart data={buckets} maxValue={Math.max(1, ...buckets.map((b) => b.value))} height={175} />
          </ChartCard>,
        );
      }
      break;
    }

    case 'keywords': {
      if (keywordMovement) {
        const kmBars = [
          { name: 'Top 3', value: keywordMovement.top_3_count ?? 0, color: 'var(--status-ok)' },
          { name: 'Page 1', value: keywordMovement.page_1_count ?? 0, color: 'var(--accent-primary)' },
          { name: 'Improved', value: keywordMovement.improved_count ?? 0, color: 'var(--prov-python)' },
          { name: 'Declined', value: keywordMovement.declined_count ?? 0, color: 'var(--status-failed)' },
          { name: 'AI Overview', value: keywordMovement.ai_overview_count ?? 0, color: 'var(--prov-ai)' },
        ].filter((b) => b.value > 0);
        if (kmBars.length > 0) {
          cards.push(
            <ChartCard key="km" title="Keyword Ranking & Movement">
              <HorizontalScoreBarChart data={kmBars} maxValue={Math.max(1, ...kmBars.map((b) => b.value))} height={180} />
            </ChartCard>,
          );
        }
      }
      const serp = report?.serp_appearance;
      if (serp && (serp.total_urls_evaluated ?? 0) > 0) {
        const eligible = serp.rich_snippets_supported_count ?? 0;
        const other = Math.max(0, (serp.total_urls_evaluated ?? 0) - eligible);
        cards.push(
          <ChartCard key="serp" title="Rich Snippet Readiness">
            <DonutBreakdownChart
              centerLabel="URLs"
              height={175}
              data={[
                { name: 'Rich Snippet Eligible', value: eligible, color: 'var(--status-ok)' },
                { name: 'Standard Snippet', value: other, color: 'var(--sev-info)' },
              ]}
            />
          </ChartCard>,
        );
      }
      const kwDeltas = (keywords ?? [])
        .filter((k) => typeof k.position_delta === 'number' && k.position_delta !== 0)
        .slice(0, 8)
        .map((k) => ({ name: k.keyword.slice(0, 20), delta: k.position_delta! }));
      if (kwDeltas.length > 0) {
        cards.push(
          <ChartCard key="kw-delta" title="Top Keyword Position Deltas">
            <DivergingDeltaChart data={kwDeltas} height={185} />
          </ChartCard>,
        );
      }
      break;
    }

    case 'content-intent': {
      const ta = report?.topical_authority;
      if (ta?.search_intent_distribution) {
        const colors = ['var(--accent-primary)', 'var(--prov-python)', 'var(--prov-ai)', 'var(--sev-high)', 'var(--sev-medium)'];
        const slices = Object.entries(ta.search_intent_distribution)
          .filter(([, v]) => v > 0)
          .map(([name, value], i) => ({ name, value, color: colors[i % colors.length] ?? 'var(--accent-primary)' }));
        if (slices.length > 0) {
          cards.push(
            <ChartCard key="intent" title="Search Intent Distribution">
              <DonutBreakdownChart data={slices} centerLabel="Pages" height={175} />
            </ChartCard>,
          );
        }
      }
      if (ta?.pages && ta.pages.length > 0) {
        const igBars = [...ta.pages]
          .sort((a, b) => b.information_gain_score - a.information_gain_score)
          .slice(0, 8)
          .map((p) => ({
            name: p.url.replace(/^https?:\/\/[^/]+/, '') || '/',
            value: Math.round(p.information_gain_score),
          }));
        cards.push(
          <ChartCard key="ig" title="Information Gain by Page">
            <HorizontalScoreBarChart data={igBars} height={190} />
          </ChartCard>,
        );
      }
      if (ta?.cannibalization_clusters && ta.cannibalization_clusters.length > 0) {
        const byTopic = new Map<string, number>();
        for (const c of ta.cannibalization_clusters) {
          const pct = Math.round(c.similarity_score * (c.similarity_score <= 1 ? 100 : 1));
          const key = c.primary_topic.slice(0, 24);
          byTopic.set(key, Math.max(byTopic.get(key) ?? 0, pct));
        }
        const cannBars = [...byTopic.entries()].slice(0, 6).map(([name, value]) => ({
          name,
          value,
          color: 'var(--sev-high)',
        }));
        cards.push(
          <ChartCard key="cann" title="Cannibalization Cluster Similarity (%)">
            <HorizontalScoreBarChart data={cannBars} unit="%" height={180} />
          </ChartCard>,
        );
      }
      break;
    }

    case 'links': {
      const cd = report?.click_depth;
      if (cd) {
        const depthBars = [
          { name: 'Depth 1', value: cd.depth_1_count ?? 0, color: 'var(--status-ok)' },
          { name: 'Depth 2', value: cd.depth_2_count ?? 0, color: 'var(--accent-primary)' },
          { name: 'Depth 3', value: cd.depth_3_count ?? 0, color: 'var(--sev-medium)' },
          { name: 'Depth 4+', value: cd.depth_4_plus_count ?? 0, color: 'var(--sev-high)' },
        ].filter((b) => b.value > 0);
        if (depthBars.length > 0) {
          cards.push(
            <ChartCard key="depth" title="Click Depth Distribution">
              <HorizontalScoreBarChart data={depthBars} maxValue={Math.max(1, ...depthBars.map((b) => b.value))} height={175} />
            </ChartCard>,
          );
        }
      }
      const lgSum = linkGraph?.summary;
      if (lgSum && (lgSum.total_pages ?? 0) > 0) {
        const orphan = lgSum.orphan_count ?? 0;
        const deep = lgSum.deep_count ?? 0;
        const weak = lgSum.weak_count ?? 0;
        const healthy = Math.max(0, (lgSum.total_pages ?? 0) - orphan - deep - weak);
        cards.push(
          <ChartCard key="lg-status" title="Internal Link Health">
            <DonutBreakdownChart
              centerLabel="Pages"
              height={175}
              data={[
                { name: 'Healthy', value: healthy, color: 'var(--status-ok)' },
                { name: 'Weak', value: weak, color: 'var(--sev-medium)' },
                { name: 'Deep', value: deep, color: 'var(--sev-high)' },
                { name: 'Orphan', value: orphan, color: 'var(--sev-critical)' },
              ]}
            />
          </ChartCard>,
        );
      }
      if (linkGraph?.clusters && linkGraph.clusters.length > 0) {
        const clBars = [...linkGraph.clusters]
          .sort((a, b) => b.node_count - a.node_count)
          .slice(0, 8)
          .map((c) => ({ name: c.name, value: c.node_count, color: 'var(--prov-python)' }));
        cards.push(
          <ChartCard key="clusters" title="Topic Cluster Sizes">
            <HorizontalScoreBarChart data={clBars} maxValue={Math.max(1, ...clBars.map((b) => b.value))} height={180} />
          </ChartCard>,
        );
      }
      break;
    }

    case 'website-map': {
      const cd = report?.click_depth;
      if (cd) {
        const depthBars = [
          { name: 'Depth 1', value: cd.depth_1_count ?? 0, color: 'var(--status-ok)' },
          { name: 'Depth 2', value: cd.depth_2_count ?? 0, color: 'var(--accent-primary)' },
          { name: 'Depth 3', value: cd.depth_3_count ?? 0, color: 'var(--sev-medium)' },
          { name: 'Depth 4+', value: cd.depth_4_plus_count ?? 0, color: 'var(--sev-high)' },
        ].filter((b) => b.value > 0);
        if (depthBars.length > 0) {
          cards.push(
            <ChartCard key="map-depth" title="Site Depth Profile">
              <HorizontalScoreBarChart data={depthBars} maxValue={Math.max(1, ...depthBars.map((b) => b.value))} height={165} />
            </ChartCard>,
          );
        }
      }
      const op = report?.orphan_pages;
      if (op && (op.total_crawled_urls ?? 0) > 0) {
        const orphans = op.orphan_count ?? 0;
        const linked = Math.max(0, (op.total_crawled_urls ?? 0) - orphans);
        cards.push(
          <ChartCard key="map-orphan" title="Linked vs. Orphan Pages">
            <DonutBreakdownChart
              centerLabel="Pages"
              height={165}
              data={[
                { name: 'Linked', value: linked, color: 'var(--status-ok)' },
                { name: 'Orphan', value: orphans, color: 'var(--sev-critical)' },
              ]}
            />
          </ChartCard>,
        );
      }
      break;
    }

    case 'performance': {
      const gp = report?.google_performance;
      const lab = gp?.lab ?? {};
      const field = gp?.field ?? {};
      const metricBars = Object.entries(lab)
        .filter(([, v]) => typeof v === 'number' && Number.isFinite(v))
        .slice(0, 6)
        .map(([k, v]) => ({ name: `Lab: ${k}`, value: Math.round((v as number) * 100) / 100, color: 'var(--accent-primary)' }));
      const fieldBars = Object.entries(field)
        .filter(([, v]) => typeof v === 'number' && Number.isFinite(v))
        .slice(0, 6)
        .map(([k, v]) => ({ name: `Field: ${k}`, value: Math.round((v as number) * 100) / 100, color: 'var(--prov-python)' }));
      const combined = [...metricBars, ...fieldBars];
      if (combined.length > 0) {
        cards.push(
          <ChartCard key="cwv" title="Lab & Field Performance Metrics">
            <HorizontalScoreBarChart
              data={combined}
              maxValue={Math.max(100, ...combined.map((b) => b.value))}
            />
          </ChartCard>,
        );
      }
      const ttfbPages = pages.filter((p) => typeof p.ttfb_ms === 'number');
      if (ttfbPages.length > 0) {
        const buckets = [
          { name: 'Fast (<200ms)', value: ttfbPages.filter((p) => p.ttfb_ms! < 200).length, color: 'var(--status-ok)' },
          { name: '200–500ms', value: ttfbPages.filter((p) => p.ttfb_ms! >= 200 && p.ttfb_ms! < 500).length, color: 'var(--accent-primary)' },
          { name: '500–1000ms', value: ttfbPages.filter((p) => p.ttfb_ms! >= 500 && p.ttfb_ms! < 1000).length, color: 'var(--sev-medium)' },
          { name: 'Slow (>1000ms)', value: ttfbPages.filter((p) => p.ttfb_ms! >= 1000).length, color: 'var(--sev-critical)' },
        ].filter((b) => b.value > 0);
        cards.push(
          <ChartCard key="ttfb-dist" title="Page TTFB Distribution">
            <HorizontalScoreBarChart data={buckets} maxValue={Math.max(1, ...buckets.map((b) => b.value))} height={175} />
          </ChartCard>,
        );
      }
      break;
    }

    case 'schema': {
      const sv = report?.schema_validation;
      if (sv) {
        const valSlices = [
          { name: 'Valid Entities', value: sv.valid_entities_count ?? 0, color: 'var(--status-ok)' },
          { name: 'Warnings', value: sv.entities_with_warnings_count ?? 0, color: 'var(--sev-medium)' },
          { name: 'Errors', value: sv.entities_with_errors_count ?? 0, color: 'var(--sev-critical)' },
        ];
        if (valSlices.some((s) => s.value > 0)) {
          cards.push(
            <ChartCard key="sv-val" title="Schema Entity Validation">
              <DonutBreakdownChart data={valSlices} centerLabel="Entities" height={175} />
            </ChartCard>,
          );
        }
        const fmtSlices = [
          { name: 'JSON-LD', value: sv.json_ld_blocks ?? 0, color: 'var(--accent-primary)' },
          { name: 'Microdata', value: sv.microdata_blocks ?? 0, color: 'var(--prov-ai)' },
        ];
        if (fmtSlices.some((s) => s.value > 0)) {
          cards.push(
            <ChartCard key="sv-fmt" title="Structured Data Formats">
              <DonutBreakdownChart data={fmtSlices} centerLabel="Blocks" height={175} />
            </ChartCard>,
          );
        }
        if (sv.issues && sv.issues.length > 0) {
          const byType: Record<string, number> = {};
          for (const iss of sv.issues) {
            byType[iss.schema_type] = (byType[iss.schema_type] ?? 0) + 1;
          }
          const tBars = Object.entries(byType)
            .map(([name, value]) => ({ name, value, color: 'var(--sev-high)' }))
            .sort((a, b) => b.value - a.value)
            .slice(0, 8);
          cards.push(
            <ChartCard key="sv-issues" title="Issues by Schema Type">
              <HorizontalScoreBarChart data={tBars} maxValue={Math.max(1, ...tBars.map((b) => b.value))} height={175} />
            </ChartCard>,
          );
        }
      }
      break;
    }

    case 'international': {
      const intl = report?.international_seo;
      const hreflangRows = (intl?.matrix ?? []).filter((m) => (m.alternates_count ?? 0) > 0);
      if (hreflangRows.length > 0) {
        const valid = hreflangRows.filter((m) => m.return_tags_valid).length;
        const invalid = hreflangRows.length - valid;
        cards.push(
          <ChartCard key="intl-ret" title="Hreflang Return-Tag Compliance">
            <DonutBreakdownChart
              centerLabel="Pages"
              height={175}
              data={[
                { name: 'Valid Return Tags', value: valid, color: 'var(--status-ok)' },
                { name: 'Missing / Invalid', value: invalid, color: 'var(--sev-critical)' },
              ]}
            />
          </ChartCard>,
        );
      }
      if (intl?.issues && intl.issues.length > 0) {
        const byType: Record<string, number> = {};
        for (const iss of intl.issues) {
          byType[iss.issue_type] = (byType[iss.issue_type] ?? 0) + 1;
        }
        const bars = Object.entries(byType).map(([name, value]) => ({ name, value, color: 'var(--sev-high)' }));
        cards.push(
          <ChartCard key="intl-iss" title="International Issues by Type">
            <HorizontalScoreBarChart data={bars} maxValue={Math.max(1, ...bars.map((b) => b.value))} height={175} />
          </ChartCard>,
        );
      }
      break;
    }

    case 'media': {
      const ma = report?.media_assets;
      if (ma) {
        const fmtSlices = [
          { name: 'Modern (WebP/AVIF)', value: ma.modern_format_count ?? 0, color: 'var(--status-ok)' },
          { name: 'Legacy Format', value: ma.non_modern_format_count ?? 0, color: 'var(--sev-medium)' },
        ];
        if (fmtSlices.some((s) => s.value > 0)) {
          cards.push(
            <ChartCard key="ma-fmt" title="Modern Image Format Adoption">
              <DonutBreakdownChart data={fmtSlices} centerLabel="Images" height={175} />
            </ChartCard>,
          );
        }
        const issBars = [
          { name: 'Missing Alt', value: ma.missing_alt_count ?? 0, color: 'var(--sev-critical)' },
          { name: 'Empty Alt', value: ma.empty_alt_count ?? 0, color: 'var(--sev-medium)' },
          { name: 'Missing Dimensions', value: ma.missing_dimensions_count ?? 0, color: 'var(--sev-high)' },
          { name: 'Mixed Content', value: ma.mixed_content_count ?? 0, color: 'var(--sev-critical)' },
        ].filter((b) => b.value > 0);
        if (issBars.length > 0) {
          cards.push(
            <ChartCard key="ma-iss" title="Media Optimization Issues">
              <HorizontalScoreBarChart data={issBars} maxValue={Math.max(1, ...issBars.map((b) => b.value))} height={175} />
            </ChartCard>,
          );
        }
      }
      break;
    }

    case 'mobile': {
      const vux = report?.visual_ux;
      if (vux?.viewports) {
        const vpBars = Object.values(vux.viewports).map((vp) => ({
          name: `${vp.device} (${vp.width}px)`,
          value: vp.detected_defects?.length ?? 0,
          color: (vp.detected_defects?.length ?? 0) > 0 ? 'var(--sev-high)' : 'var(--status-ok)',
        }));
        if (vpBars.length > 0) {
          cards.push(
            <ChartCard key="mob-vp" title="Detected Defects by Viewport">
              <HorizontalScoreBarChart data={vpBars} maxValue={Math.max(1, ...vpBars.map((b) => b.value))} height={175} />
            </ChartCard>,
          );
        }
      }
      const mobSev = severitySlicesFromFindings(findings);
      if (mobSev.length > 0) {
        cards.push(
          <ChartCard key="mob-sev" title="Mobile Findings by Severity">
            <DonutBreakdownChart data={mobSev} centerLabel="Findings" height={175} />
          </ChartCard>,
        );
      }
      break;
    }

    case 'security': {
      const sec = report?.security_audit;
      if (sec) {
        const headers = [
          sec.hsts_enabled,
          sec.csp_enabled,
          Boolean(sec.x_frame_options),
          Boolean(sec.x_content_type_options),
          Boolean(sec.referrer_policy),
          Boolean(sec.permissions_policy),
        ];
        const enabled = headers.filter(Boolean).length;
        cards.push(
          <ChartCard key="sec-hdr" title="Security Headers Coverage">
            <DonutBreakdownChart
              centerLabel="Headers"
              height={175}
              data={[
                { name: 'Configured', value: enabled, color: 'var(--status-ok)' },
                { name: 'Missing', value: headers.length - enabled, color: 'var(--sev-high)' },
              ]}
            />
          </ChartCard>,
        );
        const secIss = [
          { name: 'Info Disclosure', value: sec.information_disclosure_headers?.length ?? 0, color: 'var(--sev-medium)' },
          { name: 'Insecure Cookies', value: sec.insecure_cookies?.length ?? 0, color: 'var(--sev-high)' },
          { name: 'Critical Findings', value: sec.critical_findings?.length ?? 0, color: 'var(--sev-critical)' },
        ].filter((b) => b.value > 0);
        if (secIss.length > 0) {
          cards.push(
            <ChartCard key="sec-iss" title="Security Risk Counts">
              <HorizontalScoreBarChart data={secIss} maxValue={Math.max(1, ...secIss.map((b) => b.value))} height={175} />
            </ChartCard>,
          );
        }
      }
      break;
    }

    case 'competitors': {
      const cp = report?.competitor_seo_parity;
      const comps = cp?.competitors ?? [];
      const ranked = comps
        .filter((c) => typeof c.overall_seo_score === 'number')
        .map((c) => ({
          name: c.is_target ? `${c.domain} (You)` : c.domain,
          value: Math.round(c.overall_seo_score!),
          color: c.is_target ? 'var(--accent-primary)' : undefined,
        }))
        .sort((a, b) => b.value - a.value);
      if (ranked.length > 0) {
        cards.push(
          <ChartCard key="comp-rank" title="Overall SEO Score Parity">
            <HorizontalScoreBarChart data={ranked} />
          </ChartCard>,
        );
      }
      const target = comps.find((c) => c.is_target);
      const rivals = comps.filter((c) => !c.is_target);
      if (target && rivals.length > 0) {
        const avg = (fn: (c: (typeof rivals)[number]) => number | null | undefined) => {
          const vals = rivals.map(fn).filter((v): v is number => typeof v === 'number');
          return vals.length > 0 ? Math.round(vals.reduce((a, b) => a + b, 0) / vals.length) : undefined;
        };
        const radar = [
          { subject: 'Technical', value: target.technical_health_score, secondary: avg((c) => c.technical_health_score) },
          { subject: 'On-Page', value: target.onpage_score, secondary: avg((c) => c.onpage_score) },
          { subject: 'Content', value: target.content_depth_score, secondary: avg((c) => c.content_depth_score) },
          { subject: 'Schema', value: target.schema_score, secondary: avg((c) => c.schema_score) },
          { subject: 'Overall', value: target.overall_seo_score, secondary: avg((c) => c.overall_seo_score) },
        ]
          .filter((r) => typeof r.value === 'number')
          .map((r) => ({ subject: r.subject, value: Math.round(r.value!), secondary: r.secondary }));
        if (radar.length >= 3) {
          cards.push(
            <ChartCard key="comp-radar" title="Target vs. Peer Average">
              <PillarRadarChart data={radar} primaryLabel={target.domain} secondaryLabel="Peer Avg" height={240} />
            </ChartCard>,
          );
        }
      }
      const wcBars = comps
        .filter((c) => typeof c.avg_word_count === 'number')
        .map((c) => ({
          name: c.is_target ? `${c.domain} (You)` : c.domain,
          value: Math.round(c.avg_word_count!),
          color: c.is_target ? 'var(--accent-primary)' : 'var(--prov-python)',
        }));
      if (wcBars.length > 0) {
        cards.push(
          <ChartCard key="comp-wc" title="Avg Word Count Comparison">
            <HorizontalScoreBarChart data={wcBars} maxValue={Math.max(500, ...wcBars.map((b) => b.value))} height={180} />
          </ChartCard>,
        );
      }
      break;
    }

    case 'backlinks': {
      const bl = externalAuthority?.backlinks ?? report?.external_authority?.backlinks;
      if (bl) {
        if (typeof bl.dofollow_ratio === 'number') {
          const df = Math.round(bl.dofollow_ratio * (bl.dofollow_ratio <= 1 ? 100 : 1));
          cards.push(
            <ChartCard key="bl-df" title="Dofollow vs. Nofollow (%)">
              <DonutBreakdownChart
                centerLabel="%"
                height={175}
                data={[
                  { name: 'Dofollow', value: df, color: 'var(--status-ok)' },
                  { name: 'Nofollow', value: Math.max(0, 100 - df), color: 'var(--sev-info)' },
                ]}
              />
            </ChartCard>,
          );
        }
        if (bl.top_referring_domains && bl.top_referring_domains.length > 0) {
          const domBars = bl.top_referring_domains.slice(0, 8).map((d) => ({
            name: d.domain,
            value: d.links ?? 0,
            color: 'var(--accent-primary)',
          }));
          cards.push(
            <ChartCard key="bl-dom" title="Top Referring Domains">
              <HorizontalScoreBarChart data={domBars} maxValue={Math.max(1, ...domBars.map((b) => b.value))} height={185} />
            </ChartCard>,
          );
        }
        if (bl.anchor_distribution && bl.anchor_distribution.length > 0) {
          const ancBars = bl.anchor_distribution.slice(0, 8).map((a) => ({
            name: a.anchor.slice(0, 22),
            value: a.count,
            color: 'var(--prov-python)',
          }));
          cards.push(
            <ChartCard key="bl-anc" title="Anchor Text Distribution">
              <HorizontalScoreBarChart data={ancBars} maxValue={Math.max(1, ...ancBars.map((b) => b.value))} height={185} />
            </ChartCard>,
          );
        }
      }
      break;
    }

    case 'sitemaps-robots': {
      const op = report?.orphan_pages;
      const cm = report?.crawl_manifest;
      const sitemapTotal = Math.max(
        op?.total_sitemap_urls ?? 0,
        cm?.sitemap_urls?.length ?? 0,
        cm?.orphan_urls?.length ?? 0,
      );
      const smBars = [
        { name: 'Sitemap URLs', value: sitemapTotal, color: 'var(--accent-primary)' },
        { name: 'Crawled URLs', value: op?.total_crawled_urls ?? cm?.total_pages_crawled ?? 0, color: 'var(--status-ok)' },
        {
          name: op?.status === 'MEASURED' ? 'Orphan URLs' : 'Uncrawled Sitemap',
          value: op?.status === 'MEASURED' ? (op.orphan_count ?? 0) : (cm?.orphan_urls?.length ?? 0),
          color: 'var(--sev-critical)',
        },
      ].filter((b) => b.value > 0);
      if (smBars.length > 0) {
        cards.push(
          <ChartCard key="sm-cov" title="Sitemap vs. Crawled vs. Orphan">
            <HorizontalScoreBarChart data={smBars} maxValue={Math.max(1, ...smBars.map((b) => b.value))} height={175} />
          </ChartCard>,
        );
      }
      const excl = cm?.exclusion_breakdown;
      if (excl && Object.keys(excl).length > 0) {
        const colors = ['var(--sev-high)', 'var(--sev-medium)', 'var(--accent-primary)', 'var(--sev-info)'];
        const slices = Object.entries(excl)
          .filter(([, v]) => v > 0)
          .map(([name, value], i) => ({
            name: name.replace(/_/g, ' '),
            value,
            color: colors[i % colors.length] ?? 'var(--sev-info)',
          }));
        if (slices.length > 0) {
          cards.push(
            <ChartCard key="sm-excl" title="Crawl Directive Exclusions">
              <DonutBreakdownChart data={slices} centerLabel="Excluded" height={175} />
            </ChartCard>,
          );
        }
      }
      break;
    }

    case 'changes': {
      if (compareData) {
        const churn = [
          { name: 'New Findings', value: compareData.new_findings_count ?? 0, color: 'var(--sev-critical)' },
          { name: 'Resolved', value: compareData.resolved_findings_count ?? 0, color: 'var(--status-ok)' },
          { name: 'Persistent', value: compareData.persistent_findings_count ?? 0, color: 'var(--sev-medium)' },
        ];
        if (churn.some((s) => s.value > 0)) {
          cards.push(
            <ChartCard key="chg-churn" title="Findings Churn">
              <DonutBreakdownChart data={churn} centerLabel="Findings" height={175} />
            </ChartCard>,
          );
        }
      }
      const regs = compareData?.regressions ?? report?.regression_report?.regressions ?? [];
      const regDeltas = regs
        .map((r) => ({
          name: (r.metric ?? r.title ?? 'Metric').slice(0, 22),
          delta: typeof r.delta === 'number' ? r.delta : Number(r.delta),
        }))
        .filter((d) => Number.isFinite(d.delta) && d.delta !== 0)
        .slice(0, 8);
      if (regDeltas.length > 0) {
        cards.push(
          <ChartCard key="chg-reg" title="Regression Metric Deltas">
            <DivergingDeltaChart data={regDeltas} height={185} />
          </ChartCard>,
        );
      }
      break;
    }

    case 'issues': {
      const sevSlices = severitySlicesFromFindings(findings);
      if (sevSlices.length > 0) {
        cards.push(
          <ChartCard key="iss-sev" title="SEO Findings by Severity">
            <DonutBreakdownChart data={sevSlices} centerLabel="Findings" height={175} />
          </ChartCard>,
        );
      }
      const opps = report?.growth_opportunities ?? [];
      const parseLevel = (raw?: string | null): number | null => {
        const v = String(raw ?? '').toLowerCase();
        if (v.includes('low')) return 1;
        if (v.includes('med')) return 2;
        if (v.includes('high') || v.includes('crit')) return 3;
        return null;
      };
      const pts: ScatterPoint[] = [];
      opps.forEach((o, i) => {
        const imp = parseLevel(o.impact);
        const eff = parseLevel(o.effort);
        if (imp !== null && eff !== null) {
          pts.push({
            title: o.title ?? `Opportunity ${i + 1}`,
            impact: imp + ((Math.floor(i / 5) % 5) - 2) * 0.08,
            effort: eff + ((i % 5) - 2) * 0.08,
            severity: 'MEDIUM',
          });
        }
      });
      if (pts.length > 0) {
        cards.push(
          <ChartCard key="iss-opp" title="Growth Opportunities (Impact vs. Effort)">
            <ImpactEffortScatterChart data={pts} height={220} />
          </ChartCard>,
        );
      }
      const rmBars = [
        { name: '7-Day Sprint', value: report?.roadmap_7_days?.length ?? 0, color: 'var(--sev-critical)' },
        { name: '30-Day Plan', value: report?.roadmap_30_days?.length ?? 0, color: 'var(--accent-primary)' },
        { name: '90-Day Horizon', value: report?.roadmap_90_days?.length ?? 0, color: 'var(--prov-python)' },
      ].filter((b) => b.value > 0);
      if (rmBars.length > 0) {
        cards.push(
          <ChartCard key="iss-rm" title="Remediation Roadmap Horizon">
            <HorizontalScoreBarChart data={rmBars} maxValue={Math.max(1, ...rmBars.map((b) => b.value))} height={175} />
          </ChartCard>,
        );
      }
      break;
    }

    case 'history': {
      const runs = [...(history?.historical_runs ?? [])].reverse();
      if (runs.length >= 2) {
        const trendData = runs.map((r, i) => ({
          label: r.completed_at
            ? new Date(r.completed_at).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
            : `Run ${i + 1}`,
          score: typeof r.overall_score === 'number' ? Math.round(r.overall_score) : null,
        }));
        cards.push(
          <ChartCard key="hist-line" title="SEO Score History">
            <ScoreTrendChart
              data={trendData}
              series={[{ key: 'score', name: 'SEO Score', color: 'var(--accent-primary)' }]}
              height={220}
            />
          </ChartCard>,
        );
        const deltas = runs
          .slice(1)
          .map((r, i) => {
            const prev = runs[i];
            if (typeof r.overall_score !== 'number' || typeof prev?.overall_score !== 'number') return null;
            const label = r.completed_at
              ? new Date(r.completed_at).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
              : `Run ${i + 2}`;
            return { name: label, delta: Math.round(r.overall_score - prev.overall_score) };
          })
          .filter((d): d is { name: string; delta: number } => d !== null);
        if (deltas.length > 0) {
          cards.push(
            <ChartCard key="hist-delta" title="Run-over-Run Score Deltas">
              <DivergingDeltaChart data={deltas} height={220} />
            </ChartCard>,
          );
        }
      }
      break;
    }
  }

  return <ChartGrid cards={cards} />;
}

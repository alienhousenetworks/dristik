import React, { useState, useMemo } from 'react';
import { CrawlManifest, PageEvidence } from '../types';

interface IndexationIntelligenceViewProps {
  manifest?: CrawlManifest;
  pages?: PageEvidence[];
  domain: string;
}

type SectionTab = 'indexation' | 'coverage' | 'duplicates' | 'canonicals' | 'templates';
type FilterTab = 'all' | 'indexable' | 'noindex' | 'robots_blocked' | 'soft_404' | 'canonical_mismatch' | 'js_dependent';

export function IndexationIntelligenceView({
  manifest,
  pages: propPages,
  domain,
}: IndexationIntelligenceViewProps) {
  const [activeSection, setActiveSection] = useState<SectionTab>('indexation');
  const [activeFilter, setActiveFilter] = useState<FilterTab>('all');
  const [selectedPageForDiff, setSelectedPageForDiff] = useState<any | null>(null);

  const rawRollup = manifest?.indexation_rollup;
  const pagesList = propPages || manifest?.pages || [];
  const coverage = manifest?.coverage_report;
  const inventory = manifest?.crawl_inventory;
  const duplicateClusters = manifest?.duplicate_clusters || [];
  const canonicalConflicts = manifest?.canonical_conflicts || [];
  const templateDiagnostics = manifest?.template_diagnostics || [];

  // Fallback to synthesize page status items if indexation_rollup is not yet loaded
  const statuses = useMemo(() => {
    if (rawRollup?.pages && rawRollup.pages.length > 0) {
      return rawRollup.pages;
    }
    return pagesList.map((p) => {
      const robots = (p.robots_meta || '').toLowerCase();
      const xRobots = (p.x_robots_tag || '').toLowerCase();
      const hasNoindex = robots.includes('noindex') || xRobots.includes('noindex');
      const isCanonSelf = !p.canonical_url || p.canonical_url.replace(/\/$/, '') === p.url.replace(/\/$/, '');
      const isSoft404 = p.status_code === 200 && (
        (p.title || '').toLowerCase().includes('404') ||
        (p.title || '').toLowerCase().includes('not found') ||
        (p.h1 || []).some((h) => h.toLowerCase().includes('404') || h.toLowerCase().includes('not found'))
      );

      const rawWords = p.raw_html ? p.raw_html.split(/\s+/).length : p.word_count;
      const renderedWords = p.word_count || 0;
      const isJsOnly = p.render_mode === 'js_rendered' || (p.raw_html && renderedWords > rawWords * 2 && renderedWords > 40);
      const isIndexable = p.status_code === 200 && !hasNoindex && !isSoft404 && isCanonSelf;

      return {
        url: p.url,
        status_code: p.status_code,
        crawlable: p.status_code < 400,
        indexable: isIndexable,
        indexed_state: 'UNVERIFIED_NO_GSC',
        canonical_declared: p.canonical_url,
        canonical_selected: p.canonical_url || p.url,
        canonical_match: isCanonSelf,
        has_noindex: hasNoindex,
        x_robots_tag: p.x_robots_tag || null,
        robots_blocked: false,
        is_soft_404: isSoft404,
        is_duplicate: false,
        duplicate_of_url: null,
        gsc_coverage_state: null,
        alternate_canonical: isCanonSelf ? null : p.canonical_url,
        is_redirect: p.status_code >= 300 && p.status_code < 400,
        redirect_target: p.final_url,
        is_js_only_content: isJsOnly,
        blocked_resources: [],
        render_delta: {
          raw_word_count: rawWords,
          rendered_word_count: renderedWords,
          word_count_delta: Math.max(0, renderedWords - rawWords),
          raw_headings: p.h1 || [],
          rendered_headings: p.h1 || [],
          js_only_headings: [],
          raw_internal_links: (p.internal_links || []).length,
          rendered_internal_links: (p.internal_links || []).length,
          js_only_links_count: 0,
          js_dependency_risk: isJsOnly ? 'CRITICAL' : 'LOW',
        },
      };
    });
  }, [rawRollup, pagesList]);

  const filteredPages = useMemo(() => {
    switch (activeFilter) {
      case 'indexable':
        return statuses.filter((s: any) => s.indexable);
      case 'noindex':
        return statuses.filter((s: any) => s.has_noindex);
      case 'robots_blocked':
        return statuses.filter((s: any) => s.robots_blocked);
      case 'soft_404':
        return statuses.filter((s: any) => s.is_soft_404);
      case 'canonical_mismatch':
        return statuses.filter((s: any) => !s.canonical_match && s.canonical_declared);
      case 'js_dependent':
        return statuses.filter((s: any) => s.is_js_only_content);
      default:
        return statuses;
    }
  }, [statuses, activeFilter]);

  const stats = useMemo(() => {
    const total = statuses.length;
    const indexable = statuses.filter((s: any) => s.indexable).length;
    const noindex = statuses.filter((s: any) => s.has_noindex).length;
    const blocked = statuses.filter((s: any) => s.robots_blocked).length;
    const soft404 = statuses.filter((s: any) => s.is_soft_404).length;
    const canonMismatch = statuses.filter((s: any) => !s.canonical_match && s.canonical_declared).length;
    const jsDep = statuses.filter((s: any) => s.is_js_only_content).length;

    return { total, indexable, noindex, blocked, soft404, canonMismatch, jsDep };
  }, [statuses]);

  // Overall Coverage Counts
  const totalDiscovered = coverage?.total_discovered || inventory?.discovered_total || manifest?.total_pages_discovered || statuses.length;
  const totalCrawled = coverage?.total_crawled || inventory?.fetched_total || statuses.length;
  const totalExcluded = coverage?.total_excluded || inventory?.excluded_total || 0;
  const totalEligible = coverage?.total_eligible || inventory?.eligible_total || totalCrawled;

  return (
    <div className="space-y-6">
      {/* Top Section Navigation */}
      <div className="flex flex-wrap items-center gap-2 border-b border-line pb-2">
        <button
          type="button"
          onClick={() => setActiveSection('indexation')}
          className={`px-3 py-1.5 rounded-lg text-xs font-semibold cursor-pointer transition-colors flex items-center gap-1.5 ${
            activeSection === 'indexation'
              ? 'bg-pine text-white shadow-xs'
              : 'bg-paper-100 text-ink-600 hover:text-ink'
          }`}
        >
          <span>Indexation Engine</span>
          <span className="text-[10px] px-1.5 py-0.2 rounded-full bg-black/10 dark:bg-white/10">
            {stats.total}
          </span>
        </button>

        <button
          type="button"
          onClick={() => setActiveSection('coverage')}
          className={`px-3 py-1.5 rounded-lg text-xs font-semibold cursor-pointer transition-colors flex items-center gap-1.5 ${
            activeSection === 'coverage'
              ? 'bg-pine text-white shadow-xs'
              : 'bg-paper-100 text-ink-600 hover:text-ink'
          }`}
        >
          <span>Crawl Coverage &amp; Exclusions</span>
          <span className="text-[10px] px-1.5 py-0.2 rounded-full bg-black/10 dark:bg-white/10">
            {totalDiscovered} URLs
          </span>
        </button>

        <button
          type="button"
          onClick={() => setActiveSection('duplicates')}
          className={`px-3 py-1.5 rounded-lg text-xs font-semibold cursor-pointer transition-colors flex items-center gap-1.5 ${
            activeSection === 'duplicates'
              ? 'bg-pine text-white shadow-xs'
              : 'bg-paper-100 text-ink-600 hover:text-ink'
          }`}
        >
          <span>Duplicate Clusters</span>
          {duplicateClusters.length > 0 && (
            <span className="text-[10px] px-1.5 py-0.2 rounded-full bg-bad/20 text-bad font-bold">
              {duplicateClusters.length}
            </span>
          )}
        </button>

        <button
          type="button"
          onClick={() => setActiveSection('canonicals')}
          className={`px-3 py-1.5 rounded-lg text-xs font-semibold cursor-pointer transition-colors flex items-center gap-1.5 ${
            activeSection === 'canonicals'
              ? 'bg-pine text-white shadow-xs'
              : 'bg-paper-100 text-ink-600 hover:text-ink'
          }`}
        >
          <span>Canonical Conflicts</span>
          {canonicalConflicts.length > 0 && (
            <span className="text-[10px] px-1.5 py-0.2 rounded-full bg-bad/20 text-bad font-bold">
              {canonicalConflicts.length}
            </span>
          )}
        </button>

        <button
          type="button"
          onClick={() => setActiveSection('templates')}
          className={`px-3 py-1.5 rounded-lg text-xs font-semibold cursor-pointer transition-colors flex items-center gap-1.5 ${
            activeSection === 'templates'
              ? 'bg-pine text-white shadow-xs'
              : 'bg-paper-100 text-ink-600 hover:text-ink'
          }`}
        >
          <span>Template Diagnostics</span>
          {templateDiagnostics.length > 0 && (
            <span className="text-[10px] px-1.5 py-0.2 rounded-full bg-paper-200 text-ink-700">
              {templateDiagnostics.length}
            </span>
          )}
        </button>
      </div>

      {/* SECTION: INDEXATION ENGINE */}
      {activeSection === 'indexation' && (
        <div className="space-y-6">
          {/* Overview Stat Badges */}
          <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 gap-3 text-xs">
            <div className="bg-paper-50 dark:bg-ink-900/40 border border-line p-3 rounded-lg space-y-1">
              <span className="label text-[10px] text-ink-500 block">Evaluated Pages</span>
              <span className="text-xl font-bold font-mono text-ink block">{stats.total}</span>
              <span className="text-[10px] text-ink-500 block">Crawled corpus</span>
            </div>

            <div className="bg-paper-50 dark:bg-ink-900/40 border border-line p-3 rounded-lg space-y-1">
              <span className="label text-[10px] text-good block">Indexable Pages</span>
              <span className="text-xl font-bold font-mono text-good block">{stats.indexable}</span>
              <span className="text-[10px] text-ink-500 block">
                {stats.total ? `${Math.round((stats.indexable / stats.total) * 100)}% of total` : '—'}
              </span>
            </div>

            <div className="bg-paper-50 dark:bg-ink-900/40 border border-line p-3 rounded-lg space-y-1">
              <span className="label text-[10px] text-bad block">Noindex Tags</span>
              <span className="text-xl font-bold font-mono text-bad block">{stats.noindex}</span>
              <span className="text-[10px] text-ink-500 block">Meta / X-Robots</span>
            </div>

            <div className="bg-paper-50 dark:bg-ink-900/40 border border-line p-3 rounded-lg space-y-1">
              <span className="label text-[10px] text-warn block">Robots Blocked</span>
              <span className="text-xl font-bold font-mono text-warn block">{stats.blocked}</span>
              <span className="text-[10px] text-ink-500 block">Disallow rules</span>
            </div>

            <div className="bg-paper-50 dark:bg-ink-900/40 border border-line p-3 rounded-lg space-y-1">
              <span className="label text-[10px] text-warn block">Soft 404 Pages</span>
              <span className="text-xl font-bold font-mono text-warn block">{stats.soft404}</span>
              <span className="text-[10px] text-ink-500 block">HTTP 200 with error copy</span>
            </div>

            <div className="bg-paper-50 dark:bg-ink-900/40 border border-line p-3 rounded-lg space-y-1">
              <span className="label text-[10px] text-ink-700 block">Canonical Mismatch</span>
              <span className="text-xl font-bold font-mono text-ink-700 block">{stats.canonMismatch}</span>
              <span className="text-[10px] text-ink-500 block">Alternate declared</span>
            </div>

            <div className="bg-paper-50 dark:bg-ink-900/40 border border-line p-3 rounded-lg space-y-1">
              <span className="label text-[10px] text-ink-700 block">JS-Dependent</span>
              <span className="text-xl font-bold font-mono text-ink-700 block">{stats.jsDep}</span>
              <span className="text-[10px] text-ink-500 block">Requires JS rendering</span>
            </div>
          </div>

          {/* Filter Tabs Strip */}
          <div className="flex items-center gap-2 overflow-x-auto border-b border-line pb-2">
            <button
              type="button"
              onClick={() => setActiveFilter('all')}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold cursor-pointer transition-colors ${
                activeFilter === 'all'
                  ? 'bg-ink text-paper-50'
                  : 'bg-paper-100 text-ink-600 hover:text-ink'
              }`}
            >
              All ({stats.total})
            </button>

            <button
              type="button"
              onClick={() => setActiveFilter('indexable')}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold cursor-pointer transition-colors ${
                activeFilter === 'indexable'
                  ? 'bg-good text-paper-50'
                  : 'bg-paper-100 text-ink-600 hover:text-good'
              }`}
            >
              Indexable ({stats.indexable})
            </button>

            <button
              type="button"
              onClick={() => setActiveFilter('noindex')}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold cursor-pointer transition-colors ${
                activeFilter === 'noindex'
                  ? 'bg-bad text-paper-50'
                  : 'bg-paper-100 text-ink-600 hover:text-bad'
              }`}
            >
              Noindex ({stats.noindex})
            </button>

            <button
              type="button"
              onClick={() => setActiveFilter('robots_blocked')}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold cursor-pointer transition-colors ${
                activeFilter === 'robots_blocked'
                  ? 'bg-warn text-paper-50'
                  : 'bg-paper-100 text-ink-600 hover:text-warn'
              }`}
            >
              Robots Blocked ({stats.blocked})
            </button>

            <button
              type="button"
              onClick={() => setActiveFilter('soft_404')}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold cursor-pointer transition-colors ${
                activeFilter === 'soft_404'
                  ? 'bg-warn text-paper-50'
                  : 'bg-paper-100 text-ink-600 hover:text-warn'
              }`}
            >
              Soft 404 ({stats.soft404})
            </button>

            <button
              type="button"
              onClick={() => setActiveFilter('canonical_mismatch')}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold cursor-pointer transition-colors ${
                activeFilter === 'canonical_mismatch'
                  ? 'bg-pine text-paper-50'
                  : 'bg-paper-100 text-ink-600 hover:text-ink'
              }`}
            >
              Canonical Mismatch ({stats.canonMismatch})
            </button>

            <button
              type="button"
              onClick={() => setActiveFilter('js_dependent')}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold cursor-pointer transition-colors ${
                activeFilter === 'js_dependent'
                  ? 'bg-pine text-paper-50'
                  : 'bg-paper-100 text-ink-600 hover:text-ink'
              }`}
            >
              JS Dependency ({stats.jsDep})
            </button>
          </div>

          {/* Main Indexation Table */}
          <div className="sheet border border-line rounded-lg overflow-hidden">
            <div className="p-4 border-b border-line bg-paper-100 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <h4 className="font-sans font-bold text-ink text-base">Indexation State Machine</h4>
                <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-paper-200 border border-line text-ink-700">
                  {filteredPages.length} URLs shown
                </span>
              </div>
              <span className="text-xs text-ink-500 font-mono">16-Point Search Engine Evaluation</span>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs border-collapse">
                <thead>
                  <tr className="border-b border-line bg-paper-50 text-ink-500 font-medium">
                    <th className="p-3">Page URL</th>
                    <th className="p-3">Status</th>
                    <th className="p-3">Indexability</th>
                    <th className="p-3">Canonical Declared</th>
                    <th className="p-3">Robots Directives</th>
                    <th className="p-3">Render Delta (Raw vs JS)</th>
                    <th className="p-3 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line font-mono">
                  {filteredPages.length === 0 ? (
                    <tr>
                      <td colSpan={7} className="p-8 text-center text-ink-500 font-sans">
                        No pages matching the selected filter ({activeFilter}).
                      </td>
                    </tr>
                  ) : (
                    filteredPages.map((page: any, idx: number) => {
                      const delta = page.render_delta;
                      return (
                        <tr key={idx} className="hover:bg-paper-100/50 transition-colors">
                          <td className="p-3 font-sans max-w-xs truncate">
                            <span className="font-semibold text-ink block truncate" title={page.url}>
                              {page.url}
                            </span>
                            {page.is_soft_404 && (
                              <span className="inline-block mt-0.5 text-[9px] px-1.5 py-0.2 rounded bg-warn/15 text-warn font-semibold">
                                 Soft 404 Copy Detected
                              </span>
                            )}
                            {page.is_duplicate && (
                              <span className="inline-block mt-0.5 text-[9px] px-1.5 py-0.2 rounded bg-bad/15 text-bad font-semibold">
                                 Duplicate of {page.duplicate_of_url}
                              </span>
                            )}
                          </td>

                          <td className="p-3">
                            <span className={`px-2 py-0.5 rounded text-[11px] font-bold ${
                              page.status_code === 200
                                ? 'bg-good/15 text-good'
                                : page.status_code >= 300 && page.status_code < 400
                                ? 'bg-paper-200 text-ink-700'
                                : 'bg-bad/15 text-bad'
                            }`}>
                              {page.status_code}
                            </span>
                          </td>

                          <td className="p-3">
                            {page.indexable ? (
                              <span className="inline-flex items-center gap-1 text-good font-semibold font-sans">
                                <span>✓</span> Indexable
                              </span>
                            ) : (
                              <span className="inline-flex items-center gap-1 text-bad font-semibold font-sans">
                                <span>✕</span> Non-Indexable
                              </span>
                            )}
                          </td>

                          <td className="p-3 max-w-xs truncate font-sans text-[11px]">
                            {page.canonical_declared ? (
                              <div>
                                <span className="text-ink font-mono block truncate" title={page.canonical_declared}>
                                  {page.canonical_declared}
                                </span>
                                {!page.canonical_match && (
                                  <span className="text-warn text-[9px] block">
                                    ↗ Alternate canonical (mismatch with page URL)
                                  </span>
                                )}
                              </div>
                            ) : (
                              <span className="text-ink-400 italic">None declared</span>
                            )}
                          </td>

                          <td className="p-3 font-sans text-[11px]">
                            {page.has_noindex && (
                              <span className="px-1.5 py-0.5 rounded bg-bad/15 text-bad font-semibold mr-1">
                                noindex
                              </span>
                            )}
                            {page.robots_blocked && (
                              <span className="px-1.5 py-0.5 rounded bg-warn/15 text-warn font-semibold mr-1">
                                robots.txt blocked
                              </span>
                            )}
                            {page.x_robots_tag && (
                              <span className="px-1.5 py-0.5 rounded bg-paper-200 text-ink-700 font-mono text-[10px]">
                                {page.x_robots_tag}
                              </span>
                            )}
                            {!page.has_noindex && !page.robots_blocked && !page.x_robots_tag && (
                              <span className="text-ink-500">Standard Allow</span>
                            )}
                          </td>

                          <td className="p-3 font-sans">
                            {delta ? (
                              <div className="space-y-0.5">
                                <span className="text-[11px] text-ink block">
                                  Raw: <strong className="font-mono">{delta.raw_word_count}</strong> w · Rendered:{' '}
                                  <strong className="font-mono">{delta.rendered_word_count}</strong> w
                                </span>
                                {delta.js_dependency_risk === 'CRITICAL' && (
                                  <span className="text-[9px] font-bold text-bad bg-bad/10 px-1.5 py-0.2 rounded inline-block">
                                     High JS Dependency (+{delta.word_count_delta} words)
                                  </span>
                                )}
                              </div>
                            ) : (
                              <span className="text-ink-400">—</span>
                            )}
                          </td>

                          <td className="p-3 text-right">
                            <button
                              type="button"
                              onClick={() => setSelectedPageForDiff(page)}
                              className="px-2.5 py-1 rounded border border-line bg-paper-50 hover:bg-paper-200 text-ink text-[11px] font-semibold transition-colors cursor-pointer"
                            >
                              Compare DOM
                            </button>
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* SECTION: CRAWL COVERAGE & EXCLUSIONS */}
      {activeSection === 'coverage' && (
        <div className="space-y-6">
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
            <div className="sheet p-4 border border-line rounded-xl space-y-1">
              <span className="label text-[11px] text-ink-500 block">Total Discovered</span>
              <span className="text-2xl font-bold font-mono text-ink block">{totalDiscovered}</span>
              <span className="text-[10px] text-ink-500 block">Sitemap + Links + Pagination</span>
            </div>

            <div className="sheet p-4 border border-line rounded-xl space-y-1">
              <span className="label text-[11px] text-good block">Eligible in Frontier</span>
              <span className="text-2xl font-bold font-mono text-good block">{totalEligible}</span>
              <span className="text-[10px] text-ink-500 block">Internal crawlable URLs</span>
            </div>

            <div className="sheet p-4 border border-line rounded-xl space-y-1">
              <span className="label text-[11px] text-pine block">Crawled &amp; Analyzed</span>
              <span className="text-2xl font-bold font-mono text-pine block">{totalCrawled}</span>
              <span className="text-[10px] text-ink-500 block">
                {totalEligible ? `${Math.round((totalCrawled / totalEligible) * 100)}% coverage` : '100%'}
              </span>
            </div>

            <div className="sheet p-4 border border-line rounded-xl space-y-1">
              <span className="label text-[11px] text-warn block">Excluded / Filtered</span>
              <span className="text-2xl font-bold font-mono text-warn block">{totalExcluded}</span>
              <span className="text-[10px] text-ink-500 block">Facet traps &amp; rules</span>
            </div>
          </div>

          {/* Discovery Channels Breakdown */}
          <div className="sheet p-5 border border-line rounded-xl space-y-4">
            <h4 className="font-sans font-bold text-ink text-sm">URL Discovery Provenance</h4>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
              <div className="p-3 bg-paper-50 rounded-lg border border-line">
                <span className="text-ink-500 block text-[10px]">XML Sitemaps</span>
                <span className="text-lg font-mono font-bold text-ink">
                  {coverage?.discovered_via_sitemap ?? inventory?.discovered_via_sitemap ?? 0}
                </span>
              </div>
              <div className="p-3 bg-paper-50 rounded-lg border border-line">
                <span className="text-ink-500 block text-[10px]">Internal Hyperlinks</span>
                <span className="text-lg font-mono font-bold text-ink">
                  {coverage?.discovered_via_links ?? inventory?.discovered_via_links ?? 0}
                </span>
              </div>
              <div className="p-3 bg-paper-50 rounded-lg border border-line">
                <span className="text-ink-500 block text-[10px]">Pagination Sequences</span>
                <span className="text-lg font-mono font-bold text-pine">
                  {coverage?.discovered_via_pagination ?? manifest?.discovered_via_pagination ?? 0}
                </span>
              </div>
              <div className="p-3 bg-paper-50 rounded-lg border border-line">
                <span className="text-ink-500 block text-[10px]">Canonical Discovered</span>
                <span className="text-lg font-mono font-bold text-ink">
                  {coverage?.discovered_via_canonical ?? 0}
                </span>
              </div>
            </div>
          </div>

          {/* Exclusion Breakdown */}
          <div className="sheet p-5 border border-line rounded-xl space-y-4">
            <h4 className="font-sans font-bold text-ink text-sm">Exclusion Reasons Breakdown</h4>
            {coverage?.exclusion_breakdown && Object.keys(coverage.exclusion_breakdown).length > 0 ? (
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
                {Object.entries(coverage.exclusion_breakdown).map(([reason, count]) => (
                  <div key={reason} className="p-3 bg-paper-50 rounded-lg border border-line flex items-center justify-between">
                    <span className="font-mono text-ink-700 capitalize">{reason.replace(/_/g, ' ')}</span>
                    <span className="px-2 py-0.5 rounded font-mono font-bold bg-warn/15 text-warn">
                      {count}
                    </span>
                  </div>
                ))}
              </div>
            ) : (
              <p className="text-xs text-ink-500">No crawl exclusions recorded. All discovered internal URLs were crawl-eligible.</p>
            )}
          </div>
        </div>
      )}

      {/* SECTION: DUPLICATE CONTENT CLUSTERS */}
      {activeSection === 'duplicates' && (
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <div>
              <h4 className="font-sans font-bold text-ink text-base">Duplicate Content Clusters</h4>
              <p className="text-xs text-ink-500">
                Exact content hashing (SHA-256) and Near-Duplicate SimHash clustering (&gt;= 88% similarity)
              </p>
            </div>
            <span className="text-xs font-mono px-2.5 py-1 rounded bg-paper-100 border border-line text-ink">
              {duplicateClusters.length} clusters detected
            </span>
          </div>

          {duplicateClusters.length === 0 ? (
            <div className="sheet p-8 text-center border border-line rounded-xl space-y-2">
              <span className="text-good font-bold text-base">✓ No Duplicate Content Clusters Detected</span>
              <p className="text-xs text-ink-500">
                All crawled pages have distinctive body copy and unique SimHash signatures.
              </p>
            </div>
          ) : (
            <div className="space-y-4">
              {duplicateClusters.map((cluster) => (
                <div key={cluster.cluster_id} className="sheet p-4 border border-line rounded-xl space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line pb-2">
                    <div className="flex items-center gap-2">
                      <span className={`text-[10px] font-mono font-bold px-2 py-0.5 rounded uppercase ${
                        cluster.cluster_type === 'exact'
                          ? 'bg-bad/15 text-bad'
                          : 'bg-warn/15 text-warn'
                      }`}>
                        {cluster.cluster_type === 'exact' ? 'Exact Duplicate' : `Near Duplicate (~${cluster.similarity_pct}%)`}
                      </span>
                      <span className="text-xs font-mono text-ink-500">{cluster.cluster_id}</span>
                    </div>
                    {cluster.canonical_target ? (
                      <span className="text-[11px] font-mono text-good flex items-center gap-1">
                        <span>✓</span> Canonical points to leader
                      </span>
                    ) : (
                      <span className="text-[11px] font-mono text-bad font-semibold flex items-center gap-1">
                        <span>⚠</span> Missing or unaligned canonical target
                      </span>
                    )}
                  </div>

                  <div className="text-xs space-y-1.5">
                    <div>
                      <span className="text-[10px] uppercase font-bold text-ink-400 block">Leader URL:</span>
                      <a href={cluster.leader_url} target="_blank" rel="noreferrer" className="text-pine font-mono hover:underline break-all">
                        {cluster.leader_url}
                      </a>
                    </div>

                    <div>
                      <span className="text-[10px] uppercase font-bold text-ink-400 block">Duplicate Member URLs ({cluster.member_urls.length}):</span>
                      <div className="space-y-1 font-mono text-[11px] max-h-36 overflow-y-auto pt-1">
                        {cluster.member_urls.map((mUrl, idx) => (
                          <div key={idx} className="p-1.5 bg-paper-50 rounded border border-line/60 break-all">
                            {mUrl}
                          </div>
                        ))}
                      </div>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* SECTION: CANONICAL CONFLICT GRAPH */}
      {activeSection === 'canonicals' && (
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <div>
              <h4 className="font-sans font-bold text-ink text-base">Canonical Conflict Graph</h4>
              <p className="text-xs text-ink-500">
                Audits self-referential canonicals, cross-domain targets, relative URLs, chains, and loops.
              </p>
            </div>
            <span className="text-xs font-mono px-2.5 py-1 rounded bg-paper-100 border border-line text-ink">
              {canonicalConflicts.length} conflicts
            </span>
          </div>

          {canonicalConflicts.length === 0 ? (
            <div className="sheet p-8 text-center border border-line rounded-xl space-y-2">
              <span className="text-good font-bold text-base">✓ Clean Canonical Graph</span>
              <p className="text-xs text-ink-500">
                All pages declare absolute, self-referential or valid canonical targets without loops or multi-hop chains.
              </p>
            </div>
          ) : (
            <div className="space-y-3">
              {canonicalConflicts.map((conf, idx) => (
                <div key={idx} className="sheet p-4 border border-line rounded-xl space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="text-[10px] font-mono font-bold px-2 py-0.5 rounded bg-bad/15 text-bad uppercase">
                      {(conf.issue_type || conf.conflict_type || 'CONFLICT').replace(/_/g, ' ')}
                    </span>
                    <span className="text-xs text-ink-500 font-mono">
                      {(conf.chain_path || []).length > 1 ? `${(conf.chain_path || []).length}-hop sequence` : 'Direct conflict'}
                    </span>
                  </div>

                  <div className="text-xs space-y-1">
                    <div className="font-mono text-ink">
                      <span className="text-ink-400">Source:</span> {conf.url || conf.source_url}
                    </div>
                    <div className="font-mono text-pine">
                      <span className="text-ink-400">Target:</span> {conf.canonical_target || conf.declared_canonical || 'None'}
                    </div>
                    {conf.chain_path && conf.chain_path.length > 1 && (
                      <div className="p-2 bg-paper-50 rounded border border-line font-mono text-[11px] text-ink-700">
                        <strong>Chain:</strong> {conf.chain_path.join(' ➔ ')}
                      </div>
                    )}
                  </div>

                  <p className="text-[11px] text-ink-600 bg-paper-100 p-2 rounded border border-line">
                    <strong>Action:</strong> {conf.recommendation}
                  </p>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* SECTION: TEMPLATE DIAGNOSTICS */}
      {activeSection === 'templates' && (
        <div className="space-y-4">
          <div>
            <h4 className="font-sans font-bold text-ink text-base">Template-Level vs URL-Level Diagnostics</h4>
            <p className="text-xs text-ink-500">
              Groups URLs by URL pattern &amp; DOM structure to differentiate systemic template bugs (affecting 80%+ of pages) from isolated content defects.
            </p>
          </div>

          {templateDiagnostics.length === 0 ? (
            <div className="sheet p-8 text-center border border-line rounded-xl space-y-2">
              <span className="text-ink font-bold text-base">No Template Summaries Generated</span>
              <p className="text-xs text-ink-500">
                Run a multi-page or full-site audit to analyze structural templates across your domain.
              </p>
            </div>
          ) : (
            <div className="space-y-4">
              {templateDiagnostics.map((tmpl) => (
                <div key={tmpl.template_id} className="sheet p-4 border border-line rounded-xl space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line pb-2">
                    <div className="flex items-center gap-2">
                      <span className="font-mono font-bold text-ink text-xs">{tmpl.template_id}</span>
                      <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-paper-200 text-ink-700">
                        {tmpl.pages_count} pages
                      </span>
                    </div>

                    {tmpl.systemic_defects.length > 0 ? (
                      <span className="text-[10px] font-bold px-2 py-0.5 rounded bg-bad/15 text-bad">
                        SYSTEMIC TEMPLATE DEFECT ({tmpl.systemic_defects.length})
                      </span>
                    ) : (
                      <span className="text-[10px] font-bold px-2 py-0.5 rounded bg-good/15 text-good">
                        HEALTHY TEMPLATE
                      </span>
                    )}
                  </div>

                  <div className="grid grid-cols-3 gap-3 text-xs">
                    <div className="p-2.5 bg-paper-50 rounded border border-line">
                      <span className="text-[10px] text-ink-400 block">Missing H1 Rate</span>
                      <span className={`text-base font-mono font-bold ${tmpl.h1_missing_rate >= 0.8 ? 'text-bad' : 'text-ink'}`}>
                        {Math.round(tmpl.h1_missing_rate * 100)}%
                      </span>
                    </div>

                    <div className="p-2.5 bg-paper-50 rounded border border-line">
                      <span className="text-[10px] text-ink-400 block">Missing Title Rate</span>
                      <span className={`text-base font-mono font-bold ${tmpl.title_missing_rate >= 0.8 ? 'text-bad' : 'text-ink'}`}>
                        {Math.round(tmpl.title_missing_rate * 100)}%
                      </span>
                    </div>

                    <div className="p-2.5 bg-paper-50 rounded border border-line">
                      <span className="text-[10px] text-ink-400 block">Missing Canonical Rate</span>
                      <span className={`text-base font-mono font-bold ${tmpl.canonical_missing_rate >= 0.8 ? 'text-bad' : 'text-ink'}`}>
                        {Math.round(tmpl.canonical_missing_rate * 100)}%
                      </span>
                    </div>
                  </div>

                  {tmpl.systemic_defects.length > 0 && (
                    <div className="p-2.5 bg-bad/5 border border-bad/20 rounded-lg text-xs space-y-1">
                      <span className="font-bold text-bad block">Systemic Defects to Fix in Theme / Template Code:</span>
                      <ul className="list-disc pl-4 text-bad/90 font-mono text-[11px]">
                        {tmpl.systemic_defects.map((def, i) => (
                          <li key={i}>{def}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {tmpl.sample_urls.length > 0 && (
                    <div className="text-[11px] space-y-1 font-mono text-ink-500">
                      <span className="text-[10px] uppercase font-bold text-ink-400 block">Sample URLs:</span>
                      {tmpl.sample_urls.slice(0, 3).map((url, i) => (
                        <div key={i} className="truncate">{url}</div>
                      ))}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Side-by-Side Raw HTML vs Rendered DOM Drawer / Modal */}
      {selectedPageForDiff && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-ink/50 backdrop-blur-xs">
          <div className="bg-paper border border-line rounded-2xl shadow-2xl max-w-4xl w-full max-h-[90vh] overflow-hidden flex flex-col animate-in fade-in zoom-in-95 duration-150">
            <div className="p-5 border-b border-line flex items-center justify-between bg-paper-100">
              <div>
                <h3 className="font-sans text-lg font-bold text-ink">
                  Render Delta: Raw HTTP Stream vs Headless Browser DOM
                </h3>
                <span className="text-xs text-ink-500 font-mono truncate block max-w-xl">
                  {selectedPageForDiff.url}
                </span>
              </div>
              <button
                type="button"
                onClick={() => setSelectedPageForDiff(null)}
                className="text-ink-500 hover:text-ink p-1.5 rounded-lg border border-line bg-paper-50 transition-colors cursor-pointer"
              >
                ✕
              </button>
            </div>

            <div className="p-6 overflow-y-auto space-y-6">
              {/* Summary Metrics Comparison */}
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 text-xs">
                <div className="border border-line rounded-lg p-3 bg-paper-50 space-y-1">
                  <span className="label text-[10px] text-ink-500 block">Raw Stream Word Count</span>
                  <span className="text-2xl font-bold font-mono text-ink block">
                    {selectedPageForDiff.render_delta?.raw_word_count ?? '—'}
                  </span>
                  <span className="text-[10px] text-ink-500 block">Seen by simple bots</span>
                </div>

                <div className="border border-line rounded-lg p-3 bg-paper-50 space-y-1">
                  <span className="label text-[10px] text-ink-700 block">Rendered DOM Word Count</span>
                  <span className="text-2xl font-bold font-mono text-ink-700 block">
                    {selectedPageForDiff.render_delta?.rendered_word_count ?? '—'}
                  </span>
                  <span className="text-[10px] text-ink-500 block">Seen after JS execution</span>
                </div>

                <div className="border border-line rounded-lg p-3 bg-paper-50 space-y-1">
                  <span className="label text-[10px] text-bad block">Client JS Dependency Delta</span>
                  <span className="text-2xl font-bold font-mono text-bad block">
                    +{selectedPageForDiff.render_delta?.word_count_delta ?? 0}
                  </span>
                  <span className="text-[10px] text-ink-500 block">
                    Risk: {selectedPageForDiff.render_delta?.js_dependency_risk || 'LOW'}
                  </span>
                </div>
              </div>

              {/* Headings & Content comparison */}
              <div className="grid grid-cols-1 md:grid-cols-2 gap-6 text-xs">
                <div className="border border-line rounded-lg p-4 bg-paper-50 space-y-3">
                  <div className="flex items-center justify-between border-b border-line pb-2">
                    <span className="font-semibold text-ink">Raw HTML Headings</span>
                    <span className="text-ink-500 font-mono">
                      {(selectedPageForDiff.render_delta?.raw_headings || []).length} tags
                    </span>
                  </div>
                  <div className="space-y-1.5 font-mono text-xs max-h-48 overflow-y-auto">
                    {(selectedPageForDiff.render_delta?.raw_headings || []).length === 0 ? (
                      <p className="text-ink-400 italic">No headings found in initial raw HTML stream.</p>
                    ) : (
                      selectedPageForDiff.render_delta?.raw_headings.map((h: string, i: number) => (
                        <div key={i} className="p-1.5 bg-paper-100 rounded border border-line">
                          {h}
                        </div>
                      ))
                    )}
                  </div>
                </div>

                <div className="border border-line rounded-lg p-4 bg-paper-50 space-y-3">
                  <div className="flex items-center justify-between border-b border-line pb-2">
                    <span className="font-semibold text-ink-700">Rendered DOM Headings (Final)</span>
                    <span className="text-ink-500 font-mono">
                      {(selectedPageForDiff.render_delta?.rendered_headings || []).length} tags
                    </span>
                  </div>
                  <div className="space-y-1.5 font-mono text-xs max-h-48 overflow-y-auto">
                    {(selectedPageForDiff.render_delta?.rendered_headings || []).length === 0 ? (
                      <p className="text-ink-400 italic">No headings found in rendered DOM.</p>
                    ) : (
                      selectedPageForDiff.render_delta?.rendered_headings.map((h: string, i: number) => (
                        <div key={i} className="p-1.5 bg-paper-100 rounded border border-line">
                          {h}
                        </div>
                      ))
                    )}
                  </div>
                </div>
              </div>

              <div className="p-4 bg-paper-100 rounded-lg border border-line text-xs space-y-1">
                <span className="font-semibold text-ink block">Search Engine Crawling Implication:</span>
                <p className="text-ink-700 leading-relaxed">
                  Search engines (Googlebot, Bingbot, and AI crawlers like GPTBot and PerplexityBot) prioritize fast initial HTML streaming. If your main value proposition, headings, and internal navigation depend exclusively on client-side JavaScript execution, pages face indexation delays, missing passage extraction, or total omission from answer engines.
                </p>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

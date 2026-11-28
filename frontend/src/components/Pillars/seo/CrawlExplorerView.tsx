import React, { useMemo, useState } from 'react';
import { Badge, Button, FilterToolbar, MetricGroup, Pagination } from '../../ui';
import { ExecutiveReport, Finding } from '../../../types';
import { UrlInspectionDrawer } from './UrlInspectionDrawer';
import { Columns3, Download, Eye, Search, SlidersHorizontal, X } from 'lucide-react';

interface CrawlExplorerViewProps {
  report: ExecutiveReport;
  onSelectFinding?: (f: Finding) => void;
}

type ColumnKey =
  | 'http'
  | 'indexability'
  | 'canonical'
  | 'title'
  | 'h1'
  | 'words'
  | 'depth'
  | 'inlinks'
  | 'performance'
  | 'findings'
  | 'crawled';

const ALL_COLUMNS: Array<{ key: ColumnKey; label: string }> = [
  { key: 'http', label: 'HTTP' },
  { key: 'indexability', label: 'Indexability' },
  { key: 'canonical', label: 'Canonical' },
  { key: 'title', label: 'Page Title' },
  { key: 'h1', label: 'H1' },
  { key: 'words', label: 'Words' },
  { key: 'depth', label: 'Depth' },
  { key: 'inlinks', label: 'Inlinks' },
  { key: 'performance', label: 'TTFB' },
  { key: 'findings', label: 'Findings' },
  { key: 'crawled', label: 'Last Crawled' },
];

function getIndexabilityState(page: Record<string, any>): 'Indexable' | 'Non-indexable' | 'Unknown' {
  const code = Number(page.status_code ?? 0);
  const robotsMeta = String(page.robots_meta || '').toLowerCase();
  const xRobots = String((page.response_headers || {})['x-robots-tag'] || '').toLowerCase();
  if (robotsMeta.includes('noindex') || xRobots.includes('noindex') || (code >= 300 && code > 0)) {
    return 'Non-indexable';
  }
  if (code >= 200 && code < 300) return 'Indexable';
  return 'Unknown';
}

function getDirectory(url: string): string {
  try {
    const segs = new URL(url).pathname.split('/').filter(Boolean);
    return segs.length > 0 ? `/${segs[0]}` : '/';
  } catch {
    return '/';
  }
}

export function CrawlExplorerView({ report, onSelectFinding }: CrawlExplorerViewProps) {
  const [searchQuery, setSearchQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState<'ALL' | '200' | '3xx' | '4xx' | '5xx'>('ALL');
  const [indexFilter, setIndexFilter] = useState<'ALL' | 'Indexable' | 'Non-indexable' | 'Unknown'>('ALL');
  const [pageTypeFilter, setPageTypeFilter] = useState<string>('ALL');
  const [directoryFilter, setDirectoryFilter] = useState<string>('ALL');
  const [canonicalFilter, setCanonicalFilter] = useState<'ALL' | 'SELF' | 'MISMATCH' | 'MISSING'>('ALL');
  const [titleFilter, setTitleFilter] = useState<'ALL' | 'PRESENT' | 'MISSING'>('ALL');
  const [h1Filter, setH1Filter] = useState<'ALL' | 'PRESENT' | 'MISSING'>('ALL');
  const [schemaFilter, setSchemaFilter] = useState<'ALL' | 'PRESENT' | 'MISSING'>('ALL');
  const [severityFilter, setSeverityFilter] = useState<'ALL' | 'CRITICAL' | 'HIGH' | 'MEDIUM' | 'LOW'>('ALL');
  const [issueFilter, setIssueFilter] = useState<'ALL' | 'HAS_ISSUES' | 'CLEAN'>('ALL');
  const [depthFilter, setDepthFilter] = useState<'ALL' | '0-1' | '2-3' | '4+'>('ALL');
  const [sitemapFilter, setSitemapFilter] = useState<'ALL' | 'IN_SITEMAP' | 'NOT_IN_SITEMAP'>('ALL');
  const [languageFilter, setLanguageFilter] = useState<string>('ALL');

  const [showAdvancedFilters, setShowAdvancedFilters] = useState(false);
  const [showColumnPicker, setShowColumnPicker] = useState(false);
  const [visibleColumns, setVisibleColumns] = useState<Record<ColumnKey, boolean>>({
    http: true,
    indexability: true,
    canonical: true,
    title: true,
    h1: false,
    words: true,
    depth: false,
    inlinks: true,
    performance: true,
    findings: true,
    crawled: true,
  });
  const [selectedUrls, setSelectedUrls] = useState<string[]>([]);
  const [pageNum, setPageNum] = useState(1);
  const pageSize = 25;
  const [selectedPage, setSelectedPage] = useState<Record<string, any> | null>(null);

  const rawPages = useMemo(() => {
    return (report.crawl_manifest?.pages || report.page_reports || []) as Array<Record<string, any>>;
  }, [report]);

  const sitemapSet = useMemo(() => {
    const sm = (report.crawl_manifest as any)?.sitemap_urls || [];
    return new Set<string>(Array.isArray(sm) ? sm.map((u: string) => String(u).replace(/\/$/, '')) : []);
  }, [report]);

  const findingsByUrl = useMemo(() => {
    const map = new Map<string, Finding[]>();
    for (const f of report.findings || []) {
      const urls = Array.isArray((f as any).affected_urls)
        ? (f as any).affected_urls
        : (f as any).url
          ? [(f as any).url]
          : [];
      for (const u of urls) {
        const key = String(u).replace(/\/$/, '');
        if (!map.has(key)) map.set(key, []);
        map.get(key)!.push(f);
      }
    }
    return map;
  }, [report.findings]);

  const directories = useMemo(() => Array.from(new Set(rawPages.map((p) => getDirectory(String(p.url || ''))))).sort(), [rawPages]);
  const pageTypes = useMemo(() => Array.from(new Set(rawPages.map((p) => String(p.page_type || 'page')))).sort(), [rawPages]);
  const languages = useMemo(
    () => Array.from(new Set(rawPages.map((p) => String(p.language || p.html_lang || 'unknown')))).sort(),
    [rawPages]
  );

  const summaryStats = useMemo(() => {
    let indexable = 0;
    let nonIndexable = 0;
    let withIssues = 0;
    for (const p of rawPages) {
      const st = getIndexabilityState(p);
      if (st === 'Indexable') indexable++;
      else if (st === 'Non-indexable') nonIndexable++;
      const key = String(p.url || '').replace(/\/$/, '');
      if ((findingsByUrl.get(key) || []).length > 0) withIssues++;
    }
    return { total: rawPages.length, indexable, nonIndexable, withIssues };
  }, [rawPages, findingsByUrl]);

  const filteredPages = useMemo(() => {
    return rawPages.filter((p) => {
      const url = String(p.url || '');
      const urlKey = url.replace(/\/$/, '');
      const title = String(p.title || '');
      const code = Number(p.status_code ?? 0);
      const indexState = getIndexabilityState(p);
      const h1Count = Array.isArray(p.h1) ? p.h1.length : p.h1 ? 1 : 0;
      const schemaCount = Array.isArray(p.schema_types) ? p.schema_types.length : 0;
      const canonical = String(p.canonical_url || '').trim();
      const urlFindings = findingsByUrl.get(urlKey) || [];
      const depth = typeof p.click_depth === 'number' ? p.click_depth : null;
      const inSitemap = sitemapSet.has(urlKey);

      if (searchQuery) {
        const q = searchQuery.toLowerCase();
        if (!url.toLowerCase().includes(q) && !title.toLowerCase().includes(q)) return false;
      }
      if (statusFilter === '200' && code !== 200) return false;
      if (statusFilter === '3xx' && (code < 300 || code >= 400)) return false;
      if (statusFilter === '4xx' && (code < 400 || code >= 500)) return false;
      if (statusFilter === '5xx' && code < 500) return false;
      if (indexFilter !== 'ALL' && indexState !== indexFilter) return false;
      if (pageTypeFilter !== 'ALL' && String(p.page_type || 'page') !== pageTypeFilter) return false;
      if (directoryFilter !== 'ALL' && getDirectory(url) !== directoryFilter) return false;
      if (languageFilter !== 'ALL' && String(p.language || p.html_lang || 'unknown') !== languageFilter) return false;

      if (canonicalFilter === 'MISSING' && canonical) return false;
      if (canonicalFilter === 'SELF' && (!canonical || canonical.replace(/\/$/, '') !== urlKey)) return false;
      if (canonicalFilter === 'MISMATCH' && (!canonical || canonical.replace(/\/$/, '') === urlKey)) return false;

      if (titleFilter === 'PRESENT' && (!title || title === '—')) return false;
      if (titleFilter === 'MISSING' && title && title !== '—') return false;
      if (h1Filter === 'PRESENT' && h1Count === 0) return false;
      if (h1Filter === 'MISSING' && h1Count > 0) return false;
      if (schemaFilter === 'PRESENT' && schemaCount === 0) return false;
      if (schemaFilter === 'MISSING' && schemaCount > 0) return false;

      if (issueFilter === 'HAS_ISSUES' && urlFindings.length === 0) return false;
      if (issueFilter === 'CLEAN' && urlFindings.length > 0) return false;
      if (severityFilter !== 'ALL' && !urlFindings.some((f) => f.severity === severityFilter)) return false;

      if (depthFilter === '0-1' && (depth == null || depth > 1)) return false;
      if (depthFilter === '2-3' && (depth == null || depth < 2 || depth > 3)) return false;
      if (depthFilter === '4+' && (depth == null || depth < 4)) return false;

      if (sitemapFilter === 'IN_SITEMAP' && !inSitemap) return false;
      if (sitemapFilter === 'NOT_IN_SITEMAP' && inSitemap) return false;

      return true;
    });
  }, [
    rawPages, searchQuery, statusFilter, indexFilter, pageTypeFilter, directoryFilter,
    canonicalFilter, titleFilter, h1Filter, schemaFilter, severityFilter, issueFilter,
    depthFilter, sitemapFilter, languageFilter, findingsByUrl, sitemapSet,
  ]);

  const pageCount = Math.max(1, Math.ceil(filteredPages.length / pageSize));
  const safePage = Math.min(pageNum, pageCount);
  const paginatedPages = filteredPages.slice((safePage - 1) * pageSize, safePage * pageSize);

  const hasActiveFilters =
    searchQuery !== '' ||
    statusFilter !== 'ALL' ||
    indexFilter !== 'ALL' ||
    pageTypeFilter !== 'ALL' ||
    directoryFilter !== 'ALL' ||
    canonicalFilter !== 'ALL' ||
    titleFilter !== 'ALL' ||
    h1Filter !== 'ALL' ||
    schemaFilter !== 'ALL' ||
    severityFilter !== 'ALL' ||
    issueFilter !== 'ALL' ||
    depthFilter !== 'ALL' ||
    sitemapFilter !== 'ALL' ||
    languageFilter !== 'ALL';

  const clearFilters = () => {
    setSearchQuery('');
    setStatusFilter('ALL');
    setIndexFilter('ALL');
    setPageTypeFilter('ALL');
    setDirectoryFilter('ALL');
    setCanonicalFilter('ALL');
    setTitleFilter('ALL');
    setH1Filter('ALL');
    setSchemaFilter('ALL');
    setSeverityFilter('ALL');
    setIssueFilter('ALL');
    setDepthFilter('ALL');
    setSitemapFilter('ALL');
    setLanguageFilter('ALL');
    setPageNum(1);
  };

  const toggleSelectAllVisible = () => {
    const visibleUrls = paginatedPages.map((p) => String(p.url || ''));
    const allSelected = visibleUrls.length > 0 && visibleUrls.every((u) => selectedUrls.includes(u));
    if (allSelected) setSelectedUrls((prev) => prev.filter((u) => !visibleUrls.includes(u)));
    else setSelectedUrls((prev) => Array.from(new Set([...prev, ...visibleUrls])));
  };

  const toggleRowUrl = (u: string) => {
    setSelectedUrls((prev) => (prev.includes(u) ? prev.filter((x) => x !== u) : [...prev, u]));
  };

  const handleExportCsv = () => {
    const source =
      selectedUrls.length > 0
        ? filteredPages.filter((p) => selectedUrls.includes(String(p.url || '')))
        : filteredPages;
    const headers = ['URL', 'HTTP Status', 'Indexability', 'Canonical', 'Title', 'H1', 'Word Count', 'Crawl Depth', 'Internal Links', 'TTFB ms', 'Findings', 'Last Crawled'];
    const rows = source.map((p) => {
      const urlKey = String(p.url || '').replace(/\/$/, '');
      const fCount = (findingsByUrl.get(urlKey) || []).length;
      return [
        `"${p.url || ''}"`,
        p.status_code ?? '',
        getIndexabilityState(p),
        `"${p.canonical_url || ''}"`,
        `"${String(p.title || '').replace(/"/g, '""')}"`,
        `"${(Array.isArray(p.h1) ? p.h1.join('; ') : p.h1 || '').replace(/"/g, '""')}"`,
        p.word_count ?? 0,
        p.click_depth ?? '',
        p.internal_links_count ?? (Array.isArray(p.internal_links) ? p.internal_links.length : 0),
        p.ttfb_ms ?? '',
        fCount,
        `"${p.crawled_at || report.generated_at || ''}"`,
      ];
    });
    const csvContent = 'data:text/csv;charset=utf-8,' + [headers.join(','), ...rows.map((e) => e.join(','))].join('\n');
    const link = document.createElement('a');
    link.setAttribute('href', encodeURI(csvContent));
    link.setAttribute('download', `dristik-crawl-export-${report.domain}.csv`);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  };

  const selectClass = 'py-1.5 px-2.5 text-xs rounded-md border border-line bg-paper-100 text-ink';

  return (
    <div className="space-y-5">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h3 className="text-base font-semibold text-ink">Crawl Explorer</h3>
          <p className="text-xs text-ink-500">
            Empirical inventory of {rawPages.length} URL(s) inspected during this audit run. Select any row to open the URL detail inspector.
          </p>
        </div>
        <div className="flex items-center gap-2">
          {selectedUrls.length > 0 && (
            <Badge tone="pine">{selectedUrls.length} selected</Badge>
          )}
          <Button variant="secondary" size="sm" onClick={handleExportCsv}>
            <Download className="w-3.5 h-3.5" />
            {selectedUrls.length > 0 ? `Export selected (${selectedUrls.length})` : 'Export CSV'}
          </Button>
        </div>
      </div>

      <MetricGroup
        columns={4}
        items={[
          { label: 'Crawled URLs', value: summaryStats.total },
          { label: 'Indexable', value: summaryStats.indexable, tone: 'good' },
          { label: 'Non-indexable', value: summaryStats.nonIndexable, tone: summaryStats.nonIndexable > 0 ? 'warn' : 'default' },
          { label: 'URLs with findings', value: summaryStats.withIssues, tone: summaryStats.withIssues > 0 ? 'bad' : 'good' },
        ]}
      />

      {/* Primary Filter Toolbar */}
      <FilterToolbar
        actions={
          <div className="flex items-center gap-2 relative">
            <Button
              variant="secondary"
              size="sm"
              onClick={() => setShowAdvancedFilters((v) => !v)}
            >
              <SlidersHorizontal className="w-3.5 h-3.5" />
              {showAdvancedFilters ? 'Hide filters' : 'More filters'}
            </Button>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => setShowColumnPicker((v) => !v)}
            >
              <Columns3 className="w-3.5 h-3.5" />
              Columns
            </Button>
            {showColumnPicker && (
              <div className="absolute right-0 top-10 z-dropdown w-52 rounded-lg border border-line bg-paper-50 p-2.5 shadow-lg space-y-1.5">
                <p className="text-xs font-semibold text-ink px-1 pb-1 border-b border-line">Visible columns</p>
                {ALL_COLUMNS.map((col) => (
                  <label key={col.key} className="flex items-center gap-2 px-1 py-0.5 text-xs text-ink-700 cursor-pointer hover:text-ink">
                    <input
                      type="checkbox"
                      checked={visibleColumns[col.key]}
                      onChange={() =>
                        setVisibleColumns((prev) => ({ ...prev, [col.key]: !prev[col.key] }))
                      }
                    />
                    <span>{col.label}</span>
                  </label>
                ))}
              </div>
            )}
          </div>
        }
      >
        <div className="relative flex-1 min-w-[220px] max-w-sm">
          <Search className="w-3.5 h-3.5 absolute left-3 top-2.5 text-ink-400" />
          <input
            type="text"
            placeholder="Search URL or page title..."
            value={searchQuery}
            onChange={(e) => {
              setSearchQuery(e.target.value);
              setPageNum(1);
            }}
            className="w-full pl-8 pr-3 py-1.5 text-xs rounded-md border border-line bg-paper-100 text-ink"
          />
        </div>
        <select aria-label="HTTP Status Filter" value={statusFilter} onChange={(e) => setStatusFilter(e.target.value as any)} className={selectClass}>
          <option value="ALL">HTTP: All</option>
          <option value="200">200 OK</option>
          <option value="3xx">3xx Redirect</option>
          <option value="4xx">4xx Client Error</option>
          <option value="5xx">5xx Server Error</option>
        </select>
        <select aria-label="Indexability Filter" value={indexFilter} onChange={(e) => setIndexFilter(e.target.value as any)} className={selectClass}>
          <option value="ALL">Indexability: All</option>
          <option value="Indexable">Indexable</option>
          <option value="Non-indexable">Non-indexable</option>
          <option value="Unknown">Unknown</option>
        </select>
        <select aria-label="Canonical State Filter" value={canonicalFilter} onChange={(e) => setCanonicalFilter(e.target.value as any)} className={selectClass}>
          <option value="ALL">Canonical: All</option>
          <option value="SELF">Self-referencing</option>
          <option value="MISMATCH">Mismatch</option>
          <option value="MISSING">Missing</option>
        </select>
        <select aria-label="Findings Filter" value={issueFilter} onChange={(e) => setIssueFilter(e.target.value as any)} className={selectClass}>
          <option value="ALL">Findings: All</option>
          <option value="HAS_ISSUES">Has Findings</option>
          <option value="CLEAN">Zero Findings</option>
        </select>
        {hasActiveFilters && (
          <button
            type="button"
            onClick={clearFilters}
            className="text-xs text-pine font-medium hover:underline inline-flex items-center gap-1"
          >
            <X className="w-3.5 h-3.5" /> Clear
          </button>
        )}
      </FilterToolbar>

      {/* Collapsible Advanced Filters */}
      {showAdvancedFilters && (
        <div className="rounded-lg border border-line bg-paper-50 p-4 grid gap-2.5 sm:grid-cols-3 lg:grid-cols-5">
          <select aria-label="Page Type Filter" value={pageTypeFilter} onChange={(e) => setPageTypeFilter(e.target.value)} className={selectClass}>
            <option value="ALL">Page Type: All</option>
            {pageTypes.map((pt) => <option key={pt} value={pt}>{pt}</option>)}
          </select>
          <select aria-label="Directory Filter" value={directoryFilter} onChange={(e) => setDirectoryFilter(e.target.value)} className={selectClass}>
            <option value="ALL">Directory: All</option>
            {directories.map((dir) => <option key={dir} value={dir}>{dir}</option>)}
          </select>
          <select aria-label="Severity Filter" value={severityFilter} onChange={(e) => setSeverityFilter(e.target.value as any)} className={selectClass}>
            <option value="ALL">Severity: All</option>
            <option value="CRITICAL">Critical</option>
            <option value="HIGH">High</option>
            <option value="MEDIUM">Medium</option>
            <option value="LOW">Low</option>
          </select>
          <select aria-label="Crawl Depth Filter" value={depthFilter} onChange={(e) => setDepthFilter(e.target.value as any)} className={selectClass}>
            <option value="ALL">Crawl Depth: All</option>
            <option value="0-1">Depth 0–1</option>
            <option value="2-3">Depth 2–3</option>
            <option value="4+">Depth 4+</option>
          </select>
          <select aria-label="Title Filter" value={titleFilter} onChange={(e) => setTitleFilter(e.target.value as any)} className={selectClass}>
            <option value="ALL">Title: All</option>
            <option value="PRESENT">Title Present</option>
            <option value="MISSING">Title Missing</option>
          </select>
          <select aria-label="H1 Filter" value={h1Filter} onChange={(e) => setH1Filter(e.target.value as any)} className={selectClass}>
            <option value="ALL">H1: All</option>
            <option value="PRESENT">H1 Present</option>
            <option value="MISSING">H1 Missing</option>
          </select>
          <select aria-label="Schema Filter" value={schemaFilter} onChange={(e) => setSchemaFilter(e.target.value as any)} className={selectClass}>
            <option value="ALL">Schema: All</option>
            <option value="PRESENT">Has Schema</option>
            <option value="MISSING">No Schema</option>
          </select>
          <select aria-label="Sitemap Filter" value={sitemapFilter} onChange={(e) => setSitemapFilter(e.target.value as any)} className={selectClass}>
            <option value="ALL">Sitemap: All</option>
            <option value="IN_SITEMAP">In Sitemap</option>
            <option value="NOT_IN_SITEMAP">Not in Sitemap</option>
          </select>
          <select aria-label="Language Filter" value={languageFilter} onChange={(e) => setLanguageFilter(e.target.value)} className={selectClass}>
            <option value="ALL">Language: All</option>
            {languages.map((lang) => <option key={lang} value={lang}>{lang}</option>)}
          </select>
        </div>
      )}

      {/* Full-Width Data Explorer Table */}
      <div className="rounded-lg border border-line bg-paper-50 overflow-hidden">
        <div className="px-4 py-2.5 border-b border-line bg-paper-100/50 flex items-center justify-between text-xs text-ink-500">
          <span>
            Showing <strong className="text-ink">{paginatedPages.length}</strong> of{' '}
            <strong className="text-ink">{filteredPages.length}</strong> matching URLs ({rawPages.length} crawled)
          </span>
          <span className="font-mono text-[11px] text-ink-400">Click row for URL inspector</span>
        </div>

        <div className="overflow-x-auto max-h-[640px] overflow-y-auto">
          <table>
            <thead className="sticky top-0 z-10">
              <tr>
                <th className="w-9">
                  <input
                    type="checkbox"
                    aria-label="Select all visible URLs"
                    checked={
                      paginatedPages.length > 0 &&
                      paginatedPages.every((p) => selectedUrls.includes(String(p.url || '')))
                    }
                    onChange={toggleSelectAllVisible}
                  />
                </th>
                <th>URL</th>
                {visibleColumns.http && <th>HTTP</th>}
                {visibleColumns.indexability && <th>Indexability</th>}
                {visibleColumns.canonical && <th>Canonical</th>}
                {visibleColumns.title && <th>Page Title</th>}
                {visibleColumns.h1 && <th>H1</th>}
                {visibleColumns.words && <th>Words</th>}
                {visibleColumns.depth && <th>Depth</th>}
                {visibleColumns.inlinks && <th>Inlinks</th>}
                {visibleColumns.performance && <th>TTFB</th>}
                {visibleColumns.findings && <th>Findings</th>}
                {visibleColumns.crawled && <th>Crawled</th>}
                <th className="text-right">Inspect</th>
              </tr>
            </thead>
            <tbody>
              {paginatedPages.length === 0 ? (
                <tr>
                  <td colSpan={14} className="py-10 text-center text-sm text-ink-500">
                    {rawPages.length === 0
                      ? 'No crawled URLs recorded in this audit snapshot.'
                      : 'No URLs match the current filter criteria.'}
                  </td>
                </tr>
              ) : (
                paginatedPages.map((page, idx) => {
                  const url = String(page.url || '');
                  const urlKey = url.replace(/\/$/, '');
                  const statusCode = page.status_code != null ? Number(page.status_code) : null;
                  const indexState = getIndexabilityState(page);
                  const canonical = String(page.canonical_url || '');
                  const title = String(page.title || '—');
                  const h1s: string[] = Array.isArray(page.h1) ? page.h1 : page.h1 ? [String(page.h1)] : [];
                  const wordCount = Number(page.word_count ?? 0);
                  const depth = typeof page.click_depth === 'number' ? page.click_depth : null;
                  const inLinks = Number(page.internal_links_count ?? (Array.isArray(page.internal_links) ? page.internal_links.length : 0));
                  const ttfb = typeof page.ttfb_ms === 'number' ? `${Math.round(page.ttfb_ms)}ms` : '—';
                  const fCount = (findingsByUrl.get(urlKey) || []).length;
                  const lastCrawled =
                    page.crawled_at || report.generated_at
                      ? new Date(page.crawled_at || report.generated_at).toLocaleDateString()
                      : '—';
                  const isSelected = selectedUrls.includes(url);

                  return (
                    <tr
                      key={url || idx}
                      onClick={() => setSelectedPage(page)}
                      className={`cursor-pointer ${isSelected ? 'bg-pine/10' : ''}`}
                    >
                      <td onClick={(e) => e.stopPropagation()}>
                        <input
                          type="checkbox"
                          aria-label={`Select ${url}`}
                          checked={isSelected}
                          onChange={() => toggleRowUrl(url)}
                        />
                      </td>
                      <td className="font-mono text-xs font-medium text-ink max-w-[260px] truncate" title={url}>
                        {url}
                      </td>
                      {visibleColumns.http && (
                        <td>
                          <Badge tone={statusCode === 200 ? 'good' : statusCode && statusCode >= 400 ? 'bad' : 'warn'}>
                            {statusCode ?? '—'}
                          </Badge>
                        </td>
                      )}
                      {visibleColumns.indexability && (
                        <td>
                          <span
                            className={
                              indexState === 'Indexable'
                                ? 'text-good font-medium text-xs'
                                : indexState === 'Non-indexable'
                                  ? 'text-bad font-medium text-xs'
                                  : 'text-ink-400 text-xs'
                            }
                          >
                            {indexState}
                          </span>
                        </td>
                      )}
                      {visibleColumns.canonical && (
                        <td className="max-w-[160px] truncate font-mono text-xs text-ink-500" title={canonical || 'Missing'}>
                          {canonical ? (canonical.replace(/\/$/, '') === urlKey ? 'Self' : canonical) : <span className="text-warn">Missing</span>}
                        </td>
                      )}
                      {visibleColumns.title && (
                        <td className="max-w-[220px] truncate text-xs text-ink-700" title={title}>
                          {title}
                        </td>
                      )}
                      {visibleColumns.h1 && (
                        <td className="max-w-[160px] truncate text-xs text-ink-600">
                          {h1s.length > 0 ? h1s[0] : <span className="text-bad font-medium">Missing</span>}
                        </td>
                      )}
                      {visibleColumns.words && <td className="font-mono text-xs text-ink-600 tabular-nums">{wordCount}</td>}
                      {visibleColumns.depth && <td className="font-mono text-xs text-ink-500 tabular-nums">{depth ?? '—'}</td>}
                      {visibleColumns.inlinks && <td className="font-mono text-xs text-ink-500 tabular-nums">{inLinks}</td>}
                      {visibleColumns.performance && <td className="font-mono text-xs text-ink-500 tabular-nums">{ttfb}</td>}
                      {visibleColumns.findings && (
                        <td>
                          <Badge tone={fCount > 0 ? 'warn' : 'good'}>{fCount}</Badge>
                        </td>
                      )}
                      {visibleColumns.crawled && <td className="font-mono text-xs text-ink-400">{lastCrawled}</td>}
                      <td className="text-right">
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={(e) => {
                            e.stopPropagation();
                            setSelectedPage(page);
                          }}
                        >
                          <Eye className="w-3.5 h-3.5" />
                          Inspect
                        </Button>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>

      <Pagination page={safePage} pageCount={pageCount} onPage={setPageNum} />

      {selectedPage && (
        <UrlInspectionDrawer
          page={selectedPage}
          report={report}
          allPages={rawPages}
          onClose={() => setSelectedPage(null)}
          onSelectFinding={onSelectFinding}
        />
      )}
    </div>
  );
}

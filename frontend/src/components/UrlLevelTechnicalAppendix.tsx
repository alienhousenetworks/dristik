import React, { useState, useMemo, useEffect } from 'react';
import { PageEvidence, CrawlManifest } from '../types';

interface UrlLevelTechnicalAppendixProps {
  pages?: PageEvidence[];
  manifest?: CrawlManifest;
  domain?: string;
}

type AppendixFilter =
  | 'ALL'
  | '200'
  | 'REDIRECT'
  | 'ERROR'
  | 'CANONICAL_ISSUE'
  | 'DUPLICATES'
  | 'CANONICAL_CONFLICT'
  | 'PAGINATION'
  | 'JS_RENDERED'
  | 'MISSING_H1'
  | 'THIN_CONTENT'
  | 'PIXEL_TRUNCATED';

export function UrlLevelTechnicalAppendix({
  pages = [],
  manifest,
  domain = 'target.com',
}: UrlLevelTechnicalAppendixProps) {
  const [searchTerm, setSearchTerm] = useState('');
  const [statusFilter, setStatusFilter] = useState<AppendixFilter>('ALL');
  const [pageSize, setPageSize] = useState<number>(25);
  const [currentPage, setCurrentPage] = useState<number>(1);

  // Duplicate and conflict sets for fast lookup
  const duplicateUrls = useMemo(() => {
    const s = new Set<string>();
    (manifest?.duplicate_clusters || []).forEach((c) => {
      c.member_urls.forEach((u) => s.add(u));
    });
    return s;
  }, [manifest?.duplicate_clusters]);

  const canonicalConflictUrls = useMemo(() => {
    const s = new Set<string>();
    (manifest?.canonical_conflicts || []).forEach((c) => {
      const src = c.source_url || c.url;
      if (src) s.add(src);
    });
    return s;
  }, [manifest?.canonical_conflicts]);

  // Summary Metrics
  const totalUrls = pages.length;
  const okCount = pages.filter((p) => p.status_code >= 200 && p.status_code < 300).length;
  const redirectCount = pages.filter((p) => p.status_code >= 300 && p.status_code < 400).length;
  const errorCount = pages.filter((p) => p.status_code >= 400).length;
  const canonicalIssueCount = pages.filter((p) => {
    if (!p.canonical_url) return true;
    const cleanUrl = p.url.replace(/\/$/, '');
    const cleanCanon = p.canonical_url.replace(/\/$/, '');
    return cleanUrl !== cleanCanon;
  }).length;
  const duplicateCount = pages.filter((p) => p.is_duplicate || duplicateUrls.has(p.url)).length;
  const conflictCount = pages.filter((p) => canonicalConflictUrls.has(p.url)).length;
  const paginationCount = pages.filter((p) => p.pagination_sequence !== undefined && p.pagination_sequence !== null).length;
  const jsRenderedCount = pages.filter((p) => p.render_mode === 'js_rendered').length;
  const missingH1Count = pages.filter((p) => !p.h1 || p.h1.length === 0).length;
  const thinContentCount = pages.filter((p) => (p.word_count || 0) < 250).length;
  const pixelTruncatedCount = pages.filter(
    (p) => (p.title_pixel_width && p.title_pixel_width > 580) || p.title_pixel_status === 'TRUNCATED'
  ).length;

  const avgTtfb = useMemo(() => {
    if (!pages.length) return 0;
    const sum = pages.reduce((acc, p) => acc + (p.ttfb_ms || 0), 0);
    return Math.round(sum / pages.length);
  }, [pages]);

  // Filtered pages
  const filteredPages = useMemo(() => {
    return pages.filter((p) => {
      // 1. Text Search
      if (searchTerm) {
        const lower = searchTerm.toLowerCase();
        const urlMatch = (p.url || '').toLowerCase().includes(lower);
        const titleMatch = (p.title || '').toLowerCase().includes(lower);
        const h1Match = (p.h1 || []).some((h) => h.toLowerCase().includes(lower));
        if (!urlMatch && !titleMatch && !h1Match) return false;
      }

      // 2. Status Filter
      if (statusFilter === '200') return p.status_code >= 200 && p.status_code < 300;
      if (statusFilter === 'REDIRECT') return p.status_code >= 300 && p.status_code < 400;
      if (statusFilter === 'ERROR') return p.status_code >= 400;
      if (statusFilter === 'CANONICAL_ISSUE') {
        if (!p.canonical_url) return true;
        return p.url.replace(/\/$/, '') !== p.canonical_url.replace(/\/$/, '');
      }
      if (statusFilter === 'DUPLICATES') {
        return p.is_duplicate || duplicateUrls.has(p.url);
      }
      if (statusFilter === 'CANONICAL_CONFLICT') {
        return canonicalConflictUrls.has(p.url);
      }
      if (statusFilter === 'PAGINATION') {
        return p.pagination_sequence !== undefined && p.pagination_sequence !== null;
      }
      if (statusFilter === 'JS_RENDERED') {
        return p.render_mode === 'js_rendered';
      }
      if (statusFilter === 'MISSING_H1') {
        return !p.h1 || p.h1.length === 0;
      }
      if (statusFilter === 'THIN_CONTENT') {
        return (p.word_count || 0) < 250;
      }
      if (statusFilter === 'PIXEL_TRUNCATED') {
        return (p.title_pixel_width && p.title_pixel_width > 580) || p.title_pixel_status === 'TRUNCATED';
      }
      return true;
    });
  }, [pages, searchTerm, statusFilter, duplicateUrls, canonicalConflictUrls]);

  // Reset page when filter or search changes
  useEffect(() => {
    setCurrentPage(1);
  }, [searchTerm, statusFilter, pageSize]);

  // Pagination calculation
  const totalPages = Math.max(1, Math.ceil(filteredPages.length / pageSize));
  const safeCurrentPage = Math.min(currentPage, totalPages);
  const pagedPages = useMemo(() => {
    const start = (safeCurrentPage - 1) * pageSize;
    return filteredPages.slice(start, start + pageSize);
  }, [filteredPages, safeCurrentPage, pageSize]);

  const handleExportCsv = () => {
    const headers = [
      'URL',
      'Status Code',
      'Indexable',
      'Inlinks',
      'Crawl Depth',
      'Pagination Seq',
      'Render Mode',
      'TTFB (ms)',
      'Canonical URL',
      'Canonical Status',
      'Title',
      'Title Length',
      'Title Pixel Width (px)',
      'Title Pixel Status',
      'Primary H1',
      'H1 Count',
      'Word Count',
      'Thin Content',
      'Schema Types',
      'Images Without Alt',
      'Total Images',
    ];

    const rows = pages.map((p) => {
      const cleanUrl = p.url.replace(/\/$/, '');
      const cleanCanon = (p.canonical_url || '').replace(/\/$/, '');
      const canonStatus = !p.canonical_url ? 'MISSING' : cleanUrl === cleanCanon ? 'SELF' : 'POINTS_AWAY';

      return [
        `"${p.url}"`,
        p.status_code,
        p.is_indexable === true ? 'TRUE' : p.is_indexable === false ? 'FALSE' : 'UNKNOWN',
        p.inlinks_count ?? 0,
        p.crawl_depth ?? 0,
        p.pagination_sequence ?? '',
        `"${p.render_mode || 'http'}"`,
        Math.round(p.ttfb_ms || 0),
        `"${p.canonical_url || ''}"`,
        canonStatus,
        `"${(p.title || '').replace(/"/g, '""')}"`,
        (p.title || '').length,
        p.title_pixel_width ? Math.round(p.title_pixel_width) : '',
        p.title_pixel_status || 'OK',
        `"${((p.h1 && p.h1[0]) || '').replace(/"/g, '""')}"`,
        (p.h1 || []).length,
        p.word_count || 0,
        (p.word_count || 0) < 250 ? 'under 250' : '250 or more',
        `"${(p.schema_types || []).join('; ')}"`,
        p.images_without_alt ?? 0,
        p.total_images ?? 0,
      ].join(',');
    });

    const csvContent = [headers.join(','), ...rows].join('\n');
    const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.setAttribute('href', url);
    link.setAttribute('download', `technical-url-appendix-${domain}.csv`);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  };

  return (
    <div className="p-5 bg-paper-50 border border-line rounded-lg shadow-xs font-sans">
      {/* Header & Controls */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line pb-4">
        <div>
          <div className="flex items-center gap-2">
            <span className="font-mono text-[10px] font-bold uppercase tracking-[0.04em] text-ink-700 bg-paper-100 px-2 py-0.5 border border-line rounded">
              Diagnostic Appendix
            </span>
            <span className="text-xs text-ink-500 font-mono">
              Enterprise Crawl &amp; Indexability Ledger
            </span>
          </div>
          <h3 className="text-base font-bold text-ink mt-1">
            URL-Level Technical Appendix
          </h3>
          <p className="text-xs text-ink-600 mt-0.5">
            Full tabular audit inventory of all {totalUrls} crawled URLs with HTTP codes, internal inlinks, SERP pixel widths, canonical status, pagination, and heading structures.
          </p>
        </div>

        <button
          type="button"
          onClick={handleExportCsv}
          className="px-3 py-1.5 text-xs font-mono font-bold bg-paper-50 hover:bg-paper-100 text-ink-700 border border-line rounded shadow-xs transition-colors flex items-center gap-1.5 cursor-pointer"
        >
          <span>📥 Export Full Inventory (CSV)</span>
        </button>
      </div>

      {/* Metric Scorecards Ribbon */}
      <div className="grid grid-cols-2 sm:grid-cols-4 md:grid-cols-8 gap-2 mt-4 font-mono text-xs">
        <div className="p-2 bg-paper-100 border border-line rounded">
          <span className="text-[9px] text-ink-500 uppercase">Total Crawled</span>
          <p className="text-sm font-bold text-ink mt-0.5">{totalUrls}</p>
        </div>
        <div className="p-2 bg-good/10 border border-good/30 rounded">
          <span className="text-[9px] text-good uppercase">200 OK</span>
          <p className="text-sm font-bold text-good mt-0.5">{okCount}</p>
        </div>
        <div className="p-2 bg-paper-100 border border-line rounded">
          <span className="text-[9px] text-ink-700 uppercase">Redirects (3xx)</span>
          <p className="text-sm font-bold text-ink-700 mt-0.5">{redirectCount}</p>
        </div>
        <div className="p-2 bg-bad/10 border border-bad/30 rounded">
          <span className="text-[9px] text-bad uppercase">Errors (4xx/5xx)</span>
          <p className="text-sm font-bold text-bad mt-0.5">{errorCount}</p>
        </div>
        <div className="p-2 bg-warn/10 border border-warn/30 rounded">
          <span className="text-[9px] text-warn uppercase">Canonical Mismatch</span>
          <p className="text-sm font-bold text-warn mt-0.5">{canonicalIssueCount}</p>
        </div>
        <div className="p-2 bg-bad/10 border border-bad/30 rounded">
          <span className="text-[9px] text-bad uppercase">Duplicates</span>
          <p className="text-sm font-bold text-bad mt-0.5">{duplicateCount}</p>
        </div>
        <div className="p-2 bg-pine/10 border border-pine/30 rounded">
          <span className="text-[9px] text-pine uppercase">Pagination</span>
          <p className="text-sm font-bold text-pine mt-0.5">{paginationCount}</p>
        </div>
        <div className="p-2 bg-paper-100 border border-line rounded">
          <span className="text-[9px] text-ink-700 uppercase">JS Rendered</span>
          <p className="text-sm font-bold text-ink-700 mt-0.5">{jsRenderedCount}</p>
        </div>
      </div>

      {/* Filter and Search Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 mt-4 pt-2 border-t border-line text-xs font-mono">
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-ink-400 text-[11px] mr-1">Filter:</span>
          {[
            { key: 'ALL', label: `All (${totalUrls})` },
            { key: '200', label: `200 OK (${okCount})` },
            { key: 'REDIRECT', label: `3xx (${redirectCount})` },
            { key: 'ERROR', label: `4xx/5xx (${errorCount})` },
            { key: 'CANONICAL_ISSUE', label: `Non-Self Canonical (${canonicalIssueCount})` },
            { key: 'DUPLICATES', label: `Duplicates (${duplicateCount})` },
            { key: 'CANONICAL_CONFLICT', label: `Conflicts (${conflictCount})` },
            { key: 'PAGINATION', label: `Pagination (${paginationCount})` },
            { key: 'JS_RENDERED', label: `JS Rendered (${jsRenderedCount})` },
            { key: 'MISSING_H1', label: `Missing H1 (${missingH1Count})` },
            { key: 'THIN_CONTENT', label: `Thin (${thinContentCount})` },
            { key: 'PIXEL_TRUNCATED', label: `SERP > 580px (${pixelTruncatedCount})` },
          ].map((item) => (
            <button
              key={item.key}
              type="button"
              onClick={() => setStatusFilter(item.key as any)}
              className={`px-2 py-0.5 rounded text-[11px] font-bold transition-colors cursor-pointer ${
                statusFilter === item.key
                  ? 'bg-ink text-paper-50'
                  : 'bg-paper-100 text-ink-600 hover:text-ink hover:bg-paper-200'
              }`}
            >
              {item.label}
            </button>
          ))}
        </div>

        {/* Search Input & Page Size */}
        <div className="flex items-center gap-2">
          <input
            type="text"
            placeholder="Search URL, Title, or H1..."
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
            className="px-2.5 py-1 text-xs border border-line rounded bg-paper-50 focus:bg-paper-100 outline-none w-52 font-mono"
          />

          <select
            value={pageSize}
            onChange={(e) => setPageSize(Number(e.target.value))}
            className="px-2 py-1 text-xs border border-line rounded bg-paper-50 font-mono text-ink-700"
          >
            <option value={25}>25 / page</option>
            <option value={50}>50 / page</option>
            <option value={100}>100 / page</option>
            <option value={250}>250 / page</option>
          </select>
        </div>
      </div>

      {/* Main Appendix Table */}
      <div className="mt-3 overflow-x-auto border border-line rounded bg-paper-50">
        <table className="w-full text-left border-collapse text-xs">
          <thead>
            <tr className="bg-paper-100 text-[10px] font-mono text-ink-500 uppercase tracking-wider border-b border-line">
              <th className="py-2 px-2.5">URL &amp; Discovery</th>
              <th className="py-2 px-2.5 text-center">Status</th>
              <th className="py-2 px-2.5 text-center">Indexable</th>
              <th className="py-2 px-2.5 text-center">Inlinks</th>
              <th className="py-2 px-2.5 text-center">Depth</th>
              <th className="py-2 px-2.5 text-center">TTFB</th>
              <th className="py-2 px-2.5">Canonical Target</th>
              <th className="py-2 px-2.5">Title &amp; Pixel SERP</th>
              <th className="py-2 px-2.5">Primary H1</th>
              <th className="py-2 px-2.5">Schema</th>
              <th className="py-2 px-2.5 text-right">Words</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line font-mono text-[11px]">
            {pagedPages.length === 0 ? (
              <tr>
                <td colSpan={11} className="py-8 text-center text-ink-400 font-sans">
                  No URLs match the active filter or search query.
                </td>
              </tr>
            ) : (
              pagedPages.map((p, idx) => {
                const cleanUrl = p.url.replace(/\/$/, '');
                const cleanCanon = (p.canonical_url || '').replace(/\/$/, '');
                const canonStatus = !p.canonical_url ? 'MISSING' : cleanUrl === cleanCanon ? 'SELF' : 'POINTS_AWAY';

                const statusColor =
                  p.status_code >= 200 && p.status_code < 300
                    ? 'text-good bg-good/10 border-good/30'
                    : p.status_code >= 300 && p.status_code < 400
                    ? 'text-ink-700 bg-paper-100 border-line'
                    : 'text-bad bg-bad/10 border-bad/30';

                const ttfbColor =
                  p.ttfb_ms < 400 ? 'text-good' : p.ttfb_ms < 1000 ? 'text-warn' : 'text-bad font-bold';

                const pixelWidth = p.title_pixel_width ? Math.round(p.title_pixel_width) : 0;
                const isPixelTruncated = pixelWidth > 580 || p.title_pixel_status === 'TRUNCATED';
                const isThin = (p.word_count || 0) < 250;
                const isDup = p.is_duplicate || duplicateUrls.has(p.url);
                const isConflict = canonicalConflictUrls.has(p.url);

                let pathDisplay = p.url;
                try {
                  const u = new URL(p.url);
                  pathDisplay = u.pathname + u.search;
                } catch {
                  /* fallback */
                }

                return (
                  <tr key={idx} className="hover:bg-paper-100/50 transition-colors">
                    {/* URL */}
                    <td className="py-2 px-2.5 max-w-[260px]">
                      <div className="flex items-center gap-1.5 flex-wrap mb-0.5">
                        <a
                          href={p.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="font-bold text-ink-700 hover:underline truncate block"
                          title={p.url}
                        >
                          {pathDisplay}
                        </a>
                      </div>
                      <div className="flex items-center gap-1 flex-wrap">
                        {p.render_mode === 'js_rendered' && (
                          <span className="text-[8px] px-1 py-0.2 rounded bg-pine/15 text-pine font-bold">
                            JS DOM
                          </span>
                        )}
                        {p.pagination_sequence !== undefined && p.pagination_sequence !== null && (
                          <span className="text-[8px] px-1 py-0.2 rounded bg-paper-200 text-ink-700 font-bold">
                            Pg {p.pagination_sequence}
                          </span>
                        )}
                        {isDup && (
                          <span className="text-[8px] px-1 py-0.2 rounded bg-bad/15 text-bad font-bold">
                            DUP
                          </span>
                        )}
                        {isConflict && (
                          <span className="text-[8px] px-1 py-0.2 rounded bg-bad/15 text-bad font-bold">
                            CANON-CONFLICT
                          </span>
                        )}
                      </div>
                    </td>

                    {/* Status Code */}
                    <td className="py-2 px-2.5 text-center">
                      <span className={`px-1.5 py-0.5 rounded text-[10px] font-bold border ${statusColor}`}>
                        {p.status_code}
                      </span>
                    </td>

                    {/* Indexable */}
                    <td className="py-2 px-2.5 text-center">
                      <span
                        className={`text-[9px] px-1 py-0.5 rounded font-bold ${
                          p.is_indexable === true
                            ? 'bg-good/10 text-good border border-good/30'
                            : p.is_indexable === false
                            ? 'bg-bad/10 text-bad border border-bad/30'
                            : 'bg-paper-200 text-ink-600 border border-line'
                        }`}
                      >
                        {p.is_indexable === true ? 'Indexable' : p.is_indexable === false ? 'Blocked' : 'Unverified'}
                      </span>
                    </td>

                    {/* Inlinks */}
                    <td className="py-2 px-2.5 text-center font-bold text-ink-700">
                      {p.inlinks_count ?? p.in_degree ?? 0}
                    </td>

                    {/* Crawl Depth */}
                    <td className="py-2 px-2.5 text-center font-mono text-ink-600">
                      {p.crawl_depth ?? p.click_depth ?? 0}
                    </td>

                    {/* TTFB */}
                    <td className={`py-2 px-2.5 text-center ${ttfbColor}`}>
                      {p.ttfb_ms ? `${Math.round(p.ttfb_ms)}ms` : '—'}
                    </td>

                    {/* Canonical Status */}
                    <td className="py-2 px-2.5">
                      {canonStatus === 'SELF' ? (
                        <span className="text-[10px] text-good font-semibold">
                          ✓ Self
                        </span>
                      ) : canonStatus === 'MISSING' ? (
                        <span className="text-[10px] text-warn font-semibold bg-warn/10 px-1 py-0.5 rounded border border-warn/30">
                          Missing
                        </span>
                      ) : (
                        <div className="max-w-[140px]">
                          <span className="text-[9px] font-bold text-warn bg-warn/10 px-1 py-0.5 rounded border border-warn/30 block mb-0.5">
                            Points to:
                          </span>
                          <span
                            className="text-[9px] text-ink-500 font-mono truncate block"
                            title={p.canonical_url}
                          >
                            {p.canonical_url?.replace(/^https?:\/\/[^/]+/, '') || p.canonical_url}
                          </span>
                        </div>
                      )}
                    </td>

                    {/* Title & SERP Pixel Width */}
                    <td className="py-2 px-2.5 font-sans max-w-[200px]">
                      <p className="font-bold text-ink text-[11px] truncate" title={p.title || 'No Title'}>
                        {p.title || <span className="text-bad italic">Missing Title</span>}
                      </p>
                      <div className="flex items-center gap-1.5 mt-0.5">
                        <span
                          className={`font-mono text-[9px] px-1 py-0.2 rounded font-semibold ${
                            isPixelTruncated
                              ? 'bg-bad/10 text-bad border border-bad/30'
                              : 'bg-paper-200 text-ink-600'
                          }`}
                        >
                          {pixelWidth}px{isPixelTruncated ? ' over 580px' : ''}
                        </span>
                        <span className="text-[9px] text-ink-400 font-mono">
                          ({(p.title || '').length}ch)
                        </span>
                      </div>
                    </td>

                    {/* Primary H1 */}
                    <td className="py-2 px-2.5 font-sans max-w-[150px]">
                      <p className="text-ink-700 text-[10px] truncate" title={(p.h1 && p.h1[0]) || 'No H1'}>
                        {(p.h1 && p.h1[0]) || <span className="text-warn italic font-mono text-[9px]">✕ Missing H1</span>}
                      </p>
                    </td>

                    {/* Schema Types */}
                    <td className="py-2 px-2.5">
                      {(p.schema_types || []).length > 0 ? (
                        <div className="flex flex-wrap gap-0.5 max-w-[120px]">
                          {p.schema_types.slice(0, 2).map((s, sIdx) => (
                            <span
                              key={sIdx}
                              className="px-1 py-0.2 rounded bg-paper-100 border border-line text-ink-700 text-[8px] font-mono"
                            >
                              {s}
                            </span>
                          ))}
                          {p.schema_types.length > 2 && (
                            <span className="text-[8px] text-ink-400 font-mono">
                              +{p.schema_types.length - 2}
                            </span>
                          )}
                        </div>
                      ) : (
                        <span className="text-[10px] text-ink-400 italic">None</span>
                      )}
                    </td>

                    {/* Words */}
                    <td className="py-2 px-2.5 text-right font-mono text-[10px]">
                      <span className={isThin ? 'text-warn font-bold bg-warn/10 px-1 py-0.5 rounded border border-warn/30' : 'text-ink-700'}>
                        {p.word_count || 0}
                      </span>
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      {/* Pagination Controls & Footer Details */}
      <div className="mt-4 pt-3 border-t border-line flex flex-wrap items-center justify-between gap-3 text-xs font-mono text-ink-600">
        <div className="flex items-center gap-2">
          <span>
            Showing {filteredPages.length === 0 ? 0 : (safeCurrentPage - 1) * pageSize + 1} -{' '}
            {Math.min(safeCurrentPage * pageSize, filteredPages.length)} of {filteredPages.length} filtered URLs ({totalUrls} total)
          </span>
        </div>

        {totalPages > 1 && (
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              disabled={safeCurrentPage <= 1}
              onClick={() => setCurrentPage((p) => Math.max(1, p - 1))}
              className="px-2.5 py-1 rounded border border-line bg-paper-50 hover:bg-paper-100 disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer"
            >
              ◀ Prev
            </button>
            <span className="px-2 py-1 text-ink-700 font-semibold">
              Page {safeCurrentPage} of {totalPages}
            </span>
            <button
              type="button"
              disabled={safeCurrentPage >= totalPages}
              onClick={() => setCurrentPage((p) => Math.min(totalPages, p + 1))}
              className="px-2.5 py-1 rounded border border-line bg-paper-50 hover:bg-paper-100 disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer"
            >
              Next ▶
            </button>
          </div>
        )}
      </div>
    </div>
  );
}

import { useEffect, useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Download, Search } from 'lucide-react';
import { useSearchParams } from 'react-router-dom';
import { api } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { SeverityBadge } from '@/components/trust/SeverityBadge';
import { ProvenanceBadge } from '@/components/trust/ProvenanceBadge';
import { FindingDrawer } from '@/components/drawers/FindingDrawer';
import type { ForensicFinding } from '@/components/drawers/FindingDetailContent';
import {
  DonutBreakdownChart,
  HorizontalScoreBarChart,
  SEVERITY_COLORS,
} from '@/components/charts/Charts';
import { useActiveAudit } from '@/lib/useActiveAudit';

const PAGE_SIZE = 50;

export function FindingsExplorerPage({
  defaultSeverity = 'all',
}: {
  defaultSeverity?: 'all' | 'CRITICAL';
}) {
  const [params, setParams] = useSearchParams();
  const [page, setPage] = useState(1);
  const { auditId: selectedAuditId, analysesQuery } = useActiveAudit(null, 50);

  const q = params.get('q') ?? '';
  const severity = params.get('severity') ?? defaultSeverity;
  const pillar = params.get('pillar') ?? 'all';
  const activeFindingId = params.get('finding');

  const findingsQuery = useQuery({
    queryKey: ['findings', 'list', selectedAuditId],
    queryFn: () => api.get<ForensicFinding[]>(`/analyses/${selectedAuditId}/findings`),
    enabled: Boolean(selectedAuditId),
  });

  const rows = useMemo(() => {
    const list = findingsQuery.data ?? [];
    return list.filter((f) => {
      if (severity !== 'all' && String(f.severity ?? '').toUpperCase() !== severity) return false;
      if (pillar !== 'all' && String(f.pillar ?? '').toLowerCase() !== pillar) return false;
      if (q) {
        const ql = q.toLowerCase();
        const hay = `${f.title} ${f.category ?? ''} ${f.rule_id ?? ''} ${f.url ?? ''}`.toLowerCase();
        if (!hay.includes(ql)) return false;
      }
      return true;
    });
  }, [findingsQuery.data, severity, pillar, q]);

  useEffect(() => {
    setPage(1);
  }, [q, severity, pillar, selectedAuditId]);

  const totalPages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
  const currentPage = Math.min(page, totalPages);
  const pageStart = (currentPage - 1) * PAGE_SIZE;
  const pagedRows = useMemo(
    () => rows.slice(pageStart, pageStart + PAGE_SIZE),
    [rows, pageStart],
  );

  const activeIdx = useMemo(
    () => (activeFindingId ? rows.findIndex((r) => (r.finding_id ?? r.id) === activeFindingId) : -1),
    [rows, activeFindingId],
  );
  const activeFinding = activeIdx >= 0 ? rows[activeIdx] ?? null : null;

  const { severitySlices, pillarBars } = useMemo(() => {
    const all = findingsQuery.data ?? [];
    const sevCounts: Record<string, number> = { CRITICAL: 0, HIGH: 0, MEDIUM: 0, LOW: 0, INFO: 0 };
    const pilCounts: Record<string, number> = {};
    for (const f of all) {
      const s = String(f.severity ?? 'INFO').toUpperCase();
      sevCounts[s] = (sevCounts[s] ?? 0) + 1;
      const p = String(f.pillar ?? 'general').toLowerCase();
      pilCounts[p] = (pilCounts[p] ?? 0) + 1;
    }
    return {
      severitySlices: Object.entries(sevCounts)
        .filter(([, v]) => v > 0)
        .map(([name, value]) => ({ name, value, color: SEVERITY_COLORS[name] ?? 'var(--sev-info)' })),
      pillarBars: Object.entries(pilCounts)
        .map(([name, value]) => ({ name, value, color: 'var(--accent-primary)' }))
        .sort((a, b) => b.value - a.value),
    };
  }, [findingsQuery.data]);

  const setParam = (key: string, val: string | null) => {
    const next = new URLSearchParams(params);
    if (!val || (val === 'all' && !(key === 'severity' && defaultSeverity !== 'all'))) {
      next.delete(key);
    } else {
      next.set(key, val);
    }
    setParams(next, { replace: true });
  };

  const exportCsv = () => {
    const header = ['id', 'title', 'severity', 'pillar', 'category', 'affected_url_count', 'status'];
    const lines = [
      header.join(','),
      ...rows.map((r) =>
        [
          r.finding_id ?? r.id ?? '',
          `"${String(r.title).replace(/"/g, '""')}"`,
          r.severity ?? '',
          r.pillar ?? '',
          r.category ?? '',
          r.affected_url_count ?? '',
          r.resolution_status ?? r.status ?? '',
        ].join(','),
      ),
    ];
    const blob = new Blob([lines.join('\n')], { type: 'text/csv;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `dristik-findings-${selectedAuditId ?? 'loaded'}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  if (analysesQuery.isLoading || findingsQuery.isLoading) return <LoadingSkeleton rows={7} />;
  if (analysesQuery.error) {
    return <ErrorState error={analysesQuery.error} onRetry={() => void analysesQuery.refetch()} />;
  }
  if (findingsQuery.error) {
    return <ErrorState error={findingsQuery.error} onRetry={() => void findingsQuery.refetch()} />;
  }

  return (
    <div className="space-y-4">
      <PageHeader
        title={defaultSeverity === 'CRITICAL' ? 'Critical Findings' : 'Findings Explorer'}
        description="Forensic issue table — click any row to inspect all 15 evidence sections without leaving the table."
        actions={
          <>
                        <button
              type="button"
              disabled={rows.length === 0}
              onClick={exportCsv}
              className="inline-flex items-center gap-1.5 rounded-control border border-line-subtle bg-surface px-3 py-1.5 text-[12px] font-medium text-ink-primary hover:bg-elevated disabled:opacity-40"
            >
              <Download className="h-3.5 w-3.5" />
              Export Loaded CSV
            </button>
          </>
        }
      />

      {(findingsQuery.data?.length ?? 0) > 0 ? (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <section className="rounded-card border border-line-subtle bg-surface p-4">
            <h2 className="mb-2 text-[13px] font-semibold text-ink-primary">Findings by Severity (click to filter)</h2>
            <DonutBreakdownChart
              data={severitySlices}
              centerLabel="Total"
              height={165}
              onSliceClick={(sev) => setParam('severity', severity === sev ? 'all' : sev)}
            />
          </section>
          <section className="rounded-card border border-line-subtle bg-surface p-4">
            <h2 className="mb-2 text-[13px] font-semibold text-ink-primary">Findings by Pillar (click to filter)</h2>
            <HorizontalScoreBarChart
              data={pillarBars}
              maxValue={Math.max(1, ...pillarBars.map((b) => b.value))}
              height={165}
              onBarClick={(p) => setParam('pillar', pillar === p ? 'all' : p)}
            />
          </section>
        </div>
      ) : null}

      <div className="flex flex-wrap items-center gap-3 rounded-card border border-line-subtle bg-surface p-3">
        <div className="relative min-w-[220px] flex-1">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink-muted" />
          <input
            value={q}
            onChange={(e) => setParam('q', e.target.value || null)}
            placeholder="Search loaded findings by title, rule ID, or URL…"
            className="w-full rounded-control border border-line-subtle bg-elevated py-1.5 pl-8 pr-3 text-[13px]"
          />
        </div>
        <select
          aria-label="Filter severity"
          value={severity}
          onChange={(e) => setParam('severity', e.target.value)}
          className="rounded-control border border-line-subtle bg-surface px-3 py-1.5 text-[13px]"
        >
          <option value="all">All severities</option>
          <option value="CRITICAL">Critical</option>
          <option value="HIGH">High</option>
          <option value="MEDIUM">Medium</option>
          <option value="LOW">Low</option>
          <option value="INFO">Info</option>
        </select>
        <select
          aria-label="Filter pillar"
          value={pillar}
          onChange={(e) => setParam('pillar', e.target.value)}
          className="rounded-control border border-line-subtle bg-surface px-3 py-1.5 text-[13px]"
        >
          <option value="all">All pillars</option>
          <option value="seo">SEO</option>
          <option value="geo">GEO</option>
          <option value="aeo">AEO</option>
          <option value="cro">CRO</option>
        </select>
      </div>

      {!selectedAuditId ? (
        <EmptyState
          title="No audit selected"
          description="Run or select an audit to explore forensic findings."
        />
      ) : rows.length === 0 ? (
        <EmptyState
          variant="filtered"
          title="No findings match these filters"
          description="Try broadening severity, pillar, or search terms."
        />
      ) : (
        <div className="overflow-x-auto rounded-card border border-line-subtle bg-surface">
          <table className="w-full border-collapse text-left text-[13px]">
            <thead>
              <tr className="border-b border-line-subtle bg-elevated text-[12px] font-medium text-ink-muted">
                <th className="px-[var(--cell-px)] py-2.5">Finding</th>
                <th className="px-[var(--cell-px)] py-2.5">Severity</th>
                <th className="px-[var(--cell-px)] py-2.5">Pillar</th>
                <th className="px-[var(--cell-px)] py-2.5">Provenance</th>
                <th className="px-[var(--cell-px)] py-2.5">URLs</th>
                <th className="px-[var(--cell-px)] py-2.5">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line-subtle">
              {pagedRows.map((f, idx) => {
                const fid = f.finding_id ?? f.id ?? String(pageStart + idx);
                return (
                  <tr
                    key={fid}
                    onClick={() => setParam('finding', fid)}
                    className="h-[var(--row-height)] cursor-pointer hover:bg-elevated/70"
                  >
                    <td className="px-[var(--cell-px)]">
                      <button type="button" className="text-left font-medium text-ink-primary hover:text-accent" onClick={(e) => { e.stopPropagation(); setParam('finding', fid); }}>
                        {f.title}
                      </button>
                      <div className="flex items-center gap-2 font-mono text-[11px] text-ink-muted">
                        {f.rule_id ? <span>{f.rule_id}</span> : null}
                        {f.held_from_executive ? (
                          <span className="text-[var(--sev-high)]">held_from_executive</span>
                        ) : null}
                      </div>
                    </td>
                    <td className="px-[var(--cell-px)]">
                      {f.severity ? <SeverityBadge severity={f.severity} /> : '—'}
                    </td>
                    <td className="px-[var(--cell-px)] font-mono text-[12px] uppercase text-ink-secondary">
                      {f.pillar ?? '—'}
                    </td>
                    <td className="px-[var(--cell-px)]">
                      {f.provenance_class ? (
                        <ProvenanceBadge epistemicClass={f.provenance_class} />
                      ) : (
                        <span className="font-mono text-[11px] text-ink-muted">Unspecified</span>
                      )}
                    </td>
                    <td className="tabular-nums px-[var(--cell-px)] font-mono text-[12px]">
                      {typeof f.affected_url_count === 'number'
                        ? f.affected_url_count
                        : f.affected_urls?.length ?? '—'}
                    </td>
                    <td className="px-[var(--cell-px)] font-mono text-[12px] text-ink-secondary">
                      {f.resolution_status ?? f.status ?? 'OPEN'}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line-subtle bg-elevated px-4 py-2 text-[11px] text-ink-muted">
            <span>
              Showing {pageStart + 1}–{Math.min(pageStart + PAGE_SIZE, rows.length)} of {rows.length} findings
              {findingsQuery.data && rows.length !== findingsQuery.data.length
                ? ` (${findingsQuery.data.length} total)`
                : ''}{' '}
              for audit <span className="font-mono">{selectedAuditId}</span>.
            </span>
            {totalPages > 1 ? (
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={currentPage <= 1}
                  onClick={() => setPage((p) => Math.max(1, p - 1))}
                  className="rounded-control border border-line-subtle bg-surface px-2.5 py-1 text-[11px] font-medium text-ink-primary hover:bg-elevated disabled:opacity-40"
                >
                  Previous
                </button>
                <span className="tabular-nums font-mono">
                  Page {currentPage} of {totalPages}
                </span>
                <button
                  type="button"
                  disabled={currentPage >= totalPages}
                  onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                  className="rounded-control border border-line-subtle bg-surface px-2.5 py-1 text-[11px] font-medium text-ink-primary hover:bg-elevated disabled:opacity-40"
                >
                  Next
                </button>
              </div>
            ) : null}
          </div>
        </div>
      )}

      <FindingDrawer
        finding={activeFinding}
        onClose={() => setParam('finding', null)}
        hasPrev={activeIdx > 0}
        hasNext={activeIdx >= 0 && activeIdx < rows.length - 1}
        onPrev={() => {
          const prev = rows[activeIdx - 1];
          if (prev) setParam('finding', prev.finding_id ?? prev.id ?? null);
        }}
        onNext={() => {
          const next = rows[activeIdx + 1];
          if (next) setParam('finding', next.finding_id ?? next.id ?? null);
        }}
      />
    </div>
  );
}

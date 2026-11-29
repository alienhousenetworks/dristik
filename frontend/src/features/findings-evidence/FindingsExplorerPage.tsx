import { useMemo } from 'react';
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
import { useAnalysesList } from '@/features/dashboard/api';

export function FindingsExplorerPage({
  defaultSeverity = 'all',
}: {
  defaultSeverity?: 'all' | 'CRITICAL';
}) {
  const [params, setParams] = useSearchParams();
  const analysesQuery = useAnalysesList(30);
  const analyses = useMemo(() => analysesQuery.data ?? [], [analysesQuery.data]);

  const selectedAuditId =
    params.get('audit') ||
    analyses.find((a) => String(a.status).toLowerCase() === 'completed')?.analysis_id ||
    analyses[0]?.analysis_id ||
    null;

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

  const activeIdx = useMemo(
    () => (activeFindingId ? rows.findIndex((r) => (r.finding_id ?? r.id) === activeFindingId) : -1),
    [rows, activeFindingId],
  );
  const activeFinding = activeIdx >= 0 ? rows[activeIdx] ?? null : null;

  const setParam = (key: string, val: string | null) => {
    const next = new URLSearchParams(params);
    if (!val || val === 'all') next.delete(key);
    else next.set(key, val);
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
            {analyses.length > 0 ? (
              <select
                aria-label="Select audit"
                value={selectedAuditId ?? ''}
                onChange={(e) => setParam('audit', e.target.value)}
                className="rounded-control border border-line-subtle bg-surface px-3 py-1.5 font-mono text-[12px]"
              >
                {analyses.map((a) => (
                  <option key={a.analysis_id} value={a.analysis_id}>
                    {a.domain} · {a.status}
                  </option>
                ))}
              </select>
            ) : null}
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
              <tr className="border-b border-line-subtle bg-elevated text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
                <th className="px-[var(--cell-px)] py-2.5">Finding</th>
                <th className="px-[var(--cell-px)] py-2.5">Severity</th>
                <th className="px-[var(--cell-px)] py-2.5">Pillar</th>
                <th className="px-[var(--cell-px)] py-2.5">Provenance</th>
                <th className="px-[var(--cell-px)] py-2.5">URLs</th>
                <th className="px-[var(--cell-px)] py-2.5">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line-subtle">
              {rows.map((f, idx) => {
                const fid = f.finding_id ?? f.id ?? String(idx);
                return (
                  <tr
                    key={fid}
                    onClick={() => setParam('finding', fid)}
                    className="h-[var(--row-height)] cursor-pointer hover:bg-elevated/70"
                  >
                    <td className="px-[var(--cell-px)]">
                      <div className="font-medium text-ink-primary">{f.title}</div>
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
                      <ProvenanceBadge epistemicClass={f.provenance_class ?? 'PYTHON_VERIFIED'} />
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
          <div className="border-t border-line-subtle bg-elevated px-4 py-2 text-[11px] text-ink-muted">
            Loaded {rows.length} of {findingsQuery.data?.length ?? 0} findings for audit{' '}
            <span className="font-mono">{selectedAuditId}</span> (backend returned all).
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

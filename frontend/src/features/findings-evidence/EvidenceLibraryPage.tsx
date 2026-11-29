import { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Copy } from 'lucide-react';
import { useSearchParams } from 'react-router-dom';
import { api } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { ProvenanceBadge } from '@/components/trust/ProvenanceBadge';
import { useAnalysesList } from '@/features/dashboard/api';

interface EvidenceTrace {
  evidence_id?: string;
  id?: string;
  source?: string;
  evidence_type?: string;
  url?: string;
  selector?: string;
  sha256_hash?: string;
  hash?: string;
  captured_at?: string;
  finding_id?: string;
}

interface EvidenceExplorerResponse {
  analysis_id: string;
  total_traces: number;
  traces: EvidenceTrace[];
}

export function EvidenceLibraryPage() {
  const [params, setParams] = useSearchParams();
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const analysesQuery = useAnalysesList(30);
  const analyses = useMemo(() => analysesQuery.data ?? [], [analysesQuery.data]);

  const selectedAuditId =
    params.get('audit') ||
    analyses.find((a) => String(a.status).toLowerCase() === 'completed')?.analysis_id ||
    analyses[0]?.analysis_id ||
    null;

  const query = useQuery({
    queryKey: ['evidence', 'explorer', selectedAuditId],
    queryFn: () => api.get<EvidenceExplorerResponse>(`/analyses/${selectedAuditId}/evidence-explorer`),
    enabled: Boolean(selectedAuditId),
  });

  const handleCopy = async (hash: string) => {
    try {
      await navigator.clipboard.writeText(hash);
      setCopiedId(hash);
      setTimeout(() => setCopiedId(null), 1500);
    } catch {
      // Ignore clipboard failure
    }
  };

  if (analysesQuery.isLoading || query.isLoading) return <LoadingSkeleton rows={6} />;
  if (query.error) return <ErrorState error={query.error} onRetry={() => void query.refetch()} />;

  const traces = query.data?.traces ?? [];

  return (
    <div className="space-y-4">
      <PageHeader
        title="Evidence Library"
        description="Cryptographic evidence records, source URLs, DOM selectors, and capture timestamps."
        actions={
          analyses.length > 0 ? (
            <select
              aria-label="Select audit for evidence"
              value={selectedAuditId ?? ''}
              onChange={(e) => {
                const next = new URLSearchParams(params);
                next.set('audit', e.target.value);
                setParams(next, { replace: true });
              }}
              className="rounded-control border border-line-subtle bg-surface px-3 py-1.5 font-mono text-[12px]"
            >
              {analyses.map((a) => (
                <option key={a.analysis_id} value={a.analysis_id}>
                  {a.domain} · {a.status}
                </option>
              ))}
            </select>
          ) : null
        }
      />

      {traces.length === 0 ? (
        <EmptyState
          title="No evidence traces recorded"
          description="Evidence traces appear here once an audit collects verified DOM, HTTP, or visual records."
        />
      ) : (
        <div className="overflow-x-auto rounded-card border border-line-subtle bg-surface">
          <table className="w-full border-collapse text-left text-[13px]">
            <thead>
              <tr className="border-b border-line-subtle bg-elevated text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
                <th className="px-[var(--cell-px)] py-2.5">Evidence ID</th>
                <th className="px-[var(--cell-px)] py-2.5">Source / Class</th>
                <th className="px-[var(--cell-px)] py-2.5">URL</th>
                <th className="px-[var(--cell-px)] py-2.5">Hash</th>
                <th className="px-[var(--cell-px)] py-2.5">Captured</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line-subtle">
              {traces.map((t, idx) => {
                const id = t.evidence_id ?? t.id ?? `ev-${idx}`;
                const hash = t.sha256_hash ?? t.hash ?? '';
                return (
                  <tr key={id} className="h-[var(--row-height)] hover:bg-elevated/60">
                    <td className="px-[var(--cell-px)] font-mono text-[12px] text-ink-primary">{id}</td>
                    <td className="px-[var(--cell-px)]">
                      <ProvenanceBadge epistemicClass="PYTHON_VERIFIED" />
                    </td>
                    <td className="max-w-xs truncate px-[var(--cell-px)] font-mono text-[11px] text-ink-secondary">
                      {t.url ?? '—'}
                    </td>
                    <td className="px-[var(--cell-px)] font-mono text-[11px] text-ink-muted">
                      {hash ? (
                        <button
                          type="button"
                          onClick={() => void handleCopy(hash)}
                          className="inline-flex items-center gap-1 hover:text-accent"
                        >
                          <span>{hash.slice(0, 12)}…</span>
                          <Copy className="h-3 w-3" />
                          {copiedId === hash ? <span className="text-accent">copied</span> : null}
                        </button>
                      ) : (
                        '—'
                      )}
                    </td>
                    <td className="px-[var(--cell-px)] font-mono text-[11px] text-ink-muted">
                      {t.captured_at ? new Date(t.captured_at).toLocaleString() : '—'}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <div className="border-t border-line-subtle bg-elevated px-4 py-2 text-[11px] text-ink-muted">
            Loaded {traces.length} evidence traces for audit <span className="font-mono">{selectedAuditId}</span>.
          </div>
        </div>
      )}
    </div>
  );
}

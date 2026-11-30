import { useQuery } from '@tanstack/react-query';
import { api } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { ProvenanceBadge } from '@/components/trust/ProvenanceBadge';
import { NodeEdgeGraphView } from '@/components/charts/Charts';
import { useActiveAudit } from '@/lib/useActiveAudit';

export function FindingsVerificationPage() {
  const { auditId, audit, isLoading, error } = useActiveAudit(null, 50);

  const findingsQuery = useQuery({
    queryKey: ['findings', 'verification-funnel', auditId],
    queryFn: () =>
      api.get<Array<{ verification_status?: string | null }>>(`/analyses/${auditId}/findings`),
    enabled: Boolean(auditId),
    retry: false,
  });

  if (isLoading || findingsQuery.isLoading) return <LoadingSkeleton rows={4} />;
  if (error) return <ErrorState error={error} />;
  if (findingsQuery.error) return <ErrorState error={findingsQuery.error} onRetry={() => void findingsQuery.refetch()} />;

  const counts = new Map<string, number>();
  for (const f of findingsQuery.data ?? []) {
    const key = String(f.verification_status ?? 'UNSPECIFIED');
    counts.set(key, (counts.get(key) ?? 0) + 1);
  }

  return (
    <div className="space-y-4">
      <PageHeader
        title="Findings Verification Funnel"
        description={
          audit
            ? `Exact verification_status counts for ${audit.domain} (${audit.analysis_id}).`
            : 'Exact counts by verification_status — never converted to percentages without a backend denominator.'
        }
      />
      {counts.size === 0 ? (
        <EmptyState title="No verification records" description="Backend returned 0 findings for the selected audit." />
      ) : (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          {Array.from(counts.entries()).map(([status, count]) => (
            <div key={status} className="rounded-card border border-line-subtle bg-surface p-4">
              <div className="font-mono text-[11px] text-ink-muted">{status}</div>
              <div className="mt-1 tabular-nums font-mono text-[24px] font-semibold text-ink-primary">
                {count}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export function HypothesesPage() {
  const { auditId, audit, isLoading, error } = useActiveAudit(null, 50);

  const reportQuery = useQuery({
    queryKey: ['findings', 'hypotheses', auditId],
    queryFn: () =>
      api.get<{ exploratory_hypotheses?: Array<{ title?: string; description?: string; confidence?: number }> }>(
        `/analyses/${auditId}/report`,
      ),
    enabled: Boolean(auditId),
    retry: false,
  });

  if (isLoading || reportQuery.isLoading) return <LoadingSkeleton rows={4} />;
  if (error) return <ErrorState error={error} />;
  if (reportQuery.error) return <ErrorState error={reportQuery.error} onRetry={() => void reportQuery.refetch()} />;

  const list = reportQuery.data?.exploratory_hypotheses ?? [];

  return (
    <div className="space-y-4">
      <PageHeader
        title="Exploratory Hypotheses"
        description={
          audit
            ? `Unverified hypotheses for ${audit.domain} (${audit.analysis_id}), kept separate from confirmed findings.`
            : 'Unverified hypotheses kept strictly separate from confirmed findings.'
        }
      />
      {list.length === 0 ? (
        <EmptyState
          title="No exploratory hypotheses"
          description="Backend returned no exploratory_hypotheses for the selected audit."
        />
      ) : (
        <ul className="space-y-2">
          {list.map((h, i) => (
            <li key={i} className="rounded-card border border-line-subtle bg-surface p-4">
              <ProvenanceBadge epistemicClass="HYPOTHESIS" />
              <div className="mt-2 text-[14px] font-semibold text-ink-primary">{h.title ?? `Hypothesis ${i + 1}`}</div>
              {h.description ? <p className="mt-1 text-[13px] text-ink-secondary">{h.description}</p> : null}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function EvidenceGraphPage() {
  const { auditId, audit, isLoading, error } = useActiveAudit(null, 50);

  const graphQuery = useQuery({
    queryKey: ['evidence', 'graph', auditId],
    queryFn: () =>
      api.get<{ nodes?: Array<Record<string, unknown>>; edges?: Array<Record<string, unknown>>; [k: string]: unknown }>(
        `/analyses/${auditId}/evidence-graph`,
      ),
    enabled: Boolean(auditId),
    retry: false,
  });

  if (isLoading || graphQuery.isLoading) return <LoadingSkeleton rows={5} />;
  if (error) return <ErrorState error={error} />;

  const nodes = Array.isArray(graphQuery.data?.nodes) ? graphQuery.data.nodes : [];
  const edges = Array.isArray(graphQuery.data?.edges) ? graphQuery.data.edges : [];

  return (
    <div className="space-y-4">
      <PageHeader
        title="Evidence Lineage Graph"
        description={
          audit
            ? `Cryptographic Evidence ↔ Claim ↔ Finding ↔ Score graph for ${audit.domain} (${audit.analysis_id}).`
            : 'Cryptographic Evidence ↔ Claim ↔ Finding ↔ Score graph from GET /analyses/{id}/evidence-graph.'
        }
      />
      {graphQuery.error ? (
        <ErrorState error={graphQuery.error} onRetry={() => void graphQuery.refetch()} />
      ) : !graphQuery.data ? (
        <EmptyState title="No evidence graph" description="Backend returned an empty evidence graph payload." />
      ) : (
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
            <div className="rounded-card border border-line-subtle bg-surface p-4">
              <div className="font-mono text-[11px] text-ink-muted">Graph Nodes</div>
              <div className="mt-1 font-mono text-[22px] font-semibold text-ink-primary">{nodes.length}</div>
            </div>
            <div className="rounded-card border border-line-subtle bg-surface p-4">
              <div className="font-mono text-[11px] text-ink-muted">Lineage Edges</div>
              <div className="mt-1 font-mono text-[22px] font-semibold text-ink-primary">{edges.length}</div>
            </div>
          </div>
          {nodes.length > 0 ? (
            <NodeEdgeGraphView
              nodes={nodes.map((n, i) => ({
                id: String(n.id ?? i),
                label: String(n.label ?? n.title ?? n.id ?? `Node ${i + 1}`),
                type: String(n.type ?? n.kind ?? 'evidence'),
              }))}
              edges={edges.map((e) => ({
                source: String(e.source ?? e.from ?? ''),
                target: String(e.target ?? e.to ?? ''),
                relation: e.relation ? String(e.relation) : undefined,
              }))}
            />
          ) : null}
          {nodes.length > 0 ? (
            <div className="overflow-x-auto rounded-card border border-line-subtle bg-surface">
              <table className="w-full border-collapse text-left text-[12px]">
                <thead>
                  <tr className="border-b border-line-subtle bg-elevated text-[11px] uppercase text-ink-muted">
                    <th className="px-3 py-2">Node ID</th>
                    <th className="px-3 py-2">Type</th>
                    <th className="px-3 py-2">Label / Summary</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line-subtle">
                  {nodes.slice(0, 100).map((n, idx) => (
                    <tr key={String(n.id ?? idx)}>
                      <td className="px-3 py-2 font-mono text-ink-primary">{String(n.id ?? idx)}</td>
                      <td className="px-3 py-2 font-mono text-ink-secondary">{String(n.type ?? n.kind ?? '—')}</td>
                      <td className="px-3 py-2 text-ink-secondary">{String(n.label ?? n.title ?? n.summary ?? '—')}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <details className="rounded-card border border-line-subtle bg-surface p-4">
              <summary className="cursor-pointer font-mono text-[12px] text-ink-secondary">Inspect raw graph payload</summary>
              <pre className="mt-2 overflow-auto font-mono text-[11px]">{JSON.stringify(graphQuery.data, null, 2)}</pre>
            </details>
          )}
        </div>
      )}
    </div>
  );
}

export function EvidenceContradictionsAndIntegrityPage({ mode }: { mode: 'contradictions' | 'integrity' }) {
  const { auditId, audit, isLoading, error } = useActiveAudit(null, 50);

  const reportQuery = useQuery({
    queryKey: ['evidence', mode, auditId],
    queryFn: () => api.get<Record<string, unknown>>(`/analyses/${auditId}/report`),
    enabled: Boolean(auditId),
    retry: false,
  });

  if (isLoading || reportQuery.isLoading) return <LoadingSkeleton rows={4} />;
  if (error) return <ErrorState error={error} />;
  if (reportQuery.error) return <ErrorState error={reportQuery.error} onRetry={() => void reportQuery.refetch()} />;

  const payload =
    mode === 'contradictions'
      ? reportQuery.data?.contradiction_report ?? reportQuery.data?.contradicting_evidence_refs
      : reportQuery.data?.integrity_repairs_log ?? reportQuery.data?.evidence_integrity;

  const items = Array.isArray(payload) ? payload : null;

  return (
    <div className="space-y-4">
      <PageHeader
        title={mode === 'contradictions' ? 'Evidence Contradictions' : 'Evidence Integrity & Repairs'}
        description={
          audit
            ? `${mode === 'contradictions' ? 'Conflicting evidence signals' : 'Hash verification and integrity repair records'} for ${audit.domain} (${audit.analysis_id}).`
            : 'Explicit evidence integrity diagnostics.'
        }
      />
      {!payload || (items && items.length === 0) ? (
        <EmptyState
          title={mode === 'contradictions' ? 'No contradictions recorded' : 'No integrity repairs recorded'}
          description="Backend returned no entries for the selected audit."
        />
      ) : items ? (
        <ul className="divide-y divide-line-subtle rounded-card border border-line-subtle bg-surface">
          {items.map((item, idx) => (
            <li key={idx} className="px-4 py-3 text-[13px] text-ink-secondary">
              {typeof item === 'string' ? item : JSON.stringify(item)}
            </li>
          ))}
        </ul>
      ) : (
        <pre className="overflow-auto rounded-card border border-line-subtle bg-surface p-5 font-mono text-[12px]">
          {JSON.stringify(payload, null, 2)}
        </pre>
      )}
    </div>
  );
}

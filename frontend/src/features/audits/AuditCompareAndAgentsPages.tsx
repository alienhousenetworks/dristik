import { useQuery } from '@tanstack/react-query';
import { AlertTriangle } from 'lucide-react';
import { api } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { DivergingDeltaChart, NodeEdgeGraphView } from '@/components/charts/Charts';
import { useActiveAudit } from '@/lib/useActiveAudit';
import { FormattedData } from '@/components/data/DataView';

function StructuredRecordGrid({ data }: { data: Record<string, unknown> }) {
  const entries = Object.entries(data);
  if (entries.length === 0) {
    return <EmptyState title="Empty payload" description="Backend returned an empty object." />;
  }
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-3">
        {entries
          .filter(([, v]) => v === null || typeof v !== 'object')
          .map(([k, v]) => (
            <div key={k} className="rounded-card border border-line-subtle bg-surface p-3.5">
              <div className="font-mono text-[11px] uppercase text-ink-muted">{k}</div>
              <div className="mt-1 font-mono text-[13px] font-medium text-ink-primary">
                {v === null || v === undefined ? '—' : String(v)}
              </div>
            </div>
          ))}
      </div>
      {entries
        .filter(([, v]) => v !== null && typeof v === 'object')
        .map(([k, v]) => (
          <details key={k} open className="rounded-card border border-line-subtle bg-surface p-4">
            <summary className="cursor-pointer font-mono text-[12px] font-semibold uppercase text-ink-secondary">
              {k} {Array.isArray(v) ? `(${v.length})` : ''}
            </summary>
            {Array.isArray(v) && v.length > 0 && typeof v[0] === 'object' && v[0] !== null ? (
              <div className="mt-3 overflow-x-auto">
                <table className="w-full border-collapse text-left text-[12px]">
                  <thead>
                    <tr className="border-b border-line-subtle text-[12px] text-ink-muted">
                      {Object.keys(v[0] as Record<string, unknown>)
                        .slice(0, 6)
                        .map((col) => (
                          <th key={col} className="px-2 py-1.5 font-mono">
                            {col}
                          </th>
                        ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-line-subtle">
                    {(v as Array<Record<string, unknown>>).slice(0, 50).map((row, idx) => (
                      <tr key={idx}>
                        {Object.keys(v[0] as Record<string, unknown>)
                          .slice(0, 6)
                          .map((col) => (
                            <td key={col} className="px-2 py-1.5 font-mono text-ink-secondary">
                              {row[col] === null || row[col] === undefined
                                ? '—'
                                : typeof row[col] === 'object'
                                  ? JSON.stringify(row[col])
                                  : String(row[col])}
                            </td>
                          ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <FormattedData data={v} className="mt-2" />
            )}
          </details>
        ))}
    </div>
  );
}

export function AuditComparePage() {
  const { auditId: selectedId, isLoading, error } = useActiveAudit(null, 50);

  const compareQuery = useQuery({
    queryKey: ['audits', 'comparison', selectedId],
    queryFn: () => api.get<Record<string, unknown>>(`/audits/${selectedId}/comparison`),
    enabled: Boolean(selectedId),
    retry: false,
  });

  if (isLoading) return <LoadingSkeleton rows={5} />;
  if (error) return <ErrorState error={error} />;

  return (
    <div className="space-y-5">
      <PageHeader
        title="Compare Audit Runs"
        description="Side-by-side score deltas and finding changes with formula_version transparency."
        actions={
          null
        }
      />

      <div className="flex items-center gap-2 rounded-card border border-[var(--sev-high)]/30 bg-[var(--sev-high-bg)] px-4 py-2.5 text-[12px] text-[var(--sev-high)]">
        <AlertTriangle className="h-4 w-4 shrink-0" />
        <span>Always verify matching formula_version before treating score deltas as directly comparable.</span>
      </div>

      {compareQuery.isLoading ? (
        <LoadingSkeleton rows={4} />
      ) : compareQuery.error ? (
        <ErrorState error={compareQuery.error} onRetry={() => void compareQuery.refetch()} />
      ) : compareQuery.data ? (
        <div className="space-y-4">
          {(() => {
            const deltas = Object.entries(compareQuery.data)
              .filter(([k, v]) => typeof v === 'number' && Number.isFinite(v) && /delta|diff|change/i.test(k))
              .map(([k, v]) => ({ name: k.replace(/_/g, ' '), delta: Math.round((v as number) * 10) / 10 }));
            return deltas.length > 0 ? (
              <section className="rounded-card border border-line-subtle bg-surface p-5">
                <h2 className="mb-3 text-[15px] font-semibold text-ink-primary">Score & Metric Deltas</h2>
                <DivergingDeltaChart data={deltas} />
              </section>
            ) : null;
          })()}
          <StructuredRecordGrid data={compareQuery.data} />
        </div>
      ) : (
        <EmptyState title="No comparison data" description="Select an audit with a previous run for the same domain." />
      )}
    </div>
  );
}

export function AgentOrchestrationPage() {
  const { auditId, audit, isLoading, error } = useActiveAudit(null, 50);

  const graphQuery = useQuery({
    queryKey: ['agents', 'graph', auditId],
    queryFn: () => api.get<Record<string, unknown>>(`/analyses/${auditId}/graph`),
    enabled: Boolean(auditId),
    retry: false,
  });

  if (isLoading || graphQuery.isLoading) return <LoadingSkeleton rows={5} />;
  if (error) return <ErrorState error={error} />;

  return (
    <div className="space-y-4">
      <PageHeader
        title="Orchestration Topology"
        description={
          audit
            ? `Stages, pillar waves, and agent dependencies for ${audit.domain} (${audit.analysis_id}).`
            : 'Stages, pillar waves, and agent dependencies returned by GET /analyses/{id}/graph.'
        }
      />
      {graphQuery.error ? (
        <ErrorState error={graphQuery.error} onRetry={() => void graphQuery.refetch()} />
      ) : graphQuery.data ? (
        <div className="space-y-4">
          {(() => {
            const rawNodes = graphQuery.data.nodes;
            const nodeList = (
              Array.isArray(rawNodes)
                ? rawNodes
                : rawNodes && typeof rawNodes === 'object'
                  ? Object.values(rawNodes as Record<string, unknown>)
                  : []
            ) as Array<Record<string, unknown>>;
            if (nodeList.length === 0) return null;
            const nodes = nodeList.map((n, i) => ({
              id: String(n.id ?? n.agent_id ?? i),
              label: String(n.label ?? n.name ?? n.id ?? `Node ${i + 1}`),
              type: String(n.stage ?? n.wave ?? n.type ?? 'agent'),
            }));
            const edges = Array.isArray(graphQuery.data.edges)
              ? (graphQuery.data.edges as Array<Record<string, unknown>>).map((e) => ({
                  source: String(e.source ?? e.from ?? ''),
                  target: String(e.target ?? e.to ?? ''),
                  relation: e.relation ? String(e.relation) : undefined,
                }))
              : nodeList.flatMap((n, i) => {
                  const target = String(n.id ?? n.agent_id ?? i);
                  const deps = Array.isArray(n.dependencies) ? n.dependencies : [];
                  return deps.map((dep) => ({ source: String(dep), target }));
                });
            return <NodeEdgeGraphView nodes={nodes} edges={edges} />;
          })()}
          <StructuredRecordGrid data={graphQuery.data} />
        </div>
      ) : (
        <EmptyState title="No orchestration graph" description="Backend returned no graph nodes for this audit." />
      )}
    </div>
  );
}

export function AgentVerificationPage() {
  const { auditId, audit, isLoading, error } = useActiveAudit(null, 50);

  const findingsQuery = useQuery({
    queryKey: ['agents', 'verification-findings', auditId],
    queryFn: () =>
      api.get<Array<{ finding_id?: string; title: string; adversarial_reviewed?: boolean; held_from_executive?: boolean }>>(
        `/analyses/${auditId}/findings`,
      ),
    enabled: Boolean(auditId),
    retry: false,
  });

  if (isLoading || findingsQuery.isLoading) return <LoadingSkeleton rows={4} />;
  if (error) return <ErrorState error={error} />;
  if (findingsQuery.error) return <ErrorState error={findingsQuery.error} onRetry={() => void findingsQuery.refetch()} />;

  const reviewed = (findingsQuery.data ?? []).filter(
    (f) => f.adversarial_reviewed || f.held_from_executive,
  );

  return (
    <div className="space-y-4">
      <PageHeader
        title="Adversarial Verification Outcomes"
        description={
          audit
            ? `Findings explicitly reviewed, demoted, or held for ${audit.domain} (${audit.analysis_id}).`
            : 'Findings explicitly reviewed, demoted, or held from executive summary by governance verification.'
        }
      />
      {reviewed.length === 0 ? (
        <EmptyState
          title="No adversarial verification dispositions recorded"
          description="Findings without an explicit adversarial_reviewed flag are never assumed verified."
        />
      ) : (
        <ul className="divide-y divide-line-subtle rounded-card border border-line-subtle bg-surface">
          {reviewed.map((f, idx) => (
            <li key={f.finding_id ?? idx} className="flex items-center justify-between gap-2 px-4 py-3 text-[13px]">
              <span className="font-medium text-ink-primary">{f.title}</span>
              <span className="font-mono text-[11px] text-ink-secondary">
                {f.held_from_executive ? 'HELD_FROM_EXECUTIVE' : 'ADVERSARIAL_REVIEWED'}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

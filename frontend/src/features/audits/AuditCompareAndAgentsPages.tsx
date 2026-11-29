import { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { AlertTriangle } from 'lucide-react';
import { api } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { NotMeasured } from '@/components/trust/NotMeasured';
import { useAnalysesList } from '@/features/dashboard/api';

export function AuditComparePage() {
  const analysesQuery = useAnalysesList(50);
  const analyses = useMemo(() => analysesQuery.data ?? [], [analysesQuery.data]);
  const [baseId, setBaseId] = useState<string>('');

  const selectedId = baseId || analyses[0]?.analysis_id || null;

  const compareQuery = useQuery({
    queryKey: ['audits', 'comparison', selectedId],
    queryFn: () => api.get<Record<string, unknown>>(`/audits/${selectedId}/comparison`),
    enabled: Boolean(selectedId),
    retry: false,
  });

  if (analysesQuery.isLoading) return <LoadingSkeleton rows={5} />;

  return (
    <div className="space-y-5">
      <PageHeader
        title="Compare Audit Runs"
        description="Side-by-side score deltas and finding changes with formula_version transparency."
        actions={
          analyses.length > 0 ? (
            <select
              aria-label="Select target audit to compare"
              value={selectedId ?? ''}
              onChange={(e) => setBaseId(e.target.value)}
              className="rounded-control border border-line-subtle bg-surface px-3 py-1.5 font-mono text-[12px]"
            >
              {analyses.map((a) => (
                <option key={a.analysis_id} value={a.analysis_id}>
                  {a.domain} · {a.analysis_id.slice(0, 8)}
                </option>
              ))}
            </select>
          ) : null
        }
      />

      <div className="flex items-center gap-2 rounded-card border border-[var(--sev-high)]/30 bg-[var(--sev-high-bg)] px-4 py-2.5 text-[12px] text-[var(--sev-high)]">
        <AlertTriangle className="h-4 w-4 shrink-0" />
        <span>Always verify matching formula_version before treating score deltas as directly comparable.</span>
      </div>

      {compareQuery.isLoading ? (
        <LoadingSkeleton rows={4} />
      ) : compareQuery.error ? (
        <NotMeasured
          status="DATA_UNAVAILABLE"
          reason="No baseline audit comparison available for the selected run."
        />
      ) : (
        <pre className="overflow-auto rounded-card border border-line-subtle bg-surface p-5 font-mono text-[12px]">
          {JSON.stringify(compareQuery.data, null, 2)}
        </pre>
      )}
    </div>
  );
}

export function AgentOrchestrationPage() {
  const analysesQuery = useAnalysesList(20);
  const latest = (analysesQuery.data ?? [])[0] ?? null;

  const graphQuery = useQuery({
    queryKey: ['agents', 'graph', latest?.analysis_id],
    queryFn: () => api.get<Record<string, unknown>>(`/analyses/${latest?.analysis_id}/graph`),
    enabled: Boolean(latest?.analysis_id),
    retry: false,
  });

  if (analysesQuery.isLoading || graphQuery.isLoading) return <LoadingSkeleton rows={5} />;

  return (
    <div className="space-y-4">
      <PageHeader
        title="Orchestration Topology (Read-Only)"
        description="Stages, pillar waves, and agent dependencies returned by GET /analyses/{id}/graph."
      />
      {graphQuery.error || !graphQuery.data ? (
        <NotMeasured reason="Orchestration DAG is not available for the latest audit." />
      ) : (
        <pre className="overflow-auto rounded-card border border-line-subtle bg-surface p-5 font-mono text-[12px]">
          {JSON.stringify(graphQuery.data, null, 2)}
        </pre>
      )}
    </div>
  );
}

export function AgentVerificationPage() {
  const analysesQuery = useAnalysesList(20);
  const latest = (analysesQuery.data ?? []).find((a) => String(a.status).toLowerCase() === 'completed') ?? null;

  const findingsQuery = useQuery({
    queryKey: ['agents', 'verification-findings', latest?.analysis_id],
    queryFn: () =>
      api.get<Array<{ finding_id?: string; title: string; adversarial_reviewed?: boolean; held_from_executive?: boolean }>>(
        `/analyses/${latest?.analysis_id}/findings`,
      ),
    enabled: Boolean(latest?.analysis_id),
    retry: false,
  });

  if (analysesQuery.isLoading || findingsQuery.isLoading) return <LoadingSkeleton rows={4} />;
  if (findingsQuery.error) return <ErrorState error={findingsQuery.error} />;

  const reviewed = (findingsQuery.data ?? []).filter(
    (f) => f.adversarial_reviewed || f.held_from_executive,
  );

  return (
    <div className="space-y-4">
      <PageHeader
        title="Adversarial Verification Outcomes"
        description="Findings explicitly reviewed, demoted, or held from executive summary by governance verification."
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

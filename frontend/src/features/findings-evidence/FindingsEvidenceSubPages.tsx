import { useQuery } from '@tanstack/react-query';
import { api } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, LoadingSkeleton } from '@/components/states/DataStates';
import { NotMeasured } from '@/components/trust/NotMeasured';
import { ProvenanceBadge } from '@/components/trust/ProvenanceBadge';
import { useAnalysesList } from '@/features/dashboard/api';

export function FindingsVerificationPage() {
  const analysesQuery = useAnalysesList(20);
  const latest = (analysesQuery.data ?? []).find((a) => String(a.status).toLowerCase() === 'completed') ?? null;

  const findingsQuery = useQuery({
    queryKey: ['findings', 'verification-funnel', latest?.analysis_id],
    queryFn: () =>
      api.get<Array<{ verification_status?: string | null }>>(`/analyses/${latest?.analysis_id}/findings`),
    enabled: Boolean(latest?.analysis_id),
    retry: false,
  });

  if (analysesQuery.isLoading || findingsQuery.isLoading) return <LoadingSkeleton rows={4} />;

  const counts = new Map<string, number>();
  for (const f of findingsQuery.data ?? []) {
    const key = String(f.verification_status ?? 'UNSPECIFIED');
    counts.set(key, (counts.get(key) ?? 0) + 1);
  }

  return (
    <div className="space-y-4">
      <PageHeader
        title="Findings Verification Funnel"
        description="Exact counts by verification_status — never converted to percentages without a backend denominator."
      />
      {counts.size === 0 ? (
        <EmptyState title="No verification records" description="Run an audit to populate verification states." />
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
  const analysesQuery = useAnalysesList(20);
  const latest = (analysesQuery.data ?? []).find((a) => String(a.status).toLowerCase() === 'completed') ?? null;

  const reportQuery = useQuery({
    queryKey: ['findings', 'hypotheses', latest?.analysis_id],
    queryFn: () =>
      api.get<{ exploratory_hypotheses?: Array<{ title?: string; description?: string; confidence?: number }> }>(
        `/analyses/${latest?.analysis_id}/report`,
      ),
    enabled: Boolean(latest?.analysis_id),
    retry: false,
  });

  if (analysesQuery.isLoading || reportQuery.isLoading) return <LoadingSkeleton rows={4} />;

  const list = reportQuery.data?.exploratory_hypotheses ?? [];

  return (
    <div className="space-y-4">
      <PageHeader
        title="Exploratory Hypotheses"
        description="Unverified hypotheses kept strictly separate from confirmed findings."
      />
      {list.length === 0 ? (
        <EmptyState
          title="No exploratory hypotheses"
          description="When agents generate exploratory hypotheses, they appear here with a Hypothesis badge."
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
  const analysesQuery = useAnalysesList(20);
  const latest = (analysesQuery.data ?? []).find((a) => String(a.status).toLowerCase() === 'completed') ?? null;

  const graphQuery = useQuery({
    queryKey: ['evidence', 'graph', latest?.analysis_id],
    queryFn: () => api.get<Record<string, unknown>>(`/analyses/${latest?.analysis_id}/evidence-graph`),
    enabled: Boolean(latest?.analysis_id),
    retry: false,
  });

  if (analysesQuery.isLoading || graphQuery.isLoading) return <LoadingSkeleton rows={5} />;

  return (
    <div className="space-y-4">
      <PageHeader
        title="Evidence Lineage Graph (Accessible Table/JSON View)"
        description="Cryptographic Evidence ↔ Claim ↔ Finding ↔ Score graph from GET /analyses/{id}/evidence-graph."
      />
      {graphQuery.error || !graphQuery.data ? (
        <NotMeasured reason="Evidence Graph not yet generated for the latest completed audit." />
      ) : (
        <pre className="overflow-auto rounded-card border border-line-subtle bg-surface p-5 font-mono text-[12px]">
          {JSON.stringify(graphQuery.data, null, 2)}
        </pre>
      )}
    </div>
  );
}

export function EvidenceContradictionsAndIntegrityPage({ mode }: { mode: 'contradictions' | 'integrity' }) {
  const analysesQuery = useAnalysesList(20);
  const latest = (analysesQuery.data ?? []).find((a) => String(a.status).toLowerCase() === 'completed') ?? null;

  const reportQuery = useQuery({
    queryKey: ['evidence', mode, latest?.analysis_id],
    queryFn: () => api.get<Record<string, unknown>>(`/analyses/${latest?.analysis_id}/report`),
    enabled: Boolean(latest?.analysis_id),
    retry: false,
  });

  if (analysesQuery.isLoading || reportQuery.isLoading) return <LoadingSkeleton rows={4} />;

  const payload =
    mode === 'contradictions'
      ? reportQuery.data?.contradiction_report ?? reportQuery.data?.contradicting_evidence_refs
      : reportQuery.data?.integrity_repairs_log ?? reportQuery.data?.evidence_integrity;

  return (
    <div className="space-y-4">
      <PageHeader
        title={mode === 'contradictions' ? 'Evidence Contradictions' : 'Evidence Integrity & Repairs'}
        description={
          mode === 'contradictions'
            ? 'Conflicting evidence signals surfaced explicitly without hiding uncertainty.'
            : 'Hash verification and integrity repair records — failures are never silently masked.'
        }
      />
      {!payload ? (
        <EmptyState
          title={mode === 'contradictions' ? 'No contradictions detected' : 'No integrity repairs recorded'}
          description="Any conflicting evidence or integrity checks returned by the backend appear here."
        />
      ) : (
        <pre className="overflow-auto rounded-card border border-line-subtle bg-surface p-5 font-mono text-[12px]">
          {JSON.stringify(payload, null, 2)}
        </pre>
      )}
    </div>
  );
}

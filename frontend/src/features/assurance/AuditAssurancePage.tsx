import { useQuery } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { getAuditAssurance, getAuditScorecard } from '@/api/enterpriseAudit';
import { LoadingSkeleton } from '@/components/states/DataStates';

export function AuditAssurancePage() {
  const { id } = useParams<{ id: string }>();
  const auditId = id ?? '';

  const assurance = useQuery({
    queryKey: ['audit-assurance', auditId],
    queryFn: () => getAuditAssurance(auditId),
    enabled: Boolean(auditId),
  });

  const scorecard = useQuery({
    queryKey: ['audit-scorecard', auditId],
    queryFn: () => getAuditScorecard(auditId),
    enabled: Boolean(auditId),
  });

  if (!auditId) {
    return <div className="p-6 text-[13px] text-ink-secondary">Select an audit to inspect assurance gates and coverage.</div>;
  }
  if (assurance.isLoading) return <LoadingSkeleton />;
  if (assurance.error || !assurance.data) {
    return <div className="p-6 text-[13px] text-red-600">Unable to load audit assurance data.</div>;
  }

  const d = assurance.data;
  const gates = [
    { label: 'Gate 1: Data Integrity', gate: d.three_stage_gates.gate_1_data_integrity },
    { label: 'Gate 2: Analytical Completeness', gate: d.three_stage_gates.gate_2_analytical_completeness },
    { label: 'Gate 3: Publication Quality', gate: d.three_stage_gates.gate_3_publication_quality },
  ];

  return (
    <div className="space-y-6 p-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-[20px] font-semibold text-ink-primary">Audit Assurance & Governance</h1>
          <p className="text-[13px] text-ink-secondary">
            Methodology {d.methodology_version} · Certification: {d.certification_status} · Publication: {d.publication_status}
          </p>
        </div>
        <span className="rounded-control border border-border-subtle px-3 py-1.5 font-mono text-[12px]">
          {d.is_valid ? 'ALL HARD GATES PASSED' : `${d.failed_checks.length} GATE FAILURE(S)`}
        </span>
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
        {gates.map(({ label, gate }) => (
          <div key={label} className="rounded-card border border-border-subtle bg-surface-card p-4">
            <div className="text-[12px] text-ink-muted">{label}</div>
            <div className="mt-1 font-mono text-[16px] font-semibold text-ink-primary">{gate.status}</div>
          </div>
        ))}
      </div>

      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <div className="rounded-card border border-border-subtle bg-surface-card p-4">
          <div className="text-[11px] uppercase text-ink-muted">Discovered URLs</div>
          <div className="mt-1 font-mono text-[18px] font-semibold">{d.coverage.discovered_urls}</div>
        </div>
        <div className="rounded-card border border-border-subtle bg-surface-card p-4">
          <div className="text-[11px] uppercase text-ink-muted">Crawled URLs</div>
          <div className="mt-1 font-mono text-[18px] font-semibold">{d.coverage.crawled_urls}</div>
        </div>
        <div className="rounded-card border border-border-subtle bg-surface-card p-4">
          <div className="text-[11px] uppercase text-ink-muted">Analyzed URLs</div>
          <div className="mt-1 font-mono text-[18px] font-semibold">{d.coverage.analyzed_urls}</div>
        </div>
        <div className="rounded-card border border-border-subtle bg-surface-card p-4">
          <div className="text-[11px] uppercase text-ink-muted">Unavailable Connectors</div>
          <div className="mt-1 font-mono text-[18px] font-semibold">{d.unavailable_connectors.length}</div>
        </div>
      </div>

      {scorecard.data && (
        <div className="rounded-card border border-border-subtle bg-surface-card p-4 text-[12px] text-ink-secondary">
          <span className="font-semibold text-ink-primary">Canonical Scorecard Connected: </span>
          {String(scorecard.data.scoring_version ?? d.methodology_version)}
        </div>
      )}

      {d.failure_reasons.length > 0 && (
        <div className="rounded-card border border-red-200 bg-red-50/40 p-4 space-y-1">
          <div className="text-[12px] font-semibold text-red-700">Unresolved Gate Failures</div>
          {d.failure_reasons.map((r, i) => (
            <div key={i} className="text-[12px] text-red-700">• {r}</div>
          ))}
        </div>
      )}
    </div>
  );
}

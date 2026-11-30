import { useQuery } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { getAuditRootCauses } from '@/api/enterpriseAudit';
import { LoadingSkeleton } from '@/components/states/DataStates';

export function RootCauseExplorerPage() {
  const { id } = useParams<{ id: string }>();
  const auditId = id ?? '';

  const { data, isLoading, error } = useQuery({
    queryKey: ['audit-root-causes', auditId],
    queryFn: () => getAuditRootCauses(auditId),
    enabled: Boolean(auditId),
  });

  if (!auditId) {
    return <div className="p-6 text-[13px] text-ink-secondary">Select an audit to inspect its root-cause register.</div>;
  }
  if (isLoading) return <LoadingSkeleton />;
  if (error || !data) {
    return <div className="p-6 text-[13px] text-red-600">Unable to load root-cause register for this audit.</div>;
  }

  return (
    <div className="space-y-6 p-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-[20px] font-semibold text-ink-primary">Root-Cause Explorer</h1>
          <p className="text-[13px] text-ink-secondary">
            Canonical underlying defects consolidated across SEO, GEO, AEO, and CRO without double-counting.
          </p>
        </div>
        <div className="flex gap-3 text-[12px]">
          <span className="rounded-control border border-border-subtle px-3 py-1.5 font-mono">
            {data.total_root_causes} Root Causes
          </span>
          <span className="rounded-control border border-border-subtle px-3 py-1.5 font-mono">
            {data.cross_pillar_count} Cross-Pillar
          </span>
        </div>
      </div>

      <div className="space-y-4">
        {data.root_causes.map((rc) => (
          <div key={rc.root_cause_id} className="rounded-card border border-border-subtle bg-surface-card p-5 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <span className="font-mono text-[11px] uppercase text-ink-muted">{rc.root_cause_id}</span>
                <span className="rounded bg-surface-subtle px-2 py-0.5 text-[11px] font-semibold">{rc.severity}</span>
                <span className="text-[11px] text-ink-muted">Confidence: {Math.round(rc.confidence * 100)}%</span>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {rc.impacted_pillars.map((p) => (
                  <span key={p} className="rounded-full border border-border-subtle px-2 py-0.5 text-[11px] font-medium">
                    {p}
                  </span>
                ))}
              </div>
            </div>
            <h2 className="text-[15px] font-semibold text-ink-primary">{rc.title}</h2>
            {rc.description && <p className="text-[13px] text-ink-secondary">{rc.description}</p>}
            <div className="text-[12px] text-ink-muted">
              Affected URLs ({rc.affected_urls.length}): {rc.affected_urls.slice(0, 5).join(', ') || 'Site-wide'}
            </div>
            {rc.impacts.length > 0 && (
              <div className="border-t border-border-subtle pt-3 space-y-1.5">
                <div className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
                  Pillar Impacts ({rc.impacts.length})
                </div>
                {rc.impacts.map((imp, idx) => (
                  <div key={imp.impact_id ?? idx} className="text-[12px] text-ink-secondary">
                    <span className="font-mono text-[11px] text-ink-muted mr-2">{imp.impact_id ?? `IMP_${idx + 1}`}</span>
                    <span className="font-medium text-ink-primary mr-1">[{imp.category ?? imp.discipline}]</span>
                    {imp.consequence ?? imp.title}
                  </div>
                ))}
              </div>
            )}
            {rc.recommendation && (
              <div className="rounded bg-surface-subtle p-3 text-[12px] text-ink-primary">
                <span className="font-semibold">Recommended Fix: </span>
                {rc.recommendation}
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}

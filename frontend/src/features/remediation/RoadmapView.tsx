import { useQuery } from '@tanstack/react-query';
import { api } from '@/api/client';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';

interface RoadmapItem {
  timeframe?: string;
  title: string;
  description?: string;
  impact?: string;
  effort?: string;
  category?: string;
  related_finding_id?: string | null;
  owner_role?: string | null;
  estimated_hours?: string | null;
  verification_step?: string | null;
  priority_badge?: string | null;
}

interface RoadmapReport {
  roadmap_7_days?: RoadmapItem[];
  roadmap_30_days?: RoadmapItem[];
  roadmap_90_days?: RoadmapItem[];
}

const LANES: Array<{ key: keyof RoadmapReport; label: string }> = [
  { key: 'roadmap_7_days', label: 'Next 7 days' },
  { key: 'roadmap_30_days', label: 'Next 30 days' },
  { key: 'roadmap_90_days', label: 'Next 90 days' },
];

/** 7/30/90-day action roadmap from the sealed audit report (`roadmap_*_days`). */
export function RoadmapView({ auditId }: { auditId: string | null }) {
  const q = useQuery({
    queryKey: ['remediation', 'roadmap', auditId],
    queryFn: () => api.get<RoadmapReport>(`/analyses/${auditId}/report`),
    enabled: Boolean(auditId),
    retry: false,
  });

  if (!auditId) return <EmptyState title="No audit selected" description="Select an audit to see its roadmap." />;
  if (q.isLoading) return <LoadingSkeleton rows={4} />;
  if (q.error) return <ErrorState error={q.error} onRetry={() => void q.refetch()} />;

  const total = LANES.reduce((n, l) => n + (q.data?.[l.key]?.length ?? 0), 0);
  if (total === 0) {
    return (
      <EmptyState
        title="Report contains no roadmap items"
        description="roadmap_7_days, roadmap_30_days and roadmap_90_days are all empty in the sealed report for this audit."
      />
    );
  }

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
      {LANES.map(({ key, label }) => {
        const items = q.data?.[key] ?? [];
        return (
          <section key={key} className="space-y-2">
            <h3 className="text-[13px] font-semibold text-ink-primary">
              {label} <span className="font-mono text-ink-muted">({items.length})</span>
            </h3>
            {items.length === 0 ? (
              <p className="rounded-card border border-line-subtle bg-surface p-3 text-[12px] text-ink-muted">
                No items returned for this horizon.
              </p>
            ) : (
              items.map((it, i) => (
                <article key={`${it.title}-${i}`} className="space-y-1.5 rounded-card border border-line-subtle bg-surface p-3">
                  <div className="flex items-start justify-between gap-2">
                    <div className="text-[13px] font-medium text-ink-primary">{it.title}</div>
                    {it.priority_badge ? (
                      <span className="rounded bg-accent-soft px-1.5 py-0.5 font-mono text-[10px] text-accent">
                        {it.priority_badge}
                      </span>
                    ) : null}
                  </div>
                  {it.description ? <p className="text-[12px] text-ink-secondary">{it.description}</p> : null}
                  <div className="flex flex-wrap gap-x-3 gap-y-1 font-mono text-[11px] text-ink-muted">
                    {it.impact ? <span>impact: {it.impact}</span> : null}
                    {it.effort ? <span>effort: {it.effort}</span> : null}
                    {it.estimated_hours ? <span>{it.estimated_hours}</span> : null}
                    {it.owner_role ? <span>owner: {it.owner_role}</span> : null}
                    {it.category ? <span>{it.category}</span> : null}
                  </div>
                  {it.verification_step ? (
                    <p className="text-[11px] text-ink-secondary">Verify: {it.verification_step}</p>
                  ) : null}
                </article>
              ))
            )}
          </section>
        );
      })}
    </div>
  );
}

import { useQuery } from '@tanstack/react-query';
import { api } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { NotMeasured } from '@/components/trust/NotMeasured';

interface CompetitorRecord {
  id?: string;
  domain: string;
  status?: 'confirmed' | 'suggested' | 'rejected' | string;
  rationale?: string | null;
}

export function CompetitorsWorkspacePage() {
  const query = useQuery({
    queryKey: ['competitors', 'list'],
    queryFn: () => api.get<CompetitorRecord[] | { competitors?: CompetitorRecord[] }>('/intelligence/competitors'),
    retry: false,
  });

  if (query.isLoading) return <LoadingSkeleton rows={5} />;
  if (query.error) return <ErrorState error={query.error} onRetry={() => void query.refetch()} />;

  const items = Array.isArray(query.data) ? query.data : query.data?.competitors ?? [];

  return (
    <div className="space-y-5">
      <PageHeader
        title="Competitor Intelligence"
        description="Confirmed, suggested, and rejected rivals with transparent measurement coverage — unmeasured dimensions are never zero-filled."
      />
      {items.length === 0 ? (
        <EmptyState
          title="No competitors configured"
          description="Add rival domains in the New Audit Wizard or Competitor onboarding to unlock SEO parity, keyword gaps, and buyer-query bakeoffs."
        />
      ) : (
        <div className="overflow-x-auto rounded-card border border-line-subtle bg-surface">
          <table className="w-full border-collapse text-left text-[13px]">
            <thead>
              <tr className="border-b border-line-subtle bg-elevated text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
                <th className="px-[var(--cell-px)] py-2.5">Domain</th>
                <th className="px-[var(--cell-px)] py-2.5">Status</th>
                <th className="px-[var(--cell-px)] py-2.5">Rationale</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line-subtle">
              {items.map((c, idx) => (
                <tr key={c.id ?? c.domain ?? idx} className="h-[var(--row-height)]">
                  <td className="px-[var(--cell-px)] font-mono font-medium text-ink-primary">{c.domain}</td>
                  <td className="px-[var(--cell-px)] font-mono text-[12px] text-ink-secondary">
                    {c.status ?? 'confirmed'}
                  </td>
                  <td className="px-[var(--cell-px)] text-ink-secondary">{c.rationale ?? '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <NotMeasured
        status="NOT_MEASURED"
        reason="Competitive radar charts omit unmeasured dimensions rather than substituting 0."
      />
    </div>
  );
}

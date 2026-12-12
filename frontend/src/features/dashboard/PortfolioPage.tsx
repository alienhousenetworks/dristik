import { useMemo } from 'react';
import { Link } from '@/lib/projectRouting';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { DivergingDeltaChart, HorizontalScoreBarChart } from '@/components/charts/Charts';
import { useAnalysesList } from './api';

export function PortfolioPage() {
  const query = useAnalysesList(100);

  const items = query.data;
  const domains = useMemo(() => {
    const byDomain = new Map<
      string,
      {
        domain: string;
        latest: NonNullable<typeof items>[number];
        previous: NonNullable<typeof items>[number] | null;
        runCount: number;
      }
    >();
    for (const run of items ?? []) {
      const existing = byDomain.get(run.domain);
      if (!existing) {
        byDomain.set(run.domain, { domain: run.domain, latest: run, previous: null, runCount: 1 });
      } else {
        if (!existing.previous) existing.previous = run;
        existing.runCount += 1;
      }
    }
    return Array.from(byDomain.values());
  }, [items]);

  if (query.isLoading) return <LoadingSkeleton rows={6} />;
  if (query.error) return <ErrorState error={query.error} onRetry={() => void query.refetch()} />;

  return (
    <div>
      <PageHeader
        title="Domain Portfolio"
        description="Compare domain health across loaded workspace audits without fabricating missing deltas."
        actions={
          <Link
            to="/audits/new"
            className="rounded-control bg-accent px-3.5 py-2 text-[13px] font-medium text-white hover:bg-accent-hover"
          >
            Audit Domain
          </Link>
        }
      />
      {domains.length === 0 ? (
        <EmptyState
          title="No audited domains"
          description="Run an audit to populate your workspace domain portfolio."
        />
      ) : (
        <div className="space-y-6">
          {domains.some((d) => typeof d.latest.score_overall === 'number') ? (
            <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
              <section className="rounded-card border border-line-subtle bg-surface p-5">
                <h2 className="mb-3 text-[15px] font-semibold text-ink-primary">Domain Health Ranking</h2>
                <HorizontalScoreBarChart
                  data={domains
                    .filter((d) => typeof d.latest.score_overall === 'number')
                    .map((d) => ({ name: d.domain, value: Math.round(d.latest.score_overall!) }))
                    .sort((a, b) => b.value - a.value)}
                />
              </section>
              {domains.some(
                (d) => typeof d.latest.score_overall === 'number' && typeof d.previous?.score_overall === 'number',
              ) ? (
                <section className="rounded-card border border-line-subtle bg-surface p-5">
                  <h2 className="mb-3 text-[15px] font-semibold text-ink-primary">Score Delta vs. Previous Run</h2>
                  <DivergingDeltaChart
                    data={domains
                      .filter(
                        (d) =>
                          typeof d.latest.score_overall === 'number' &&
                          typeof d.previous?.score_overall === 'number',
                      )
                      .map((d) => ({
                        name: d.domain,
                        delta: Math.round(d.latest.score_overall! - d.previous!.score_overall!),
                      }))}
                  />
                </section>
              ) : null}
            </div>
          ) : null}

          <div className="overflow-x-auto rounded-card border border-line-subtle bg-surface">
          <table className="w-full border-collapse text-left text-[13px]">
            <thead>
              <tr className="border-b border-line-subtle bg-elevated text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
                <th className="px-[var(--cell-px)] py-2.5">Domain</th>
                <th className="px-[var(--cell-px)] py-2.5">Latest Score</th>
                <th className="px-[var(--cell-px)] py-2.5">Delta vs Previous</th>
                <th className="px-[var(--cell-px)] py-2.5">Status</th>
                <th className="px-[var(--cell-px)] py-2.5">Audits</th>
                <th className="px-[var(--cell-px)] py-2.5 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line-subtle">
              {domains.map(({ domain, latest, previous, runCount }) => {
                const delta =
                  typeof latest.score_overall === 'number' &&
                  typeof previous?.score_overall === 'number'
                    ? Math.round(latest.score_overall - previous.score_overall)
                    : null;
                return (
                  <tr key={domain} className="h-[var(--row-height)] hover:bg-elevated/60">
                    <td className="px-[var(--cell-px)] font-medium text-ink-primary">{domain}</td>
                    <td className="tabular-nums px-[var(--cell-px)] font-mono">
                      {typeof latest.score_overall === 'number' ? Math.round(latest.score_overall) : 'Not measured'}
                    </td>
                    <td className="tabular-nums px-[var(--cell-px)] font-mono text-ink-secondary">
                      {delta === null ? 'No previous audit' : `${delta > 0 ? '+' : ''}${delta}`}
                    </td>
                    <td className="px-[var(--cell-px)] font-mono text-[12px] text-ink-secondary">
                      {latest.status}
                    </td>
                    <td className="tabular-nums px-[var(--cell-px)]">{runCount}</td>
                    <td className="px-[var(--cell-px)] text-right">
                      <Link
                        to={`/audits/${latest.analysis_id}/overview`}
                        className="font-medium text-accent hover:underline"
                      >
                        Open
                      </Link>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <div className="border-t border-line-subtle bg-elevated px-4 py-2 text-[11px] text-ink-muted">
            Loaded {domains.length} domains from {query.data?.length ?? 0} audits.
          </div>
        </div>
        </div>
      )}
    </div>
  );
}

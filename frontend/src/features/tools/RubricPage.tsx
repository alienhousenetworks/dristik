import { useQuery } from '@tanstack/react-query';
import { api } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';

export function RubricPage() {
  const query = useQuery({
    queryKey: ['meta', 'scoring-rubric'],
    queryFn: () => api.get<Record<string, unknown>>('/meta/scoring-rubric'),
  });

  if (query.isLoading) return <LoadingSkeleton rows={6} />;
  if (query.error) return <ErrorState error={query.error} onRetry={() => void query.refetch()} />;

  return (
    <div className="mx-auto max-w-report space-y-5">
      <PageHeader
        title="Scoring Methodology & Rubric"
        description="Live scoring methodology returned verbatim from GET /api/v1/meta/scoring-rubric."
      />
      <pre className="overflow-auto rounded-card border border-line-subtle bg-surface p-5 font-mono text-[12px] text-ink-primary">
        {JSON.stringify(query.data, null, 2)}
      </pre>
    </div>
  );
}

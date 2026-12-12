import { useQuery } from '@tanstack/react-query';
import { api } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { FormattedData } from '@/components/data/DataView';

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
        description="How each score is calculated, as the scoring engine applies it today."
      />
      <FormattedData data={query.data} />
    </div>
  );
}

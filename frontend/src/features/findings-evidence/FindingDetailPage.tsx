import { useQuery } from '@tanstack/react-query';
import { ArrowLeft } from 'lucide-react';
import { Link, useParams } from 'react-router-dom';
import { api } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import {
  FindingDetailContent,
  type ForensicFinding,
} from '@/components/drawers/FindingDetailContent';

export function FindingDetailPage() {
  const { id } = useParams<{ id: string }>();

  const query = useQuery({
    queryKey: ['findings', 'detail', id],
    queryFn: () => api.get<ForensicFinding>(`/findings/${id}`),
    enabled: Boolean(id),
  });

  if (query.isLoading) return <LoadingSkeleton rows={8} />;
  if (query.error) return <ErrorState error={query.error} onRetry={() => void query.refetch()} />;

  return (
    <div className="mx-auto max-w-4xl space-y-4">
      <Link
        to="/findings"
        className="inline-flex items-center gap-1 text-[12px] font-medium text-ink-secondary hover:text-accent"
      >
        <ArrowLeft className="h-3.5 w-3.5" />
        Back to Findings Explorer
      </Link>
      <PageHeader
        title="Finding Forensic Record"
        description="Complete 15-section evidence, algorithm trace, AI analysis, and workflow inspection."
      />
      {query.data ? <FindingDetailContent finding={query.data} /> : null}
    </div>
  );
}

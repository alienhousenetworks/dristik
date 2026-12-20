import { useQuery } from '@tanstack/react-query';
import { api } from '@/api/client';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import type { AnalysisSummary, ReportSummaryPayload } from '@/features/dashboard/api';
import { Link } from '@/lib/projectRouting';

/** The written summary of the selected audit, above its PDFs. */
export function ReportSummaryCard({ audit }: { audit: AnalysisSummary }) {
  const id = audit.analysis_id;
  const completed = String(audit.status).toLowerCase() === 'completed';
  const query = useQuery({
    queryKey: ['reports', 'workspace', id],
    queryFn: () => api.get<ReportSummaryPayload & { story_summary?: string | null }>(`/analyses/${id}/report`),
    enabled: completed,
    retry: false,
  });
  return (
    <section aria-label="Executive summary" className="space-y-3 rounded-card border border-line-subtle bg-surface p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-[15px] font-semibold text-ink-primary">Summary · {audit.domain}</h2>
          <p className="text-[12px] text-ink-muted">
            {audit.completed_at ? `Audited ${new Date(audit.completed_at).toLocaleDateString()}` : 'Not completed'}
            {typeof audit.page_count === 'number' ? ` · ${audit.page_count} pages` : ''}
          </p>
        </div>
        <div className="text-right">
          <div className="tabular-nums text-[22px] font-semibold text-ink-primary">
            {typeof audit.score_overall === 'number' ? `${Math.round(audit.score_overall)}/100` : 'Not measured'}
          </div>
          <div className="text-[12px] text-ink-muted">Overall score</div>
        </div>
      </div>
      {!completed ? (
        <p className="text-[13px] text-ink-secondary">The summary appears when this audit completes.</p>
      ) : query.isLoading ? (
        <LoadingSkeleton rows={2} />
      ) : query.error ? (
        <ErrorState error={query.error} onRetry={() => void query.refetch()} />
      ) : (
        <p className="whitespace-pre-line text-[14px] leading-relaxed text-ink-primary">
          {query.data?.story_summary || 'This audit has no written summary. Open the report for scores and findings.'}
        </p>
      )}
      {completed ? (
        <Link to={`/reports/${id}`} className="inline-block text-[13px] font-medium text-accent hover:underline">
          Read the full report
        </Link>
      ) : null}
    </section>
  );
}

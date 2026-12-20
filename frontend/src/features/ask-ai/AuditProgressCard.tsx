import { useQuery } from '@tanstack/react-query';
import { Loader2 } from 'lucide-react';
import { api } from '@/api/client';
import { auditStatusLabel } from '@/features/dashboard/api';
import { Link } from '@/lib/projectRouting';

const DONE = ['completed', 'failed', 'stopped', 'cancelled'];

const linkClass =
  'rounded-control border border-line-subtle bg-surface px-3 py-1.5 text-[12px] font-medium text-ink-primary hover:border-accent hover:text-accent';

/** Live progress of one audit inside the chat, with the next steps once it ends. */
export function AuditProgressCard({ analysisId }: { analysisId: string }) {
  const query = useQuery({
    queryKey: ['live-audit', 'status', analysisId],
    queryFn: () =>
      api.get<{ website_url?: string; status?: string; progress_percentage?: number | null; current_step?: string | null; error?: string | null }>(
        `/analyses/${analysisId}`,
      ),
    refetchInterval: (q) => (DONE.includes(String(q.state.data?.status ?? '').toLowerCase()) ? false : 5000),
  });
  const status = String(query.data?.status ?? '').toLowerCase();
  const progress = query.data?.progress_percentage;
  const done = DONE.includes(status);

  return (
    <div className="space-y-2 rounded-control border border-line-subtle bg-surface p-3" aria-live="polite">
      <div className="flex items-center justify-between gap-2 text-[12px]">
        <span className="inline-flex min-w-0 items-center gap-1.5 font-medium text-ink-primary">
          {!done && !query.error ? <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-accent" /> : null}
          <span className="truncate">{query.data?.website_url ?? 'Audit'}</span>
        </span>
        <span className="shrink-0 text-ink-muted">
          {query.error ? 'Status could not be loaded' : query.data ? auditStatusLabel(status) : 'Loading…'}
          {!done && typeof progress === 'number' ? ` · ${Math.round(progress)}%` : ''}
        </span>
      </div>
      {!done && typeof progress === 'number' ? (
        <div
          role="progressbar"
          aria-label="Audit progress"
          aria-valuenow={Math.round(progress)}
          aria-valuemin={0}
          aria-valuemax={100}
          className="h-1.5 overflow-hidden rounded-full bg-elevated"
        >
          <div className="h-full bg-accent transition-[width]" style={{ width: `${Math.min(100, Math.max(0, progress))}%` }} />
        </div>
      ) : null}
      {!done && query.data?.current_step ? <p className="text-[12px] text-ink-secondary">{query.data.current_step}</p> : null}
      {status === 'failed' && query.data?.error ? (
        <p className="text-[12px] text-[var(--sev-critical)]">{query.data.error}</p>
      ) : null}
      <div className="flex flex-wrap gap-1.5">
        {status === 'completed' ? (
          <>
            <Link to={`/reports/${analysisId}`} className={linkClass}>Open report</Link>
            <Link to={`/findings?audit=${analysisId}`} className={linkClass}>See problems</Link>
            <Link to={`/remediation?audit=${analysisId}`} className={linkClass}>Plan the fixes</Link>
          </>
        ) : (
          <Link to={`/execution/${analysisId}`} className={linkClass}>{done ? 'See what happened' : 'Watch it live'}</Link>
        )}
      </div>
    </div>
  );
}

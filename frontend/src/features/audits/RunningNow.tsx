import { Radio } from 'lucide-react';
import { auditStatusLabel, isRunningAudit, type AnalysisSummary } from '@/features/dashboard/api';
import { Link } from '@/lib/projectRouting';

/** Audits in progress, at the top of Audit mode, one click from the live view. */
export function RunningNow({ audits }: { audits: AnalysisSummary[] }) {
  const running = audits.filter((a) => isRunningAudit(a.status));
  if (running.length === 0) return null;
  return (
    <section aria-label="Running now" className="space-y-2">
      <h2 className="text-[14px] font-semibold text-ink-primary">Running now</h2>
      <div className="grid gap-2 md:grid-cols-2 xl:grid-cols-3">
        {running.slice(0, 6).map((a) => {
          const progress = typeof a.progress === 'number' ? Math.min(100, Math.max(0, Math.round(a.progress))) : null;
          return (
            <Link
              key={a.analysis_id}
              to={`/execution/${a.analysis_id}`}
              className="space-y-2 rounded-card border border-accent/40 bg-accent-soft/40 p-3 hover:border-accent"
            >
              <span className="flex items-center justify-between gap-2 text-[13px]">
                <span className="truncate font-medium text-ink-primary">{a.domain}</span>
                <span className="inline-flex shrink-0 items-center gap-1 text-[12px] font-medium text-accent">
                  <Radio className="h-3.5 w-3.5" /> Watch live
                </span>
              </span>
              {progress !== null ? (
                <span className="block h-1.5 overflow-hidden rounded-full bg-elevated">
                  <span className="block h-full bg-accent" style={{ width: `${progress}%` }} />
                </span>
              ) : null}
              <span className="block text-[12px] text-ink-secondary">
                {auditStatusLabel(a.status)}
                {progress !== null ? ` · ${progress}%` : ''}
              </span>
            </Link>
          );
        })}
      </div>
    </section>
  );
}

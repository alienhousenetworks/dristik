import type { ScoreValue } from '@/api/types';
import { cn } from '@/lib/cn';

export interface ScoreRingProps {
  label: string;
  value: ScoreValue | null | undefined;
  onExplain?: () => void;
  className?: string;
}

/**
 * Honest Score Ring:
 * - Renders 0–100 numeric ring ONLY when backend supplies a numeric score (0 is valid only when returned as 0).
 * - Renders hatched empty ring + explicit reason when null/undefined/unmeasured.
 */
export function ScoreRing({ label, value, onExplain, className }: ScoreRingProps) {
  const isMeasured = typeof value?.score === 'number' && !Number.isNaN(value.score);
  const clamped = isMeasured ? Math.max(0, Math.min(100, value.score as number)) : 0;
  const radius = 28;
  const circumference = 2 * Math.PI * radius;
  const offset = circumference - (clamped / 100) * circumference;

  const reason =
    value?.reason ??
    (value?.status === 'NOT_CONFIGURED'
      ? 'Source not configured'
      : value?.status === 'DATA_UNAVAILABLE'
        ? 'Data unavailable'
        : value?.status === 'INSUFFICIENT_DATA'
          ? 'Insufficient data'
          : 'Not measured');

  return (
    <div
      className={cn(
        'flex flex-col justify-between rounded-card border border-line-subtle bg-surface p-[var(--card-p)] transition-colors duration-micro',
        className,
      )}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="text-[12px] font-medium uppercase tracking-wider text-ink-muted">
            {label}
          </div>
          {isMeasured ? (
            <div className="mt-1 flex items-baseline gap-2">
              <span className="tabular-nums text-[28px] font-semibold leading-tight text-ink-primary">
                {Math.round(clamped)}
              </span>
              {value?.grade ? (
                <span className="rounded-[6px] bg-elevated px-1.5 py-0.5 text-[12px] font-semibold text-ink-secondary">
                  {value.grade}
                </span>
              ) : null}
            </div>
          ) : (
            <div className="mt-1.5 text-[13px] font-medium text-ink-secondary">Not measured</div>
          )}
          {isMeasured && value?.health_label ? (
            <div className="mt-0.5 text-[12px] text-ink-secondary">{value.health_label}</div>
          ) : null}
          {!isMeasured ? (
            <div className="mt-0.5 text-[12px] text-ink-muted">{reason}</div>
          ) : null}
        </div>

        <svg
          width="68"
          height="68"
          viewBox="0 0 68 68"
          className="shrink-0"
          aria-label={isMeasured ? `${label}: ${Math.round(clamped)} out of 100` : `${label}: ${reason}`}
        >
          <circle
            cx="34"
            cy="34"
            r={radius}
            fill="none"
            stroke="var(--border-subtle)"
            strokeWidth="5"
            strokeDasharray={isMeasured ? undefined : '4 4'}
          />
          {isMeasured ? (
            <circle
              cx="34"
              cy="34"
              r={radius}
              fill="none"
              stroke="var(--accent-primary)"
              strokeWidth="5"
              strokeLinecap="round"
              strokeDasharray={circumference}
              strokeDashoffset={offset}
              transform="rotate(-90 34 34)"
            />
          ) : null}
          <text
            x="34"
            y="38"
            textAnchor="middle"
            className="tabular-nums fill-[var(--text-primary)] text-[13px] font-semibold"
          >
            {isMeasured ? Math.round(clamped) : '—'}
          </text>
        </svg>
      </div>

      <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-line-subtle pt-2.5 text-[11px] text-ink-muted">
        <div className="flex flex-wrap items-center gap-2 font-mono">
          {value?.formula_version ? <span>v:{value.formula_version}</span> : null}
          {typeof value?.evidence_coverage === 'number' ? (
            <span>cov:{Math.round(value.evidence_coverage * 100)}%</span>
          ) : null}
        </div>
        {onExplain ? (
          <button
            type="button"
            onClick={onExplain}
            className="font-sans text-[12px] font-medium text-accent hover:underline"
          >
            Why this score
          </button>
        ) : null}
      </div>
    </div>
  );
}

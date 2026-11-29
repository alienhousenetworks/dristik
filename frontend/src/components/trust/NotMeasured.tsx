import type { MeasurementStatus } from '@/api/types';
import { cn } from '@/lib/cn';

const STATUS_LABELS: Record<Exclude<MeasurementStatus, 'MEASURED'>, string> = {
  NOT_MEASURED: 'Not measured',
  NOT_CONFIGURED: 'Not configured',
  DATA_UNAVAILABLE: 'Data unavailable',
  INSUFFICIENT_DATA: 'Insufficient data',
};

export interface NotMeasuredProps {
  status?: Exclude<MeasurementStatus, 'MEASURED'>;
  reason: string;
  actionLabel?: string;
  onAction?: () => void;
  className?: string;
}

export function NotMeasured({
  status = 'NOT_MEASURED',
  reason,
  actionLabel,
  onAction,
  className,
}: NotMeasuredProps) {
  return (
    <div
      role="status"
      className={cn(
        'surface-hatched flex flex-wrap items-center justify-between gap-2 rounded-control border border-line-strong px-3 py-2 text-[12px] text-ink-secondary',
        className,
      )}
    >
      <div className="flex flex-col gap-0.5">
        <span className="font-semibold text-ink-primary">{STATUS_LABELS[status]}</span>
        <span>{reason}</span>
      </div>
      {actionLabel && onAction ? (
        <button
          type="button"
          onClick={onAction}
          className="rounded-control border border-line-strong bg-surface px-2.5 py-1 text-[12px] font-medium text-accent transition-colors duration-micro hover:bg-elevated"
        >
          {actionLabel}
        </button>
      ) : null}
    </div>
  );
}

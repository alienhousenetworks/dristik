import { Radio } from 'lucide-react';
import type { SseConnectionStatus } from '@/api/sse';
import { auditStatusLabel } from '@/features/dashboard/api';
import { cn } from '@/lib/cn';

const PIPELINE_STEPS = [
  { key: 'queued', label: 'Queued' },
  { key: 'ingesting', label: 'Ingesting' },
  { key: 'deterministic_analysis', label: 'Deterministic' },
  { key: 'planning', label: 'Planning' },
  { key: 'specialist_execution', label: 'Specialists' },
  { key: 'adversarial_verification', label: 'Verification' },
  { key: 'scoring', label: 'Scoring' },
  { key: 'executive_synthesis', label: 'Synthesis' },
  { key: 'completed', label: 'Completed' },
] as const;

export function PipelineStageLadder({
  status,
  progress,
  connectionStatus,
}: {
  status: string | null;
  progress: number | null | undefined;
  connectionStatus: SseConnectionStatus;
}) {
  const normalized = (status ?? 'queued').toLowerCase();
  const activeIdx = PIPELINE_STEPS.findIndex((s) => s.key === normalized);
  const isFailed = normalized === 'failed';

  return (
    <div className="rounded-card border border-line-subtle bg-surface px-4 py-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-[12px]">
          <span className="font-semibold text-ink-primary">Execution Stage</span>
          <span className="rounded bg-elevated px-2 py-0.5 font-mono text-[11px] text-ink-secondary">
            {auditStatusLabel(normalized)}
          </span>
          {typeof progress === 'number' ? (
            <span className="tabular-nums font-mono text-[11px] text-ink-muted">
              {Math.round(progress)}%
            </span>
          ) : null}
        </div>
        <div className="inline-flex items-center gap-1.5 text-[11px] font-medium">
          <Radio
            className={cn(
              'h-3.5 w-3.5',
              connectionStatus === 'connected'
                ? 'text-[var(--status-ok)]'
                : connectionStatus === 'reconnecting'
                  ? 'text-[var(--status-degraded)]'
                  : 'text-ink-muted',
            )}
          />
          <span className="capitalize text-ink-secondary">SSE {connectionStatus}</span>
        </div>
      </div>

      <ol className="mt-2.5 grid grid-cols-3 gap-1.5 sm:grid-cols-9">
        {PIPELINE_STEPS.map((step, idx) => {
          const done = activeIdx > idx || normalized === 'completed';
          const current = activeIdx === idx && !isFailed;
          return (
            <li
              key={step.key}
              className={cn(
                'truncate rounded-[6px] border px-2 py-1 text-center font-mono text-[10.5px]',
                current
                  ? 'border-accent bg-accent-soft font-semibold text-accent'
                  : done
                    ? 'border-[var(--status-ok)]/30 bg-elevated text-ink-primary'
                    : 'border-line-subtle bg-canvas text-ink-muted',
              )}
              title={step.key.replace(/_/g, ' ')}
            >
              {step.label}
            </li>
          );
        })}
      </ol>
    </div>
  );
}

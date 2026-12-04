import { useState } from 'react';
import { Check, ChevronDown, ChevronRight, CircleAlert, Loader2 } from 'lucide-react';
import type { SseConnectionStatus } from '@/api/sse';
import { useLiveAuditStore } from '@/stores/liveAuditStore';
import { cn } from '@/lib/cn';

export const PIPELINE_PHASES = [
  { key: 'ingesting', num: '01', label: 'Ingestion', aliases: ['queued', 'ingesting', 'crawling'] },
  { key: 'deterministic_analysis', num: '02', label: 'Deterministic', aliases: ['deterministic_analysis', 'deterministic'] },
  { key: 'planning', num: '03', label: 'Planning', aliases: ['planning'] },
  { key: 'specialist_execution', num: '04', label: 'Specialists', aliases: ['specialist_execution', 'specialists', 'analyzing'] },
  { key: 'adversarial_verification', num: '05', label: 'Verification', aliases: ['adversarial_verification', 'verification'] },
  { key: 'scoring', num: '06', label: 'Scoring', aliases: ['scoring'] },
  { key: 'executive_synthesis', num: '07', label: 'Synthesis', aliases: ['executive_synthesis', 'synthesis'] },
  { key: 'report_generation', num: '08', label: 'Report', aliases: ['report_generation', 'reporting', 'report'] },
  { key: 'completed', num: '09', label: 'Complete', aliases: ['completed'] },
] as const;

function resolvePhaseIndex(status: string | null): number {
  const norm = (status ?? 'queued').toLowerCase();
  const idx = PIPELINE_PHASES.findIndex((p) => (p.aliases as readonly string[]).includes(norm) || p.key === norm);
  return idx >= 0 ? idx : 0;
}

export function PipelineStageLadder({
  status,
  progress,
}: {
  status: string | null;
  progress: number | null | undefined;
  connectionStatus?: SseConnectionStatus;
}) {
  const [expandedPhase, setExpandedPhase] = useState<string | null>(null);
  const activityFeed = useLiveAuditStore((s) => s.activityFeed);

  const normalized = (status ?? 'queued').toLowerCase();
  const activeIdx = resolvePhaseIndex(status);
  const isCompleted = normalized === 'completed';
  const isFailed = normalized === 'failed';
  const isPaused = normalized === 'paused';
  const isStopped = normalized === 'stopped' || normalized === 'cancelled';

  const clampedProgress =
    typeof progress === 'number' && Number.isFinite(progress)
      ? Math.max(0, Math.min(100, Math.round(progress)))
      : null;

  const expandedEvents = expandedPhase
    ? activityFeed.filter((ev) => {
        const st = String(ev.phase_id ?? ev.stage ?? '').toLowerCase();
        const phase = PIPELINE_PHASES.find((p) => p.key === expandedPhase);
        return phase ? (phase.aliases as readonly string[]).includes(st) || st === phase.key : false;
      })
    : [];

  return (
    <div className="rounded-card border border-line-subtle bg-surface px-4 py-3">
      <ol className="flex items-center gap-1 overflow-x-auto pb-1">
        {PIPELINE_PHASES.map((phase, idx) => {
          const done = isCompleted || activeIdx > idx;
          const current = !isCompleted && activeIdx === idx;
          const phaseFailed = current && isFailed;
          const phasePaused = current && (isPaused || isStopped);
          const isOpen = expandedPhase === phase.key;

          return (
            <li key={phase.key} className="flex min-w-0 flex-1 items-center">
              <button
                type="button"
                onClick={() => setExpandedPhase(isOpen ? null : phase.key)}
                className={cn(
                  'group flex w-full min-w-[98px] items-center gap-2 rounded-control border px-2.5 py-1.5 text-left transition-colors',
                  phaseFailed
                    ? 'border-[var(--sev-critical)]/50 bg-[var(--sev-critical-bg)] text-[var(--sev-critical)]'
                    : current
                      ? 'border-accent/70 bg-accent-soft text-ink-primary'
                      : done
                        ? 'border-[var(--status-ok)]/30 bg-elevated/60 text-ink-primary'
                        : 'border-line-subtle/70 bg-canvas/60 text-ink-muted hover:border-line-subtle',
                )}
              >
                <span
                  className={cn(
                    'flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[10px] font-semibold',
                    phaseFailed
                      ? 'bg-[var(--sev-critical)] text-white'
                      : done
                        ? 'bg-[var(--status-ok)] text-white'
                        : current
                          ? 'bg-accent text-white'
                          : 'bg-elevated text-ink-muted',
                  )}
                >
                  {phaseFailed ? (
                    <CircleAlert className="h-3 w-3" />
                  ) : done ? (
                    <Check className="h-3 w-3" />
                  ) : current && !phasePaused ? (
                    <Loader2 className="h-3 w-3 animate-spin" />
                  ) : (
                    idx + 1
                  )}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-[11px] font-semibold leading-tight">
                    {phase.num}. {phase.label}
                  </span>
                  <span className="block truncate text-[10px] leading-tight opacity-75">
                    {phaseFailed
                      ? 'Failed'
                      : phasePaused
                        ? isPaused
                          ? 'Paused'
                          : 'Stopped'
                        : done
                          ? 'Completed'
                          : current
                            ? 'Running'
                            : 'Queued'}
                  </span>
                </span>
                {isOpen ? (
                  <ChevronDown className="h-3 w-3 shrink-0 opacity-60" />
                ) : (
                  <ChevronRight className="h-3 w-3 shrink-0 opacity-0 group-hover:opacity-60" />
                )}
              </button>
              {idx < PIPELINE_PHASES.length - 1 ? (
                <span
                  aria-hidden="true"
                  className={cn(
                    'mx-0.5 h-px w-2 shrink-0',
                    done ? 'bg-[var(--status-ok)]/60' : 'bg-line-subtle',
                  )}
                />
              ) : null}
            </li>
          );
        })}
      </ol>

      <div className="mt-2.5 flex items-center gap-3">
        <span className="shrink-0 text-[11px] font-medium text-ink-secondary">Overall Progress</span>
        <div className="h-2 flex-1 overflow-hidden rounded-full bg-canvas">
          <div
            className={cn(
              'h-full rounded-full transition-all duration-300',
              isFailed
                ? 'bg-[var(--sev-critical)]'
                : isCompleted
                  ? 'bg-[var(--status-ok)]'
                  : 'bg-gradient-to-r from-[var(--status-ok)] to-accent',
            )}
            style={{ width: `${clampedProgress ?? (isCompleted ? 100 : 0)}%` }}
          />
        </div>
        <span className="w-10 shrink-0 text-right font-mono text-[11px] font-semibold tabular-nums text-ink-primary">
          {clampedProgress !== null ? `${clampedProgress}%` : isCompleted ? '100%' : '—'}
        </span>
      </div>

      {expandedPhase ? (
        <div className="mt-2.5 rounded-control border border-line-subtle bg-canvas px-3 py-2">
          <div className="mb-1.5 flex items-center justify-between text-[11px]">
            <span className="font-semibold text-ink-primary">
              Phase Events · {PIPELINE_PHASES.find((p) => p.key === expandedPhase)?.label}
            </span>
            <span className="font-mono text-ink-muted">{expandedEvents.length} events</span>
          </div>
          {expandedEvents.length === 0 ? (
            <p className="text-[11px] text-ink-muted">No execution events recorded for this phase yet.</p>
          ) : (
            <ul className="max-h-32 space-y-1 overflow-y-auto font-mono text-[11px]">
              {expandedEvents.slice(-15).map((ev) => (
                <li key={ev.event_id} className="flex items-start gap-2 text-ink-secondary">
                  <span className="shrink-0 text-ink-muted">
                    {new Date(ev.timestamp).toLocaleTimeString([], { hour12: false })}
                  </span>
                  {ev.agent_name ? (
                    <span className="shrink-0 text-accent">[{ev.agent_name}]</span>
                  ) : null}
                  <span className="truncate text-ink-primary">{ev.message ?? ev.event_type}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      ) : null}
    </div>
  );
}

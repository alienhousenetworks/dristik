import { useEffect, useState } from 'react';
import {
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Circle,
  Cpu,
  Globe,
  Loader2,
  XCircle,
} from 'lucide-react';
import { useLiveAuditStore, type LifecycleStatus } from '@/stores/liveAuditStore';
import { cn } from '@/lib/cn';

function StatusIcon({ status }: { status: LifecycleStatus }) {
  if (status === 'completed') return <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-[var(--status-ok)]" />;
  if (status === 'failed') return <XCircle className="h-3.5 w-3.5 shrink-0 text-[var(--status-error)]" />;
  if (status === 'running') return <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-accent" />;
  return <Circle className="h-3 w-3 shrink-0 text-ink-muted" />;
}

export function PhaseExecutionTree({
  onSelectCall,
  onInspectPage,
}: {
  onSelectCall?: (callId: string) => void;
  onInspectPage?: (pageUrl: string, label?: string) => void;
}) {
  const phases = useLiveAuditStore((s) => s.phases);
  const phaseOrder = useLiveAuditStore((s) => s.phaseOrder);
  const currentStage = useLiveAuditStore((s) => s.currentStage);
  const selectCall = useLiveAuditStore((s) => s.selectCall);

  const [expanded, setExpanded] = useState<Record<string, boolean>>({});

  // Auto-expand the currently running phase unless explicitly toggled closed.
  useEffect(() => {
    if (currentStage && expanded[currentStage] === undefined) {
      setExpanded((prev) => ({ ...prev, [currentStage]: true }));
    }
  }, [currentStage, expanded]);

  const toggle = (phaseId: string) => {
    setExpanded((prev) => ({ ...prev, [phaseId]: !prev[phaseId] }));
  };

  const handleOpenCall = (callId: string) => {
    selectCall(callId);
    onSelectCall?.(callId);
  };

  if (phaseOrder.length === 0) {
    return (
      <div className="flex h-full min-h-[360px] flex-col items-center justify-center rounded-card border border-line-subtle bg-surface p-6 text-center">
        <Loader2 className="h-5 w-5 animate-spin text-accent" />
        <p className="mt-2 text-[12.5px] font-medium text-ink-primary">Waiting for orchestrator phases…</p>
        <p className="mt-1 text-[11.5px] text-ink-muted">
          Phases, sub-phases, and live agent activity will stream here as execution begins.
        </p>
      </div>
    );
  }

  return (
    <section
      aria-label="Phase Execution Tree"
      className="flex h-full min-h-[540px] flex-col overflow-hidden rounded-card border border-line-subtle bg-surface"
    >
      <div className="flex items-center justify-between border-b border-line-subtle bg-elevated/60 px-3.5 py-2.5">
        <span className="font-mono text-[11px] font-semibold uppercase tracking-wider text-ink-secondary">
          Phase Execution Tree
        </span>
        <span className="font-mono text-[10.5px] text-ink-muted">{phaseOrder.length} phases</span>
      </div>

      <div className="flex-1 space-y-2 overflow-y-auto p-3">
        {phaseOrder.map((phaseId, idx) => {
          const phase = phases[phaseId];
          if (!phase) return null;
          const isOpen = expanded[phaseId] ?? phase.status === 'running';
          const num = String(idx + 1).padStart(2, '0');
          const doneSubs = phase.subPhaseOrder.filter(
            (sid) => phase.subPhases[sid]?.status === 'completed',
          ).length;

          return (
            <div
              key={phaseId}
              className={cn(
                'rounded-control border transition-colors',
                phase.status === 'running'
                  ? 'border-accent/50 bg-accent-soft/20'
                  : 'border-line-subtle bg-canvas/60',
              )}
            >
              <button
                type="button"
                onClick={() => toggle(phaseId)}
                className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left"
              >
                <div className="flex min-w-0 items-center gap-2">
                  {isOpen ? (
                    <ChevronDown className="h-3.5 w-3.5 shrink-0 text-ink-muted" />
                  ) : (
                    <ChevronRight className="h-3.5 w-3.5 shrink-0 text-ink-muted" />
                  )}
                  <StatusIcon status={phase.status} />
                  <span className="font-mono text-[11px] text-ink-muted">{num}</span>
                  <span className="truncate text-[12.5px] font-semibold text-ink-primary">
                    {phase.label}
                  </span>
                </div>
                <div className="flex shrink-0 items-center gap-2">
                  {phase.subPhaseOrder.length > 0 ? (
                    <span className="font-mono text-[10px] text-ink-muted">
                      {doneSubs}/{phase.subPhaseOrder.length}
                    </span>
                  ) : null}
                  {phase.callIds.length > 0 ? (
                    <span className="inline-flex items-center gap-1 rounded bg-elevated px-1.5 py-0.5 font-mono text-[10px] text-accent">
                      <Cpu className="h-2.5 w-2.5" />
                      {phase.callIds.length}
                    </span>
                  ) : null}
                </div>
              </button>

              {isOpen ? (
                <div className="space-y-1.5 border-t border-line-subtle/60 px-3 py-2.5">
                  {phase.latestSummary ? (
                    <div className="rounded bg-surface/80 px-2.5 py-1.5 text-[11.5px] text-ink-secondary">
                      <span className="mr-1.5 font-mono text-[10px] uppercase tracking-wide text-accent">
                        Live
                      </span>
                      {phase.latestSummary}
                    </div>
                  ) : null}

                  {phase.subPhaseOrder.map((subId, sIdx) => {
                    const sub = phase.subPhases[subId];
                    if (!sub) return null;
                    const subNum = `${num}.${sIdx + 1}`;
                    return (
                      <div
                        key={subId}
                        className={cn(
                          'rounded border px-2.5 py-2 text-[11.5px]',
                          sub.status === 'running'
                            ? 'border-accent/40 bg-surface'
                            : 'border-line-subtle/60 bg-surface/50',
                        )}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <div className="flex min-w-0 items-center gap-1.5">
                            <StatusIcon status={sub.status} />
                            <span className="font-mono text-[10px] text-ink-muted">{subNum}</span>
                            <span className="truncate font-medium text-ink-primary">{sub.label}</span>
                          </div>
                          <div className="flex shrink-0 items-center gap-1.5">
                            {sub.pageUrl && onInspectPage ? (
                              <button
                                type="button"
                                onClick={() => onInspectPage(sub.pageUrl!, `${sub.label}`)}
                                className="inline-flex items-center gap-1 rounded border border-line-subtle px-1.5 py-0.5 font-mono text-[10px] text-ink-secondary hover:border-accent hover:text-accent"
                                title={`Inspect ${sub.pageUrl}`}
                              >
                                <Globe className="h-2.5 w-2.5" />
                                Page
                              </button>
                            ) : null}
                            {sub.callIds.length > 0 ? (
                              <button
                                type="button"
                                onClick={() => {
                                  const cid = sub.callIds[sub.callIds.length - 1];
                                  if (cid) handleOpenCall(cid);
                                }}
                                className="inline-flex items-center gap-1 rounded border border-accent/40 bg-accent-soft/40 px-1.5 py-0.5 font-mono text-[10px] text-accent hover:bg-accent-soft"
                              >
                                <Cpu className="h-2.5 w-2.5" />
                                {sub.callIds.length} LLM
                              </button>
                            ) : null}
                          </div>
                        </div>
                        {sub.latestSummary ? (
                          <p className="mt-1 line-clamp-2 pl-5 text-[11px] text-ink-muted">
                            {sub.latestSummary}
                          </p>
                        ) : null}
                      </div>
                    );
                  })}
                </div>
              ) : null}
            </div>
          );
        })}
      </div>
    </section>
  );
}

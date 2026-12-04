import { useState } from 'react';
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Clock,
  Cpu,
  Loader2,
  Play,
  Wrench,
} from 'lucide-react';
import { useLiveAuditStore } from '@/stores/liveAuditStore';
import type { LiveFindingRecord } from '../hooks/useLiveAuditSession';
import { cn } from '@/lib/cn';

type TraceTab = 'activity' | 'plan' | 'tools' | 'findings';

function formatDuration(startedAt: string, updatedAt: string): string {
  const diffSec = Math.max(
    0,
    Math.floor((new Date(updatedAt).getTime() - new Date(startedAt).getTime()) / 1000),
  );
  const mins = String(Math.floor(diffSec / 60)).padStart(2, '0');
  const secs = String(diffSec % 60).padStart(2, '0');
  return `${mins}:${secs}`;
}

export function ExecutionTracePanel({
  findings,
  onSelectFinding,
}: {
  findings: LiveFindingRecord[];
  onSelectFinding: (findingId: string) => void;
}) {
  const [tab, setTab] = useState<TraceTab>('activity');
  const agents = useLiveAuditStore((s) => s.agents);
  const selectedAgentId = useLiveAuditStore((s) => s.selectedAgentId);
  const activityFeed = useLiveAuditStore((s) => s.activityFeed);

  const selectedAgent =
    (selectedAgentId ? agents[selectedAgentId] : null) ?? Object.values(agents)[0] ?? null;

  const agentEvents = selectedAgent
    ? activityFeed.filter((ev) => ev.agent_id === selectedAgent.agentId)
    : activityFeed;

  const agentFindings = selectedAgent?.pillar
    ? findings.filter(
        (f) => String(f.pillar ?? '').toLowerCase() === String(selectedAgent.pillar).toLowerCase(),
      )
    : findings;

  return (
    <section
      aria-label="Execution Trace"
      className="flex h-full min-h-0 flex-col rounded-card border border-line-subtle bg-surface"
    >
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-line-subtle px-3.5 py-2.5">
        <div className="flex items-center gap-2">
          <Activity className="h-3.5 w-3.5 text-accent" />
          <h2 className="text-[11px] font-semibold uppercase tracking-wider text-ink-primary">
            Execution Trace
          </h2>
        </div>
        <div className="flex items-center gap-1 rounded-control bg-canvas p-0.5 text-[11px]">
          {(['activity', 'plan', 'tools', 'findings'] as const).map((t) => (
            <button
              key={t}
              type="button"
              onClick={() => setTab(t)}
              className={cn(
                'rounded px-2.5 py-1 font-medium capitalize transition-colors',
                tab === t
                  ? 'bg-accent text-white'
                  : 'text-ink-muted hover:text-ink-primary',
              )}
            >
              {t}
            </button>
          ))}
        </div>
      </header>

      {!selectedAgent ? (
        <div className="flex flex-1 flex-col items-center justify-center p-6 text-center">
          <Activity className="h-6 w-6 text-ink-muted" />
          <p className="mt-2 text-[12.5px] font-medium text-ink-secondary">
            No active agent selected
          </p>
          <p className="mt-1 max-w-xs text-[11px] text-ink-muted">
            Select an agent from the Agent Manager once execution begins to inspect its live progress, tasks, tool calls, and findings.
          </p>
        </div>
      ) : (
        <div className="flex min-h-0 flex-1 flex-col overflow-y-auto p-3.5 space-y-3">
          {/* Agent Header */}
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-control border border-line-subtle bg-canvas/80 px-3 py-2.5">
            <div className="min-w-0">
              <p className="truncate text-[13px] font-semibold text-ink-primary">
                {selectedAgent.name}
              </p>
              <p className="truncate text-[11px] text-ink-muted">
                {selectedAgent.pillar ? `${selectedAgent.pillar.toUpperCase()} Specialist` : 'Audit Agent'}
                {selectedAgent.currentPageUrl ? ` · ${selectedAgent.currentPageUrl}` : ''}
              </p>
            </div>
            <div className="flex items-center gap-2 font-mono text-[10.5px]">
              {selectedAgent.modelId ? (
                <span className="inline-flex items-center gap-1 rounded border border-line-subtle bg-surface px-2 py-0.5 text-ink-secondary">
                  <Cpu className="h-3 w-3 text-accent" />
                  {selectedAgent.modelId}
                </span>
              ) : null}
              <span className="inline-flex items-center gap-1 text-ink-muted">
                <Clock className="h-3 w-3" />
                {formatDuration(selectedAgent.startedAt, selectedAgent.updatedAt)}
              </span>
            </div>
          </div>

          {tab === 'activity' ? (
            <>
              {/* Live Progress Summary */}
              <div className="rounded-control border border-accent/30 bg-accent-soft/40 p-3">
                <p className="font-mono text-[10px] font-semibold uppercase tracking-wider text-accent">
                  Live Progress Summary
                </p>
                <p className="mt-1 text-[12px] leading-relaxed text-ink-primary">
                  {selectedAgent.lastMessage ?? 'Awaiting next execution update from runtime.'}
                </p>
              </div>

              {/* Error Block if failed */}
              {selectedAgent.status === 'failed' && selectedAgent.lastError ? (
                <div className="rounded-control border border-[var(--sev-critical)]/40 bg-[var(--sev-critical-bg)] p-3 text-[11.5px]">
                  <div className="flex items-center gap-1.5 font-semibold text-[var(--sev-critical)]">
                    <AlertTriangle className="h-3.5 w-3.5" />
                    Agent Error
                  </div>
                  <p className="mt-1 font-mono text-[11px] text-ink-primary">
                    {selectedAgent.lastError}
                  </p>
                </div>
              ) : null}

              {/* Task Checklist */}
              {selectedAgent.tasks.length > 0 ? (
                <div className="space-y-1.5">
                  {selectedAgent.tasks.map((task) => (
                    <div
                      key={task.taskId}
                      className={cn(
                        'flex items-center justify-between gap-2 rounded-control border px-3 py-2 text-[11.5px]',
                        task.status === 'running'
                          ? 'border-accent/50 bg-accent-soft/40 text-ink-primary'
                          : 'border-line-subtle bg-canvas/50 text-ink-secondary',
                      )}
                    >
                      <div className="flex min-w-0 items-center gap-2">
                        {task.status === 'completed' ? (
                          <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-[var(--status-ok)]" />
                        ) : task.status === 'failed' ? (
                          <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-[var(--sev-critical)]" />
                        ) : (
                          <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-accent" />
                        )}
                        <span className="truncate font-medium">{task.name}</span>
                      </div>
                      <span className="shrink-0 font-mono text-[10.5px] capitalize text-ink-muted">
                        {task.status}
                      </span>
                    </div>
                  ))}
                </div>
              ) : null}

              {/* Active Tool Execution */}
              {selectedAgent.activeTool ? (
                <div className="rounded-control border border-line-subtle bg-canvas p-3">
                  <div className="flex items-center justify-between">
                    <span className="inline-flex items-center gap-1.5 text-[11.5px] font-semibold text-ink-primary">
                      <Play className="h-3 w-3 text-[var(--status-ok)]" />
                      Tool Execution: {selectedAgent.activeTool.name}
                    </span>
                    <span className="rounded bg-accent-soft px-1.5 py-0.5 font-mono text-[9.5px] font-semibold uppercase text-accent">
                      Running
                    </span>
                  </div>
                  {selectedAgent.activeTool.operation ? (
                    <p className="mt-1 font-mono text-[11px] text-ink-secondary">
                      {selectedAgent.activeTool.operation}
                      {selectedAgent.activeTool.target ? ` · ${selectedAgent.activeTool.target}` : ''}
                    </p>
                  ) : null}
                </div>
              ) : null}

              {/* Agent Inline Event Log */}
              <div className="rounded-control border border-line-subtle bg-canvas/70 p-2.5">
                <p className="mb-1.5 font-mono text-[10px] uppercase tracking-wider text-ink-muted">
                  Recent Agent Events ({agentEvents.length})
                </p>
                {agentEvents.length === 0 ? (
                  <p className="font-mono text-[11px] text-ink-muted">No events yet.</p>
                ) : (
                  <ul className="space-y-1 font-mono text-[11px]">
                    {agentEvents.slice(-8).map((ev) => (
                      <li key={ev.event_id} className="flex items-start gap-2">
                        <span className="shrink-0 text-ink-muted">
                          {new Date(ev.timestamp).toLocaleTimeString([], { hour12: false })}
                        </span>
                        <span className="truncate text-ink-secondary">
                          {ev.message ?? ev.event_type}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </>
          ) : null}

          {tab === 'plan' ? (
            <div className="space-y-2">
              {selectedAgent.tasks.length === 0 ? (
                <p className="text-[12px] text-ink-muted">
                  No structured task plan emitted by this agent yet.
                </p>
              ) : (
                selectedAgent.tasks.map((task, idx) => (
                  <div
                    key={task.taskId}
                    className="rounded-control border border-line-subtle bg-canvas/60 p-2.5"
                  >
                    <div className="flex items-center justify-between text-[11.5px]">
                      <span className="font-semibold text-ink-primary">
                        {idx + 1}. {task.name}
                      </span>
                      <span className="font-mono text-[10px] uppercase text-ink-muted">
                        {task.status}
                      </span>
                    </div>
                    {task.summary ? (
                      <p className="mt-1 text-[11px] text-ink-secondary">{task.summary}</p>
                    ) : null}
                  </div>
                ))
              )}
            </div>
          ) : null}

          {tab === 'tools' ? (
            <div className="space-y-2">
              {selectedAgent.toolCalls.length === 0 ? (
                <p className="text-[12px] text-ink-muted">
                  No tool calls recorded for this agent yet.
                </p>
              ) : (
                selectedAgent.toolCalls.map((tc) => (
                  <div
                    key={tc.id}
                    className="rounded-control border border-line-subtle bg-canvas/60 p-2.5 font-mono text-[11px]"
                  >
                    <div className="flex items-center justify-between">
                      <span className="inline-flex items-center gap-1.5 font-semibold text-ink-primary">
                        <Wrench className="h-3 w-3 text-accent" />
                        {tc.name}
                        {tc.operation ? ` · ${tc.operation}` : ''}
                      </span>
                      <span className="text-[10px] uppercase text-ink-muted">
                        {tc.status}
                        {typeof tc.durationMs === 'number' ? ` · ${tc.durationMs}ms` : ''}
                      </span>
                    </div>
                    {tc.target ? (
                      <p className="mt-1 truncate text-ink-muted">{tc.target}</p>
                    ) : null}
                  </div>
                ))
              )}
            </div>
          ) : null}

          {tab === 'findings' ? (
            <div className="space-y-2">
              {agentFindings.length === 0 ? (
                <p className="text-[12px] text-ink-muted">
                  No findings recorded for this agent yet.
                </p>
              ) : (
                agentFindings.map((f) => {
                  const fid = f.finding_id ?? f.id ?? f.title;
                  return (
                    <button
                      key={fid}
                      type="button"
                      onClick={() => onSelectFinding(fid)}
                      className="w-full rounded-control border border-line-subtle bg-canvas/60 p-2.5 text-left hover:border-accent/50"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="truncate text-[12px] font-medium text-ink-primary">
                          {f.title}
                        </span>
                        {f.severity ? (
                          <span className="shrink-0 rounded bg-elevated px-1.5 py-0.5 font-mono text-[10px] uppercase text-ink-secondary">
                            {f.severity}
                          </span>
                        ) : null}
                      </div>
                    </button>
                  );
                })
              )}
            </div>
          ) : null}
        </div>
      )}
    </section>
  );
}

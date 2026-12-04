import { Bot, Cpu, Layers, Search, ShieldCheck, Sparkles, TrendingUp, Users } from 'lucide-react';
import { useLiveAuditStore, type AgentLiveState, type LifecycleStatus } from '@/stores/liveAuditStore';
import { cn } from '@/lib/cn';

function statusPillClasses(status: LifecycleStatus): string {
  switch (status) {
    case 'running':
      return 'border-accent/40 bg-accent-soft text-accent';
    case 'completed':
      return 'border-[var(--status-ok)]/40 bg-[var(--status-ok)]/15 text-[var(--status-ok)]';
    case 'failed':
      return 'border-[var(--sev-critical)]/40 bg-[var(--sev-critical-bg)] text-[var(--sev-critical)]';
    case 'waiting':
    case 'paused':
    case 'retrying':
      return 'border-[var(--status-degraded)]/40 bg-[var(--status-degraded)]/15 text-[var(--status-degraded)]';
    default:
      return 'border-line-subtle bg-canvas text-ink-muted';
  }
}

function agentIcon(agent: AgentLiveState) {
  const key = `${agent.pillar ?? ''} ${agent.name}`.toLowerCase();
  if (key.includes('orchestrator')) return Cpu;
  if (key.includes('seo')) return Search;
  if (key.includes('geo')) return Layers;
  if (key.includes('aeo')) return Sparkles;
  if (key.includes('cro')) return TrendingUp;
  if (key.includes('verif')) return ShieldCheck;
  return Bot;
}

export function AgentManagerPanel() {
  const agentsMap = useLiveAuditStore((s) => s.agents);
  const selectedAgentId = useLiveAuditStore((s) => s.selectedAgentId);
  const selectAgent = useLiveAuditStore((s) => s.selectAgent);

  const agents = Object.values(agentsMap);
  const runningCount = agents.filter((a) => a.status === 'running').length;
  const completedCount = agents.filter((a) => a.status === 'completed').length;
  const failedCount = agents.filter((a) => a.status === 'failed').length;

  return (
    <section
      aria-label="Agent Manager"
      className="flex h-full min-h-0 flex-col rounded-card border border-line-subtle bg-surface"
    >
      <header className="flex items-center justify-between border-b border-line-subtle px-3.5 py-2.5">
        <div className="flex items-center gap-2">
          <Users className="h-3.5 w-3.5 text-accent" />
          <h2 className="text-[11px] font-semibold uppercase tracking-wider text-ink-primary">
            Agent Manager
          </h2>
        </div>
        <span className="rounded bg-elevated px-2 py-0.5 font-mono text-[10.5px] text-ink-secondary">
          {agents.length} {agents.length === 1 ? 'Agent' : 'Agents'}
        </span>
      </header>

      <div className="flex items-center gap-3 border-b border-line-subtle/70 bg-canvas/40 px-3.5 py-1.5 font-mono text-[10.5px] text-ink-muted">
        <span>
          <strong className="text-accent">{runningCount}</strong> running
        </span>
        <span>
          <strong className="text-[var(--status-ok)]">{completedCount}</strong> done
        </span>
        {failedCount > 0 ? (
          <span>
            <strong className="text-[var(--sev-critical)]">{failedCount}</strong> failed
          </span>
        ) : null}
      </div>

      <div className="flex-1 space-y-2 overflow-y-auto p-3">
        {agents.length === 0 ? (
          <div className="rounded-control border border-dashed border-line-subtle bg-canvas/50 px-3 py-6 text-center">
            <Bot className="mx-auto h-5 w-5 text-ink-muted" />
            <p className="mt-2 text-[12px] font-medium text-ink-secondary">
              Waiting for runtime agents
            </p>
            <p className="mt-1 text-[11px] text-ink-muted">
              Specialist agents appear here as the orchestrator dispatches tasks.
            </p>
          </div>
        ) : (
          agents.map((agent) => {
            const Icon = agentIcon(agent);
            const isSelected = selectedAgentId === agent.agentId;
            return (
              <button
                key={agent.agentId}
                type="button"
                onClick={() => selectAgent(agent.agentId)}
                className={cn(
                  'w-full rounded-control border p-2.5 text-left transition-colors',
                  isSelected
                    ? 'border-accent bg-accent-soft/60'
                    : 'border-line-subtle bg-canvas/70 hover:border-line-subtle hover:bg-elevated/60',
                )}
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="flex min-w-0 items-center gap-2">
                    <span
                      className={cn(
                        'flex h-7 w-7 shrink-0 items-center justify-center rounded-control border',
                        isSelected
                          ? 'border-accent/40 bg-accent/15 text-accent'
                          : 'border-line-subtle bg-surface text-ink-secondary',
                      )}
                    >
                      <Icon className="h-3.5 w-3.5" />
                    </span>
                    <div className="min-w-0">
                      <p className="truncate text-[12px] font-semibold text-ink-primary">
                        {agent.name}
                      </p>
                      <p className="truncate font-mono text-[10px] text-ink-muted">
                        {agent.modelId
                          ? `${agent.modelProvider ? `${agent.modelProvider} · ` : ''}${agent.modelId}`
                          : agent.pillar
                            ? agent.pillar.toUpperCase()
                            : 'Runtime worker'}
                      </p>
                    </div>
                  </div>
                  <span
                    className={cn(
                      'shrink-0 rounded border px-1.5 py-0.5 font-mono text-[9.5px] font-semibold uppercase',
                      statusPillClasses(agent.status),
                    )}
                  >
                    {agent.status}
                  </span>
                </div>

                {agent.lastMessage ? (
                  <p className="mt-2 line-clamp-2 text-[11px] leading-snug text-ink-secondary">
                    {agent.lastMessage}
                  </p>
                ) : null}

                <div className="mt-2 flex items-center justify-between font-mono text-[10px] text-ink-muted">
                  <span>{agent.tasks.length} tasks</span>
                  <div className="flex items-center gap-2">
                    {agent.findingsCount > 0 ? (
                      <span className="text-ink-secondary">{agent.findingsCount} findings</span>
                    ) : null}
                    {agent.errorCount > 0 ? (
                      <span className="text-[var(--sev-critical)]">{agent.errorCount} err</span>
                    ) : null}
                  </div>
                </div>
              </button>
            );
          })
        )}
      </div>
    </section>
  );
}

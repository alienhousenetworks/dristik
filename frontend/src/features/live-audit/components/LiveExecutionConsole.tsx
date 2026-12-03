import { useEffect, useMemo, useRef, useState } from 'react';
import { AlertOctagon, ArrowRight, Bot, ChevronDown, ChevronRight, GitBranch, Terminal } from 'lucide-react';
import type { ExecutionEvent } from '@/api/types';
import { useLiveAuditStore } from '@/stores/liveAuditStore';
import { cn } from '@/lib/cn';
import { AgentHandoffGraph } from './AgentHandoffGraph';

const FILTERS = ['all', 'handoffs', 'crawl', 'seo', 'geo', 'aeo', 'cro', 'errors', 'findings'] as const;
type FeedFilter = (typeof FILTERS)[number];

function isBudgetExhaustedEvent(ev: ExecutionEvent): boolean {
  const hay = `${ev.event_type} ${ev.message ?? ''}`.toLowerCase();
  return (
    hay.includes('budget_exhausted') ||
    (hay.includes('budget') && (hay.includes('exhaust') || hay.includes('exceed') || hay.includes('limit'))) ||
    hay.includes('max_model_calls')
  );
}

function isHandoffEvent(ev: ExecutionEvent): boolean {
  const hay = `${ev.event_type} ${ev.message ?? ''}`.toLowerCase();
  return (
    hay.includes('handoff') ||
    hay.includes('dispatch') ||
    hay.includes('delegat') ||
    ev.event_type.includes('agent_start') ||
    ev.event_type.includes('stage_start')
  );
}

function eventTag(ev: ExecutionEvent): { label: string; color: string } {
  if (isBudgetExhaustedEvent(ev)) return { label: 'EXHAUSTED', color: 'text-red-400' };
  if (ev.event_type.includes('fail') || ev.event_type.includes('error')) return { label: 'ERROR', color: 'text-red-400' };
  if (isHandoffEvent(ev)) return { label: 'HANDOFF', color: 'text-sky-400' };
  if (ev.finding_id || ev.event_type.includes('finding')) return { label: 'FINDING', color: 'text-amber-300' };
  if (ev.agent_name || ev.agent_id) return { label: 'AGENT', color: 'text-emerald-400' };
  return { label: 'STAGE', color: 'text-slate-400' };
}

export function LiveExecutionConsole({
  onSelectEvent,
}: {
  onSelectEvent: (ev: ExecutionEvent) => void;
}) {
  const [filter, setFilter] = useState<FeedFilter>('all');
  const [selectedAgent, setSelectedAgent] = useState<string | null>(null);
  const [autoScroll, setAutoScroll] = useState(true);
  const [viewMode, setViewMode] = useState<'terminal' | 'graph'>('terminal');
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const terminalEndRef = useRef<HTMLDivElement | null>(null);

  const agents = useLiveAuditStore((s) => s.agents);
  const feed = useLiveAuditStore((s) => s.activityFeed);
  const auditStatus = useLiveAuditStore((s) => s.executionStatus);

  const agentList = useMemo(() => Object.values(agents), [agents]);

  const budgetExhaustedEvent = useMemo(
    () => feed.find((ev) => isBudgetExhaustedEvent(ev)) ?? null,
    [feed],
  );

  // Derive live task handoff chain (Agent/Stage A -> Agent/Stage B)
  const handoffs = useMemo(() => {
    const chain: Array<{ id: string; from: string; to: string; time: string }> = [];
    let prevActor: string | null = null;
    for (const ev of feed) {
      const actor = ev.agent_name || ev.stage || null;
      if (!actor) continue;
      if (prevActor && prevActor !== actor) {
        chain.push({
          id: ev.event_id,
          from: prevActor,
          to: actor,
          time: new Date(ev.timestamp).toLocaleTimeString(),
        });
      }
      prevActor = actor;
    }
    return chain.slice(-6);
  }, [feed]);

  const filteredFeed = useMemo(() => {
    return feed.filter((ev) => {
      if (selectedAgent && ev.agent_id !== selectedAgent) return false;
      if (filter === 'all') return true;
      if (filter === 'handoffs') return isHandoffEvent(ev);
      if (filter === 'errors') {
        return ev.event_type.includes('fail') || ev.event_type.includes('error') || isBudgetExhaustedEvent(ev);
      }
      if (filter === 'findings') return Boolean(ev.finding_id) || ev.event_type.includes('finding');
      return String(ev.pillar ?? ev.stage ?? '').toLowerCase().includes(filter);
    });
  }, [feed, filter, selectedAgent]);

  useEffect(() => {
    if (autoScroll) {
      terminalEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
    }
  }, [filteredFeed.length, autoScroll]);

  const isRunning = ['running', 'queued', 'in_progress', 'processing'].includes(
    String(auditStatus ?? '').toLowerCase(),
  );

  return (
    <section
      aria-label="Execution Intelligence"
      className="flex h-full min-h-[540px] flex-col overflow-hidden rounded-card border border-line-subtle bg-surface"
    >
      {/* Terminal Header */}
      <div className="border-b border-line-subtle px-3.5 py-2.5">
        <div className="flex items-center justify-between gap-2">
          <div className="flex min-w-0 items-center gap-2">
            <Terminal className="h-4 w-4 shrink-0 text-accent" />
            <h2 className="truncate text-[13.5px] font-semibold text-ink-primary">
              Live Task Stream &amp; Terminal
            </h2>
          </div>
          <div className="flex shrink-0 items-center gap-2">
            {budgetExhaustedEvent ? (
              <span className="inline-flex items-center gap-1 rounded bg-red-500/15 px-2 py-0.5 font-mono text-[10px] font-semibold uppercase text-red-500">
                <AlertOctagon className="h-3 w-3" />
                BUDGET EXHAUSTED
              </span>
            ) : isRunning ? (
              <span className="inline-flex items-center gap-1.5 rounded bg-emerald-500/15 px-2 py-0.5 font-mono text-[10px] font-semibold uppercase text-emerald-600 dark:text-emerald-400">
                <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-emerald-500" />
                STREAMING
              </span>
            ) : null}
            <label className="inline-flex cursor-pointer items-center gap-1 text-[11px] text-ink-muted">
              <input
                type="checkbox"
                checked={autoScroll}
                onChange={(e) => setAutoScroll(e.target.checked)}
                className="rounded border-line-subtle"
              />
              Follow
            </label>
          </div>
        </div>

        <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap gap-1">
            {FILTERS.map((f) => (
              <button
                key={f}
                type="button"
                onClick={() => setFilter(f)}
                className={cn(
                  'rounded-[6px] px-2 py-0.5 text-[11px] font-medium capitalize transition-colors duration-micro',
                  filter === f
                    ? 'bg-accent text-white'
                    : 'bg-elevated text-ink-secondary hover:text-ink-primary',
                )}
              >
                {f}
              </button>
            ))}
          </div>
          <div className="inline-flex rounded-[6px] border border-line-subtle bg-elevated p-0.5 text-[11px]">
            <button
              type="button"
              onClick={() => setViewMode('terminal')}
              className={cn(
                'inline-flex items-center gap-1 rounded px-2 py-0.5 font-medium',
                viewMode === 'terminal' ? 'bg-surface text-accent shadow-sm' : 'text-ink-secondary',
              )}
            >
              <Terminal className="h-3 w-3" />
              Terminal
            </button>
            <button
              type="button"
              onClick={() => setViewMode('graph')}
              className={cn(
                'inline-flex items-center gap-1 rounded px-2 py-0.5 font-medium',
                viewMode === 'graph' ? 'bg-surface text-accent shadow-sm' : 'text-ink-secondary',
              )}
            >
              <GitBranch className="h-3 w-3" />
              Agent Graph
            </button>
          </div>
        </div>
      </div>

      {/* Explicit Budget Exhausted Banner */}
      {budgetExhaustedEvent ? (
        <div
          role="alert"
          className="flex items-start gap-2 border-b border-red-500/30 bg-red-950/90 px-3.5 py-2.5 font-mono text-[11px] text-red-200"
        >
          <AlertOctagon className="mt-0.5 h-4 w-4 shrink-0 text-red-400" />
          <div>
            <div className="font-semibold text-red-300">[LLM BUDGET EXHAUSTED]</div>
            <div className="mt-0.5 text-red-200/90">
              {budgetExhaustedEvent.message ||
                'AI inference budget limit reached for this audit. LLM calls halted — deterministic crawl & scoring continue without boilerplate fallbacks.'}
            </div>
          </div>
        </div>
      ) : null}

      {/* Live Task Handoffs Strip */}
      {handoffs.length > 0 ? (
        <div className="border-b border-line-subtle bg-elevated/50 px-3 py-2">
          <div className="mb-1 flex items-center justify-between font-mono text-[10px] font-semibold uppercase tracking-wider text-ink-muted">
            <span>Live Task Handoffs</span>
            <span>{handoffs.length}</span>
          </div>
          <div className="flex items-center gap-1.5 overflow-x-auto pb-0.5 font-mono text-[10.5px]">
            {handoffs.map((h) => (
              <span
                key={h.id}
                title={`${h.from} → ${h.to} (${h.time})`}
                className="inline-flex shrink-0 items-center gap-1 rounded border border-line-subtle bg-surface px-2 py-0.5 text-ink-secondary"
              >
                <span className="whitespace-nowrap text-ink-primary">{h.from.replace(/_/g, ' ')}</span>
                <ArrowRight className="h-3 w-3 shrink-0 text-accent" />
                <span className="whitespace-nowrap text-accent">{h.to.replace(/_/g, ' ')}</span>
              </span>
            ))}
          </div>
        </div>
      ) : null}

      {/* Active Agents Filter Strip */}
      {agentList.length > 0 ? (
        <div className="border-b border-line-subtle bg-elevated/30 p-2.5">
          <div className="mb-1.5 flex items-center justify-between text-[11px] font-medium text-ink-muted">
            <span>Active Agents ({agentList.length})</span>
            {selectedAgent ? (
              <button
                type="button"
                onClick={() => setSelectedAgent(null)}
                className="text-accent hover:underline"
              >
                Clear filter
              </button>
            ) : null}
          </div>
          <div className="flex flex-wrap gap-1.5">
            {agentList.slice(0, 12).map((a) => (
              <button
                key={a.agentId}
                type="button"
                onClick={() => setSelectedAgent((prev) => (prev === a.agentId ? null : a.agentId))}
                className={cn(
                  'inline-flex items-center gap-1 rounded-[6px] border px-2 py-0.5 text-[11px]',
                  selectedAgent === a.agentId
                    ? 'border-accent bg-accent-soft text-accent'
                    : 'border-line-subtle bg-surface text-ink-secondary hover:border-line-strong',
                )}
              >
                <Bot className="h-3 w-3" />
                <span className="max-w-[110px] truncate">{a.name}</span>
                <span className="font-mono text-[10px] opacity-75">· {a.status}</span>
              </button>
            ))}
          </div>
        </div>
      ) : null}

      {/* Streaming Monospace Terminal Output OR Agent Handoff Graph */}
      {viewMode === 'graph' ? (
        <AgentHandoffGraph agents={agentList} feed={feed} />
      ) : (
        <div className="flex-1 overflow-y-auto bg-[#0B0F17] p-3 font-mono text-[11.5px] leading-relaxed text-slate-200">
          {filteredFeed.length === 0 ? (
            <div className="py-12 text-center text-slate-500">
              $ waiting for execution stream events...
            </div>
          ) : (
            <div className="space-y-1">
              {filteredFeed.map((ev) => {
                const tag = eventTag(ev);
                const exhausted = isBudgetExhaustedEvent(ev);
                const isExpanded = expandedId === ev.event_id;
                return (
                  <div
                    key={ev.event_id}
                    className={cn(
                      'rounded transition-colors',
                      exhausted && 'border border-red-500/40 bg-red-950/60',
                    )}
                  >
                    <button
                      type="button"
                      onClick={() => {
                        setExpandedId(isExpanded ? null : ev.event_id);
                        onSelectEvent(ev);
                      }}
                      className="flex w-full flex-col gap-0.5 rounded px-2 py-1.5 text-left hover:bg-white/5"
                    >
                      <div className="flex w-full items-center gap-1.5 text-[10.5px]">
                        <span className="shrink-0 text-slate-500">
                          {isExpanded ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />}
                        </span>
                        <span className={cn('shrink-0 font-semibold', tag.color)}>
                          [{tag.label}]
                        </span>
                        <span className="shrink-0 text-slate-500">
                          {new Date(ev.timestamp).toLocaleTimeString()}
                        </span>
                        <span className="ml-auto shrink-0 text-[10px] text-slate-600">#{ev.sequence}</span>
                      </div>
                      <div className="w-full break-words pl-[18px] text-[11.5px] leading-snug text-slate-200">
                        {ev.agent_name ? (
                          <span className="mr-1.5 text-sky-300">{ev.agent_name}:</span>
                        ) : ev.stage ? (
                          <span className="mr-1.5 text-slate-400">{ev.stage.replace(/_/g, ' ')}:</span>
                        ) : null}
                        {ev.message || ev.event_type}
                      </div>
                    </button>
                    {isExpanded ? (
                      <div className="mx-6 mb-2 rounded border border-slate-800 bg-slate-950/80 p-2 text-[10.5px] text-slate-300">
                        <div className="flex flex-wrap gap-3 text-slate-400">
                          <span>event: <strong className="text-slate-200">{ev.event_type}</strong></span>
                          {ev.pillar ? <span>pillar: <strong className="text-slate-200">{ev.pillar}</strong></span> : null}
                          {ev.finding_id ? <span>finding: <strong className="text-amber-300">{ev.finding_id}</strong></span> : null}
                          {ev.agent_id ? <span>agent: <strong className="text-emerald-300">{ev.agent_id}</strong></span> : null}
                        </div>
                      </div>
                    ) : null}
                  </div>
                );
              })}
              {isRunning ? (
                <div className="flex items-center gap-1.5 px-2 pt-1 text-emerald-400">
                  <span>$</span>
                  <span className="inline-block h-3.5 w-2 animate-pulse bg-emerald-400" />
                </div>
              ) : null}
              <div ref={terminalEndRef} />
            </div>
          )}
        </div>
      )}
    </section>
  );
}

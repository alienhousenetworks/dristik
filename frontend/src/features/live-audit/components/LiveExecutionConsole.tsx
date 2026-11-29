import { useMemo, useState } from 'react';
import { Bot } from 'lucide-react';
import type { ExecutionEvent } from '@/api/types';
import { useLiveAuditStore } from '@/stores/liveAuditStore';
import { cn } from '@/lib/cn';

const FILTERS = ['all', 'crawl', 'seo', 'geo', 'aeo', 'cro', 'errors', 'findings'] as const;
type FeedFilter = (typeof FILTERS)[number];

export function LiveExecutionConsole({
  onSelectEvent,
}: {
  onSelectEvent: (ev: ExecutionEvent) => void;
}) {
  const [filter, setFilter] = useState<FeedFilter>('all');
  const [selectedAgent, setSelectedAgent] = useState<string | null>(null);
  const agents = useLiveAuditStore((s) => s.agents);
  const feed = useLiveAuditStore((s) => s.activityFeed);

  const agentList = useMemo(() => Object.values(agents), [agents]);

  const filteredFeed = useMemo(() => {
    return feed.filter((ev) => {
      if (selectedAgent && ev.agent_id !== selectedAgent) return false;
      if (filter === 'all') return true;
      if (filter === 'errors') return ev.event_type.includes('fail') || ev.event_type.includes('error');
      if (filter === 'findings') return Boolean(ev.finding_id) || ev.event_type.includes('finding');
      return String(ev.pillar ?? ev.stage ?? '').toLowerCase().includes(filter);
    });
  }, [feed, filter, selectedAgent]);

  return (
    <section
      aria-label="Execution Intelligence"
      className="flex h-full min-h-[540px] flex-col rounded-card border border-line-subtle bg-surface"
    >
      <div className="border-b border-line-subtle px-3.5 py-3">
        <h2 className="text-[14px] font-semibold text-ink-primary">Execution Intelligence</h2>
        <div className="mt-2 flex flex-wrap gap-1">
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
      </div>

      {agentList.length > 0 ? (
        <div className="border-b border-line-subtle bg-elevated/40 p-2.5">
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

      <div className="flex-1 overflow-y-auto p-2.5">
        {filteredFeed.length === 0 ? (
          <div className="py-12 text-center text-[12px] text-ink-muted">
            No execution events match the active filter yet.
          </div>
        ) : (
          <ul className="space-y-1.5">
            {filteredFeed
              .slice()
              .reverse()
              .map((ev) => (
                <li key={ev.event_id}>
                  <button
                    type="button"
                    onClick={() => onSelectEvent(ev)}
                    className="w-full rounded-control border border-line-subtle bg-elevated/50 px-2.5 py-2 text-left transition-colors duration-micro hover:border-accent"
                  >
                    <div className="flex items-center justify-between gap-2 font-mono text-[10px] text-ink-muted">
                      <span>#{ev.sequence} · {ev.event_type}</span>
                      <span>{new Date(ev.timestamp).toLocaleTimeString()}</span>
                    </div>
                    <div className="mt-0.5 text-[12px] text-ink-primary">
                      {ev.message || ev.agent_name || ev.stage || 'Event recorded'}
                    </div>
                  </button>
                </li>
              ))}
          </ul>
        )}
      </div>
    </section>
  );
}

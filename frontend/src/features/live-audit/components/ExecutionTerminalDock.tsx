import { useEffect, useMemo, useRef, useState } from 'react';
import {
  ChevronDown,
  ChevronUp,
  Copy,
  Maximize2,
  Minimize2,
  Search,
  Terminal,
} from 'lucide-react';
import type { ExecutionEvent, TerminalStreamKind } from '@/api/types';
import { inferEventStream, useLiveAuditStore } from '@/stores/liveAuditStore';
import { cn } from '@/lib/cn';

const STREAM_FILTERS: Array<'ALL' | TerminalStreamKind> = [
  'ALL',
  'SYSTEM',
  'MODEL',
  'AGENT',
  'TOOL',
  'STDOUT',
  'STDERR',
  'FINDINGS',
  'VERIFICATION',
];

function streamColor(stream: TerminalStreamKind): string {
  switch (stream) {
    case 'STDERR':
      return 'text-[var(--sev-critical)]';
    case 'TOOL':
      return 'text-[var(--status-ok)]';
    case 'MODEL':
      return 'text-accent';
    case 'FINDINGS':
    case 'VERIFICATION':
      return 'text-[var(--status-degraded)]';
    default:
      return 'text-ink-secondary';
  }
}

export function ExecutionTerminalDock({
  onJumpToEvent,
}: {
  onJumpToEvent?: (ev: ExecutionEvent) => void;
}) {
  const activityFeed = useLiveAuditStore((s) => s.activityFeed);
  const connectionStatus = useLiveAuditStore((s) => s.connectionStatus);
  const selectAgent = useLiveAuditStore((s) => s.selectAgent);

  const [streamFilter, setStreamFilter] = useState<'ALL' | TerminalStreamKind>('ALL');
  const [search, setSearch] = useState('');
  const [autoFollow, setAutoFollow] = useState(true);
  const [collapsed, setCollapsed] = useState(false);
  const [fullscreen, setFullscreen] = useState(false);
  const scrollRef = useRef<HTMLDivElement | null>(null);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return activityFeed.filter((ev) => {
      const stream = inferEventStream(ev);
      if (streamFilter !== 'ALL' && stream !== streamFilter) return false;
      if (!q) return true;
      const hay = `${ev.event_type} ${ev.agent_name ?? ''} ${ev.stage ?? ''} ${ev.message ?? ''}`.toLowerCase();
      return hay.includes(q);
    });
  }, [activityFeed, streamFilter, search]);

  useEffect(() => {
    if (autoFollow && !collapsed && scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [filtered.length, autoFollow, collapsed]);

  return (
    <section
      aria-label="Execution Terminal"
      className={cn(
        'flex flex-col rounded-card border border-line-subtle bg-surface',
        fullscreen && 'fixed inset-4 z-50 shadow-2xl',
      )}
    >
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-line-subtle px-3 py-2">
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setCollapsed((c) => !c)}
            className="inline-flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-ink-primary"
          >
            <Terminal className="h-3.5 w-3.5 text-accent" />
            Execution Terminal
            {collapsed ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
          </button>

          <div className="flex flex-wrap items-center gap-1">
            {STREAM_FILTERS.map((f) => (
              <button
                key={f}
                type="button"
                onClick={() => setStreamFilter(f)}
                className={cn(
                  'rounded px-2 py-0.5 font-mono text-[10px] font-medium transition-colors',
                  streamFilter === f
                    ? 'bg-accent text-white'
                    : 'bg-canvas text-ink-muted hover:text-ink-primary',
                )}
              >
                {f}
              </button>
            ))}
          </div>
        </div>

        <div className="flex items-center gap-2">
          <span className="inline-flex items-center gap-1.5 font-mono text-[10px] text-ink-muted">
            <span
              className={cn(
                'h-2 w-2 rounded-full',
                connectionStatus === 'connected'
                  ? 'bg-[var(--status-ok)]'
                  : connectionStatus === 'reconnecting'
                    ? 'bg-[var(--status-degraded)]'
                    : 'bg-ink-muted',
              )}
            />
            {connectionStatus === 'connected' ? 'STREAMING' : connectionStatus.toUpperCase()}
          </span>

          <label className="inline-flex cursor-pointer items-center gap-1 text-[11px] text-ink-secondary">
            <input
              type="checkbox"
              checked={autoFollow}
              onChange={(e) => setAutoFollow(e.target.checked)}
              className="accent-[var(--accent)]"
            />
            Auto-follow
          </label>

          <div className="relative">
            <Search className="pointer-events-none absolute left-2 top-1/2 h-3 w-3 -translate-y-1/2 text-ink-muted" />
            <input
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search logs..."
              className="h-6 w-36 rounded-control border border-line-subtle bg-canvas pl-6 pr-2 text-[11px] text-ink-primary placeholder:text-ink-muted focus:border-accent focus:outline-none"
            />
          </div>

          <button
            type="button"
            onClick={() => setFullscreen((f) => !f)}
            className="inline-flex items-center gap-1 rounded-control border border-line-subtle bg-canvas px-2 py-0.5 text-[11px] text-ink-secondary hover:text-ink-primary"
            title={fullscreen ? 'Exit fullscreen' : 'Expand terminal'}
          >
            {fullscreen ? <Minimize2 className="h-3 w-3" /> : <Maximize2 className="h-3 w-3" />}
            {fullscreen ? 'Exit' : 'Expand'}
          </button>
        </div>
      </header>

      {!collapsed ? (
        <div
          ref={scrollRef}
          className={cn(
            'overflow-y-auto bg-canvas/90 p-2.5 font-mono text-[11px] leading-relaxed',
            fullscreen ? 'flex-1' : 'h-44',
          )}
        >
          {filtered.length === 0 ? (
            <p className="text-ink-muted">
              Awaiting execution events matching current filter...
            </p>
          ) : (
            <ul className="space-y-1">
              {filtered.map((ev) => {
                const stream = inferEventStream(ev);
                return (
                  <li
                    key={ev.event_id}
                    className="group flex items-start gap-2 rounded px-1.5 py-0.5 hover:bg-elevated/60"
                  >
                    <span className="shrink-0 text-ink-muted">
                      [{new Date(ev.timestamp).toLocaleTimeString([], { hour12: false })}]
                    </span>
                    <span className={cn('w-16 shrink-0 font-semibold', streamColor(stream))}>
                      {stream}
                    </span>
                    {ev.agent_id ? (
                      <button
                        type="button"
                        onClick={() => {
                          selectAgent(ev.agent_id!);
                          onJumpToEvent?.(ev);
                        }}
                        className="shrink-0 text-accent hover:underline"
                      >
                        [{ev.agent_name ?? ev.agent_id}]
                      </button>
                    ) : (
                      <span className="shrink-0 text-ink-muted">
                        [{(ev.phase_id ?? ev.stage ?? 'SYSTEM').toUpperCase()}]
                      </span>
                    )}
                    <span className="min-w-0 flex-1 break-words text-ink-primary">
                      {ev.message ?? ev.event_type}
                    </span>
                    <button
                      type="button"
                      onClick={() => void navigator.clipboard?.writeText(JSON.stringify(ev))}
                      className="shrink-0 opacity-0 text-ink-muted hover:text-ink-primary group-hover:opacity-100"
                      title="Copy event JSON"
                    >
                      <Copy className="h-3 w-3" />
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      ) : null}
    </section>
  );
}

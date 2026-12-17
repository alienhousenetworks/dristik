import type { TraceEvent } from './api';

export type StatusTone = 'ok' | 'running' | 'failed' | 'warn' | 'idle';

export function statusTone(status: string | null | undefined): StatusTone {
  const s = String(status ?? '').toLowerCase();
  if (s === 'completed' || s === 'success') return 'ok';
  if (s === 'running' || s === 'ready' || s === 'queued') return 'running';
  if (s === 'failed' || s === 'error') return 'failed';
  if (['partial', 'unavailable', 'unmeasured', 'skipped_dependency', 'paused', 'blocked'].includes(s)) return 'warn';
  return 'idle';
}

export const TONE_COLOR: Record<StatusTone, string> = {
  ok: 'var(--status-ok)',
  running: 'var(--status-info)',
  failed: 'var(--status-failed)',
  warn: 'var(--status-degraded)',
  idle: 'var(--status-unknown)',
};

export function statusLabel(status: string | null | undefined): string {
  const s = String(status ?? 'pending').toLowerCase();
  return s.replace(/_/g, ' ');
}

export function formatMs(ms: number | null | undefined): string {
  if (!ms || ms <= 0) return '—';
  if (ms < 1000) return `${Math.round(ms)} ms`;
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)} s`;
  return `${Math.floor(ms / 60_000)}m ${Math.round((ms % 60_000) / 1000)}s`;
}

export function formatTime(iso: string | null | undefined): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleTimeString(undefined, { hour12: false });
}

export function shortAgentId(agentId: string): string {
  return agentId.replace(/\.v\d+$/, '');
}

export interface TerminalLine {
  key: string;
  ts: string;
  level: 'info' | 'ok' | 'warn' | 'error' | 'model' | 'debug';
  source: string;
  text: string;
}

function levelOf(raw: string): TerminalLine['level'] {
  const s = raw.toLowerCase();
  if (s === 'error' || s === 'critical') return 'error';
  if (s === 'warning' || s === 'warn') return 'warn';
  if (s === 'success') return 'ok';
  if (s === 'debug') return 'debug';
  return 'info';
}

/** Flatten trace events into terminal lines (captured log batches expand to one line per record). */
export function toTerminalLines(events: TraceEvent[], labelFor?: (e: TraceEvent) => string): TerminalLine[] {
  const out: TerminalLine[] = [];
  for (const e of events) {
    const source = labelFor ? labelFor(e) : shortAgentId(e.agent_id ?? e.node_id ?? 'pipeline');
    const p = e.payload ?? {};
    switch (e.kind) {
      case 'logs':
        (p.lines ?? []).forEach((ln: { ts: string; level: string; logger: string; message: string }, i: number) =>
          out.push({ key: `${e.event_id}:${i}`, ts: ln.ts, level: levelOf(ln.level), source, text: `${ln.logger}: ${ln.message}` }),
        );
        break;
      case 'node.log':
        out.push({ key: e.event_id, ts: e.created_at, level: levelOf(String(p.level)), source, text: `[${p.action}] ${p.message}` });
        break;
      case 'node.started':
        out.push({ key: e.event_id, ts: e.created_at, level: 'info', source, text: `▶ step started (${(p.input?.upstream ?? []).length} upstream, ${(p.input?.agents ?? []).length} specialists)` });
        break;
      case 'node.finished':
        out.push({
          key: e.event_id,
          ts: e.created_at,
          level: p.status === 'completed' ? 'ok' : p.status === 'failed' ? 'error' : 'warn',
          source,
          text: `■ step ${p.status}${p.output?.output_summary ? ` · ${p.output.output_summary}` : ''}${p.output?.error_message ? ` · ${p.output.error_message}` : ''}`,
        });
        break;
      case 'agent.started':
        out.push({ key: e.event_id, ts: e.created_at, level: 'info', source, text: `▶ agent started · mode=${p.input?.execution_mode ?? '?'} · evidence=${p.input?.evidence_slice_count ?? 0}/${p.input?.evidence_total ?? 0}` });
        break;
      case 'agent.finished': {
        const st = String(p.status ?? '');
        out.push({
          key: e.event_id,
          ts: e.created_at,
          level: st === 'completed' ? 'ok' : st === 'error' || st === 'failed' ? 'error' : 'warn',
          source,
          text: `■ agent ${st} in ${formatMs(p.duration_ms)} · ${p.output?.claims_count ?? 0} claim(s)${p.output?.unavailable_reason ? ` · ${p.output.unavailable_reason}` : ''}`,
        });
        break;
      }
      case 'llm.started':
        out.push({ key: e.event_id, ts: e.created_at, level: 'model', source, text: `→ model call ${p.provider ?? ''}/${p.model ?? ''} (max_tokens=${p.max_tokens ?? '?'})` });
        break;
      case 'llm.completed':
        out.push({ key: e.event_id, ts: e.created_at, level: 'model', source, text: `← model response ${formatMs(p.duration_ms)} · ${p.total_tokens ?? 0} tokens${p.thinking ? ' · with reasoning' : ''}` });
        break;
      case 'llm.failed':
        out.push({ key: e.event_id, ts: e.created_at, level: 'error', source, text: `✕ model call failed: ${p.error ?? ''}` });
        break;
    }
  }
  return out;
}

export interface LlmCall {
  call_id: string;
  started?: TraceEvent;
  completed?: TraceEvent;
  failed?: TraceEvent;
}

/** Pair llm.started / llm.completed / llm.failed by call id, oldest first. */
export function groupLlmCalls(events: TraceEvent[]): LlmCall[] {
  const map = new Map<string, LlmCall>();
  for (const e of events) {
    if (!e.kind.startsWith('llm.')) continue;
    const id = String(e.payload?.call_id ?? e.event_id);
    const call = map.get(id) ?? { call_id: id };
    if (e.kind === 'llm.started') call.started = e;
    else if (e.kind === 'llm.completed') call.completed = e;
    else call.failed = e;
    map.set(id, call);
  }
  return Array.from(map.values());
}

/** Events from the last execution of an agent or step (from its latest *.started onward). */
export function latestExecution(events: TraceEvent[], startKind: 'agent.started' | 'node.started'): TraceEvent[] {
  for (let i = events.length - 1; i >= 0; i -= 1) {
    if (events[i]?.kind === startKind) return events.slice(i);
  }
  return events;
}

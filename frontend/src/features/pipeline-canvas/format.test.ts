import { describe, expect, it } from 'vitest';
import type { TraceEvent } from './api';
import { aggregateStatus } from './CanvasGraph';
import { groupLlmCalls, latestExecution, statusTone, toTerminalLines } from './format';

function ev(kind: TraceEvent['kind'], payload: Record<string, unknown> = {}, seq = 1): TraceEvent {
  return { event_id: `e${seq}`, seq, kind, node_id: 'node_x', agent_id: 'seo.html.v3', created_at: '2026-12-17T10:00:00Z', payload };
}

describe('pipeline canvas formatting', () => {
  it('maps statuses to tones', () => {
    expect(statusTone('completed')).toBe('ok');
    expect(statusTone('running')).toBe('running');
    expect(statusTone('error')).toBe('failed');
    expect(statusTone('partial')).toBe('warn');
    expect(statusTone('not_executed')).toBe('idle');
  });

  it('aggregates phase status from its steps', () => {
    expect(aggregateStatus(['completed', 'running'])).toBe('running');
    expect(aggregateStatus(['completed', 'failed'])).toBe('failed');
    expect(aggregateStatus(['completed', 'completed'])).toBe('completed');
    expect(aggregateStatus(['completed', 'pending'])).toBe('partial');
    expect(aggregateStatus(['pending', 'pending'])).toBe('pending');
  });

  it('pairs model call events by call id', () => {
    const calls = groupLlmCalls([
      ev('llm.started', { call_id: 'a', system_prompt: 's' }, 1),
      ev('llm.started', { call_id: 'b' }, 2),
      ev('llm.completed', { call_id: 'a', thinking: 't' }, 3),
      ev('llm.failed', { call_id: 'b', error: 'boom' }, 4),
    ]);
    expect(calls).toHaveLength(2);
    expect(calls[0]?.completed?.payload.thinking).toBe('t');
    expect(calls[1]?.failed?.payload.error).toBe('boom');
  });

  it('keeps only the latest execution of an agent', () => {
    const events = [ev('agent.started', {}, 1), ev('agent.finished', {}, 2), ev('agent.started', {}, 3), ev('logs', { lines: [] }, 4)];
    expect(latestExecution(events, 'agent.started').map((e) => e.seq)).toEqual([3, 4]);
  });

  it('expands captured log batches into terminal lines', () => {
    const lines = toTerminalLines([
      ev('logs', { lines: [{ ts: 't', level: 'WARNING', logger: 'dristik.x', message: 'careful' }] }),
      ev('agent.finished', { status: 'completed', duration_ms: 1200, output: { claims_count: 2 } }, 2),
    ]);
    expect(lines[0]).toMatchObject({ level: 'warn', source: 'seo.html' });
    expect(lines[0]?.text).toContain('careful');
    expect(lines[1]?.level).toBe('ok');
    expect(lines[1]?.text).toContain('2 claim(s)');
  });
});

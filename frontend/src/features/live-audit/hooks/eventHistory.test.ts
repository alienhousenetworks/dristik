import type { ExecutionEvent } from '@/api/types';
import { subscribeSse } from '@/api/sse';
import { applyHistory, applyStreamEvent, createInitialLiveAuditState } from '@/stores/liveAuditStore';
import { loadEventHistory } from './useLiveAuditSession';

const ev = (sequence: number, event_type = 'agent.progress', extra: Partial<ExecutionEvent> = {}) =>
  ({ event_id: `e${sequence}`, sequence, event_type, timestamp: `t${sequence}`, agent_id: 'ag', ...extra }) as ExecutionEvent;

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

it('loads every page of a long run, not only the oldest events', async () => {
  const fetchMock = vi.fn(async (url: string) => {
    const since = Number(new URL(url, 'http://x').searchParams.get('since_sequence'));
    return new Response(JSON.stringify(since === 0
      ? { events: [ev(1), ev(2)], last_sequence: 2, has_more: true }
      : { events: [ev(3)], last_sequence: 3, has_more: false }));
  });
  vi.stubGlobal('fetch', fetchMock);
  expect((await loadEventHistory('an_1')).map((e) => e.sequence)).toEqual([1, 2, 3]);
});

it('does not let late history undo a newer live event', () => {
  const live = applyStreamEvent(createInitialLiveAuditState('an_1'), ev(3, 'agent.completed'));
  const state = applyHistory(live, [ev(1, 'agent.started'), ev(2), ev(3, 'agent.completed')]);
  expect(state.agents.ag?.status).toBe('completed');
  expect(state.activityFeed.map((e) => e.sequence)).toEqual([1, 2, 3]);
});

it('stops reconnecting when the stream answers 404, and backs off when it opens and closes', async () => {
  vi.useFakeTimers();
  const gone = vi.fn(async () => new Response('', { status: 404 }));
  vi.stubGlobal('fetch', gone);
  subscribeSse({ path: '/s', onEvent: () => undefined });
  await vi.advanceTimersByTimeAsync(60_000);
  expect(gone).toHaveBeenCalledTimes(1);

  const empty = vi.fn(async () => new Response(''));
  vi.stubGlobal('fetch', empty);
  const stop = subscribeSse({ path: '/s', onEvent: () => undefined });
  await vi.advanceTimersByTimeAsync(16_000);
  stop();
  expect(empty.mock.calls.length).toBeLessThanOrEqual(5);
});

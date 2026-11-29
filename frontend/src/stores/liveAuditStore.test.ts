import { applyStreamEvent, createInitialLiveAuditState } from './liveAuditStore';
import type { ExecutionEvent } from '@/api/types';

function makeEvent(overrides: Partial<ExecutionEvent>): ExecutionEvent {
  return {
    event_id: 'ev-1',
    sequence: 1,
    event_type: 'agent_progress',
    timestamp: '2026-11-29T12:00:00Z',
    ...overrides,
  };
}

describe('liveAuditStore applyStreamEvent', () => {
  it('deduplicates by event_id and orders by sequence', () => {
    let state = createInitialLiveAuditState('audit-1');
    state = applyStreamEvent(state, makeEvent({ event_id: 'e2', sequence: 2, message: 'second' }));
    state = applyStreamEvent(state, makeEvent({ event_id: 'e1', sequence: 1, message: 'first' }));
    state = applyStreamEvent(state, makeEvent({ event_id: 'e2', sequence: 2, message: 'dup' }));

    expect(state.activityFeed).toHaveLength(2);
    expect(state.activityFeed[0]?.event_id).toBe('e1');
    expect(state.activityFeed[1]?.event_id).toBe('e2');
    expect(state.lastSequence).toBe(2);
  });

  it('respects Follow Live Agent toggle when page_hash updates arrive', () => {
    let state = createInitialLiveAuditState('audit-1');
    state = applyStreamEvent(
      state,
      makeEvent({ event_id: 'e1', sequence: 1, page_hash: 'hash-home', section_id: 'hero' }),
    );
    expect(state.selectedPageHash).toBe('hash-home');

    // User manually selects another page -> followLiveAgent turns off
    state = { ...state, selectedPageHash: 'hash-pricing', followLiveAgent: false };
    state = applyStreamEvent(
      state,
      makeEvent({ event_id: 'e2', sequence: 2, page_hash: 'hash-about' }),
    );
    expect(state.selectedPageHash).toBe('hash-pricing');
    expect(state.activeVisualFocus?.pageHash).toBe('hash-about');
  });
});

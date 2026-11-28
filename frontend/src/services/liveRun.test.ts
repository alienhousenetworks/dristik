import { describe, expect, it } from 'vitest';
import { applyStreamEvent, mergeLiveStatus, mergePolledRun } from './liveRun';

const run = {
  status: 'ingesting',
  progress_percentage: 20,
  current_step: 'Crawling',
};

describe('applyStreamEvent', () => {
  it('keeps the pipeline stage when a progressive report event arrives', () => {
    const next = applyStreamEvent(run, {
      stage: 'progressive_report_ready',
      progress: 35,
      message: 'Progressive Report Ready: Sub-Phase 1.1',
    });
    expect(next.status).toBe('ingesting');
    expect(next.progress_percentage).toBe(35);
    expect(next.current_step).toContain('Sub-Phase 1.1');
  });

  it('ignores heartbeat frames for the step text and does not rewind progress', () => {
    const next = applyStreamEvent(run, { stage: 'heartbeat', progress: 10, message: 'Crawling' });
    expect(next.status).toBe('ingesting');
    expect(next.progress_percentage).toBe(20);
    expect(next.current_step).toBe('Crawling');
  });

  it('accepts a real stage change', () => {
    const next = applyStreamEvent(run, { stage: 'planning', progress: 40, message: 'Planning' });
    expect(next.status).toBe('planning');
    expect(next.progress_percentage).toBe(40);
  });
});

describe('mergeLiveStatus', () => {
  it('keeps a newer stream stage when the database poll is behind', () => {
    expect(mergeLiveStatus('specialist_execution', 'ingesting')).toBe('specialist_execution');
  });

  it('accepts pause, resume, and completion', () => {
    expect(mergeLiveStatus('specialist_execution', 'paused')).toBe('paused');
    expect(mergeLiveStatus('paused', 'ingesting')).toBe('ingesting');
    expect(mergeLiveStatus('scoring', 'completed')).toBe('completed');
    expect(mergeLiveStatus('completed', 'scoring')).toBe('completed');
  });
});

describe('mergePolledRun', () => {
  it('keeps the live graph and does not rewind progress', () => {
    const prev = {
      status: 'planning',
      progress_percentage: 48,
      current_step: 'Planning the audit',
      graph: { progress_percentage: 48 },
      report: undefined,
    };
    const next = mergePolledRun(prev, {
      status: 'ingesting',
      progress_percentage: 20,
      current_step: 'Crawling',
      graph: { progress_percentage: 20 },
      report: undefined,
    });
    expect(next.status).toBe('planning');
    expect(next.progress_percentage).toBe(48);
    expect(next.current_step).toBe('Planning the audit');
    expect(next.graph).toEqual({ progress_percentage: 48 });
  });
});

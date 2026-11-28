export const LIVE_RUN_STAGES = new Set([
  'queued',
  'ingesting',
  'deterministic_analysis',
  'planning',
  'specialist_execution',
  'adversarial_verification',
  'scoring',
  'executive_synthesis',
  'completed',
  'failed',
  'paused',
  'stopped',
]);

export interface LiveStreamPayload {
  stage?: string;
  progress?: number;
  message?: string;
  data?: { report_ready?: boolean };
}

export interface LiveRunFields {
  status: string;
  progress_percentage: number;
  current_step: string;
}

/**
 * Apply one server-sent event onto the audit the page is showing.
 * Heartbeats and progressive-report notices must not replace the pipeline stage.
 */
export function applyStreamEvent<T extends LiveRunFields>(prev: T, payload: LiveStreamPayload): T {
  const stage = payload.stage || '';
  const nextStatus = LIVE_RUN_STAGES.has(stage) ? stage : prev.status;
  const progress = typeof payload.progress === 'number' ? payload.progress : prev.progress_percentage;
  const step = stage !== 'heartbeat' && payload.message ? payload.message : prev.current_step;
  return {
    ...prev,
    status: nextStatus,
    progress_percentage: Math.max(prev.progress_percentage || 0, progress || 0),
    current_step: step,
  };
}

export function isTerminalRunStatus(status: string | undefined): boolean {
  return status === 'completed' || status === 'failed' || status === 'stopped';
}

const STAGE_ORDER = [
  'queued',
  'ingesting',
  'deterministic_analysis',
  'planning',
  'specialist_execution',
  'adversarial_verification',
  'scoring',
  'executive_synthesis',
];

/** A slower poll must not move the pipeline backwards over a newer stream event. */
export function mergeLiveStatus(prev: string, next: string | undefined): string {
  if (!next) return prev;
  if (next === 'completed' || next === 'failed' || next === 'stopped' || next === 'paused') return next;
  if (prev === 'completed' || prev === 'failed' || prev === 'stopped') return prev;
  if (prev === 'paused') return next;
  const prevRank = STAGE_ORDER.indexOf(prev);
  const nextRank = STAGE_ORDER.indexOf(next);
  if (nextRank === -1) return prev;
  if (prevRank === -1) return next;
  return nextRank >= prevRank ? next : prev;
}

export interface PolledRunFields extends LiveRunFields {
  report?: unknown;
  telemetry?: unknown;
  updated_at?: string;
  graph?: unknown;
}

export function mergePolledRun<T extends PolledRunFields>(prev: T, data: T): T {
  const status = mergeLiveStatus(prev.status, data.status);
  const progress = Math.max(prev.progress_percentage || 0, data.progress_percentage || 0);
  const acceptedServer = status === (data.status || prev.status);
  const useServerStep =
    acceptedServer && (data.progress_percentage || 0) >= (prev.progress_percentage || 0) && !!data.current_step;
  return {
    ...prev,
    ...data,
    status,
    progress_percentage: progress,
    current_step: useServerStep ? data.current_step : prev.current_step,
    report: data.report ?? prev.report,
    telemetry: data.telemetry ?? prev.telemetry,
    updated_at: data.updated_at || prev.updated_at,
    graph: prev.graph,
  };
}

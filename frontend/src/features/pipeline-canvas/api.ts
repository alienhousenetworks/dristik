import { useEffect, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';

/* ------------------------------------------------------------------ types */

export interface CanvasSection {
  section_id: string;
  title: string;
  description: string;
  order: number;
  node_ids: string[];
}

export interface CanvasNode {
  node_id: string;
  section_id: string;
  section_title: string;
  title: string;
  description: string;
  agent_name: string;
  dependencies: string[];
  status: string;
  can_run_separately: boolean;
  pipeline_only: boolean;
  missing_dependencies: string[];
  started_at: string | null;
  completed_at: string | null;
  duration_ms: number;
  error_message: string | null;
  evidence_count: number;
  claims_count: number;
  findings_count: number;
  output_summary: string | null;
}

export interface CanvasAgent {
  agent_id: string;
  agent_name: string;
  domain: string;
  description: string;
  capabilities: string[];
  allowed_models: string[];
  execution_mode: 'deterministic' | 'hybrid' | 'model';
  dependencies: string[];
  required_evidence: string[];
  forbidden_operations: string[];
  token_budget: number;
  timeout_sec: number;
  risk_level: string;
  wave: number | null;
  node_id: string | null;
  task_card: string;
  status: string;
  mode: string | null;
  claims_count: number;
  unavailable_reason: string | null;
  missing_dependencies: string[];
  can_run_separately: boolean;
}

/** A pipeline worker: an engine, gate or non-registry agent that runs inside a step. */
export interface CanvasWorker {
  worker_id: string;
  name: string;
  mode: 'code' | 'ai' | 'hybrid';
  description: string;
  node_id: string;
  order: number;
  status: string;
  summary: string | null;
  unavailable_reason: string | null;
  duration_ms: number | null;
  updated_at: string | null;
}

export interface CanvasJobs {
  active: string | null;
  queued: string[];
  last_result: {
    job: string;
    success: boolean;
    error: string | null;
    failed_node: string | null;
    finished_at: string;
  } | null;
  full_run_active: boolean;
}

export interface CanvasPayload {
  analysis_id: string;
  website_url: string;
  run_status: string;
  can_execute: boolean;
  graph: {
    progress_percentage: number;
    completed_nodes: number;
    total_nodes: number;
    is_paused: boolean;
    sections: CanvasSection[];
    nodes: Record<string, CanvasNode>;
    jobs: CanvasJobs;
  };
  node_agents: Record<string, string[]>;
  agents: Record<string, CanvasAgent>;
  node_workers: Record<string, string[]>;
  workers: Record<string, CanvasWorker>;
  total_workers: number;
  total_agents: number;
  total_waves: number;
  trace_cursor: number;
}

export type TraceKind =
  | 'node.started'
  | 'node.finished'
  | 'node.log'
  | 'agent.started'
  | 'agent.finished'
  | 'llm.started'
  | 'llm.completed'
  | 'llm.failed'
  | 'logs';

export interface TraceEvent {
  event_id: string;
  seq: number;
  kind: TraceKind;
  node_id: string | null;
  agent_id: string | null;
  created_at: string;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  payload: Record<string, any>;
}

export interface AgentIo {
  agent_id: string;
  result: Record<string, unknown> | null;
  prompt_templates: { specialist_system: string; task_card: string | null };
  worker: (Omit<CanvasWorker, 'order' | 'status' | 'summary' | 'unavailable_reason' | 'duration_ms' | 'updated_at'>) | null;
}

/* ------------------------------------------------------------------ status */

const TERMINAL_RUN = ['completed', 'failed', 'stopped', 'cancelled'];

export function isCanvasLive(data: CanvasPayload | undefined): boolean {
  if (!data) return false;
  const jobs = data.graph.jobs;
  if (jobs.active || jobs.queued.length > 0 || jobs.full_run_active) return true;
  if (!TERMINAL_RUN.includes(String(data.run_status).toLowerCase())) return true;
  if (Object.values(data.graph.nodes).some((n) => n.status === 'running')) return true;
  if (Object.values(data.agents).some((a) => a.status === 'running')) return true;
  return Object.values(data.workers ?? {}).some((w) => w.status === 'running');
}

/* ------------------------------------------------------------------ queries */

export function useCanvas(auditId: string | null) {
  return useQuery({
    queryKey: ['pipeline-canvas', auditId],
    queryFn: () => api.get<CanvasPayload>(`/analyses/${auditId}/pipeline-canvas`),
    enabled: Boolean(auditId),
    refetchInterval: (q) => (isCanvasLive(q.state.data as CanvasPayload | undefined) ? 2500 : false),
  });
}

export function useAgentIo(auditId: string | null, agentId: string | null) {
  return useQuery({
    queryKey: ['pipeline-canvas', auditId, 'agent-io', agentId],
    queryFn: () => api.get<AgentIo>(`/analyses/${auditId}/agents/${agentId}/io`),
    enabled: Boolean(auditId && agentId),
    staleTime: 10_000,
  });
}

const MAX_EVENTS = 4000;

/**
 * Trace events for the whole run, or one step / one agent. Loads the latest window, then polls
 * with a cursor while `live` so new input, prompts, thinking, output and logs stream in.
 */
export function useTrace(
  auditId: string | null,
  scope: { nodeId?: string | null; agentId?: string | null },
  live: boolean,
  initialLimit = 400,
) {
  const [events, setEvents] = useState<TraceEvent[]>([]);
  const [loading, setLoading] = useState(false);
  const cursorRef = useRef(0);
  /** False until the first window is in: polling from cursor 0 would fetch the oldest events. */
  const readyRef = useRef(false);
  const key = `${auditId}|${scope.nodeId ?? ''}|${scope.agentId ?? ''}`;

  useEffect(() => {
    if (!auditId) return;
    let cancelled = false;
    cursorRef.current = 0;
    readyRef.current = false;
    setEvents([]);
    setLoading(true);
    api
      .get<{ events: TraceEvent[]; cursor: number }>(`/analyses/${auditId}/trace`, {
        node_id: scope.nodeId ?? undefined,
        agent_id: scope.agentId ?? undefined,
        latest: true,
        limit: initialLimit,
      })
      .then((res) => {
        if (cancelled) return;
        cursorRef.current = res.cursor;
        setEvents(res.events);
      })
      .catch(() => undefined)
      .finally(() => {
        if (cancelled) return;
        readyRef.current = true;
        setLoading(false);
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  useEffect(() => {
    if (!auditId || !live) return;
    let cancelled = false;
    let inFlight = false;
    const tick = async () => {
      // On a slow connection wait for the last answer instead of stacking requests.
      if (inFlight || !readyRef.current) return;
      inFlight = true;
      try {
        const res = await api.get<{ events: TraceEvent[]; cursor: number }>(`/analyses/${auditId}/trace`, {
          node_id: scope.nodeId ?? undefined,
          agent_id: scope.agentId ?? undefined,
          since: cursorRef.current,
          limit: 500,
        });
        if (cancelled || res.events.length === 0) return;
        cursorRef.current = res.cursor;
        setEvents((prev) => {
          const seen = new Set(prev.map((e) => e.event_id));
          const merged = prev.concat(res.events.filter((e) => !seen.has(e.event_id)));
          return merged.length > MAX_EVENTS ? merged.slice(-MAX_EVENTS) : merged;
        });
      } catch {
        /* transient; next tick retries */
      } finally {
        inFlight = false;
      }
    };
    const handle = window.setInterval(tick, 1500);
    void tick();
    return () => {
      cancelled = true;
      window.clearInterval(handle);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, live]);

  return { events, loading };
}

/* ------------------------------------------------------------------ actions */

export type RunTarget =
  | { kind: 'agent'; id: string }
  | { kind: 'node'; id: string }
  | { kind: 'section'; id: string }
  | { kind: 'plan'; id: string; mode: 'upstream' | 'downstream' };

export function useRunTarget(auditId: string | null) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (target: RunTarget) => {
      switch (target.kind) {
        case 'agent':
          return api.post(`/analyses/${auditId}/agents/${encodeURIComponent(target.id)}/run`);
        case 'node':
          return api.post(`/analyses/${auditId}/nodes/${target.id}/run`);
        case 'section':
          return api.post(`/analyses/${auditId}/sections/${target.id}/run`);
        case 'plan':
          return api.post(`/analyses/${auditId}/nodes/${target.id}/run-plan`, undefined, { mode: target.mode });
      }
    },
    onSettled: () => void qc.invalidateQueries({ queryKey: ['pipeline-canvas', auditId] }),
  });
}

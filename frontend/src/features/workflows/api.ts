import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, ApiError } from '@/api/client';

export interface Field {
  key: string; label: string; type: string; required?: boolean; default?: unknown; options?: [string, string][]; help?: string;
  min?: number; max?: number; show_if?: Record<string, unknown>;
}
export interface NodeType { label: string; category: string; summary: string; ports: string[]; start?: boolean; fields: Field[] }
export interface ToolArg { name: string; type: string; label: string; default: unknown; options?: string[]; min?: number; max?: number; required?: boolean }
export interface Tool { key: string; label: string; description: string; permission: string; args: ToolArg[]; external_cost?: boolean; vault?: boolean }
export interface ModelOption { id: string; label: string; available: boolean; provider?: string; model?: string }
export interface Meta {
  node_types: Record<string, NodeType>; events: Record<string, { label: string; source: string }>; operators: Record<string, string>;
  tools: Tool[]; models: ModelOption[]; can: { edit: boolean; approve: boolean; run_paid_tools: boolean };
}
export interface GNode { id: string; type: string; name: string; position: { x: number; y: number }; config: Record<string, unknown> }
export interface GEdge { id: string; source: string; target: string; port: string }
export interface Graph { nodes: GNode[]; edges: GEdge[]; settings?: { max_parallel?: number; max_run_cost_usd?: number; run_timeout_minutes?: number } }
export interface Problem { node_id: string | null; field: string | null; message: string }
export interface Validation {
  valid: boolean; errors: Problem[]; warnings: Problem[]; order: string[]; parallel_groups: string[][]; estimated_max_cost_usd: number;
  permissions_needed: string[];
}
export type WfStatus = 'draft' | 'active' | 'paused' | 'archived';
export interface Workflow {
  workflow_id: string; name: string; description: string; status: WfStatus; published_version: number | null; template_key: string | null;
  start_type: 'manual' | 'schedule' | 'event' | null; trigger_event: string | null; next_fire_at: string | null; created_by: string;
  created_at: string; updated_at: string; has_unpublished_changes: boolean; start: { type: string; config: Record<string, unknown> };
  graph: Graph; versions?: { version: number; published_by: string; published_at: string; note: string }[];
  stats?: { runs: number; succeeded: number; failed: number; last_run_at: string | null; cost_usd: number }; node_count?: number;
}
export type RunStatus = 'queued' | 'running' | 'waiting_approval' | 'paused' | 'retry_wait' | 'succeeded' | 'failed' | 'cancelled';
export type NodeStatus = 'pending' | 'running' | 'retry_wait' | 'waiting_approval' | 'succeeded' | 'failed' | 'skipped' | 'cancelled' | 'rejected';
export interface Progress { current: string[]; completed: number; failed: string[]; skipped: number; total: number; retries: number; duration_s: number | null }
export interface Run {
  run_id: string; workflow_id: string; workflow_name?: string; version: number; status: RunStatus; trigger_type: string;
  trigger: Record<string, unknown>; created_by: string; created_at: string; started_at: string | null; finished_at: string | null; error: string | null;
  input_tokens: number; output_tokens: number; cost_usd: number; unpriced_calls: number; model_calls: number; api_calls: number;
  external_api_calls: number; resume_count: number; estimated_max_cost_usd: number | null; is_test: number; progress: Progress;
  cancel_requested: number; pause_requested: number;
}
export interface LogLine { at: string; kind: string; [k: string]: unknown }
export interface NodeRun {
  node_id: string; node_type: string; status: NodeStatus; attempt: number; port: string | null; started_at: string | null; finished_at: string | null;
  next_attempt_at: string | null; input: unknown; output: unknown; error: string | null; input_tokens: number; output_tokens: number;
  cost_usd: number; unpriced_calls: number; model: string | null; model_calls: number; api_calls: number; external_api_calls: number;
  logs: LogLine[]; duration_s: number | null;
}
export interface Approval {
  approval_id: string; run_id: string; workflow_id: string; workflow_name?: string; node_id: string; status: 'pending' | 'approved' | 'rejected' | 'expired' | 'cancelled';
  message: string; approvers: string[]; context: Record<string, unknown>; requested_at: string; expires_at: string; decided_by: string | null;
  decided_at: string | null; note: string | null;
}
export interface Artifact { artifact_id: string; node_id: string; kind: string; title: string; mime: string; created_at: string; size: number }
export interface AuditRow { audit_id: string; workflow_id: string | null; run_id: string | null; actor: string; action: string; at: string; detail: Record<string, unknown> }
export interface RunDetail extends Run { graph: Graph; nodes: Record<string, NodeRun>; approvals: Approval[]; artifacts: Artifact[]; audit: AuditRow[] }
export interface Template { key: string; template_id?: string; name: string; description: string; category: string; builtin: boolean; node_count: number; graph: Graph; created_at?: string; created_by?: string }
export interface Costs {
  days: number; note: string;
  totals: { runs: number; cost_usd: number; input_tokens: number; output_tokens: number; model_calls: number; api_calls: number; external_api_calls: number; unpriced_calls: number; estimated_max_cost_usd: number };
  by_workflow: { workflow_id: string; name: string | null; runs: number; cost_usd: number; tokens: number; model_calls: number; api_calls: number; estimated_max_cost_usd: number | null; unpriced_calls: number }[];
  by_day: { day: string; runs: number; cost_usd: number; tokens: number }[];
  by_model: { model: string; calls: number; input_tokens: number; output_tokens: number; cost_usd: number; unpriced_calls: number }[];
}
export interface EventRow { event_id: string; event_type: string; source: string; occurred_at: string | null; created_at: string; dispatched: number; payload: Record<string, unknown> }
export interface Detector { label: string; source: string; listening: boolean; detector: { last_run_at: string; status: string; detail: string } | null }

const KEY = 'workflows';
export const base = (pid: string) => `/projects/${pid}/workflows`;
export const ACTIVE: RunStatus[] = ['queued', 'running', 'waiting_approval', 'paused', 'retry_wait'];

function useW<T>(pid: string | undefined, path: string, query?: Record<string, string | undefined>, opts: { enabled?: boolean; refetch?: number | false | ((data: T | undefined) => number | false) } = {}) {
  const q = query ? Object.fromEntries(Object.entries(query).filter(([, v]) => v !== undefined && v !== '')) as Record<string, string> : undefined;
  return useQuery({ queryKey: [KEY, pid, path, q], queryFn: () => api.get<T>(`${base(pid!)}${path}`, q), enabled: Boolean(pid) && (opts.enabled ?? true),
    refetchInterval: (s) => (typeof opts.refetch === 'function' ? opts.refetch(s.state.data as T | undefined) : opts.refetch ?? false) });
}
export function useWMutation<B, R = unknown>(pid: string, method: 'post' | 'put' | 'delete', path: (b: B) => string, body?: (b: B) => unknown) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (b: B) => (method === 'delete' ? api.delete<R>(`${base(pid)}${path(b)}`) : api[method]<R>(`${base(pid)}${path(b)}`, body ? body(b) : b)),
    onSuccess: () => void qc.invalidateQueries({ queryKey: [KEY, pid] }),
  });
}

export const useMeta = (pid?: string) => useW<Meta>(pid, '/meta');
export const useWorkflows = (pid?: string, archived = false) => useW<{ workflows: Workflow[] }>(pid, '', { include_archived: archived ? 'true' : undefined });
export const useWorkflow = (pid?: string, wid?: string | null) => useW<Workflow>(pid, `/${wid}`, undefined, { enabled: Boolean(wid) });
export const useTemplates = (pid?: string) => useW<{ templates: Template[] }>(pid, '/templates');
/** Poll fast while a run can still change. */
const isActive = (r: { status: RunStatus }) => ACTIVE.includes(r.status);
export const useRuns = (pid?: string, q: { workflow_id?: string; status?: string; limit?: string } = {}, poll = false) =>
  useW<{ runs: Run[] }>(pid, '-runs', q, { refetch: poll ? (d) => (d && !d.runs.some(isActive) ? 15_000 : 3000) : false });
export const useRun = (pid?: string, rid?: string | null, poll = true) => useW<RunDetail>(pid, `-runs/${rid}`, undefined, { enabled: Boolean(rid), refetch: poll ? (d) => (d && !isActive(d) ? false : 3000) : false });
export const useApprovals = (pid?: string, status?: string) => useW<{ approvals: Approval[] }>(pid, '-approvals', { status }, { refetch: 10000 });
export const useCosts = (pid?: string, days = 30) => useW<Costs>(pid, '-costs', { days: String(days) });
export const useEvents = (pid?: string) => useW<{ events: EventRow[]; detectors: Record<string, Detector> }>(pid, '-events');
export const useWorkflowAudit = (pid?: string, wid?: string | null) => useW<{ audit: AuditRow[] }>(pid, `/${wid}/audit`, undefined, { enabled: Boolean(wid) });

/** The structured part of a 422 (validation errors), when the API sent one. */
export function problems(err: unknown): { message: string; errors: Problem[]; warnings: Problem[] } | null {
  if (!(err instanceof ApiError)) return null;
  const raw = (err.rawBody as { detail?: unknown } | undefined)?.detail;
  if (raw && typeof raw === 'object' && 'message' in raw) {
    const d = raw as { message: string; errors?: Problem[]; warnings?: Problem[] };
    return { message: d.message, errors: d.errors ?? [], warnings: d.warnings ?? [] };
  }
  return null;
}
export function errorText(err: unknown): string {
  const p = problems(err);
  if (p) return p.message;
  return err instanceof ApiError ? err.detail : err instanceof Error ? err.message : String(err);
}

export const usd = (v: number | null | undefined) => (v === null || v === undefined ? '—' : v < 0.01 && v > 0 ? `$${v.toFixed(4)}` : `$${v.toFixed(2)}`);
export const secs = (v: number | null | undefined) => (v === null || v === undefined ? '—' : v < 60 ? `${v.toFixed(0)}s` : v < 3600 ? `${Math.floor(v / 60)}m ${Math.round(v % 60)}s` : `${(v / 3600).toFixed(1)}h`);
export const when = (s: string | null | undefined) => (s ? new Date(s).toLocaleString() : '—');
export const num = (v: number | null | undefined) => (v === null || v === undefined ? '—' : v.toLocaleString());

export function defaults(meta: Meta, type: string): Record<string, unknown> {
  return Object.fromEntries((meta.node_types[type]?.fields ?? []).filter((f) => f.default !== undefined).map((f) => [f.key, f.default]));
}

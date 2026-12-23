import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, ApiError } from '@/api/client';

const B = '/platform';
const KEY = ['platform'];

export function errText(err: unknown): string {
  if (err instanceof ApiError) return err.detail;
  return err instanceof Error ? err.message : String(err);
}

export interface Agg {
  key?: string | null; label?: string; day?: string; calls: number; requests: number | null; input_tokens: number | null; output_tokens: number | null;
  cached_tokens: number | null; cost_usd: number | null; actual_usd: number | null; unpriced: number | null; errors: number | null; cache_hits: number | null;
}
export interface Budget {
  budget_id: string; scope: 'ai' | 'jobs'; feature: string; period: 'day' | 'month'; limit_usd: number | null; limit_calls: number | null; limit_jobs: number | null;
  max_concurrent: number | null; enforcement: 'block' | 'warn'; warn_at_pct: number; updated_by: string | null; updated_at: string;
  spent_usd?: number; spent_calls?: number; used_pct?: number; state?: 'ok' | 'warning' | 'exceeded';
}
export interface Usage {
  days: number; since: string; totals: Agg & { estimated_usd: number }; by_feature: Agg[]; by_model: Agg[]; by_workflow: Agg[]; by_day: Agg[]; by_execution: Agg[];
  features: Record<string, string>; budgets: Budget[];
}
export interface AiCall {
  call_id: string; feature: string; workflow_id: string | null; execution_id: string | null; source: string; provider: string | null; model: string | null;
  input_tokens: number; output_tokens: number; cached_tokens: number; requests: number; cost_usd: number | null; cost_basis: string; status: string;
  error: string | null; created_at: string;
}
export interface Execution {
  source: 'job' | 'workflow' | 'ai_visibility' | 'integration'; id: string; kind: string; feature: string; label: string; subject: string | null; project_id: string | null;
  status: string; raw_status: string; created_at: string; started_at: string | null; finished_at: string | null; duration_s: number | null; attempts: number | null;
  max_attempts: number | null; error: string | null; next_retry_at?: string | null; dead_letter: boolean; cancel_requested: boolean; can_cancel: boolean; can_retry: boolean;
  detail?: string | null; counts?: Record<string, number>;
  ai: { calls: number; cost_usd: number; unpriced_calls: number; input_tokens: number; output_tokens: number } | null;
}
export interface Executions { since: string; items: Execution[]; counts: Record<string, number>; dead_letter: number; unavailable_sources: Record<string, string> }
export interface Link { kind: string; id: string; label: string; relation: string; traceable: boolean }
export interface Envelope {
  kind: string; id: string; label: string; classification: string; classification_meaning: string; presentable_as_measurement: boolean; value: unknown; state: string;
  tenant: { org_id: string; project_id: string | null }; source: string; collected_at: string | null; method: string; method_kind: string; reference: string | null;
  processing_version: string; confidence: number | null; confidence_basis: string | null;
  freshness: { age_hours: number | null; expected_within_hours: number | null; stale: boolean };
  supporting_content: string | null; supporting_content_sha256: string | null; methodology: string; fields: Record<string, unknown>; links: Link[];
  synthetic: boolean; validation: string[];
}
export interface Check {
  key: string; title: string; category: string; status: 'pass' | 'warn' | 'fail' | 'error' | 'not_applicable'; count: number; detail: string; samples: string[];
  evidence_kind?: string | null; last_collected_at?: string | null; expected_within_hours?: number;
}
export interface HealthRun { run_id: string; started_at: string; finished_at?: string | null; status: string; summary: Record<string, number>; checks: Check[]; trigger?: string }
export interface Entity {
  key: string; label: string; storage: string; table: string | null; identity: string; tenant: string; history: string; evidence: string | null;
  count: number | null; last_at: string | null; available: boolean; note?: string; trace?: string;
}

export const usd = (v: number | null | undefined, digits = 4) => (v === null || v === undefined ? '—' : `$${Number(v).toFixed(digits)}`);
export const num = (v: number | null | undefined) => (v === null || v === undefined ? '—' : Number(v).toLocaleString());

export const useUsage = (days: number) => useQuery({ queryKey: [...KEY, 'usage', days], queryFn: () => api.get<Usage>(`${B}/ai-usage`, { days }) });
export interface UnitStat { samples: number; p50_usd: number; p90_usd: number; mean_usd: number; max_usd: number; total_usd: number }
export interface UnitCosts {
  days: number; scope: string; calls_read: number; truncated: boolean; notes: string;
  per_call: (UnitStat & { feature: string; label: string })[];
  per_check_by_engine: (UnitStat & { engine: string })[];
  per_execution: (UnitStat & { feature: string; label: string })[];
  per_project_month: UnitStat & { top: { org_id: string; project_id: string; cost_usd: number; monthly_usd: number }[] };
  unpriced_calls: Record<string, number>;
}
export const useUnitCosts = (days: number, allOrgs: boolean) => useQuery({
  queryKey: [...KEY, 'unit-costs', days, allOrgs],
  queryFn: () => api.get<UnitCosts>(`${B}/ai-usage/unit-costs`, { days, ...(allOrgs ? { all_orgs: true } : {}) }),
});
export const useCalls = (feature?: string, execution_id?: string) => useQuery({
  queryKey: [...KEY, 'calls', feature ?? '', execution_id ?? ''],
  queryFn: () => api.get<{ calls: AiCall[] }>(`${B}/ai-usage/calls`, { ...(feature ? { feature } : {}), ...(execution_id ? { execution_id } : {}), limit: 100 }),
});
export const useBudgets = () => useQuery({ queryKey: [...KEY, 'budgets'], queryFn: () => api.get<{ budgets: Budget[]; features: Record<string, string>; job_features: string[] }>(`${B}/budgets`) });
export const useExecutions = (f: { days: number; source?: string; status?: string }) => useQuery({
  queryKey: [...KEY, 'executions', f], refetchInterval: 15_000, refetchIntervalInBackground: false,
  queryFn: () => api.get<Executions>(`${B}/executions`, { days: f.days, ...(f.source ? { source: f.source } : {}), ...(f.status ? { status: f.status } : {}) }),
});
export const useClasses = () => useQuery({ queryKey: [...KEY, 'classes'], queryFn: () => api.get<{ classes: { key: string; description: string; presentable_as_measurement: boolean }[]; kinds: string[] }>(`${B}/evidence/classes`) });
export const useRecent = (kind: string) => useQuery({ queryKey: [...KEY, 'recent', kind], enabled: !!kind,
  queryFn: () => api.get<{ items: { id: string; label: string; at: string | null; status: string }[] }>(`${B}/evidence/${kind}`) });
export const useTrace = (kind: string, id: string) => useQuery({ queryKey: [...KEY, 'trace', kind, id], enabled: !!kind && !!id, retry: false,
  queryFn: () => api.get<Envelope>(`${B}/evidence/${kind}/trace`, { id }) });
export const useHealth = () => useQuery({ queryKey: [...KEY, 'health'], queryFn: () => api.get<{ latest: HealthRun | null; history: HealthRun[] }>(`${B}/data-health`) });
export const useEntities = () => useQuery({ queryKey: [...KEY, 'entities'], queryFn: () => api.get<{ entities: Entity[] }>(`${B}/entities`) });

export function useAct<TBody, TOut = unknown>(fn: (b: TBody) => Promise<TOut>) {
  const qc = useQueryClient();
  return useMutation({ mutationFn: fn, onSuccess: () => qc.invalidateQueries({ queryKey: KEY }) });
}

export const actions = {
  putBudget: (b: Partial<Budget> & { scope: 'ai' | 'jobs' }) => api.put<{ budget: Budget }>(`${B}/budgets`, b),
  deleteBudget: (id: string) => api.delete<{ deleted: boolean }>(`${B}/budgets/${id}`),
  cancel: (e: { source: string; id: string }) => api.post<{ state: string }>(`${B}/executions/${e.source}/${encodeURIComponent(e.id)}/cancel`),
  retry: (e: { source: string; id: string }) => api.post<{ state: string }>(`${B}/executions/${e.source}/${encodeURIComponent(e.id)}/retry`),
  runHealth: () => api.post<HealthRun>(`${B}/data-health/run`),
};

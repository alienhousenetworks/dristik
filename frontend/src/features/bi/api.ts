import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, ApiError, API_BASE } from '@/api/client';

export type Evidence = 'MEASURED' | 'DERIVED' | 'ESTIMATED';
export type SourceStatus = 'MEASURED' | 'NOT_CONNECTED' | 'NOT_MEASURED' | 'UNAVAILABLE' | 'NOT_CONFIGURED' | 'RESTRICTED';
export type ChartType = 'auto' | 'kpi' | 'line' | 'bar' | 'stacked_bar' | 'pie' | 'table';
export type Compare = 'previous_period' | 'previous_year' | null;

export interface Dataset {
  key: string; label: string; group: string; description: string; source: string; evidence: Evidence; freshness_hours: number; dimensions: string[];
  link: string; windowed: boolean; sensitive: boolean; metrics: string[]; allowed: boolean;
}
export interface Dimension { key: string; label: string; kind?: string; description?: string; multi?: boolean }
export interface Metric {
  key: string; label: string; dataset: string; aggregation: string; definition: string; unit: string; lower_is_better: boolean; dimensions: string[];
  source: string; evidence: Evidence; freshness_hours: number; entity_scoped: boolean;
}
export interface Catalog { groups: string[]; datasets: Dataset[]; dimensions: Dimension[]; metrics: Metric[]; presets: string[]; examples: string[] }

export interface Filter { dimension: string; op: 'in' | 'not_in' | 'contains' | 'not_empty'; values: string[] }
export interface DateRange { preset: string; start?: string; end?: string }
export interface Plan {
  metrics: string[]; dimensions: string[]; filters: Filter[]; date_range: DateRange; compare: Compare;
  sort?: { by: string; on: 'value' | 'change' | 'change_pct'; direction: 'asc' | 'desc' } | null;
  limit?: number; chart?: ChartType; granularity?: 'day' | 'week' | 'month';
  having?: { metric: string; on: string; op: string; value: number } | null;
}
export interface Column { key: string; label: string; kind: 'dimension' | 'metric' | 'previous' | 'change'; unit?: string; lower_is_better?: boolean }
export type Row = Record<string, unknown>;
export interface Coverage {
  dataset: string; label: string; status: SourceStatus; reason: string | null; rows_scanned: number | null; last_data_at: string | null;
  fresh?: boolean | null; freshness_hours: number; evidence: Evidence; window?: unknown; notes?: string[]; observations?: { scheduled: number; valid: number };
}
export interface Source { dataset: string; label: string; source: string; evidence: Evidence; link: string }
export interface Chart { type: ChartType; x: string | null; series: string | null; y: string[]; compare: boolean; units: Record<string, string> }
export interface Reference { dataset: string; row: Row; records: Row[] }
export interface QueryResult {
  plan: Plan; interpretation: string; date_range: { start: string; end: string; days: number; compare?: { start: string; end: string } | null };
  columns: Column[]; rows: Row[]; totals: Row; rows_total: number; truncated: boolean; metrics: Metric[]; coverage: Coverage[]; warnings: string[];
  explanations: string[]; sources: Source[]; references: Reference[]; chart: Chart; validation: { passed: boolean; checks: { check: string; passed: boolean; detail?: string }[] };
  executed_at: string; duration_ms: number;
}
export interface Answer {
  seq?: number; question?: string; intent: string; interpreter?: string | null; headline: string; interpretation?: string; metrics_used?: Metric[];
  date_range?: QueryResult['date_range']; coverage?: Coverage[]; result?: Pick<QueryResult, 'columns' | 'rows' | 'totals' | 'rows_total' | 'truncated' | 'chart'>;
  chart?: Chart; sources?: Source[]; references?: Reference[]; evidence?: Row[]; warnings?: string[]; explanations?: string[];
  validation?: QueryResult['validation']; plan?: Plan; focus?: Row; suggestions?: string[]; steps?: string[]; summary?: string[];
  saved_query?: SavedQuery; trend?: { columns: Column[]; rows: Row[]; marker: string };
}
export interface Turn { turn_id: string; seq: number; question: string; intent: string; interpreter: string; answer: Answer; created_at: string }
export interface Session { session_id: string; title: string; created_at: string; updated_at: string; turns?: Turn[] | number }
export interface SavedQuery { query_id: string; title: string; question: string | null; plan: Plan; chart: Record<string, unknown>; created_by: string; created_at: string; updated_at: string }
export interface Widget { widget_id?: string; title: string; note?: string; plan: Plan }
export interface Share { share_id: string; report_id: string; title: string; expires_at: string; revoked_at: string | null; views: number; last_viewed_at: string | null;
  created_by: string; created_at: string; active: boolean; token?: string | null }
export interface Report { report_id: string; title: string; description: string; widgets: Widget[]; created_by: string; created_at: string; updated_at: string; shares?: Share[] }
export interface ReportRun { report_id: string; title: string; description: string; generated_at: string; summary: string[];
  widgets: (Widget & { result?: QueryResult; error?: string })[] }
export interface ExportRow { export_id: string; kind: 'query' | 'report'; format: 'csv' | 'json' | 'pdf'; title: string; ref_id: string | null; status: 'ready' | 'failed';
  error: string | null; filename: string | null; media_type: string | null; size_bytes: number | null; rows: number | null; created_by: string; created_at: string; expires_at: string }
export interface HistoryRow { log_id: string; user_id: string; source: string; question: string | null; plan: Plan | null; status: string; error: string | null;
  rows: number | null; duration_ms: number | null; created_at: string }
export interface Settings { sensitive_roles: string[]; analyst_llm: boolean; roles: string[]; sensitive_datasets: string[]; updated_by?: string; updated_at?: string }
export interface PublicReport { title: string; description: string; generated_at: string; expires_at: string; summary: string[];
  widgets: { title: string; note?: string; error?: string | null; result: Omit<QueryResult, 'plan' | 'references' | 'validation' | 'executed_at' | 'duration_ms'> | null }[] }

export const emptyPlan = (metric = 'ai_visibility_pct'): Plan => ({ metrics: [metric], dimensions: [], filters: [], date_range: { preset: 'last_28_days' }, compare: null,
  sort: null, limit: 50, chart: 'auto', granularity: 'day' });

export function errText(err: unknown): string {
  if (err instanceof ApiError) {
    const raw = (err.rawBody as { detail?: unknown } | undefined)?.detail;
    if (raw && typeof raw === 'object' && 'message' in raw) return String((raw as { message: string }).message);
    return err.detail;
  }
  return err instanceof Error ? err.message : String(err);
}

const P = (pid: string) => `/projects/${pid}/bi`;

export const useCatalog = () => useQuery({ queryKey: ['bi', 'catalog'], queryFn: () => api.get<Catalog>('/bi/catalog'), staleTime: 300_000 });
export const useSettings = () => useQuery({ queryKey: ['bi', 'settings'], queryFn: () => api.get<Settings>('/bi/settings') });
export const useCoverage = (pid?: string) => useQuery({ queryKey: ['bi', pid, 'coverage'], queryFn: () => api.get<Coverage[]>(`${P(pid!)}/coverage`), enabled: !!pid });
export const useSessions = (pid?: string) => useQuery({ queryKey: ['bi', pid, 'sessions'], queryFn: () => api.get<Session[]>(`${P(pid!)}/sessions`), enabled: !!pid });
export const useSession = (pid?: string, sid?: string | null) =>
  useQuery({ queryKey: ['bi', pid, 'session', sid], queryFn: () => api.get<Session & { turns: Turn[] }>(`${P(pid!)}/sessions/${sid}`), enabled: !!pid && !!sid });
export const useQueries = (pid?: string) => useQuery({ queryKey: ['bi', pid, 'queries'], queryFn: () => api.get<SavedQuery[]>(`${P(pid!)}/queries`), enabled: !!pid });
export const useReports = (pid?: string) => useQuery({ queryKey: ['bi', pid, 'reports'], queryFn: () => api.get<Report[]>(`${P(pid!)}/reports`), enabled: !!pid });
export const useShares = (pid?: string) => useQuery({ queryKey: ['bi', pid, 'shares'], queryFn: () => api.get<Share[]>(`${P(pid!)}/shares`), enabled: !!pid });
export const useExports = (pid?: string) => useQuery({ queryKey: ['bi', pid, 'exports'], queryFn: () => api.get<ExportRow[]>(`${P(pid!)}/exports`), enabled: !!pid });
export const useHistory = (pid?: string, mine = false) =>
  useQuery({ queryKey: ['bi', pid, 'history', mine], queryFn: () => api.get<HistoryRow[]>(`${P(pid!)}/history`, { mine: mine ? 'true' : undefined }), enabled: !!pid });

export function useRunQuery(pid?: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ plan, source = 'builder' }: { plan: Plan; source?: string }) => api.post<QueryResult>(`${P(pid!)}/query`, { plan, source }),
    onSettled: () => qc.invalidateQueries({ queryKey: ['bi', pid, 'history'] }),
  });
}
export const runQuery = (pid: string, plan: Plan, source = 'explorer') => api.post<QueryResult>(`${P(pid)}/query`, { plan, source });
export const drill = (pid: string, plan: Plan, row: Row, metric?: string) =>
  api.post<{ records: Row[]; row: Row; note: string | null }>(`${P(pid)}/drill`, { plan, row, metric });
export const dimensionValues = (pid: string, dimension: string, metric: string) =>
  api.post<{ values: string[] }>(`${P(pid)}/dimension-values`, { dimension, metric });

export function useAsk(pid?: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ sid, question }: { sid: string | null; question: string }) => {
      const id = sid ?? (await api.post<Session>(`${P(pid!)}/sessions`, {})).session_id;
      const answer = await api.post<Answer>(`${P(pid!)}/sessions/${id}/ask`, { question });
      return { sid: id, answer };
    },
    onSuccess: ({ sid }) => {
      qc.invalidateQueries({ queryKey: ['bi', pid, 'session', sid] });
      qc.invalidateQueries({ queryKey: ['bi', pid, 'sessions'] });
      qc.invalidateQueries({ queryKey: ['bi', pid, 'queries'] });
      qc.invalidateQueries({ queryKey: ['bi', pid, 'history'] });
    },
  });
}

function useInvalidating<V, R>(pid: string | undefined, keys: string[], fn: (v: V) => Promise<R>) {
  const qc = useQueryClient();
  return useMutation({ mutationFn: fn, onSuccess: () => keys.forEach((k) => qc.invalidateQueries({ queryKey: ['bi', pid, k] })) });
}
export const useDeleteSession = (pid?: string) => useInvalidating(pid, ['sessions'], (sid: string) => api.delete(`${P(pid!)}/sessions/${sid}`));
export const useSaveQuery = (pid?: string) =>
  useInvalidating(pid, ['queries'], (b: { title: string; plan: Plan; question?: string | null }) => api.post<SavedQuery>(`${P(pid!)}/queries`, b));
export const useDeleteQuery = (pid?: string) => useInvalidating(pid, ['queries'], (id: string) => api.delete(`${P(pid!)}/queries/${id}`));
export const useSaveReport = (pid?: string) =>
  useInvalidating(pid, ['reports'], ({ id, ...b }: { id?: string; title: string; description: string; widgets: Widget[] }) =>
    id ? api.put<Report>(`${P(pid!)}/reports/${id}`, b) : api.post<Report>(`${P(pid!)}/reports`, b));
export const useDeleteReport = (pid?: string) => useInvalidating(pid, ['reports', 'shares'], (id: string) => api.delete(`${P(pid!)}/reports/${id}`));
export const runReport = (pid: string, id: string) => api.post<ReportRun>(`${P(pid)}/reports/${id}/run`);
export const useShare = (pid?: string) =>
  useInvalidating(pid, ['shares'], ({ id, days }: { id: string; days: number }) => api.post<Share>(`${P(pid!)}/reports/${id}/share`, { expires_days: days }));
export const useRevoke = (pid?: string) => useInvalidating(pid, ['shares'], (id: string) => api.post(`${P(pid!)}/shares/${id}/revoke`));
export const useExport = (pid?: string) =>
  useInvalidating(pid, ['exports'], (b: { kind: 'query' | 'report'; format: 'csv' | 'json' | 'pdf'; plan?: Plan; report_id?: string; title?: string }) =>
    api.post<ExportRow>(`${P(pid!)}/exports`, b));
export const downloadUrl = (pid: string, id: string) => `${API_BASE}${P(pid)}/exports/${id}/download`;
export function useSaveSettings() {
  const qc = useQueryClient();
  return useMutation({ mutationFn: (b: Partial<Pick<Settings, 'sensitive_roles' | 'analyst_llm'>>) => api.put<Settings>('/bi/settings', b),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['bi', 'settings'] }); qc.invalidateQueries({ queryKey: ['bi', 'catalog'] }); } });
}
export const publicReport = (token: string) => api.get<PublicReport>(`/public/bi-reports/${token}`);

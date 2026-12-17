import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, ApiError } from '@/api/client';

export type Status = 'NOT_CONFIGURED' | 'CONFIGURED' | 'AUTHENTICATING' | 'VALIDATING' | 'OPERATIONAL' | 'DEGRADED' | 'UNMEASURED' | 'FAILED' | 'DISCONNECTED';
export interface CredField { key: string; label: string; secret: boolean; required: boolean; help: string }
export interface Provider {
  key: string; label: string; category: string; description: string; docs_url: string; auth_types: string[]; oauth_configured: boolean; oauth_env: string[];
  credential_fields: CredField[]; entities: string[]; operations: { operation: string; description: string }[]; default_interval_minutes: number;
}
export interface Check { check: string; passed: boolean; detail: string; required: boolean }
export interface Connection {
  connection_id: string; project_id: string | null; provider: string; provider_label: string; category: string; label: string; auth_type: string; status: Status;
  status_meaning: string; status_reason: string | null; stage: string; has_credentials: boolean; token_expires_at: string | null; scopes: string[];
  account: Record<string, unknown> | null; settings: Record<string, unknown> | null; discovery: Record<string, unknown> | null; checks: Check[] | null;
  sync_interval_minutes: number | null; last_validated_at: string | null; last_sync_at: string | null; last_success_at: string | null; last_error: string | null;
  consecutive_failures: number; next_sync_at: string | null; created_by: string; created_at: string; disconnected_at: string | null;
}
export interface Run {
  run_id: string; connection_id: string; kind: string; trigger: string; status: string; stage: string | null; attempt: number; started_at: string;
  finished_at: string | null; records_in: number | null; records_stored: number | null; by_entity: Record<string, number> | null; error: string | null;
  rate_limited: number; retry_at: string | null;
}
export interface Overview {
  providers: Provider[]; connections: Connection[]; health: { connections: number; by_status: Record<string, number> }; statuses: Record<Status, string>;
  stages: string[]; oauth_redirect_uri: string; credentials_encryption: { ready: boolean; reason?: string }; mcp: { endpoint: string; protocol: string };
  bi: { rest: string; odata: string }; catalog: Record<string, string[]>;
}
export interface ApiKey {
  token_id: string; kind: string; name: string; scopes: string[]; project_ids: string[]; role: string; prefix: string; expires_at: string; revoked_at: string | null;
  revoked_by: string | null; last_used_at: string | null; last_ip: string | null; use_count: number; rate_per_minute: number; daily_rows: number; created_by: string;
  created_at: string; token?: string;
}
export interface OAuthClient { client_id: string; name: string; kind: string; redirect_uris: string[]; scopes: string[]; created_by: string | null; created_at: string;
  disabled_at: string | null; client_secret?: string }
export interface Grant { family_id: string; client_id: string; client_name: string | null; client_kind: string | null; email: string; scopes: string[]; project_ids: string[];
  first_at: string; last_used_at: string | null; uses: number; expires_at: string; active: boolean }
export interface LogEvent { event_id: string; category: string; action: string; actor: string; subject: string | null; outcome: string; ip: string | null;
  detail: Record<string, unknown> | null; created_at: string }
export interface FeedLog { log_id: string; client: string; project_id: string | null; dataset: string | null; protocol: string; status: number; rows: number;
  error: string | null; duration_ms: number | null; created_at: string; token_name: string | null; token_prefix: string | null }
export interface Subscription { subscription_id: string; project_id: string; connection_id: string; channel_id: string; channel_name: string | null; events: string[];
  thresholds: Record<string, number>; report_schedule: string | null; report_id: string | null; enabled: number; created_by: string; created_at: string; last_report_at: string | null }
export interface Delivery { delivery_id: string; target: string; channel_name: string | null; kind: string; status: string; attempts: number; error: string | null;
  created_at: string; delivered_at: string | null; next_attempt_at: string | null }
export interface Alert { alert_id: string; project_id: string; event: string; title: string; detail: Record<string, unknown>; created_at: string }
export interface TaskLink { link_id: string; project_id: string; connection_id: string; board_id: string; item_id: string; source_kind: string; source_id: string;
  title: string; status: string | null; assignee: string | null; due_date: string | null; last_synced_at: string | null; created_at: string }
export interface Board { id: string; name: string; groups: { id: string; title: string }[]; columns: { id: string; title: string; type: string }[];
  mapping: Record<string, string | null> }
export interface McpSettings { endpoint: string; protocol: string; transport: string; auth: { oauth_metadata: string; protected_resource: string; methods: string[] };
  tools: { name: string; description: string }[]; resources: { uriTemplate: string; name: string; description: string }[]; clients: Record<string, unknown> }
export interface BiSettings { datasets: { key: string; label: string; description: string; group: string; sensitive: boolean }[]; rest: string; odata: string;
  limits: { max_days: number; page_max: number; odata_page: number }; looker_files: string[]; tools: Record<string, { type: string; auth: string[]; incremental_refresh?: string }>;
  schema_versions: Record<string, { status: string; released: string }> }
export interface Attribution { status: string; reason: string | null; notes: string[]; last: string | null; days: number;
  by_channel: { channel: string; leads: number; won_deals: number; revenue: number }[]; by_ai_engine: { ai_engine: string; leads: number; won_deals: number; revenue: number }[] }

export function errText(err: unknown): string {
  if (err instanceof ApiError) return err.detail;
  return err instanceof Error ? err.message : String(err);
}

const B = '/integrations-center';
const KEY = ['ig'];
export const useOverview = () => useQuery({ queryKey: [...KEY, 'overview'], queryFn: () => api.get<Overview>(`${B}/overview`), refetchInterval: 30_000, refetchIntervalInBackground: false });
export const useRuns = (cid?: string) => useQuery({ queryKey: [...KEY, 'runs', cid ?? 'all'], queryFn: () => api.get<{ runs: Run[] }>(`${B}/runs`,
  cid ? { connection_id: cid } : undefined) });
export const useKeys = () => useQuery({ queryKey: [...KEY, 'keys'], queryFn: () => api.get<{ keys: ApiKey[]; scopes: string[] }>(`${B}/api-keys`) });
export const useClients = () => useQuery({ queryKey: [...KEY, 'clients'], queryFn: () => api.get<{ clients: OAuthClient[] }>(`${B}/oauth-clients`) });
export const useGrants = () => useQuery({ queryKey: [...KEY, 'grants'], queryFn: () => api.get<{ clients: Grant[] }>(`${B}/connected-clients`) });
export const useSecurityLog = (category?: string) => useQuery({ queryKey: [...KEY, 'security', category ?? ''],
  queryFn: () => api.get<{ events: LogEvent[] }>(`${B}/security-log`, category ? { category } : undefined) });
export const useExportLog = () => useQuery({ queryKey: [...KEY, 'exports'], queryFn: () => api.get<{ exports: FeedLog[] }>(`${B}/export-log`) });
export const useSubscriptions = () => useQuery({ queryKey: [...KEY, 'subs'],
  queryFn: () => api.get<{ subscriptions: Subscription[]; events: Record<string, string>; default_thresholds: Record<string, number> }>(`${B}/subscriptions`) });
export const useDeliveries = () => useQuery({ queryKey: [...KEY, 'deliveries'], queryFn: () => api.get<{ deliveries: Delivery[] }>(`${B}/deliveries`) });
export const useAlerts = () => useQuery({ queryKey: [...KEY, 'alerts'], queryFn: () => api.get<{ alerts: Alert[] }>(`${B}/alerts`) });
export const useTasks = () => useQuery({ queryKey: [...KEY, 'tasks'], queryFn: () => api.get<{ tasks: TaskLink[] }>(`${B}/tasks`) });
export const useBoards = (cid?: string) => useQuery({ queryKey: [...KEY, 'boards', cid], enabled: !!cid,
  queryFn: () => api.get<{ boards: Board[]; users: { id: string; name: string }[] }>(`${B}/monday/${cid}/boards`) });
export const useMcp = () => useQuery({ queryKey: [...KEY, 'mcp'], queryFn: () => api.get<McpSettings>(`${B}/mcp`) });
export const useBi = () => useQuery({ queryKey: [...KEY, 'bi'], queryFn: () => api.get<BiSettings>(`${B}/bi`) });
export const useAttribution = (pid?: string, days = 90) => useQuery({ queryKey: [...KEY, 'attr', pid, days], enabled: !!pid,
  queryFn: () => api.get<Attribution>(`${B}/attribution`, { project_id: pid!, days }) });

export function useAct<TBody, TOut = unknown>(fn: (b: TBody) => Promise<TOut>) {
  const qc = useQueryClient();
  return useMutation({ mutationFn: fn, onSuccess: () => qc.invalidateQueries({ queryKey: KEY }) });
}

export const actions = {
  oauthStart: (b: { provider: string; project_id?: string | null; settings?: Record<string, unknown>; reconnect?: string }) =>
    api.post<{ connection_id: string; authorize_url: string }>(`${B}/connections/oauth/start`, b),
  credentials: (b: { provider: string; project_id?: string | null; fields: Record<string, string>; settings?: Record<string, unknown>; connection_id?: string }) =>
    api.post<{ connection: Connection }>(`${B}/connections/credentials`, b),
  verify: (cid: string) => api.post<{ connection: Connection }>(`${B}/connections/${cid}/verify`),
  sync: (b: { cid: string; full?: boolean }) => api.post<Run>(`${B}/connections/${b.cid}/sync`, { full: !!b.full }),
  refresh: (cid: string) => api.post<{ connection: Connection }>(`${B}/connections/${cid}/refresh`),
  disconnect: (b: { cid: string; purge: boolean }) => api.post(`${B}/connections/${b.cid}/disconnect`, { purge: b.purge }),
  update: (b: { cid: string; settings?: Record<string, unknown>; sync_interval_minutes?: number; label?: string; project_id?: string }) =>
    api.patch<{ connection: Connection }>(`${B}/connections/${b.cid}`, { settings: b.settings, sync_interval_minutes: b.sync_interval_minutes, label: b.label,
      project_id: b.project_id }),
  createKey: (b: { name: string; scopes: string[]; project_ids: string[]; role?: string; expires_days: number; rate_per_minute: number; daily_rows: number }) =>
    api.post<ApiKey>(`${B}/api-keys`, b),
  revokeKey: (id: string) => api.delete(`${B}/api-keys/${id}`),
  createClient: (b: { client_name: string; redirect_uris: string[]; scope: string }) => api.post<OAuthClient>(`${B}/oauth-clients`, b),
  disableClient: (id: string) => api.delete(`${B}/oauth-clients/${id}`),
  revokeGrant: (id: string) => api.delete(`${B}/connected-clients/${id}`),
  subscribe: (b: { project_id: string; connection_id: string; channel_id: string; events: string[]; thresholds: Record<string, number>; report_schedule?: string | null;
    report_id?: string | null }) => api.post<{ subscription: Subscription }>(`${B}/subscriptions`, b),
  toggleSub: (b: { id: string; enabled: boolean }) => api.patch(`${B}/subscriptions/${b.id}`, { enabled: b.enabled }),
  deleteSub: (id: string) => api.delete(`${B}/subscriptions/${id}`),
  testSub: (id: string) => api.post<{ delivered: boolean; status: string | null; error: string | null }>(`${B}/subscriptions/${id}/test`),
  createTask: (b: { connection_id: string; project_id: string; board_id: string; group_id?: string | null; title: string; description?: string; source_kind: string;
    source_id: string; status?: string | null; assignee_id?: string | null; due_date?: string | null; link?: string | null }) =>
    api.post<{ task: TaskLink & { created: boolean; unmapped_columns?: string[] } }>(`${B}/tasks`, b),
  updateTask: (b: { id: string; status?: string | null; assignee_id?: string | null; due_date?: string | null }) =>
    api.patch<{ task: TaskLink }>(`${B}/tasks/${b.id}`, { status: b.status, assignee_id: b.assignee_id, due_date: b.due_date }),
};

export const STATUS_TONE: Record<string, string> = {
  OPERATIONAL: 'bg-status-ok-bg text-status-ok', DEGRADED: 'bg-status-degraded-bg text-status-degraded', FAILED: 'bg-status-failed-bg text-status-failed', UNMEASURED: 'bg-elevated text-ink-secondary',
  AUTHENTICATING: 'bg-status-info-bg text-status-info', VALIDATING: 'bg-status-info-bg text-status-info', CONFIGURED: 'bg-status-info-bg text-status-info', DISCONNECTED: 'bg-elevated text-ink-secondary',
  NOT_CONFIGURED: 'bg-elevated text-ink-secondary',
};

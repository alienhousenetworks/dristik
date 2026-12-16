/**
 * Integration hub API (backend: /api/v1/integrations).
 * Secrets are write-only: the backend never returns credential values.
 */
import { api } from './client';

export type ConnectionMode = 'oauth' | 'byok' | 'builtin';

export type IntegrationStatus =
  | 'NOT_CONFIGURED'
  | 'NOT_CONNECTED'
  | 'CONNECTED'
  | 'VERIFIED'
  | 'SYNCING'
  | 'OPERATIONAL'
  | 'DEGRADED'
  | 'RATE_LIMITED'
  | 'EXPIRED'
  | 'REVOKED'
  | 'FAILED'
  | 'DISABLED'
  | 'REQUIRES_IMPLEMENTATION'
  | 'UNMEASURED';

export type ProviderCategory =
  | 'search'
  | 'authority'
  | 'ai'
  | 'analytics'
  | 'crawl'
  | 'commerce'
  | 'cms'
  | 'messaging';

export interface CredentialField {
  name: string;
  label: string;
  secret: boolean;
  required: boolean;
  placeholder: string;
  help: string;
}

export interface Connection {
  id: string;
  provider: string;
  label: string;
  name: string;
  mode: ConnectionMode;
  status: IntegrationStatus;
  target_url: string;
  connected_at: string;
  last_verified_at: string | null;
  last_sync_ok_at: string | null;
  last_error: string | null;
  verification_message: string | null;
  model: string | null;
  property_id: string | null;
  stored_fields: string[];
  secret_hint: string | null;
}

export interface ProviderEntry {
  key: string;
  label: string;
  category: ProviderCategory;
  description: string;
  modes: ConnectionMode[];
  available_modes: ConnectionMode[];
  byok_fields: CredentialField[];
  builtin: { supported: boolean; configured: boolean; cost_credits_per_call: number; cost_note: string };
  oauth: { supported: boolean; configured: boolean; needs_shop: boolean };
  live_verification: boolean;
  github_app?: { configured: boolean } | null;
  docs_url: string;
  unimplemented: string[];
  status: IntegrationStatus;
  connection: Connection | null;
}

export interface Catalog {
  providers: ProviderEntry[];
  categories: ProviderCategory[];
  statuses: IntegrationStatus[];
  credit_balance: number | null;
}

export interface Verification {
  ok: boolean;
  code: string;
  message: string;
  details: Record<string, unknown>;
}

export interface BudgetMetric {
  metric: 'calls' | 'credits' | 'usd';
  spent: number;
  limit: number;
  used_pct: number | null;
  state: 'OK' | 'WARNING' | 'EXCEEDED';
}

export interface UsageBudget {
  budget_id: string;
  provider: string;
  period: 'day' | 'month';
  limit_calls: number | null;
  limit_credits: number | null;
  limit_usd: number | null;
  enforcement: 'block' | 'warn';
  warn_at_pct: number;
  period_start: string;
  metrics: BudgetMetric[];
  in_flight_calls: number;
}

export interface BudgetInput {
  provider: string;
  period: 'day' | 'month';
  limit_calls?: number | null;
  limit_credits?: number | null;
  limit_usd?: number | null;
  enforcement: 'block' | 'warn';
  warn_at_pct?: number;
}

export interface UsageSummary {
  org_id: string;
  days: number;
  total_credits: number;
  total_cost_usd?: number | null;
  cost_note?: string;
  budgets?: UsageBudget[];
  items: { provider: string; mode: string; status: string; calls: number; units: number; credits: number; cost_usd?: number | null; priced_calls?: number }[];
}

export interface OAuthStart {
  method: 'GET' | 'POST';
  url: string;
  body?: Record<string, string>;
}

/** Backlink providers are also handed to the backlink data pipeline; this says whether it took the key. */
export interface ConnectResult {
  connection: Connection;
  verification: Verification;
  backlink_pipeline?: { status: 'CONNECTED' | 'NOT_MIRRORED' | 'FAILED' | 'DISCONNECTED'; detail?: string };
}

export const integrationsApi = {
  catalog: () => api.get<Catalog>('/integrations/catalog'),
  connections: () => api.get<{ connections: Connection[] }>('/integrations/connections'),
  connect: (body: { provider: string; mode: ConnectionMode; values?: Record<string, string>; name?: string }) =>
    api.post<ConnectResult>('/integrations/connections', body),
  test: (id: string) =>
    api.post<{ connection: Connection; verification: Verification }>(`/integrations/connections/${encodeURIComponent(id)}/test`),
  updateCredentials: (id: string, body: { mode?: ConnectionMode; values?: Record<string, string> }) =>
    api.put<ConnectResult>(
      `/integrations/connections/${encodeURIComponent(id)}/credentials`,
      body,
    ),
  disconnect: (id: string) =>
    api.delete<{ deleted: boolean; provider_revocation: string }>(`/integrations/connections/${encodeURIComponent(id)}`),
  oauthStart: (provider: string, params: { domain?: string; shop?: string } = {}) =>
    api.get<OAuthStart>(`/integrations/oauth/${encodeURIComponent(provider)}/start`, params),
  usage: (days = 30) => api.get<UsageSummary>('/integrations/usage', { days }),
  saveBudget: (body: BudgetInput) => api.put<{ budgets: UsageBudget[] }>('/integrations/usage/budgets', body),
  deleteBudget: (id: string) => api.delete<void>(`/integrations/usage/budgets/${encodeURIComponent(id)}`),
  pullData: (id: string, days = 30) =>
    api.get<{ connection: Connection; data: DataPull }>(`/integrations/connections/${encodeURIComponent(id)}/data`, { days }),
  githubAppStart: () => api.get<OAuthStart>('/integrations/github-app/start'),
  generateIndexNowKey: (siteUrl: string) =>
    api.post<IndexNowKey>('/integrations/indexnow/generate-key', { site_url: siteUrl }),
};

/** Providers with a read-only data pull. */
export const DATA_PULL_PROVIDERS: Record<string, string> = {
  shopify: 'Pull recent orders',
  woocommerce: 'Pull recent orders',
  webflow: 'List site pages',
  google_analytics_4: 'Pull AI referrals',
};

export interface DataPull {
  resource: string;
  rows?: Record<string, unknown>[];
  assistants?: { assistant: string; sessions: number; classifications: string[] }[];
  total_ai_sessions?: number;
  limitation?: string;
  complete?: boolean;
  note?: string | null;
  source: string;
  retrieved_at?: string;
}

export interface IndexNowKey {
  key: string;
  site_url: string;
  file_name: string;
  file_content: string;
  key_location: string;
  instructions: string;
}

/** Statuses where the integration is usable with verified evidence. */
export const HEALTHY_STATUSES: IntegrationStatus[] = ['VERIFIED', 'OPERATIONAL', 'SYNCING'];

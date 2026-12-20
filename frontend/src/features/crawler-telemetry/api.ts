import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';

export type Verification = 'VERIFIED_IP' | 'UNVERIFIED_IP' | 'USER_AGENT_ONLY' | 'UNKNOWN';
export type Intent = 'RETRIEVAL' | 'INDEXER' | 'TRAINING' | 'SHOPPING_AGENT' | 'OTHER' | 'UNKNOWN';
export type Provider = 'cloudflare' | 'cloudfront' | 'cloudfront_realtime' | 'fastly' | 'vercel' | 'akamai' | 'wordpress' | 'generic';
export interface Rate { value: number | null; numerator: number; denominator: number; status: 'MEASURED' | 'NOT_MEASURED' }
export interface Filters { days: number; bot?: string; intent?: Intent | ''; verification?: Verification | ''; source_id?: string; ai_only?: boolean }

export interface RegistryEntry {
  token: string; operator: string; intent: Intent; ai: boolean; note: string; ranges: string[]; rdns: string[];
  robots_token_only: boolean; verification_method: string; verifiable: boolean;
}
export interface Meta {
  providers: Record<Provider, string>; waf_reported: Record<Provider, boolean>; intents: Record<Intent, string>;
  verification_states: Verification[]; rules: Record<string, string>; registry: RegistryEntry[]; fastly_format: string;
  cloudfront_realtime_fields: string[];
}
export interface BotRow {
  bot: string; operator: string | null; ai: number; requests: number; verified: number; unverified: number; urls: number; errors: number;
  bytes: number; last_seen: string; first_seen: string; verified_share: Rate; requests_per_day: number;
}
export interface Summary {
  has_data: boolean; sources: number;
  totals: {
    requests: number; ai_crawler_requests: number; verified_requests: number; unverified_ip_requests: number; user_agent_only_requests: number;
    unknown_requests: number; unique_urls: number; ai_unique_urls: number; bytes: number; requests_per_day: number; active_days: number;
    first_seen: string | null; last_seen: string | null; ai_verified_share: Rate;
    errors: { '403': number; '404': number; '5xx': number; waf_blocks: number; waf_reporting: { reported_by: string[]; not_reported_by: string[] } };
    latency_ms: { p50: number | null; p95: number | null; n: number }; share_of_all_traffic: Rate;
  };
  bots: BotRow[];
  intents: { intent: Intent; label: string; requests: number; avg_confidence: number; share: Rate; sample_event_ids: string[] }[];
  verification: { verification: Verification; requests: number }[];
  statuses: { status: number | null; requests: number }[];
  trend: { day: string; requests: number; verified: number; unverified: number; unverifiable: number; bytes: number }[];
  top_urls: { url_key: string; requests: number; bots: number; last_seen: string; errors: number }[];
  crawl_frequency: { bot: string; urls: number; revisited_urls: number; median_days_between_visits: number | null }[];
  product_coverage: { status: 'NOT_MEASURED'; reason: string } | {
    status: 'MEASURED'; products: number; crawled_any: Rate; crawled_by_ai: Rate; crawled_by_verified: Rate; never_crawled: string[] };
  open_alerts: number;
}
export interface BotDetail {
  bot: string; operator: string | null; ai: boolean; requests: number; intent: Intent;
  intents: { intent: Intent; label: string; requests: number; avg_confidence: number }[];
  verification: Partial<Record<Verification, number>>; ips: number; urls: number; first_seen: string; last_seen: string;
  registry: RegistryEntry | null; evidence: { text: string; requests_sampled: number }[]; top_urls: { url_key: string; requests: number }[];
  sample_event_ids: string[];
}
export interface VerificationBot {
  bot: string; requests: number; states: Record<Verification, number>; methods: Record<string, number>; registry: RegistryEntry | null;
  custom_ranges: string[]; spoofed_ips: { ip: string; requests: number; last_seen: string; detail: string | null }[];
  sample_event_ids: Partial<Record<Verification, string[]>>;
}
export interface VerificationStatus {
  bots: VerificationBot[]; registry: RegistryEntry[]; range_lists: { token: string; url: string; loaded_at: string | null; prefixes: number | null }[];
  custom_ranges: Record<string, string[]>; rule: string;
}
export interface Timeline { granularity: 'day' | 'hour'; group_by: string; groups: string[]; points: ({ bucket: string; other: number } & Record<string, number | string>)[] }
export interface UrlRow { url_key: string; is_product: number; requests: number; bots: number; verified: number; errors: number; first_seen: string; last_seen: string; bytes: number }
export interface CtEvent {
  event_id: string; source_id: string; batch_id: string; line_no: number; provider: Provider; ts: string; host: string | null; method: string;
  path: string; query: string; url_key: string; status: number | null; bytes: number | null; latency_ms: number | null; cache: string | null;
  waf: number | null; ip: string | null; ua: string; bot: string | null; operator: string | null; ai: number; intent: Intent; confidence: number;
  evidence: string[]; verification: Verification; verification_method: string | null; verification_detail: string | null;
  request_id: string | null; edge: string | null; is_product: number;
}
export interface EventDetail extends CtEvent {
  batch: { batch_id: string; received_at: string; auth_method: string; status: string; lines: number; provider: string; raw_expires_at: string | null };
  raw_line: string | null; raw_status: 'available' | 'expired' | 'missing';
}
export interface UrlDetail {
  url_key: string; never_crawled: boolean;
  crawlers: { bot: string; operator: string | null; requests: number; first_seen: string; last_seen: string; days: number; failures: number; bytes: number;
    verified: number; unverified: number; unverifiable: number; requests_per_day: number; statuses: Record<string, number> }[];
  history: { day: string; bot: string; n: number; max_status: number; min_status: number }[];
  status_changes: { at: string; from: number | null; to: number | null; bot: string | null; event_id: string }[];
  recent_events: CtEvent[];
}
export interface Errors {
  requests: number; error_rate: Rate; by_status: { status: number; n: number; sample_event_ids: string[] }[];
  by_bot: { bot: string; verification: Verification; s403: number; s404: number; s5xx: number; s429: number; waf: number; n: number }[];
  by_url: { url_key: string; is_product: number; n: number; statuses: string; bots: string | null; last_seen: string; sample_event_ids: string[] }[];
  waf_reporting: { reported_by: string[]; not_reported_by: string[] };
  trend: { day: string; s403: number; s404: number; s5xx: number; waf: number }[];
}
export interface PerfGroup { requests: number; bytes: number; latency_ms: { p50: number | null; p95: number | null; p99: number | null; n: number }; cache_hit_ratio: Rate; cache: Record<string, number> }
export interface Performance {
  requests: number; bytes: number; latency_ms: { p50: number | null; p95: number | null; p99: number | null; n: number }; cache_hit_ratio: Rate;
  by_provider: (PerfGroup & { provider: string })[]; by_bot: (PerfGroup & { bot: string })[]; by_edge: (PerfGroup & { edge: string })[];
  bandwidth: { day: string; bytes: number; requests: number }[]; latency_basis: string;
}
export interface Setup { endpoint: string | null; steps: string[]; log_format?: string; iam_policy?: unknown; api_example?: unknown }
export interface Source {
  source_id: string; provider: Provider; name: string; status: 'active' | 'paused'; token_hint: string; config: Record<string, unknown>;
  created_at: string; rotated_at: string | null; last_received_at: string | null; last_status: string | null; last_error: string | null;
  has_secret: boolean; setup: Setup; recent?: { batches: number; stored: number; rejected: number; duplicates: number };
}
export interface CreatedSource extends Source { token: string; signing_secret: string | null; notice: string }
export interface Batch {
  batch_id: string; source_id: string; provider: Provider; received_at: string; auth_method: string; delivery_id: string | null; bytes: number;
  status: 'accepted' | 'partial' | 'rejected' | 'duplicate'; lines: number; parsed: number; automation: number; stored: number; duplicates: number;
  human: number; rejected: number; foreign_host: number; errors: { line?: number; error: string; sample?: string }[]; first_event_at: string | null;
  last_event_at: string | null; raw_expires_at: string | null; duration_ms: number | null; detail: string | null;
}
export interface Alert {
  alert_id: string; rule: string; subject: string; severity: 'critical' | 'high' | 'medium' | 'low'; title: string; detail: Record<string, unknown>;
  evidence: string[]; status: 'open' | 'acknowledged' | 'resolved'; first_seen: string; last_seen: string; occurrences: number;
  acknowledged_by: string | null; acknowledged_at: string | null; resolved_at: string | null; resolution: string | null;
}
export interface CrawlVsCitationRow {
  url_key: string; url: string;
  bucket: 'crawled_and_cited' | 'cited_with_crawl_errors' | 'cited_not_crawled' | 'crawled_not_cited';
  crawl_requests: number; ai_crawl_requests: number; verified_crawls: number; crawl_errors: number; bots: number;
  last_crawl: string | null; citations: number; engines: string[]; prompts: number; last_cited: string | null;
  crawl_to_citation_lag_days: number | null;
}
export interface CrawlVsCitations {
  has_crawl_data: boolean; has_citation_data: boolean;
  totals: {
    unique_urls: number; crawled_urls: number; cited_urls: number; crawled_and_cited: number;
    cited_with_crawl_errors: number; cited_not_crawled: number; crawled_not_cited: number;
    citation_rate_of_crawled: Rate; crawl_coverage_of_cited: Rate;
  };
  rows: CrawlVsCitationRow[];
}
export interface CtSettings {
  important_urls: string[]; custom_ranges: Record<string, string[]>; raw_retention_days: number; event_retention_days: number;
  rate_limit_per_minute: number; max_events_per_day: number; muted_rules: string[]; thresholds: Record<string, number>;
}

const KEY = 'crawler-telemetry';
const base = (pid: string) => `/projects/${pid}/crawler-telemetry`;
export const fq = (f: Filters): Record<string, string> => {
  const q: Record<string, string> = { days: String(f.days) };
  if (f.bot) q.bot = f.bot;
  if (f.intent) q.intent = f.intent;
  if (f.verification) q.verification = f.verification;
  if (f.source_id) q.source_id = f.source_id;
  if (f.ai_only) q.ai_only = 'true';
  return q;
};
function useC<T>(pid: string | undefined, path: string, query?: Record<string, string>, enabled = true) {
  return useQuery({ queryKey: [KEY, pid, path, query], queryFn: () => api.get<T>(`${base(pid!)}${path}`, query), enabled: Boolean(pid) && enabled });
}
export function useCMutation<B, R = unknown>(pid: string, method: 'post' | 'patch' | 'put' | 'delete', path: (b: B) => string, body?: (b: B) => unknown) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (b: B) => {
      const url = `${base(pid)}${path(b)}`;
      if (method === 'delete') return api.delete<R>(url);
      return api[method]<R>(url, body ? body(b) : b);
    },
    onSuccess: () => void qc.invalidateQueries({ queryKey: [KEY, pid] }),
  });
}

export const useMeta = (pid?: string) => useC<Meta>(pid, '/meta');
export const useSummary = (pid: string | undefined, f: Filters) => useC<Summary>(pid, '/summary', fq(f));
export const useBots = (pid: string | undefined, f: Filters) => useC<{ bots: BotDetail[]; intents: { intent: Intent; label: string }[] }>(pid, '/bots', fq(f));
export const useVerification = (pid: string | undefined, f: Filters) => useC<VerificationStatus>(pid, '/verification', fq(f));
export const useTimeline = (pid: string | undefined, f: Filters, granularity: 'day' | 'hour', groupBy: string) =>
  useC<Timeline>(pid, '/timeline', { ...fq(f), granularity, group_by: groupBy });
export const useUrls = (pid: string | undefined, f: Filters, search: string, sort: string) =>
  useC<{ total: number; urls: UrlRow[] }>(pid, '/urls', { ...fq(f), search, sort, limit: '200' });
export const useUrlDetail = (pid: string | undefined, key: string | null, f: Filters) =>
  useC<UrlDetail>(pid, '/urls/detail', { ...fq(f), url_key: key ?? '' }, Boolean(key));
export const useErrors = (pid: string | undefined, f: Filters) => useC<Errors>(pid, '/errors', fq(f));
export const usePerformance = (pid: string | undefined, f: Filters) => useC<Performance>(pid, '/performance', fq(f));
export const useCrawlVsCitations = (pid: string | undefined, f: Filters) =>
  useC<CrawlVsCitations>(pid, '/citations-link', fq(f));
export const useEvents = (pid: string | undefined, f: Filters, ids?: string[]) =>
  useC<{ events: CtEvent[]; total: number }>(pid, '/events', ids?.length ? { ...fq(f), ids: ids.join(',') } : { ...fq(f), limit: '100' });
export const useEvent = (pid: string | undefined, id: string | null) => useC<EventDetail>(pid, `/events/${id}`, undefined, Boolean(id));
export const useSources = (pid?: string) => useC<{ sources: Source[]; providers: Record<Provider, string> }>(pid, '/sources');
export const useBatches = (pid?: string, sourceId?: string) => useC<{ batches: Batch[] }>(pid, '/batches', sourceId ? { source_id: sourceId } : undefined);
export const useAlerts = (pid?: string, status?: string) =>
  useC<{ alerts: Alert[]; rules: Record<string, string>; thresholds: Record<string, number> }>(pid, '/alerts', status ? { status } : undefined);
export const useSettings = (pid?: string) => useC<CtSettings>(pid, '/settings');

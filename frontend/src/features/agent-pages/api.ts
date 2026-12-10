import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';

export type ServingState = 'serving' | 'delivery_off' | 'not_published' | 'parity_drift' | 'stale' | 'paused';
export interface BotInfo { token: string; operator: string; purpose: string; verification_method: string; verifiable: boolean }
export interface Meta {
  options: Record<string, string>; platforms: Record<string, string>; bots: BotInfo[]; reasons: Record<string, string>;
  statuses: Record<string, string>; token_method: string; compiler: string;
}
export interface Settings {
  enabled: boolean; allowed_operators: string[]; blocked_bots: string[]; custom_ranges: Record<string, string[]>; allow_unverifiable: boolean;
  serve_markdown_on_accept: boolean; auto_update: boolean; auto_publish: boolean; require_separate_approver: boolean;
  check_interval_hours: number; freshness_max_hours: number; min_preservation: number; max_added_words: number;
  platform: string | null; origin_url: string | null; edge_timeout_ms: number;
}
export interface Tokens {
  original_html: number; main_content_html: number; extracted_content: number; clean_html: number; markdown: number; jsonld: number;
  removed_markup_overhead: number; content_to_markup_ratio: number | null; token_reduction_pct: number | null;
  content_preservation_pct: number; main_text_kept_pct?: number; method: string;
}
export interface PageRow {
  page_id: string; url: string; status: string; deployed_version_id: string | null; latest_version_id: string | null; source_status: number | null; source_hash: string | null;
  last_checked_at: string | null; last_changed_at: string | null; check_interval_hours: number; serving_state: ServingState;
  latest_status: string | null; latest_version_no: number | null; deployed_version_no: number | null; validation: string | null;
  tokens: Tokens | null; issues: number; title: string | null;
}
export interface Check { code: string; label: string; status: 'pass' | 'fail' | 'warn' | 'review'; detail: string }
export interface Validation { status: 'passed' | 'needs_review' | 'failed'; checks: Check[]; fact_issues: { statement: string; status: string; explanation: string }[] }
export interface VersionLight {
  version_id: string; page_id: string; version_no: number; origin: string; status: string; source_url: string; content_hash: string;
  artifact_hash: string; tokens: Tokens; validation: Validation; parity: { status: string; checked_at: string; detail: string } | null;
  created_by: string; created_at: string; approved_by: string | null; approved_at: string | null; review_note: string | null;
  published_at: string | null; base_version_id: string | null;
}
export interface Removed { category: string; label: string; count: number; bytes: number; tokens: number; samples: string[] }
export interface Extraction {
  title: string | null; canonical: string; canonical_declared: string | null; description: string; lang: string | null; robots: string;
  main_content_source: string; headings: { level: number; text: string }[]; heading_issues: string[];
  entities: { name: string; type: string; source: string }[]; product: Record<string, unknown> | null;
  tables: { caption: string | null; header: string[]; rows: string[][] }[]; lists: { ordered: boolean; items: string[] }[];
  faqs: { question: string; answer: string; source: string }[]; internal_links: { url: string; text: string }[];
  external_references: { url: string; text: string }[]; author: string | null; published: string | null; modified: string | null;
  structured_data_types: string[]; prices: string[]; key_facts: string[]; word_count: number; page_word_count: number;
}
export interface Version extends VersionLight {
  url: string; clean_html: string; markdown: string; jsonld: { source: unknown[]; generated: unknown[] }; metadata: Record<string, unknown>;
  extraction: Extraction; report: {
    removed: Removed[]; preserved: Record<string, unknown> & { prices: string[]; prices_missing: string[]; numbers_missing: string[] };
    added: Record<string, unknown>; hashes: Record<string, string>;
  };
  issues: { code: string; severity: string; message: string; fix?: string }[];
  recommendations: { code: string; message: string; option: string; option_label: string; applied: boolean }[];
  proposal: { options: string[] } | null; is_deployed: boolean;
}
export interface Deployment { deploy_id: string; page_id: string; version_id: string | null; action: string; target: string; status: string; detail: Record<string, unknown>; actor: string; created_at: string }
export interface PageEvent { event_id: string; page_id: string; kind: string; detail: Record<string, unknown>; created_at: string; url?: string }
export interface AuditFinding { title: string; severity: string; category: string | null; pillar: string | null; rule_id: string | null; recommendation: string }
export interface PageDetail extends PageRow {
  versions: VersionLight[]; events: PageEvent[]; deployments: Deployment[];
  audit: { analysis_id: string | null; findings: AuditFinding[]; weakness: number };
}
export interface Candidate { url: string; title: string | null; word_count: number | null; findings: number; weakness: number; top_issues: string[]; audit_analysis_id: string | null }
export interface PerfRate { value: number | null; numerator: number; denominator: number; status: 'MEASURED' | 'NOT_MEASURED' }
export interface Performance {
  page_id: string; url: string; days: number; first_published_at: string | null; serving_state: ServingState;
  delivery: { served: number; fell_back: number; by_day: { day: string; served: number; fell_back: number }[];
    by_bot: Record<string, { served: number; fell_back: number }>; fallback_reasons: Record<string, number> };
  tokens_saved_per_request: number | null;
  ai_citations: { status: 'NOT_MEASURED'; reason: string } | {
    status: 'MEASURED'; citations: number; engines: Record<string, number>; before: PerfRate; after: PerfRate | null; basis: string;
    recent: { observed_at: string; engine_key: string; url: string; observation_id: string }[] };
}
export interface Overview {
  settings: Settings; pages: number; published: number; serving: number; pending_review: number; failed_validation: number; drift: number;
  stale: number; avg_token_reduction_pct: number | null; requests_30d: { served: number; fell_back: number; by_bot: Record<string, number>; fallback_reasons: Record<string, number> };
  rows: PageRow[];
}
export interface TokenRow extends Omit<Tokens, 'method'> { page_id: string; url: string; version_no: number }
export interface CacheRow {
  page_id: string; url: string; state: ServingState; deployed_version_id: string | null; deployed_version_no: number | null; edge_cache_key: string | null;
  parity: { status: string; detail: string } | null; checked_hours_ago: number | null; freshness_max_hours: number; fresh: boolean;
  next_check_in_hours: number; source_status: number | null; last_changed_at: string | null;
  requests_7d: { served: number; fell_back: number; reasons: Record<string, number>; last_served_at: string | null };
}
export interface BotRow extends BotInfo { policy: string; robots_disallowed_pages: string[]; requests_30d: Record<string, number> }
export interface EdgeScript { platform: string; name: string; filename: string; language: string; code: string; setup: string[]; notes: string[] }
export interface EdgeKey { key_id: string; prefix: string; created_by: string; created_at: string; revoked_at: string | null; last_used_at: string | null }
export interface Decision { decision: 'serve' | 'origin'; reason: string; reason_text: string; bot: string | null; operator: string | null; verification: string | null; verification_detail?: string; version_no?: number; format?: string }

const KEY = 'agent-pages';
const base = (pid: string) => `/projects/${pid}/agent-pages`;
function useA<T>(pid: string | undefined, path: string, query?: Record<string, string | number | undefined>, enabled = true) {
  return useQuery({ queryKey: [KEY, pid, path, query], queryFn: () => api.get<T>(`${base(pid!)}${path}`, query as Record<string, string>), enabled: Boolean(pid) && enabled });
}
export function useAMutation<B, R = unknown>(pid: string, method: 'post' | 'patch' | 'put' | 'delete', path: (b: B) => string, body?: (b: B) => unknown) {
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

export const useMeta = (pid?: string) => useA<Meta>(pid, '/meta');
export const useOverview = (pid?: string) => useA<Overview>(pid, '/overview');
export const useSettings = (pid?: string) => useA<Settings>(pid, '/settings');
export const usePages = (pid?: string) => useA<{ pages: PageRow[] }>(pid, '/pages');
export const useCandidates = (pid?: string, on = true) => useA<{ candidates: Candidate[] }>(pid, '/candidates', undefined, on);
export const usePerformance = (pid?: string, id?: string | null, on = true) => useA<Performance>(pid, `/pages/${id}/performance`, undefined, Boolean(id) && on);
export const usePage = (pid?: string, id?: string | null) => useA<PageDetail>(pid, `/pages/${id}`, undefined, Boolean(id));
export const useVersion = (pid?: string, id?: string | null) => useA<Version>(pid, `/versions/${id}`, undefined, Boolean(id));
export const useDiff = (pid?: string, a?: string | null, b?: string | null) =>
  useA<{ diff: string; lines_added: number; lines_removed: number; from: { version_no: number }; to: { version_no: number }; tokens: { from: number; to: number } }>(pid, `/versions/${a}/diff/${b}`, undefined, Boolean(a && b && a !== b));
export const useReview = (pid?: string) => useA<{ versions: (VersionLight & { url: string })[] }>(pid, '/review');
export const useTokens = (pid?: string) => useA<{ method: string; pages: TokenRow[]; total_original: number; total_markdown: number; total_reduction_pct: number | null }>(pid, '/tokens');
export const useDelivery = (pid?: string, days = 30) => useA<{ by_day: { day: string; served: number; fell_back: number }[]; by_verification: Record<string, number>; reasons: Record<string, string> }>(pid, '/delivery', { days });
export const useDeployments = (pid?: string) => useA<{ deployments: Deployment[]; keys: EdgeKey[] }>(pid, '/deployments');
export const useEvents = (pid?: string) => useA<{ events: PageEvent[] }>(pid, '/events');
export const useCacheHealth = (pid?: string) => useA<{ policy: Record<string, string | number>; pages: CacheRow[]; reasons: Record<string, string> }>(pid, '/cache-health');
export const useBotAccess = (pid?: string) => useA<{ enabled: boolean; robots: Record<string, string>; pages: number; bots: BotRow[]; reasons: Record<string, string> }>(pid, '/bot-access');
export const useScript = (pid?: string, platform?: string | null) => useA<EdgeScript>(pid, '/edge/script', { platform: platform ?? '' }, Boolean(platform));
export const useKeys = (pid?: string) => useA<{ keys: EdgeKey[] }>(pid, '/edge/keys');

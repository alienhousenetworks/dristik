import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';

export type Mode = 'inherit' | 'allow' | 'block' | 'restrict';
export type Purpose = 'training' | 'search' | 'user_fetch' | 'search_engine';
export interface Crawler { token: string; operator: string; purpose: Purpose; purpose_label: string; effect: string; note: string | null }
export interface Target { label: string; kind: string; summary: string }
export interface Meta {
  crawlers: Crawler[]; purposes: Record<Purpose, string>; targets: Record<string, Target>; statuses: Record<string, string>;
  exclusion_reasons: Record<string, string>; sections: string[]; modes: Record<Mode, string>;
}
export interface CrawlerEntry { mode: Mode; disallow?: string[]; allow?: string[]; crawl_delay?: string }
export interface Policy {
  crawlers: Record<string, CrawlerEntry>; custom_agents: (CrawlerEntry & { token: string })[]; global_disallow: string[];
  inherit_default_rules: boolean; sitemaps: string[]; base: string;
}
export interface Issue { severity: 'error' | 'warning' | 'info'; line?: number | null; message: string }
export interface ConflictItem { code: string; severity: 'error' | 'warning' | 'info'; message: string; bots?: string[]; paths?: string[] }
export interface MatrixRow {
  token: string; operator: string; purpose: string; purpose_label: string; access: 'allowed' | 'partial' | 'blocked'; root_allowed: boolean;
  matched_rule: string | null; source: string; blocked_samples: string[]; blocked_count: number; sampled: number; note: string | null;
}
export interface PolicyEval {
  policy: Policy; robots_txt: string; syntax: { valid: boolean; issues: Issue[]; groups: number; bytes: number };
  conflicts: ConflictItem[]; matrix: MatrixRow[];
}
export interface TargetCfg { enabled: boolean; mode?: 'pull' | 'kv'; integration_id?: string | null; base_branch?: string; paths?: Record<string, string>; webhook_url?: string | null; webhook_secret_set?: boolean }
export interface Override { include?: boolean; optional?: boolean; section?: string; title?: string; description?: string }
export interface Settings {
  manage_robots: boolean; manage_llms: boolean; manage_llms_full: boolean; max_links: number; max_full_pages: number;
  overrides: Record<string, Override>; extra_urls: string[]; require_separate_approver: boolean; validation_interval_hours: number;
  targets: Record<string, TargetCfg>; published_release_id: string | null; last_validation_at: string | null; last_success_at: string | null;
  last_validation_status: string | null;
}
export interface Score { importance: number; quality: number; relevance: number | null; freshness: number | null; lastmod: string | null; citations: number; total: number }
export interface SelRow {
  url: string; url_key: string; type: string; section: string; title: string; description: string; word_count: number; in_sitemap: boolean;
  score: Score; reasons: string[]; reason_text: string[]; override: boolean | null; optional: boolean; manual: boolean; included: boolean;
  duplicate_of?: string | null;
}
export interface Checks {
  robots: { valid: boolean; issues: Issue[] } | null; conflicts: ConflictItem[];
  llms: { valid: boolean; issues: { severity: string; message: string }[]; links: number; bytes: number } | null;
  llms_full: { valid: boolean; issues: { severity: string; message: string }[]; links: number; bytes: number } | null;
  llms_full_stats: { pages: number; skipped_no_text: string[]; truncated: string[]; chars: number } | null; blocking: string[];
}
export interface ReleaseLight {
  release_id: string; version_no: number; status: string; hashes: Record<string, string | null>; checks: Checks;
  source: { analysis_id: string | null; crawled_pages: number; sitemap_urls: number; brand_profile_version: number | null; header_source: string;
    live_robots_found: boolean; signals: Record<string, string>; generated_at: string };
  base_release_id: string | null; note: string | null; created_by: string; created_at: string; approved_by: string | null; approved_at: string | null;
  review_note: string | null; published_at: string | null;
}
export interface Release extends ReleaseLight {
  robots_txt: string | null; llms_txt: string | null; llms_full_txt: string | null; policy: Policy;
  selection: { rows: SelRow[]; included: number; excluded: number }; is_published: boolean;
}
export interface Deployment { deploy_id: string; release_id: string; action: string; target: string; status: string; detail: Record<string, unknown>; actor: string; created_at: string }
export interface PullKey { key_id: string; prefix: string; label: string | null; created_by: string; created_at: string; revoked_at: string | null; last_used_at: string | null }
export interface Check { code: string; label: string; status: 'pass' | 'warn' | 'fail' | 'info' | 'not_run'; detail: string; file: string | null; data: unknown }
export interface LiveFile {
  file: string; url: string; status: number | null; error: string | null; final_url: string; content_type: string; bytes: number;
  detected: { release_id: string; version_no: number } | null; expected: { release_id: string; version_no: number } | null; managed: boolean;
  served_by_dristik: string | null;
}
export interface Validation {
  validation_id: string; expected_release_id: string | null; detected_release_id: string | null; status: 'passed' | 'warning' | 'failed';
  drift: boolean; trigger: string; actor: string; created_at: string;
  results: { status: string; drift: boolean; base_url: string; files: Record<string, LiveFile>; checks: Check[]; sitemap: { files: unknown[]; urls: number; truncated: boolean } };
}
export interface Overview {
  settings: Settings; published: ReleaseLight | null; latest: ReleaseLight | null; pending_review: number; approved_unpublished: number; releases: number;
  last_validation: { validation_id: string; status: string; drift: boolean; created_at: string; detected_release_id: string | null; expected_release_id: string | null; trigger: string } | null;
  live_files: Record<string, { status: number | null; detected: { release_id: string; version_no: number } | null; managed: boolean; url: string }> | null;
  deployments: Deployment[];
}
export interface Instructions { target: string; label: string; kind: string; summary: string; filename: string | null; language: string; code: string; steps: string[]; notes: string[] }
export interface Integration { integration_id: string; provider: string; name: string; repository: string | null; branch: string | null; status: string }
export interface Diff {
  from: { release_id: string; version_no: number }; to: { release_id: string; version_no: number };
  files: Record<string, { diff: string; added: number; removed: number }>; policy_changes: { token: string; from: Mode; to: Mode }[];
  pages_added: string[]; pages_removed: string[];
}

const KEY = 'ai-files';
const base = (pid: string) => `/projects/${pid}/ai-files`;
function useF<T>(pid: string | undefined, path: string, query?: Record<string, string | number | boolean | undefined>, enabled = true) {
  return useQuery({ queryKey: [KEY, pid, path, query], queryFn: () => api.get<T>(`${base(pid!)}${path}`, query as Record<string, string>), enabled: Boolean(pid) && enabled });
}
export function useFMutation<B, R = unknown>(pid: string, method: 'post' | 'put' | 'delete', path: (b: B) => string, body?: (b: B) => unknown) {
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
/** Live preview: not cached across edits and does not invalidate anything. */
export function usePreview(pid: string) {
  return useMutation({ mutationFn: (policy: Policy) => api.post<PolicyEval>(`${base(pid)}/policy/preview`, { policy }) });
}

export const useMeta = (pid?: string) => useF<Meta>(pid, '/meta');
export const useOverview = (pid?: string) => useF<Overview>(pid, '/overview');
export const useSettings = (pid?: string) => useF<Settings>(pid, '/settings');
export const usePolicy = (pid?: string, reimport = false) => useF<PolicyEval & { source: string; live_robots_txt: string | null }>(pid, '/policy', reimport ? { reimport: true } : undefined);
export const useReleases = (pid?: string) => useF<{ releases: ReleaseLight[]; published_release_id: string | null }>(pid, '/releases');
export const useRelease = (pid?: string, id?: string | null) => useF<Release>(pid, `/releases/${id}`, undefined, Boolean(id));
export const useDiff = (pid?: string, a?: string | null, b?: string | null) => useF<Diff>(pid, `/releases/${a}/diff/${b}`, undefined, Boolean(a && b && a !== b));
export const useDeployments = (pid?: string) => useF<{ deployments: Deployment[]; keys: PullKey[] }>(pid, '/deployments');
export const useInstructions = (pid?: string, target?: string | null) => useF<Instructions>(pid, `/deploy/${target}/instructions`, undefined, Boolean(target));
export const useIntegrations = (pid?: string) => useF<{ integrations: Integration[] }>(pid, '/integrations');
export const useValidations = (pid?: string) => useF<{ validations: Validation[] }>(pid, '/validations');

export const FILE_NAMES = { robots_txt: 'robots.txt', llms_txt: 'llms.txt', llms_full_txt: 'llms-full.txt' } as const;
export type FileKey = keyof typeof FILE_NAMES;
export const fileName = (k: string): string => FILE_NAMES[k as FileKey] ?? k;

export function download(name: string, text: string) {
  const url = URL.createObjectURL(new Blob([text], { type: 'text/plain;charset=utf-8' }));
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}

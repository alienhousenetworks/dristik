import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';

export type FieldStatus = 'OBSERVED' | 'NOT_IN_RESPONSE' | 'UNOBSERVABLE';
export type Capability = 'EXPOSED' | 'IF_PRESENT' | 'UNOBSERVABLE';

export interface SurfaceInfo { key: string; name: string; vendor: string; method: string | null; note: string; observable: boolean; capabilities: Record<string, Capability> }
export interface Meta {
  surfaces: SurfaceInfo[]; fields: Record<string, string>; default_surfaces: string[]; field_statuses: Record<FieldStatus, string>;
  catalogue_kinds: Record<string, string>; health_checks: Record<string, { label: string; severity: string }>;
  amazon_marketplaces: string[]; rufus: { status: string; reason: string };
}
export interface SurfaceSummary {
  name: string; observable: boolean; method: string | null; note: string; observations: number; answered: number;
  statuses: Record<string, number>; own_presence_rate: number | null; products_displayed: number; field_status: Record<string, FieldStatus>;
}
export interface Run { run_id: string; trigger: string; status: string; started_at: string; finished_at: string | null; counts: Record<string, unknown> }
export interface Overview {
  window_days: number; surfaces: Record<string, SurfaceSummary>; fields: Record<string, string>;
  catalogue: { active_products: number; groups: number; seen: number; never_seen: number };
  rows: { total: number; matched: number; possible: number; unmatched: number; competitor: number };
  issues: Record<string, number>; top_competitors: { name: string; rows: number }[];
  observations: { total: number; answered: number; unobservable: number; failed_or_blocked: number };
  last_run: Run | null; prompts: number;
}
export interface Product {
  product_key: string; source_id: string; source_kind: string; external_id: string; group_id: string; sku: string | null; gtin: string | null;
  mpn: string | null; title: string; brand: string | null; description: string | null; price: number | null; currency: string | null;
  availability: string | null; url: string | null; image_url: string | null; category: string | null; variant_attrs: Record<string, string>;
  rating: number | null; review_count: number | null; merchant: string | null; status: string; first_seen: string; last_seen: string;
}
export interface Source {
  source_id: string; kind: string; name: string; config: Record<string, unknown>; auto_sync: number; interval_hours: number;
  last_sync_at: string | null; last_status: string | null; products: number; last_sync: Sync | null;
}
export interface Sync {
  sync_id: string; source_id: string; trigger: string; status: string; started_at: string; finished_at: string | null;
  counts: Record<string, number>; errors: { ref?: string; url?: string; field?: string; code: string; message: string }[]; reason: string | null;
}
export interface Change { change_id: string; product_key: string; title: string | null; change_type: string; field: string | null; old_value: string | null; new_value: string | null; changed_at: string }
export interface Prompt {
  prompt_id: string; prompt_text: string; surfaces: string[]; country: string; category: string; enabled: number; created_at: string;
  latest: Record<string, { status: string; observed_at: string; products: number }>;
}
export interface Checks {
  recommended?: boolean;
  price?: { status: string; observed?: number; catalogue?: number; diff_pct?: number | null; currency?: string | null };
  link?: { status: string; url?: string; merchant?: string };
  image?: { status: string }; variant?: { status: string }; availability?: { status: string; observed?: string; catalogue?: string };
}
export interface ObsProduct {
  row_id: string; obs_id: string; surface: string; prompt_id: string; observed_at: string; display: 'product_card' | 'text_mention';
  position: number | null; title: string; brand: string | null; price: number | null; currency: string | null; price_text: string | null;
  merchant: string | null; merchant_domain: string | null; url: string | null; image_url: string | null; rating: number | null;
  review_count: number | null; availability: string | null; purchase_action: string | null; evidence: Record<string, unknown>;
  matched_product_key: string | null; match_method: string | null; match_score: number | null; match_status: string;
  competitor: string | null; is_own_brand: number; merchant_class: string | null; checks: Checks;
}
export interface Observation {
  obs_id: string; run_id: string | null; prompt_id: string; prompt_text: string; surface: string; method: string | null; country: string;
  status: string; reason: string | null; observed_at: string; field_status: Record<string, FieldStatus>; products: number;
  product_counts?: Record<string, number>; answer_excerpt?: string; answer_text?: string; raw?: unknown; raw_truncated?: number;
  product_rows?: ObsProduct[];
}
export interface SkuRow {
  product_key: string; title: string; sku: string | null; gtin: string | null; group_id: string; variant_attrs: Record<string, string>;
  price: number | null; currency: string | null; image_url: string | null; appearances: number; observations_present: number;
  appearance_rate: number | null; recommended: number; avg_position: number | null; surfaces: Record<string, number>;
  last_seen: string | null; issues: Record<string, number>; never_appeared: boolean;
}
export interface SkuVisibility {
  window_days: number; answered_observations: number; products: SkuRow[];
  summary: Record<string, number>;
  prompts: { prompt_id: string; prompt_text: string; answers: number; own_recommendations: number; competitor_recommendations: Record<string, number>; dominated_by: string | null }[];
}
export interface CompareRow {
  title: string; own: boolean; product_key: string | null; competitor: string | null; appearances: number; recommended: number;
  by_surface: Record<string, { times: number; rate: number | null; avg_position: number | null; min_price: number | null; max_price: number | null }>;
  evidence: { row_id: string; obs_id: string; surface: string; observed_at: string }[];
}
export interface Merchant {
  merchant: string; domain: string | null; class: string | null; rows: number; own_products: number; competitor_products: number;
  surfaces: Record<string, number>; share: number | null; avg_price_diff_pct: number | null; price_mismatches: number;
}
export interface Competitor {
  competitor: string; rows: number; recommended: number; presence_rate: number | null; surfaces: Record<string, number>;
  top_prompts: { prompt_text: string; rows: number }[];
  products: { title: string; times: number; avg_position: number | null; prices: string[]; merchants: Record<string, number>; surfaces: Record<string, number>; evidence_row: string }[];
}
export interface HealthIssue { code: string; label: string; severity: string; detail: string; evidence: Record<string, unknown> }
export interface Health {
  status: string; counts: Record<string, number>; checks: Record<string, { label: string; severity: string }>;
  products: { product_key: string; title: string; sku: string | null; url: string | null; page_status: string; page_checked_at: string | null; issues: HealthIssue[]; score: number }[];
  variant_groups: { group_id: string; titles: string[]; problems: string[] }[];
  competitor_dominance: SkuVisibility['prompts'];
  pages: { checked: number; not_checked: number; robots_blocked: number };
}
export interface ListingSummary { listing_id: string; asin: string; marketplace: string; title: string; product_key: string | null; content_score: number | null; updated_at: string; scores: Record<string, number | null> }
export interface Dimension { score: number | null; findings?: string[]; [k: string]: unknown }
export interface ListingAnalysis {
  listing_id: string; asin: string; marketplace: string; title: string; content_score: number | null; dimensions: Record<string, Dimension>;
  rufus_visibility: { status: string; reason: string }; linked_product: { title: string; sku: string | null } | null;
  data?: Record<string, unknown>; suggested_questions?: string[];
}

const KEY = 'shopping';
const base = (pid: string) => `/projects/${pid}/shopping`;
function useS<T>(pid: string | undefined, path: string, query?: Record<string, string | number | undefined>, enabled = true) {
  return useQuery({ queryKey: [KEY, pid, path, query], queryFn: () => api.get<T>(`${base(pid!)}${path}`, query as Record<string, string>), enabled: Boolean(pid) && enabled });
}
export function useSMutation<B, R = unknown>(pid: string, method: 'post' | 'patch' | 'put' | 'delete', path: (b: B) => string, body?: (b: B) => unknown) {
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

export const useMeta = (pid?: string) => useS<Meta>(pid, '/meta');
export const useOverview = (pid?: string, days = 30) => useS<Overview>(pid, '/overview', { days });
export const useSettings = (pid?: string) => useS<Record<string, unknown>>(pid, '/settings');
export const useConnections = (pid?: string) => useS<{ connections: { integration_id: string; kind: string; target: string | null }[]; kinds: Record<string, string> }>(pid, '/catalog/connections');
export const useSources = (pid?: string) => useS<{ sources: Source[] }>(pid, '/catalog/sources');
export const useProducts = (pid?: string, status = 'active') => useS<{ products: Product[]; total: number }>(pid, '/catalog/products', { status });
export const useSyncs = (pid?: string) => useS<{ syncs: Sync[] }>(pid, '/catalog/syncs');
export const useChanges = (pid?: string) => useS<{ changes: Change[] }>(pid, '/catalog/changes');
export const usePrompts = (pid?: string) => useS<{ prompts: Prompt[]; limit: number }>(pid, '/prompts');
export const useHistory = (pid?: string, surface?: string) => useS<{ observations: Observation[]; runs: Run[] }>(pid, '/observations', { days: 90, surface });
export const useObservation = (pid: string | undefined, id: string | null) => useS<Observation>(pid, `/observations/${id}`, undefined, Boolean(id));
export const useMatches = (pid?: string, status = 'possible') => useS<{ rows: ObsProduct[] }>(pid, '/matches', { status });
export const useSkuVisibility = (pid?: string, surface?: string) => useS<SkuVisibility>(pid, '/sku-visibility', { days: 30, surface });
export const useCompare = (pid?: string, promptId?: string) => useS<{ products: CompareRow[]; answered: Record<string, number>; prompts: { prompt_id: string; prompt_text: string }[] }>(pid, '/products/compare', { days: 30, prompt_id: promptId });
export const useMerchants = (pid?: string) => useS<{ merchants: Merchant[]; rows_with_merchant: number; rows_without_merchant: number }>(pid, '/merchants', { days: 30 });
export const useCompetitors = (pid?: string) => useS<{ competitors: Competitor[]; own_presence_rate: number | null; answered_observations: number; unattributed_products: number }>(pid, '/competitors', { days: 30 });
export const useHealth = (pid?: string) => useS<Health>(pid, '/health');
export const useListings = (pid?: string) => useS<{ listings: ListingSummary[]; rufus_visibility: { status: string; reason: string } }>(pid, '/amazon/listings');
export const useListing = (pid: string | undefined, id: string | null) => useS<ListingAnalysis>(pid, `/amazon/listings/${id}`, undefined, Boolean(id));

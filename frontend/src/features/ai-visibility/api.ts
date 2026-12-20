import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';

export interface Rate {
  value: number | null;
  numerator: number;
  denominator: number;
  status: 'MEASURED' | 'NOT_MEASURED';
}
export interface Mean {
  value: number | null;
  n: number;
  status: 'MEASURED' | 'NOT_MEASURED';
}
export interface ObsCounts {
  scheduled: number;
  valid: number;
  failed: number;
  unavailable: number;
  empty: number;
}
export interface CompetitorStats {
  hostname: string;
  name: string;
  mention_rate: Rate;
  recommendation_rate: Rate;
  citation_rate: Rate;
  avg_position: Mean;
  citations: number;
  share_of_voice: Rate;
  citation_share: Rate;
}
export interface Summary {
  observations: ObsCounts;
  response_coverage: Rate;
  brand_mention_rate: Rate;
  recommendation_rate: Rate;
  share_of_voice: Rate;
  citation_frequency: Rate;
  citation_share: Rate;
  avg_citation_position: Mean;
  avg_brand_position: Mean;
  avg_list_rank: Mean;
  answer_present_rate: Rate;
  sentiment: { distribution: Record<'positive' | 'neutral' | 'mixed' | 'negative', number>; avg_score: Mean; basis: string };
  competitors: CompetitorStats[];
}
export interface EngineMethod {
  adapter_id: string;
  label: string;
  collection: string;
  geo: string;
  model?: string;
}
export interface EngineInfo {
  key: string;
  name: string;
  vendor: string;
  supported: boolean;
  available: boolean;
  note: string;
  methods: EngineMethod[];
  active_method: EngineMethod | null;
  unavailable_reasons: string[];
}
export interface EngineRow extends Omit<Summary, 'avg_list_rank' | 'answer_present_rate'> {
  engine_key: string;
  name: string;
  vendor: string;
  supported: boolean;
  available: boolean;
  active_method: EngineMethod | null;
  unavailable_reasons: string[];
  note: string;
  models_seen: string[];
  collections_seen: string[];
  last_observed_at: string | null;
  last_status: string | null;
  last_error: string | null;
}
export interface TrendPointData {
  bucket: string;
  brand_mention_rate: number | null;
  share_of_voice: number | null;
  citation_frequency: number | null;
  citation_share: number | null;
  recommendation_rate: number | null;
  response_coverage: number | null;
  avg_brand_position: number | null;
  valid: number;
  scheduled: number;
  competitors: Record<string, number | null>;
}
export interface Trend {
  granularity: string;
  by: string | null;
  series: { key: string; label: string; points: TrendPointData[] }[];
  note: string;
}
export interface ChangeItem {
  prompt_id: string;
  prompt_text?: string;
  engine_key: string;
  location_key: string;
  previous_observation_id?: string;
  current_observation_id?: string;
  previous_position?: number | null;
  current_position?: number | null;
}
export interface Comparison {
  period: string;
  windows: { current: { start: string; end: string; label: string }; previous: { start: string; end: string; label: string } };
  basis: string;
  matched_slots: number;
  unmatched: { current_only: number; previous_only: number };
  metrics: Record<string, { current: Rate; previous: Rate; change_pts: number | null }>;
  current: Summary;
  previous: Summary;
  gained_visibility: ChangeItem[];
  lost_visibility: ChangeItem[];
  citations_gained: ChangeItem[];
  citations_lost: ChangeItem[];
  competitor_growth: { hostname: string; name: string; mention_rate: { current: Rate; previous: Rate | null; change_pts: number | null }; share_of_voice: { current: Rate; previous: Rate | null; change_pts: number | null } }[];
  engines: { engine_key: string; name: string; current: Rate; previous: Rate; change_pts: number | null; declining: boolean }[];
  notes: string[];
}
export interface Location {
  country: string;
  region?: string;
  city: string;
  language: string;
}
export interface Prompt {
  prompt_id: string;
  prompt_text: string;
  category: string;
  priority: 'high' | 'medium' | 'low';
  tags: string[];
  campaign: string;
  engines: string[];
  locations: Location[];
  tracking_frequency: string;
  enabled: boolean;
  source: string;
  version: number;
  created_at: string;
  updated_at: string;
  last_run_at: string | null;
  variants?: Record<string, string>;
}
export interface PromptsPayload {
  prompts: Prompt[];
  categories: Record<string, string>;
  priorities: string[];
  frequencies: string[];
  engines: EngineInfo[];
  campaigns: string[];
  tags: string[];
}
export interface PromptPerf {
  prompt_id: string;
  prompt_text: string;
  category: string;
  priority: string;
  tags: string[];
  campaign: string;
  enabled: boolean;
  version: number;
  tracking_frequency: string;
  last_run_at: string | null;
  observations: ObsCounts;
  brand_mention_rate: Rate;
  share_of_voice: Rate;
  citation_frequency: Rate;
  avg_brand_position: Mean;
  recommendation_rate: Rate;
  sentiment: Summary['sentiment'];
  momentum_pts: number | null;
  engines: Record<string, { status: string; mentioned: boolean | null; position: number | null; cited: boolean | null; observation_id: string; observed_at: string }>;
  top_competitors: { name: string; mention_rate: number }[];
}
export interface Citation {
  url: string;
  host: string;
  position: number;
  ownership: 'owned' | 'competitor' | 'third_party';
  competitor: string | null;
  canonical_url?: string;
  state?: SourceState;
  citation_type?: 'inline' | 'footnote' | null;
  citation_role?: 'primary' | 'supporting' | null;
  retrieval_state?: RetrievalState;
  title?: string;
}
export interface Observation {
  observation_id: string;
  run_id: string;
  prompt_id: string;
  prompt_version: number;
  prompt_text: string;
  category: string;
  engine_key: string;
  method_id: string | null;
  collection: string | null;
  model_version: string | null;
  status: 'SUCCESS' | 'FAILED' | 'UNAVAILABLE' | 'EMPTY';
  error: string | null;
  attempts: number;
  latency_ms: number | null;
  location_key: string;
  req_country: string;
  req_city: string | null;
  req_language: string | null;
  geo_status: string;
  verified_geo: { country: string; source: string } | null;
  answer_present: boolean;
  brand_mentioned: boolean | null;
  brand_recommended: boolean | null;
  brand_cited: boolean | null;
  brand_position: number | null;
  brand_list_rank: number | null;
  brand_citation_position: number | null;
  sentiment: string | null;
  sentiment_score: number | null;
  citations: Citation[];
  competitors: { name: string; hostname: string; mentioned: boolean; position: number | null; recommended: boolean; cited: boolean }[];
  observed_at: string;
  excerpt?: string;
  raw_content?: string;
  extraction?: { method: string; brand: { passages: string[]; mention_count: number }; competitors: { name: string; passages: string[] }[]; products: { name: string; mentioned: boolean }[] };
  provider_metadata?: Record<string, unknown>;
  retrieval_telemetry?: 'exposed' | 'not_exposed' | null;
  text_links?: string[];
  req_region?: string | null;
  sent_prompt?: string | null;
  prompt_variant?: string | null;
  geo_verification?: GeoVerification | null;
}
export interface LocationRow {
  location_key: string;
  label: string;
  requested: Location;
  geo_status: Record<string, number>;
  verified_countries: Record<string, number>;
  engines: string[];
  top_competitor: CompetitorStats | null;
  observations: ObsCounts;
  response_coverage: Rate;
  brand_mention_rate: Rate;
  share_of_voice: Rate;
  citation_frequency: Rate;
  citation_share: Rate;
  avg_brand_position: Mean;
  competitors: CompetitorStats[];
}
export interface MonitorSettings {
  enabled: boolean;
  engines: string[];
  localize_api_prompts: boolean;
  max_observations_per_run: number;
  enrich_sources?: boolean;
}
export interface Run {
  run_id: string;
  trigger: string;
  status: string;
  started_at: string;
  finished_at: string | null;
  planned: number;
  succeeded: number;
  failed: number;
  unavailable: number;
  empty: number;
  detail: string | null;
}
export interface Filters {
  days: number;
  engines?: string[];
  locations?: string[];
  category?: string;
  tag?: string;
  campaign?: string;
  prompt_ids?: string[];
  /** Evidence explorer only. */
  status?: string;
  mentioned?: boolean;
  /** Citation & source screens. */
  competitor?: string;
  source_category?: string;
  date_from?: string;
  date_to?: string;
}

export function filterQuery(f: Filters): Record<string, string | number | undefined> {
  return {
    days: f.days,
    engines: f.engines?.length ? f.engines.join(',') : undefined,
    locations: f.locations?.length ? f.locations.join(',') : undefined,
    prompt_ids: f.prompt_ids?.length ? f.prompt_ids.join(',') : undefined,
    category: f.category || undefined,
    tag: f.tag || undefined,
    campaign: f.campaign || undefined,
  };
}

/** Visibility filters plus competitor, source category and an explicit date range. */
export function sourceQuery(f: Filters): Record<string, string | number | undefined> {
  return {
    ...filterQuery(f),
    competitor: f.competitor || undefined,
    source_category: f.source_category || undefined,
    date_from: f.date_from || undefined,
    date_to: f.date_to || undefined,
  };
}

const base = (pid: string) => `/projects/${pid}/ai-visibility`;
const KEY = 'ai-visibility';

function useAiv<T>(pid: string | undefined, path: string, query?: Record<string, string | number | boolean | undefined>, enabled = true) {
  return useQuery({
    queryKey: [KEY, pid ?? '', path, query ?? {}],
    queryFn: () => api.get<T>(`${base(pid!)}${path}`, query),
    enabled: Boolean(pid) && enabled,
  });
}

export const useEngines = (pid?: string) =>
  useAiv<{ engines: EngineInfo[]; settings: MonitorSettings; collections: Record<string, string> }>(pid, '/engines');
export const useOverview = (pid: string | undefined, f: Filters) =>
  useAiv<{ summary: Summary; engines: EngineRow[]; week: Comparison; trend: Trend; last_run: Run | null; settings: MonitorSettings; prompts: { tracked: number; enabled: number }; brand: { name: string } }>(
    pid, '/overview', filterQuery(f));
export const useEngineComparison = (pid: string | undefined, f: Filters) =>
  useAiv<{ engines: EngineRow[]; trend: Trend }>(pid, '/engine-comparison', filterQuery(f));
export const useCompetitors = (pid: string | undefined, f: Filters) =>
  useAiv<{ brand: Pick<Summary, 'brand_mention_rate' | 'share_of_voice' | 'citation_frequency' | 'citation_share' | 'avg_brand_position' | 'recommendation_rate'>; competitors: CompetitorStats[]; observations: ObsCounts; trend: Trend; by_engine: { engine_key: string; name: string; brand: Rate; competitors: CompetitorStats[] }[] }>(
    pid, '/competitors', filterQuery(f));
export const usePromptPerformance = (pid: string | undefined, f: Filters) =>
  useAiv<{ prompts: PromptPerf[] }>(pid, '/prompt-performance', filterQuery(f));
export const useTrends = (pid: string | undefined, f: Filters, granularity: string, by: string) =>
  useAiv<Trend>(pid, '/trends', { ...filterQuery(f), granularity, by: by || undefined });
export const useCompare = (pid: string | undefined, period: string, f: Filters) =>
  useAiv<Comparison>(pid, '/compare', { period, engines: filterQuery(f).engines, locations: filterQuery(f).locations, prompt_ids: filterQuery(f).prompt_ids });
export const useGeo = (pid: string | undefined, f: Filters) =>
  useAiv<{ locations: LocationRow[]; trend: Trend; geo_status_legend: Record<string, string> }>(pid, '/geo', filterQuery(f));
export const useCitations = (pid: string | undefined, f: Filters) =>
  useAiv<{
    valid_responses: number; responses_with_citations: number; total_citations: number;
    ownership_share: Record<'owned' | 'competitor' | 'third_party', Rate>;
    top_domains: { domain: string; ownership: string; competitor: string | null; citations: number; share: Rate; responses: number; engines: string[]; avg_position: number | null }[];
    owned_urls: { url: string; citations: number; engines: string[]; prompts: number; avg_position: number | null; last_observation_id: string }[];
    owned_position_distribution: Record<string, number>;
    citation_frequency: Rate; citation_share: Rate; avg_citation_position: Mean;
    by_engine: { engine_key: string; name: string; citation_frequency: Rate; avg_citation_position: Mean }[];
  }>(pid, '/citations', filterQuery(f));
export const useObservations = (pid: string | undefined, f: Filters, extra: { status?: string; mentioned?: boolean; limit: number; offset: number }) =>
  useAiv<{ observations: Observation[] }>(pid, '/observations', { ...filterQuery(f), ...extra });
export const useObservation = (pid: string | undefined, id: string | null) =>
  useAiv<Observation>(pid, `/observations/${id}`, undefined, Boolean(id));
export const usePrompts = (pid?: string) => useAiv<PromptsPayload>(pid, '/prompts');
export const usePromptDetail = (pid: string | undefined, id: string | null) =>
  useAiv<{ prompt: Prompt; changes: { version: number; prompt_text: string; changed_fields: string[]; changed_by: string | null; changed_at: string }[]; summary: Summary; trend: Trend; by_location: LocationRow[]; observations: Observation[] }>(
    pid, `/prompts/${id}`, undefined, Boolean(id));
export const useSuggestions = (pid: string | undefined, enabled: boolean) =>
  useAiv<{ suggestions: { prompt_text: string; category: string; tags: string[] }[]; missing_profile_fields: string[] }>(pid, '/prompts/suggestions', undefined, enabled);
export const useRuns = (pid?: string) => useAiv<{ runs: Run[] }>(pid, '/runs');

function useInvalidate(pid: string) {
  const qc = useQueryClient();
  return () => void qc.invalidateQueries({ queryKey: [KEY, pid] });
}

export function useAivMutation<B, R = unknown>(pid: string, method: 'post' | 'patch' | 'put' | 'delete', path: (b: B) => string, body?: (b: B) => unknown) {
  const invalidate = useInvalidate(pid);
  return useMutation({
    mutationFn: (b: B) => {
      const url = `${base(pid)}${path(b)}`;
      if (method === 'delete') return api.delete<R>(url);
      return api[method]<R>(url, body ? body(b) : b);
    },
    onSuccess: invalidate,
  });
}

export function useRunNow(pid: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (b: { prompt_ids?: string[]; engines?: string[] }) =>
      api.post<{ status: string; planned: number; detail?: string }>(`${base(pid)}/run`, b),
    onSuccess: () => {
      // Runs execute in the background; refresh as observations arrive.
      for (const ms of [4000, 15000, 45000, 120000]) setTimeout(() => void qc.invalidateQueries({ queryKey: [KEY, pid] }), ms);
    },
  });
}

// ------------------------------------------------------------------------------ citation & source intelligence
export const SOURCE_CATEGORIES = ['OWNED', 'COMPETITOR', 'EDITORIAL', 'UGC', 'REFERENCE', 'OTHER', 'UNKNOWN'] as const;
export type SourceCategory = (typeof SOURCE_CATEGORIES)[number];
export type SourceState = 'cited_inline' | 'cited_footnote' | 'cited_legacy' | 'retrieved_only';
export type RetrievalState = 'observed' | 'not_observed' | 'unknown';

export interface CitationRecord {
  citation_id: string;
  observation_id: string;
  prompt_id: string;
  engine_key: string;
  location_key: string;
  observed_at: string;
  url: string;
  canonical_url: string;
  canonical_status: string;
  domain: string;
  title: string | null;
  source_snippet: string | null;
  answer_segments: string[];
  state: SourceState;
  retrieval_state: RetrievalState;
  position: number | null;
  position_basis: string | null;
  retrieval_rank: number | null;
  citation_type: string | null;
  citation_role: string | null;
  category: SourceCategory;
  ownership: string;
  competitor_host: string | null;
  retrieval_telemetry: string;
  provenance: string;
}
export interface DomainStat {
  domain: string;
  category: SourceCategory;
  method: string | null;
  confidence: number | null;
  needs_review: boolean | null;
  cited: number;
  retrieved_only: number;
  answers: number;
  prompts: number;
  engines: string[];
  urls: number;
  avg_position: number | null;
  first_position: number;
  influence_score: number;
  last_seen: string;
  last_observation_id: string;
}
export interface UrlStat {
  canonical_url: string;
  url: string;
  domain: string;
  title: string;
  category: SourceCategory;
  citations: number;
  answers: number;
  prompts: number;
  engines: string[];
  avg_position: number | null;
  last_observation_id: string;
}
export interface EditorialItem {
  domain: string;
  category: SourceCategory;
  answers_without_brand: number;
  prompts: number;
  engines: string[];
  competitors: string[];
  top_urls: string[];
  score: number;
  observation_ids: string[];
}
export interface ExclusiveBlock {
  competitor: string;
  name: string;
  sources: { domain: string; category: SourceCategory; answers: number; prompts: number; urls: string[]; observation_ids: string[] }[];
}
export interface SourceOverview {
  totals: { valid_answers: number; answers_with_citations: number; citations: number; retrieved_only: number; domains: number; urls: number; legacy_rows: number };
  retrieval_telemetry_coverage: Rate;
  category_distribution: { category: SourceCategory; citations: number; share: Rate; retrieved_only: number }[];
  influential_domains: DomainStat[];
  influence_formula: string;
  top_urls: UrlStat[];
  new_sources: { domains: string[]; urls: string[] };
  lost_sources: { domains: string[]; urls: string[] };
  competitor_exclusive: ExclusiveBlock[];
  editorial_opportunities: EditorialItem[];
  review_pending: number;
}
export interface HistoryItem {
  prompt_id: string;
  prompt_text: string;
  engine_key: string;
  location_key: string;
  previous_observation_id: string;
  current_observation_id: string;
  previous_at: string;
  current_at: string;
  url?: string;
  position?: number | null;
  previous_position?: number | null;
  competitor?: string;
  name?: string;
  from_urls?: string[];
  to_urls?: string[];
  from_domain?: string;
  to_domain?: string;
}
export type HistoryKind = 'acquired' | 'lost' | 'improved' | 'declined' | 'competitor_gains' | 'competitor_losses' | 'url_changes' | 'domain_changes';
export type CitationHistory = Record<HistoryKind, HistoryItem[]> & {
  matched_slots: number;
  current_only: number;
  previous_only: number;
  counts: Record<HistoryKind, number>;
  basis: string;
  previous_window: [string, string];
};
export interface TimelinePoint {
  bucket: string;
  answers: number;
  answers_citing: number;
  citation_rate: Rate;
  avg_position: number | null;
  best_position: number | null;
  by_engine: Record<string, number | null>;
  observation_ids: string[];
}
export interface Timeline {
  target: string;
  value: string;
  granularity: string;
  points: TimelinePoint[];
  note: string;
}
export interface Classification {
  domain: string;
  category: SourceCategory;
  method: string;
  confidence: number;
  reason: string | null;
  evidence: Record<string, unknown>;
  suggestion: string | null;
  needs_review: boolean;
  reviewed_by: string | null;
  reviewed_at: string | null;
  classified_at: string;
}
export interface DomainProfile {
  status: string;
  title: string | null;
  site_name: string | null;
  description: string | null;
  og_type: string | null;
  generator: string | null;
  schema_types: string[];
  fetched_at: string;
  error: string | null;
}
export interface RetrievalExplorer {
  states: Record<string, number>;
  retrieval_states: Record<string, number>;
  engines: { engine_key: string; states: Record<string, number>; telemetry_coverage: Rate }[];
  owned_retrieved_not_cited: { canonical_url: string; title: string | null; times_retrieved_not_cited: number; prompts: number; engines: string[]; cited_in_other_answers: boolean; observation_ids: string[] }[];
  cited_without_observed_retrieval: { domain: string; category: SourceCategory; citations: number; observation_ids: string[] }[];
  retrieval_to_citation: { domain: string; category: SourceCategory; answers_retrieved: number; answers_cited: number; citation_conversion: Rate }[];
  brand_vs_competitors: { entity: string; name: string; answers_retrieved: number; answers_cited: number; citation_conversion: Rate; retrieved_not_cited: number }[];
  note: string;
}
export interface DomainDetail {
  domain: string;
  classification: Classification | null;
  manual_override: { category: string; competitor_name: string | null; note: string | null; created_by: string; updated_at: string } | null;
  classification_history: { from_category: string | null; to_category: string; method: string; actor: string | null; note: string | null; at: string }[];
  profile: DomainProfile | null;
  stats: Partial<DomainStat>;
  urls: UrlStat[];
  states: Record<string, number>;
  retrieval_states: Record<string, number>;
  co_cited_with_competitors: Record<string, number>;
  answer_segments: { segment: string; observation_id: string; engine_key: string; prompt_id: string; url: string }[];
  timeline: Timeline;
  recent: { observation_id: string; observed_at: string; engine_key: string; state: SourceState; position: number | null; canonical_url: string; retrieval_state: RetrievalState }[];
}
export interface CompetitorSourceProfile {
  answers: number;
  citations: number;
  category_mix: Record<SourceCategory, Rate>;
  top_sources: { domain: string; category: SourceCategory; citations: number }[];
}
export interface CompetitorSources {
  brand: CompetitorSourceProfile;
  competitors: {
    competitor: string;
    name: string;
    own_site: { citations: number; retrieved_only: number; answers: number; avg_position: number | null; top_urls: UrlStat[] };
    answers_present: CompetitorSourceProfile;
    shared_sources_with_brand: string[];
    sources_brand_lacks: string[];
  }[];
  exclusive: ExclusiveBlock[];
}
export interface Recommendation {
  action: string;
  priority: 'high' | 'medium' | 'low';
  text: string;
  evidence: { competitor_url: string; customer_url: string | null; observation_ids: string[]; [k: string]: unknown };
}
export interface Opportunity {
  opportunity_id: string;
  prompt_id: string;
  prompt_text: string;
  engine_key: string;
  competitor_url: string;
  competitor_domain: string;
  competitor_host: string | null;
  answers: number;
  best_position: number | null;
  observation_ids: string[];
  answer_segments: string[];
  status: 'new' | 'open' | 'sent' | 'dismissed';
  customer_url: string | null;
  match_score: number | null;
  analysis_status: 'pending' | 'analyzed' | 'failed';
  analysis_error: string | null;
  content_item_id: string | null;
  analysis: {
    competitor_page: { url: string; title: string; words: number; schema_types: string[] };
    customer_page: { url: string; title: string; words: number } | null;
    match: { score: number; threshold: number; candidates: { url: string; title: string; score: number }[]; basis: string };
    comparison: {
      coverage: { competitor_words: number; customer_words: number | null; missing_topics: string[] };
      factual_evidence: { competitor_fact_sentences: number; customer_fact_sentences: number; competitor_examples: string[] };
      entities: { missing: string[]; from_ai_answer: string[] };
      supporting_information: { gaps: { signal: string; label: string }[]; schema_types_missing: string[]; pricing_detail_missing: boolean };
    };
    recommendations: Recommendation[];
  } | null;
  last_seen: string;
  /** 0–100 value score: consistency, prompt intent and priority, engine traffic share (GA4), prominence, feasibility. */
  value_score?: number;
  value_reason?: string;
}
export interface ReviewItem extends Classification {
  citations: number;
  profile: DomainProfile | null;
}
export interface Ownership {
  project_domains: string[];
  project_competitors: { hostname: string; name: string }[];
  owned: { domain: string; note: string | null; created_by: string; updated_at: string }[];
  competitors: { domain: string; competitor_name: string | null; note: string | null; created_by: string; updated_at: string }[];
  other_overrides: { domain: string; category: string }[];
}

export const useSourceOverview = (pid: string | undefined, f: Filters) =>
  useAiv<SourceOverview>(pid, '/sources/overview', sourceQuery(f));
export const useCitationHistory = (pid: string | undefined, f: Filters) =>
  useAiv<CitationHistory>(pid, '/citations/history', sourceQuery(f));
export const useCitationTimeline = (pid: string | undefined, f: Filters, target: string, value: string, granularity: string) =>
  useAiv<Timeline>(pid, '/citations/timeline', { ...sourceQuery(f), target, value: value || undefined, granularity },
    target === 'brand' || Boolean(value));
export const useRetrieval = (pid: string | undefined, f: Filters) =>
  useAiv<RetrievalExplorer>(pid, '/citations/retrieval', sourceQuery(f));
export const useCitationRecords = (pid: string | undefined, f: Filters, extra: { state?: string; domain?: string; observation_id?: string; limit?: number }, enabled = true) =>
  useAiv<{ records: CitationRecord[] }>(pid, '/citations/records', { ...sourceQuery(f), ...extra }, enabled);
export const useSourceDomains = (pid: string | undefined, f: Filters, search: string) =>
  useAiv<{ domains: DomainStat[] }>(pid, '/sources/domains', { ...sourceQuery(f), search: search || undefined });
export const useDomainDetail = (pid: string | undefined, domain: string | null, f: Filters) =>
  useAiv<DomainDetail>(pid, `/sources/domains/${encodeURIComponent(domain ?? '')}`, sourceQuery(f), Boolean(domain));
export const useReviewQueue = (pid?: string) =>
  useAiv<{ items: ReviewItem[]; categories: SourceCategory[]; threshold: number }>(pid, '/sources/review');
export const useOwnership = (pid?: string) => useAiv<Ownership>(pid, '/sources/ownership');
export const useCompetitorSources = (pid: string | undefined, f: Filters) =>
  useAiv<CompetitorSources>(pid, '/sources/competitors', sourceQuery(f));
export const useOpportunities = (pid: string | undefined, q: { status?: string; engine?: string; competitor?: string }) =>
  useAiv<{ items: Opportunity[]; ranking_basis?: string | null; by_engine: Record<string, number>; counts: Record<string, number> }>(pid, '/opportunities', q);

// ------------------------------------------------------------------------------ geography
export interface GeoVerification {
  method: string;
  requested: { level: string; country: string; region: string | null; city: string | null; language: string };
  applied: { requested_level: string; level: string; mechanism: string; provider_value: string | null; hinted_in_prompt: boolean };
  geo_status: string;
  signals: { signal: string; supports: boolean | null; detail: string }[];
  verdict: 'consistent' | 'mixed_signals' | 'contradicted' | 'no_location_signal' | 'provider_reports_other_location';
  evidence_strength: 'strong' | 'moderate' | 'weak' | 'none';
  limitations: string[];
}
export interface VerificationSummary {
  observations: number;
  requested_level: string | null;
  applied_levels: Record<string, number>;
  targeted_at_requested_level: Rate;
  evidence_strength: Record<string, number>;
  verdicts: Record<string, number>;
  geo_status: Record<string, number>;
}
export interface RankRow {
  entity: string;
  name: string;
  mention_rate: Rate;
  recommendation_rate: Rate;
  avg_position: Mean;
  citation_rate: Rate;
  rank?: number | null;
}
export interface GeoPlace {
  location_key: string;
  label: string;
  level: 'country' | 'region' | 'city';
  country: string;
  country_name: string;
  region: string | null;
  city: string | null;
  language: string;
  lat: number | null;
  lon: number | null;
  registered: boolean;
}
export interface GeoLocation extends GeoPlace {
  engines: string[];
  observations: ObsCounts;
  response_coverage: Rate;
  brand_mention_rate: Rate;
  share_of_voice: Rate;
  recommendation_rate: Rate;
  citation_frequency: Rate;
  citation_share: Rate;
  avg_brand_position: Mean;
  sentiment: Summary['sentiment'];
  ranking: RankRow[];
  sources: {
    citations: number;
    category_distribution: Record<string, { citations: number; share: Rate }>;
    top_urls: { url: string; canonical_url: string; domain: string; category: string; citations: number; avg_position: number | null; observation_ids: string[] }[];
    owned_urls: { url: string; canonical_url: string; citations: number }[];
  };
  verification: VerificationSummary;
  last_observed_at: string;
}
export interface Rollup {
  key: string;
  label: string;
  locations: number;
  observations: ObsCounts;
  brand_mention_rate: Rate;
  share_of_voice: Rate;
  recommendation_rate: Rate;
  citation_frequency: Rate;
  avg_brand_position: Mean;
  sentiment: Summary['sentiment'];
  ranking: RankRow[];
  verification: VerificationSummary;
}
export interface PromptCell {
  observation_id: string;
  observed_at: string;
  status: string;
  mentioned: boolean | null;
  position: number | null;
  recommended: boolean | null;
  cited: boolean | null;
  sentiment: string | null;
  competitors: { name: string; hostname: string; position: number | null }[];
  cited_urls: { url: string; domain: string; category: string; position: number | null }[];
  applied_level: string | null;
  verdict: string | null;
  evidence_strength: string | null;
  geo_status: string;
}
export interface PromptAcross {
  prompt: { prompt_id: string; prompt_text: string; variants: Record<string, string> };
  asked: { label: string; text: string; variant: string | null; templated: boolean }[];
  locations: (GeoPlace & { engines: Record<string, PromptCell>; summary: { observations: ObsCounts; brand_mention_rate: Rate; avg_brand_position: Mean; citation_frequency: Rate }; ranking: RankRow[] })[];
}
export interface GeoFinding {
  location_key: string;
  label: string;
  level: string;
  valid_answers: number;
  observation_ids: string[];
  location_evidence: Record<string, number>;
  [k: string]: unknown;
}
export interface GeoOpportunities {
  competitor_dominated: (GeoFinding & { name: string; gap_pts: number; competitor_mention_rate: Rate; brand_mention_rate: Rate })[];
  brand_absent: (GeoFinding & { competitors_present: string[] })[];
  citations_declining: (GeoFinding & { previous: Rate; current: Rate; drop_pts: number })[];
  local_publications: (GeoFinding & { share_of_citations: Rate; publications: { domain: string; category: string; citations: number; why: string[]; observation_ids: string[] }[] })[];
  pages_lack_local_info: (GeoFinding & { pages_checked: number; terms: string[] })[];
  content_opportunities: { location_key: string; label: string; level: string; priority: 'high' | 'medium'; reasons: string[]; recommendations: string[]; competitor_urls: string[]; observation_ids: string[] }[];
  counts: Record<string, number>;
  thresholds: { min_valid_answers: number; competitor_dominance_pts: number; citation_decline_pts: number };
  customer_pages_checked: number | null;
}
export interface GeoExecutionRow extends GeoPlace {
  engine_key: string;
  attempted: number;
  valid: number;
  failed: number;
  unavailable: number;
  empty: number;
  success_rate: Rate;
  verification: VerificationSummary;
  top_errors: { error: string; count: number }[];
  last_status: string;
  last_observed_at: string;
  last_observation_id: string;
}

export function geoQuery(f: Filters, extra: { country?: string; languages?: string } = {}) {
  return { ...filterQuery(f), country: extra.country || undefined, languages: extra.languages || undefined };
}
export const useGeoLocations = (pid: string | undefined, f: Filters, country = '') =>
  useAiv<{ brand: string; locations: GeoLocation[] }>(pid, '/geo/locations', geoQuery(f, { country }));
export const useGeoCountries = (pid: string | undefined, f: Filters) =>
  useAiv<{ brand: string; countries: Rollup[]; languages: Rollup[] }>(pid, '/geo/countries', geoQuery(f));
export const useGeoCities = (pid: string | undefined, f: Filters, country: string) =>
  useAiv<{ brand: string; locations: GeoLocation[]; country_baseline: GeoLocation[] }>(pid, '/geo/cities', geoQuery(f, { country }));
export const useGeoPrompt = (pid: string | undefined, promptId: string | null, f: Filters) =>
  useAiv<PromptAcross>(pid, `/geo/prompts/${promptId}`, geoQuery(f), Boolean(promptId));
export const useGeoRankings = (pid: string | undefined, f: Filters) =>
  useAiv<{ brand: string; locations: Pick<GeoLocation, 'location_key' | 'label' | 'level' | 'observations' | 'ranking' | 'verification'>[] }>(pid, '/geo/rankings', geoQuery(f));
export const useGeoCitationHistory = (pid: string | undefined, f: Filters, granularity: string) =>
  useAiv<{ granularity: string; series: { location_key: string; label: string; points: { bucket: string; answers: number; citation_rate: Rate; avg_position: number | null; observation_ids: string[] }[] }[]; changes: CitationHistory; changes_by_location: Record<string, Record<string, number>> }>(
    pid, '/geo/citation-history', { ...geoQuery(f), granularity });
export const useGeoOpportunities = (pid: string | undefined, f: Filters) =>
  useAiv<GeoOpportunities & { audit_analysis_id: string | null }>(pid, '/geo/opportunities', geoQuery(f));
export const useGeoExecution = (pid: string | undefined, f: Filters) =>
  useAiv<{ rows: GeoExecutionRow[] }>(pid, '/geo/execution', geoQuery(f));
export const useGeoCapabilities = (pid?: string) =>
  useAiv<{ engines: { engine_key: string; name: string; available: boolean; active_method: string | null; geo: { levels: string[]; mechanism: string; detail: string } | null }[]; proxy_policy: string; statuses: Record<string, string> }>(pid, '/geo/capabilities');

// ------------------------------------------------------------------------------ perception
export type PerceptionLabel = 'positive' | 'negative' | 'neutral' | 'mixed' | 'uncertain';
export interface Band { key: string; label: string }
export interface PerceptionStats {
  value: number | null;
  band: Band | null;
  n: number;
  uncertain: number;
  passages: number;
  answers: number;
  distribution: Record<PerceptionLabel, number>;
  status: 'MEASURED' | 'NOT_MEASURED';
  low_sample: boolean;
  claim_ids: string[];
}
export interface PerceptionCell {
  value: number | null;
  band: Band | null;
  n: number;
  uncertain: number;
  passages?: number;
  status: string;
  low_sample: boolean;
  claim_ids: string[];
}
export interface ClaimEvidence {
  claim_id: string;
  observation_id: string;
  engine_key: string;
  location_key: string;
  observed_at: string;
  entity: string;
  entity_name: string;
  attribute: string;
  sentiment: PerceptionLabel;
  score: number | null;
  confidence: number;
  passage: string;
  uncertain_reason: string | null;
  tags: string[];
}
export interface Claim extends ClaimEvidence {
  span: [number, number];
  cues: { positive?: string[]; negative?: string[] };
  reported_by_users: boolean;
  inherited: boolean;
  lexical_lean: string | null;
  method: string;
  original: { sentiment: PerceptionLabel; score: number | null };
  review: { sentiment: PerceptionLabel; score: number | null; note: string; reviewed_by: string; reviewed_at: string } | null;
  attribute_label: string;
  band: Band | null;
  context: { before: string; passage: string; after: string } | null;
  passage_verified: boolean;
  prompt_text: string | null;
  model_version: string | null;
}
export interface PerceptionMeta {
  method: string;
  labels: PerceptionLabel[];
  attributes: { key: string; label: string }[];
  entities: { entity: string; name: string }[];
  bands: { min: number; key: string; label: string }[];
  bands_note: string;
  uncertain_note: string;
  method_note: string;
}
export interface PerceptionDashboard {
  overall: PerceptionStats;
  previous: { value: number | null; n: number };
  delta: number | null;
  coverage: { valid_answers: number; answers_mentioning_brand: number; answers_with_brand_passages: number };
  attributes: (PerceptionStats & { attribute: string; label: string; previous: number | null })[];
  strongest_positive: ClaimEvidence[];
  strongest_negative: ClaimEvidence[];
  uncertain_examples: ClaimEvidence[];
  open_alerts: number;
}
export interface PerceptionTrends {
  granularity: string;
  by: string | null;
  buckets: string[];
  series: { key: string; label: string; total: PerceptionStats; points: { bucket: string; value: number | null; n: number; uncertain: number; claim_ids: string[] }[] }[];
}
export interface PerceptionHeatmap {
  rows_by: string;
  rows: { key: string; label: string; cells: Record<string, PerceptionCell> }[];
  attributes: { key: string; label: string }[];
}
export interface CompetitorPerception {
  entities: { entity: string; name: string }[];
  rows: { attribute: string; label: string; cells: Record<string, PerceptionCell>; gap_vs: Record<string, number> }[];
  note: string;
}
export interface EnginePerception {
  engines: { engine_key: string; valid_answers: number; overall: PerceptionStats; best_attributes: { attribute: string; label: string; value: number; n: number; claim_ids: string[] }[]; worst_attributes: { attribute: string; label: string; value: number; n: number; claim_ids: string[] }[] }[];
}
export interface NarrativeAlert {
  key: string;
  type: string;
  severity: 'critical' | 'high' | 'medium' | 'info';
  title: string;
  detail: string;
  entity_name: string | null;
  passages: number;
  answers: number;
  engines: string[];
  locations: string[];
  first_seen: string | null;
  last_seen: string | null;
  claim_ids: string[];
  evidence: ClaimEvidence[];
  status: 'open' | 'acknowledged' | 'dismissed';
  verification?: string;
}
export interface NarrativeRule { rule_id: string; kind: 'incorrect' | 'outdated'; phrase: string; correct_fact: string; created_at: string }
export interface Narratives {
  alerts: NarrativeAlert[];
  open: number;
  counts_by_type: Record<string, number>;
  customer_pages_checked: number | null;
  rules: NarrativeRule[];
  thresholds: { repeated_min_answers: number; competitor_shift_pts: number };
}
export interface EvidenceQuery {
  entity?: string;
  attribute?: string;
  sentiment?: string;
  claim_ids?: string[];
  observation_id?: string;
  offset?: number;
}

export interface CitationFlow {
  total_citations: number;
  nodes: { name: string; stage: 'engine' | 'category' | 'domain' | 'outcome' }[];
  links: { source: number; target: number; value: number }[];
}
export interface ObjectionTheme {
  key: string;
  theme: string;
  attribute: string;
  count: number;
  answers: number;
  engines: string[];
  cues: string[];
  first_seen: string;
  last_seen: string;
  sample_passages: { claim_id: string; observation_id: string; engine_key: string; passage: string; observed_at: string }[];
  claim_ids: string[];
}
export interface RecurringObjections {
  entity: string;
  total_objection_claims: number;
  themes: ObjectionTheme[];
}

export const useCitationFlow = (pid: string | undefined, f: Filters, topDomains = 12) =>
  useAiv<CitationFlow>(pid, '/sources/flow', { ...sourceQuery(f), top_domains: String(topDomains) });
export const useRecurringObjections = (pid: string | undefined, f: Filters, entity = 'brand') =>
  useAiv<RecurringObjections>(pid, '/perception/objections', { ...geoQuery(f), entity });

export const usePerceptionMeta = (pid?: string) => useAiv<PerceptionMeta>(pid, '/perception/meta');
export const usePerceptionDashboard = (pid: string | undefined, f: Filters) => useAiv<PerceptionDashboard>(pid, '/perception/dashboard', geoQuery(f));
export const usePerceptionTrends = (pid: string | undefined, f: Filters, q: { granularity: string; by: string; entity: string; attribute: string }) =>
  useAiv<PerceptionTrends>(pid, '/perception/trends', { ...geoQuery(f), ...q, by: q.by || undefined });
export const usePerceptionHeatmap = (pid: string | undefined, f: Filters, rows: string, entity: string) =>
  useAiv<PerceptionHeatmap>(pid, '/perception/heatmap', { ...geoQuery(f), rows, entity });
export const useCompetitorPerception = (pid: string | undefined, f: Filters) => useAiv<CompetitorPerception>(pid, '/perception/competitors', geoQuery(f));
export const useEnginePerception = (pid: string | undefined, f: Filters, entity: string) =>
  useAiv<EnginePerception>(pid, '/perception/engines', { ...geoQuery(f), entity });
export const useNarratives = (pid: string | undefined, f: Filters) => useAiv<Narratives>(pid, '/perception/narratives', geoQuery(f));
export const usePerceptionEvidence = (pid: string | undefined, f: Filters, q: EvidenceQuery, enabled = true) =>
  useAiv<{ total: number; offset: number; limit: number; claims: Claim[] }>(pid, '/perception/evidence', {
    ...(q.claim_ids?.length || q.observation_id ? {} : geoQuery(f)),
    entity: q.entity || undefined, attribute: q.attribute || undefined, sentiment: q.sentiment || undefined,
    claim_ids: q.claim_ids?.length ? q.claim_ids.join(',') : undefined, observation_id: q.observation_id || undefined,
    offset: q.offset || undefined,
  }, enabled);

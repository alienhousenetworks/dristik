import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';
import type { MetricAction, MetricEnvelope } from '@/components/measurement/types';
export type { MetricAction, MetricEnvelope };

export interface ProjectDomain {
  domain_id: string;
  hostname: string;
  role: 'PRIMARY' | 'SECONDARY' | 'SUBDOMAIN';
  verification_status: 'UNVERIFIED' | 'VERIFIED';
  verification_method?: string | null;
  verified_at?: string | null;
  created_at: string;
}

export interface ProjectCompetitor {
  competitor_id: string;
  hostname: string;
  name: string;
  source: string;
  status: string;
  created_at: string;
}

export interface ProjectMarket {
  market_id: string;
  country: string;
  language: string;
  device: 'desktop' | 'mobile';
  search_engine: 'google' | 'bing';
  location_name: string;
  is_default: boolean;
  location_code: number;
  created_at: string;
}

export interface ProjectBrand {
  brand_name: string;
  aliases: string[];
  description: string;
  industry: string;
  focus_areas: string[];
  updated_at: string;
}

export interface Project {
  project_id: string;
  org_id: string;
  name: string;
  primary_domain: string;
  status: 'ACTIVE' | 'ARCHIVED';
  is_default: boolean;
  site_type: string;
  reporting_currency?: string;
  created_at: string;
  updated_at: string;
  archived_at: string | null;
  domains: ProjectDomain[];
  competitors: ProjectCompetitor[];
  markets: ProjectMarket[];
  brand: ProjectBrand | null;
  properties?: Record<string, { property_id: string; label: string; updated_at: string }>;
}

export interface OnboardingStep {
  key: string;
  label: string;
  group: 'core' | 'data';
  state: 'DONE' | 'TODO' | 'IN_PROGRESS';
  done: boolean;
  evidence: string;
  action: MetricAction | null;
}

export interface OnboardingStatus {
  project_id: string;
  steps: OnboardingStep[];
  completed: number;
  total: number;
  percent: number;
  core_setup_complete: boolean;
  next_step: string | null;
}

export interface LayoutWidget {
  widget_id: string;
  size: 'sm' | 'md' | 'lg';
  hidden?: boolean;
}

export interface WidgetMeta {
  widget_id: string;
  label: string;
  source: string;
  permission: string;
  kind: 'kpi' | 'chart' | 'list';
}

export interface DashboardPayload {
  project: Project;
  layout: LayoutWidget[];
  layout_customized: boolean;
  widget_catalogue: WidgetMeta[];
  kpis: Record<string, MetricEnvelope>;
  onboarding: OnboardingStatus | null;
}

export interface TrendPointApi {
  t: string;
  v: number;
  observation_id?: string | null;
}

export interface TrendSeriesApi {
  source: string;
  label: string;
  status: string;
  granularity?: string;
  metrics: Record<string, TrendPointApi[]>;
}

export interface TrendPayload {
  project_id: string;
  since: string;
  series: TrendSeriesApi[];
}

export interface MarketCatalogue {
  countries: { code: string; name: string; default_language: string; location_code: number }[];
  languages: { code: string; name: string }[];
  devices: string[];
  search_engines: string[];
}

export interface SearchResult {
  type: string;
  title: string;
  subtitle: string;
  route: string;
  score: number;
  project_id?: string;
  hostname?: string;
  keyword?: string;
}

export interface SearchPayload {
  query: string;
  classification: { kind: string; reason?: string };
  market: string | null;
  results: SearchResult[];
}

export const projectKeys = {
  all: ['projects'] as const,
  list: (archived: boolean) => ['projects', 'list', archived] as const,
  detail: (id: string) => ['projects', 'detail', id] as const,
  dashboard: (id: string) => ['projects', 'dashboard', id] as const,
  trend: (id: string, days: number) => ['projects', 'trend', id, days] as const,
  onboarding: (id: string) => ['projects', 'onboarding', id] as const,
  events: (id: string) => ['projects', 'events', id] as const,
  catalogue: ['projects', 'market-catalogue'] as const,
  search: (q: string, country: string | null) => ['search', q, country] as const,
};

export function useProjects(includeArchived = false) {
  return useQuery({
    queryKey: projectKeys.list(includeArchived),
    queryFn: () => api.get<{ projects: Project[]; count: number }>('/projects', { include_archived: includeArchived }),
    staleTime: 30_000,
  });
}

export function useProject(projectId: string | null | undefined) {
  return useQuery({
    queryKey: projectKeys.detail(projectId ?? ''),
    queryFn: () => api.get<Project>(`/projects/${projectId}`),
    enabled: Boolean(projectId),
  });
}

export function useProjectDashboard(projectId: string | null | undefined) {
  return useQuery({
    queryKey: projectKeys.dashboard(projectId ?? ''),
    queryFn: () => api.get<DashboardPayload>(`/projects/${projectId}/dashboard`),
    enabled: Boolean(projectId),
    staleTime: 60_000,
  });
}

export function useProjectTrend(projectId: string | null | undefined, days = 180) {
  return useQuery({
    queryKey: projectKeys.trend(projectId ?? '', days),
    queryFn: () => api.get<TrendPayload>(`/projects/${projectId}/trend`, { days }),
    enabled: Boolean(projectId),
    staleTime: 5 * 60_000,
  });
}

export function useProjectEvents(projectId: string | null | undefined) {
  return useQuery({
    queryKey: projectKeys.events(projectId ?? ''),
    queryFn: () =>
      api.get<{ events: { event_id: string; action: string; actor: string | null; payload: Record<string, unknown>; created_at: string }[] }>(
        `/projects/${projectId}/events`,
        { limit: 50 },
      ),
    enabled: Boolean(projectId),
  });
}

export function useMarketCatalogue() {
  return useQuery({
    queryKey: projectKeys.catalogue,
    queryFn: () => api.get<MarketCatalogue>('/projects/markets/catalogue'),
    staleTime: Infinity,
  });
}

export function useUniversalSearch(query: string, country: string | null) {
  const q = query.trim();
  return useQuery({
    queryKey: projectKeys.search(q, country),
    queryFn: () => api.get<SearchPayload>('/search', { q, country: country ?? undefined }),
    enabled: q.length >= 2,
    placeholderData: keepPreviousData,
    staleTime: 15_000,
  });
}

/** Every registry mutation returns the full project; refresh everything derived from it. */
function useProjectMutation<TVars>(fn: (vars: TVars) => Promise<Project>) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: (project) => {
      qc.setQueryData(projectKeys.detail(project.project_id), project);
      void qc.invalidateQueries({ queryKey: projectKeys.all });
    },
  });
}

export interface CreateProjectInput {
  primary_domain: string;
  name?: string;
  country?: string;
  language?: string;
  device?: string;
  site_type?: string;
}

export const useCreateProject = () => useProjectMutation((body: CreateProjectInput) => api.post<Project>('/projects', body));
export const useUpdateProject = (id: string) =>
  useProjectMutation((body: { name?: string; site_type?: string; reporting_currency?: string }) => api.patch<Project>(`/projects/${id}`, body));
export const useArchiveProject = () => useProjectMutation((id: string) => api.post<Project>(`/projects/${id}/archive`));
export const useRestoreProject = () => useProjectMutation((id: string) => api.post<Project>(`/projects/${id}/restore`));
export const useSetDefaultProject = () => useProjectMutation((id: string) => api.post<Project>(`/projects/${id}/default`));
export const useAddDomain = (id: string) =>
  useProjectMutation((hostname: string) => api.post<Project>(`/projects/${id}/domains`, { hostname }));
export const useRemoveDomain = (id: string) =>
  useProjectMutation((domainId: string) => api.delete<Project>(`/projects/${id}/domains/${domainId}`));
export const useSetCompetitors = (id: string) =>
  useProjectMutation((competitors: { domain: string; name?: string }[]) =>
    api.put<Project>(`/projects/${id}/competitors`, { competitors }),
  );
export const useAddMarket = (id: string) =>
  useProjectMutation((body: { country: string; language?: string; device?: string; search_engine?: string; location_name?: string; make_default?: boolean }) =>
    api.post<Project>(`/projects/${id}/markets`, body),
  );
export const useDefaultMarket = (id: string) =>
  useProjectMutation((marketId: string) => api.post<Project>(`/projects/${id}/markets/${marketId}/default`));
export const useRemoveMarket = (id: string) =>
  useProjectMutation((marketId: string) => api.delete<Project>(`/projects/${id}/markets/${marketId}`));
export const useSetBrand = (id: string) =>
  useProjectMutation((body: { brand_name: string; aliases: string[]; description?: string; industry?: string; focus_areas: string[] }) =>
    api.put<Project>(`/projects/${id}/brand`, body),
  );

export function useSaveLayout(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (widgets: LayoutWidget[]) => api.put<{ widgets: LayoutWidget[] }>(`/projects/${id}/layout`, { widgets }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: projectKeys.dashboard(id) }),
  });
}

// ------------------------------------------------------------------ search performance (GSC + GA4)
export interface PerformanceKpi {
  envelope: MetricEnvelope;
  previous: number | null;
  change: number | null;
  change_pct: number | null;
  higher_is_better: boolean;
}

export interface PerformanceSource {
  provider: 'google_search_console' | 'google_analytics_4';
  label: string;
  status: string;
  reason?: string | null;
  action?: MetricAction | null;
  connection: { linked: boolean; source: string | null; status: string; last_error?: string | null };
  bound_property: string | null;
  available_properties: { property_id: string; label: string; domain?: string | null }[];
  snapshot: {
    snapshot_id: string;
    collected_at: string;
    data_state: string;
    period_start: string | null;
    period_end: string | null;
    note: string | null;
    partial_errors: string[];
    property_id: string | null;
  } | null;
}

export interface QueryRow {
  query: string;
  clicks: number | null;
  impressions: number | null;
  ctr: number | null;
  position: number | null;
  previous_clicks: number | null;
  clicks_change: number | null;
  position_change: number | null;
}

export interface PageRow {
  page: string;
  path: string;
  host: string;
  clicks: number | null;
  impressions: number | null;
  ctr: number | null;
  position: number | null;
  previous_clicks: number | null;
  clicks_change: number | null;
  sessions: number | null;
  users: number | null;
  engagement_rate: number | null;
  conversions: number | null;
  revenue: number | null;
  sources: string[];
}

export interface DimensionRow {
  country?: string | null;
  device?: string | null;
  search_appearance?: string | null;
  clicks: number | null;
  impressions: number | null;
  ctr: number | null;
  position: number | null;
}

export interface Opportunity {
  id: string;
  type: 'striking_distance' | 'low_ctr' | 'declining_page' | 'no_conversions' | 'cannibalization';
  query: string | null;
  page: string | null;
  impact: number | null;
  title: string;
  detail: string;
  rule: string;
  evidence: Record<string, unknown>;
  measurement_status: 'DERIVED';
}

export interface SearchPerformancePayload {
  project_id: string;
  domain: string;
  period_days: number;
  periods: number[];
  sources: Record<'google_search_console' | 'google_analytics_4', PerformanceSource>;
  kpis: { search: PerformanceKpi[]; analytics: PerformanceKpi[] };
  queries: { rows: QueryRow[]; row_count: number; cap_reached: boolean; status: string };
  pages: { rows: PageRow[]; row_count: number; search_console_rows: number; joined_rows: number; cap_reached: boolean; join_rule: string };
  countries: DimensionRow[];
  devices: DimensionRow[];
  search_appearance: DimensionRow[];
  branded: {
    status: string;
    reason?: string;
    terms: string[];
    branded_queries?: number;
    non_branded_queries?: number;
    branded_clicks?: number;
    non_branded_clicks?: number;
    branded_click_share?: number | null;
    basis?: string;
  };
  opportunities: Opportunity[];
  sitemaps: { path: string; errors: string | null; warnings: string | null; is_pending: boolean | null; last_submitted: string | null }[];
  notes: string[];
}

export interface PerformanceSyncResult {
  results: { provider: string; ok: boolean; outcome: string; message?: string; data_state?: string; note?: string; partial_errors?: string[] }[];
}

export function useSearchPerformance(projectId: string | null | undefined, periodDays: number) {
  return useQuery({
    queryKey: ['projects', 'search-performance', projectId ?? '', periodDays],
    queryFn: () => api.get<SearchPerformancePayload>(`/projects/${projectId}/search-performance`, { period_days: periodDays }),
    enabled: Boolean(projectId),
    staleTime: 60_000,
    placeholderData: keepPreviousData,
  });
}

export function useSyncSearchPerformance(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { providers?: string[]; period_days: number }) =>
      api.post<PerformanceSyncResult>(`/projects/${projectId}/search-performance/sync`, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['projects', 'search-performance', projectId] });
      void qc.invalidateQueries({ queryKey: projectKeys.dashboard(projectId) });
      void qc.invalidateQueries({ queryKey: ['projects', 'trend', projectId] });
    },
  });
}

export const useBindProperty = (id: string) =>
  useProjectMutation((vars: { provider: string; property_id: string | null; label?: string }) =>
    api.put<Project>(`/projects/${id}/properties/${vars.provider}`, { property_id: vars.property_id, label: vars.label ?? '' }),
  );

// ------------------------------------------------------------------ competitive intelligence
export interface ChoiceShareRow {
  hostname: string;
  name: string;
  is_self: boolean;
  answers_present: number;
  answers_cited: number;
  answers_named: number;
  named_first: number;
  presence_rate_pct: number | null;
  citation_rate_pct: number | null;
  choice_share_pct: number | null;
}

export interface ChoiceSharePayload {
  status: string;
  reason: string | null;
  action?: MetricAction | null;
  answers: number;
  engines?: string[];
  observed_at?: string | null;
  audit: { analysis_id: string; completed_at: string | null } | null;
  rows: ChoiceShareRow[];
  by_engine: { key: string; answers: number; presence_pct: Record<string, number> }[];
  by_category: { key: string; answers: number; presence_pct: Record<string, number> }[];
  cited_elsewhere: { hostname: string; answers: number; kind: string }[];
  method?: string;
}

export interface Battlecard {
  competitor: string;
  hostname: string | null;
  sentiment: string;
  mention_count: number;
  win_count: number;
  loss_count: number;
  summary: string;
  strengths: string[];
  weaknesses: string[];
  winning_prompts: string[];
  losing_prompts: string[];
  top_cited_domains: string[];
}

export interface BattlecardsPayload {
  status: string;
  reason: string | null;
  brand_name?: string;
  responses_analyzed: number;
  battlecards: Battlecard[];
  method?: string;
}

export interface SuggestionsPayload {
  status: string;
  reason: string | null;
  suggestions: { hostname: string; evidence: string; answers: number }[];
  note: string;
}

export function useChoiceShare(projectId: string | null | undefined) {
  return useQuery({
    queryKey: ['projects', 'competitive', projectId ?? '', 'choice-share'],
    queryFn: () => api.get<ChoiceSharePayload>(`/projects/${projectId}/competitive/choice-share`),
    enabled: Boolean(projectId),
  });
}

export function useBattlecards(projectId: string | null | undefined) {
  return useQuery({
    queryKey: ['projects', 'competitive', projectId ?? '', 'battlecards'],
    queryFn: () => api.get<BattlecardsPayload>(`/projects/${projectId}/competitive/battlecards`),
    enabled: Boolean(projectId),
  });
}

export function useCompetitorSuggestions(projectId: string | null | undefined) {
  return useQuery({
    queryKey: ['projects', 'competitive', projectId ?? '', 'suggestions'],
    queryFn: () => api.get<SuggestionsPayload>(`/projects/${projectId}/competitive/suggestions`),
    enabled: Boolean(projectId),
  });
}

export function useRejectSuggestion(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (hostname: string) => api.post<{ rejected: string[] }>(`/projects/${projectId}/competitive/suggestions/reject`, { hostname }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['projects', 'competitive', projectId] }),
  });
}

// ------------------------------------------------------------------ first-party AI traffic
export interface SiteKey {
  site_key: string;
  label: string;
  created_at: string;
  revoked_at: string | null;
  last_seen_at: string | null;
  snippet: string | null;
}

export interface TrafficKpi {
  value: number | null;
  previous: number | null;
  change_pct: number | null;
  change_pts: number | null;
}

export interface AiPlatformRow {
  platform: string;
  sessions: number;
  conversions: number;
  assisted_conversions: number;
  revenue: number;
  conversion_rate_pct: number | null;
  revenue_per_session: number | null;
  detected_by: Record<string, number>;
}

export interface AiTrafficPayload {
  status: string;
  reason: string | null;
  action?: MetricAction | null;
  period_days: number;
  model: string;
  currency: string;
  has_site_key: boolean;
  observed_at?: string | null;
  kpis?: Record<'sessions' | 'ai_sessions' | 'ai_share_pct' | 'ai_conversions' | 'ai_revenue' | 'all_conversions' | 'ai_conversion_rate_pct', TrafficKpi>;
  not_attributable_sessions?: number;
  reconciled_conversions?: number;
  by_platform?: AiPlatformRow[];
  top_pages?: { landing_page: string; ai_sessions: number; platforms: Record<string, number> }[];
  daily?: { date: string; sessions: number; ai_sessions: number }[];
  disclosure?: string;
}

export function useAiTraffic(projectId: string | null | undefined, periodDays: number, model: string) {
  return useQuery({
    queryKey: ['projects', 'ai-traffic', projectId ?? '', periodDays, model],
    queryFn: () => api.get<AiTrafficPayload>(`/projects/${projectId}/ai-traffic`, { period_days: periodDays, model }),
    enabled: Boolean(projectId),
    placeholderData: keepPreviousData,
    // While waiting for the first event after installing the snippet, check again every 15 s.
    refetchInterval: (q) => (q.state.data?.status === 'NOT_MEASURED' ? 15_000 : false),
  });
}

export function useSiteKeys(projectId: string | null | undefined) {
  return useQuery({
    queryKey: ['projects', 'site-keys', projectId ?? ''],
    queryFn: () => api.get<{ keys: SiteKey[] }>(`/projects/${projectId}/site-keys`),
    enabled: Boolean(projectId),
  });
}

export function useCreateSiteKey(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (label: string) => api.post<{ site_key: string; snippet: string }>(`/projects/${projectId}/site-keys`, { label }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['projects', 'site-keys', projectId] });
      void qc.invalidateQueries({ queryKey: ['projects', 'ai-traffic', projectId] });
    },
  });
}

export function useRevokeSiteKey(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (key: string) => api.delete<void>(`/projects/${projectId}/site-keys/${encodeURIComponent(key)}`),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['projects', 'site-keys', projectId] });
      void qc.invalidateQueries({ queryKey: ['projects', 'ai-traffic', projectId] });
    },
  });
}

// ------------------------------------------------------------------ monitoring & alerts
export interface ProjectAlert {
  alert_id: string;
  rule: string;
  severity: 'high' | 'medium' | 'low' | 'info' | string;
  title: string;
  detail: string;
  evidence: Record<string, unknown>;
  created_at: string;
  acknowledged_at: string | null;
  acknowledged_by: string | null;
  delivery_status: string;
  delivery_error: string | null;
}

export interface AlertRule {
  enabled: boolean;
  threshold?: number;
  min_sessions?: number;
}

export interface MonitorSettings {
  rules: Record<string, AlertRule>;
  webhook_url: string | null;
  has_webhook_secret: boolean;
  last_evaluated_at: string | null;
  rule_labels?: Record<string, string>;
  webhook_secret?: string;
}

export interface EvaluationResult {
  created: ProjectAlert[];
  checks: { rule: string; status: string; reason: string }[];
}

export interface HistoryCompare {
  baseline: { analysis_id: string; completed_at: string | null; page_count: number | null };
  current: { analysis_id: string; completed_at: string | null; page_count: number | null };
  scores: { key: string; label: string; baseline: number | null; current: number | null; change: number | null; status: string }[];
  findings: {
    status: string;
    reason: string | null;
    new: { title: string; severity: string; rule_id: string | null; affected_count: number }[];
    resolved: { title: string; severity: string; rule_id: string | null; affected_count: number }[];
    persisting: number;
  };
  notes: string[];
}

export function useProjectAlerts(projectId: string | null | undefined, includeAcknowledged: boolean) {
  return useQuery({
    queryKey: ['projects', 'alerts', projectId ?? '', includeAcknowledged],
    queryFn: () =>
      api.get<{ alerts: ProjectAlert[]; last_evaluated_at: string | null; rule_labels: Record<string, string> }>(`/projects/${projectId}/alerts`, {
        include_acknowledged: includeAcknowledged,
      }),
    enabled: Boolean(projectId),
  });
}

export function useEvaluateAlerts(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.post<EvaluationResult>(`/projects/${projectId}/alerts/evaluate`),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['projects', 'alerts', projectId] }),
  });
}

export function useAcknowledgeAlert(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (alertId: string) => api.post<ProjectAlert>(`/projects/${projectId}/alerts/${alertId}/acknowledge`),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['projects', 'alerts', projectId] }),
  });
}

export function useMonitorSettings(projectId: string | null | undefined) {
  return useQuery({
    queryKey: ['projects', 'monitoring', projectId ?? ''],
    queryFn: () => api.get<MonitorSettings>(`/projects/${projectId}/monitoring`),
    enabled: Boolean(projectId),
  });
}

export function useSaveMonitorSettings(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { rules?: Record<string, Partial<AlertRule>>; webhook_url?: string; clear_webhook?: boolean }) =>
      api.put<MonitorSettings>(`/projects/${projectId}/monitoring`, body),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['projects', 'monitoring', projectId] }),
  });
}

export function useTestWebhook(projectId: string) {
  return useMutation({ mutationFn: () => api.post<{ status: string; error?: string | null }>(`/projects/${projectId}/monitoring/test-webhook`) });
}

export function useHistoryCompare(projectId: string | null | undefined, baseline: string | null, current: string | null) {
  return useQuery({
    queryKey: ['projects', 'history', projectId ?? '', baseline, current],
    queryFn: () => api.get<HistoryCompare>(`/projects/${projectId}/history/compare`, { baseline: baseline ?? '', current: current ?? '' }),
    enabled: Boolean(projectId && baseline && current && baseline !== current),
  });
}

// ------------------------------------------------------------------ GEO pages & AI crawlers
export interface GeoPageRow {
  path: string;
  url: string;
  ai_citations: number;
  cited_by_engines: string[];
  cited_for_queries: string[];
  passages: number;
  avg_passage_score: number | null;
  highly_citable: number;
  weakest: { text: string; score: number | null; tier: string | null; issues: string[] }[];
}

export interface GeoPagesPayload {
  status: string;
  reason: string | null;
  action?: MetricAction | null;
  crawl_audit?: { analysis_id: string; completed_at: string | null };
  citations?: { status: string; reason: string | null; answers: number; audit: string | null; pages_cited: number };
  passages?: { status: string; scanned: number; pages_with_text: number; readiness_score: number | null; method: string | null; reason: string | null };
  pages: GeoPageRow[];
}

export interface CrawlerBot {
  bot: string;
  operator: string;
  purpose: 'training' | 'search' | 'user_fetch' | string;
  requests: number;
  blocked: number;
  errors: number;
  blocked_pct: number;
  top_paths: { path: string; requests: number }[];
}

export interface CrawlerUpload {
  upload_id: string;
  filename: string;
  uploaded_at: string;
  uploaded_by: string | null;
  duplicate?: boolean;
  summary: {
    lines_parsed: number;
    lines_unparsed: number;
    ai_requests: number;
    first_seen: string | null;
    last_seen: string | null;
    bots: CrawlerBot[];
    top_paths: { path: string; requests: number }[];
    suspicious_ips: number;
  };
}

export function useGeoPages(projectId: string | null | undefined) {
  return useQuery({
    queryKey: ['projects', 'geo-pages', projectId ?? ''],
    queryFn: () => api.get<GeoPagesPayload>(`/projects/${projectId}/geo/pages`),
    enabled: Boolean(projectId),
    staleTime: 60_000,
  });
}

export function useCrawlerLogs(projectId: string | null | undefined) {
  return useQuery({
    queryKey: ['projects', 'ai-crawlers', projectId ?? ''],
    queryFn: () => api.get<{ status: string; reason: string | null; uploads: CrawlerUpload[]; identity_note: string }>(`/projects/${projectId}/ai-crawlers`),
    enabled: Boolean(projectId),
  });
}

export function useUploadCrawlerLog(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (file: File) => api.upload<CrawlerUpload>(`/projects/${projectId}/ai-crawlers/logs`, file, { 'X-Filename': file.name.slice(0, 200) }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['projects', 'ai-crawlers', projectId] }),
  });
}

export function useDeleteCrawlerLog(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (uploadId: string) => api.delete<void>(`/projects/${projectId}/ai-crawlers/logs/${uploadId}`),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['projects', 'ai-crawlers', projectId] }),
  });
}

// ------------------------------------------------------------------ keyword research
export interface KeywordRow {
  keyword: string;
  search_volume: number | null;
  cpc_usd: number | null;
  competition: number | null;
  competition_level: string | null;
  keyword_difficulty: number | null;
  intent: string | null;
  trend: { year: number; month: number; search_volume: number | null }[];
  serp_features: string[];
  results_count: number | null;
  word_count: number;
  is_question: boolean;
}

export interface ResearchMeta {
  status: string;
  reason: string | null;
  action?: MetricAction | null;
  evidence_class: string;
  provider: string;
  method: string;
  fetched_at: string | null;
  cached: boolean;
  cost_usd: number | null;
  market: { country: string; language_code: string; location_code: number };
}

export interface KeywordOverviewPayload extends ResearchMeta {
  keyword: string;
  metrics: KeywordRow | null;
  variations: KeywordRow[];
  questions: KeywordRow[];
  note: string;
}

export interface KeywordMagicInput {
  seed: string;
  match: 'broad' | 'phrase' | 'related';
  country?: string;
  sort?: 'volume' | 'kd' | 'cpc';
  limit?: number;
  offset?: number;
  questions_only?: boolean;
  min_volume?: number | null;
  max_volume?: number | null;
  min_kd?: number | null;
  max_kd?: number | null;
  intent?: string | null;
  include?: string[];
  exclude?: string[];
}

export interface KeywordMagicPayload extends ResearchMeta {
  seed: string;
  rows: KeywordRow[];
  total_count: number | null;
  offset: number;
  limit: number;
  groups: { word: string; count: number }[];
}

export interface SavedKeyword {
  keyword: string;
  country: string;
  tags: string[];
  source: string;
  tracked: boolean;
  added_at: string;
}

export function useKeywordOverview(projectId: string | null | undefined, keyword: string, country: string | null) {
  return useQuery({
    queryKey: ['projects', 'kw-overview', projectId ?? '', keyword, country],
    queryFn: () => api.get<KeywordOverviewPayload>(`/projects/${projectId}/keywords/overview`, { keyword, country }),
    enabled: Boolean(projectId && keyword.trim()),
    staleTime: 10 * 60_000,
  });
}

export function useKeywordMagic(projectId: string | null | undefined, input: KeywordMagicInput | null) {
  return useQuery({
    queryKey: ['projects', 'kw-magic', projectId ?? '', input],
    queryFn: () => api.post<KeywordMagicPayload>(`/projects/${projectId}/keywords/magic`, input),
    enabled: Boolean(projectId && input?.seed.trim()),
    staleTime: 10 * 60_000,
    placeholderData: keepPreviousData,
  });
}

export function useSavedKeywords(projectId: string | null | undefined) {
  return useQuery({
    queryKey: ['projects', 'keywords', projectId ?? ''],
    queryFn: () => api.get<{ keywords: SavedKeyword[] }>(`/projects/${projectId}/keywords`),
    enabled: Boolean(projectId),
  });
}

export function useSaveKeywords(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { keywords: string[]; country: string; tags?: string[]; source?: string; track?: boolean }) =>
      api.post<{ keywords: SavedKeyword[] }>(`/projects/${projectId}/keywords`, body),
    onSuccess: (data) => qc.setQueryData(['projects', 'keywords', projectId], data),
  });
}

export function useUpdateKeywords(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { keywords: { keyword: string; country: string }[]; tracked?: boolean; remove?: boolean }) =>
      api.patch<{ keywords: SavedKeyword[] }>(`/projects/${projectId}/keywords`, body),
    onSuccess: (data) => qc.setQueryData(['projects', 'keywords', projectId], data),
  });
}

export type GapBucket = 'shared' | 'missing' | 'weak' | 'strong' | 'untapped' | 'unique';

export interface GapRow {
  keyword: string;
  search_volume: number | null;
  keyword_difficulty: number | null;
  cpc_usd: number | null;
  intent: string | null;
  positions: Record<string, number | null>;
  urls: Record<string, string | null>;
}

export interface KeywordGapPayload {
  status: string;
  reason: string | null;
  action?: MetricAction | null;
  domains: string[];
  counts: Partial<Record<GapBucket, number>>;
  buckets: Record<GapBucket, GapRow[]>;
  skipped_competitors?: Record<string, string | null>;
  notes?: string[];
  method?: string;
}

export interface StrategyCluster {
  name: string;
  head_tokens: string[];
  keywords: { keyword: string; search_volume: number | null; keyword_difficulty?: number | null }[];
  keyword_count: number;
  total_volume: number;
  avg_difficulty: number | null;
  intent: string | null;
  page: { url: string; title: string | null; match: number } | null;
  recommendation: string;
}

export interface StrategyPayload {
  status: string;
  reason: string | null;
  action?: MetricAction | null;
  pillars: { pillar: string; clusters: StrategyCluster[]; total_volume: number; keyword_count: number }[];
  cluster_count?: number;
  keyword_count?: number;
  pages_considered?: number;
  crawl_audit?: string | null;
  method?: string;
}

export function useKeywordGap(projectId: string) {
  return useMutation({
    mutationFn: (body: { competitors: string[]; country?: string; limit?: number }) =>
      api.post<KeywordGapPayload>(`/projects/${projectId}/keywords/gap`, body),
  });
}

export function useKeywordStrategy(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { seeds: string[]; use_saved?: boolean; country?: string; save_as_tags?: boolean }) =>
      api.post<StrategyPayload>(`/projects/${projectId}/keywords/strategy`, body),
    onSuccess: (_d, vars) => {
      if (vars.save_as_tags) void qc.invalidateQueries({ queryKey: ['projects', 'keywords', projectId] });
    },
  });
}

// ------------------------------------------------------------------ position tracking
export interface RankRow {
  keyword: string;
  country: string;
  tags: string[];
  checked: boolean;
  checked_at: string | null;
  position: number | null;
  url: string | null;
  change: number | null;
  best: number | null;
  history: { at: string; position: number | null }[];
  features: string[];
  owned_features: string[];
  ai_overview_present: boolean | null;
  ai_overview_cited: boolean | null;
  competitors: Record<string, number | null>;
}

export interface RankSettings {
  frequency: 'daily' | 'weekly';
  device: 'desktop' | 'mobile';
  last_run_at: string | null;
  last_run_status: string | null;
  last_run_detail: string | null;
}

export interface RankingsPayload {
  status: string;
  reason: string | null;
  settings: RankSettings;
  days: number;
  summary: {
    tracked: number;
    checked: number;
    visibility: { value: number | null; status: string; method: string };
    average_position: number | null;
    improved: number;
    declined: number;
    distribution: Record<'top3' | 'top10' | 'top20' | 'top100' | 'not_ranking', number>;
    ai_overviews: { present: number; cited: number; of_checked: number };
    competitor_visibility: Record<string, number | null>;
  };
  rows: RankRow[];
  competitors: string[];
  evidence: { positions: string; source: string; scope: string };
}

export function useRankings(projectId: string | null | undefined, days = 30) {
  return useQuery({
    queryKey: ['projects', 'rankings', projectId ?? '', days],
    queryFn: () => api.get<RankingsPayload>(`/projects/${projectId}/rankings`, { days }),
    enabled: Boolean(projectId),
  });
}

export function useRankCheckNow(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.post<{ queued: number }>(`/projects/${projectId}/rankings/check`, {}),
    onSuccess: () => {
      setTimeout(() => void qc.invalidateQueries({ queryKey: ['projects', 'rankings', projectId] }), 5000);
    },
  });
}

export function useSaveRankSettings(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { frequency: string; device: string }) => api.put<RankSettings>(`/projects/${projectId}/rankings/settings`, body),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['projects', 'rankings', projectId] }),
  });
}

export interface RankDigestSettings {
  enabled: boolean;
  recipients: string[];
  last_sent_at: string | null;
  last_status: string | null;
}

export interface RankMove {
  keyword: string;
  country: string;
  previous: number | null;
  current: number | null;
  change: number;
  url: string | null;
  checked_at: string;
}

export interface RankDigestPayload {
  settings: RankDigestSettings;
  preview: {
    status: string;
    reason: string | null;
    latest_check_at: string | null;
    counts: Record<'compared' | 'up' | 'down' | 'unchanged' | 'entered_top10' | 'left_top10' | 'new_ranking' | 'lost_ranking', number>;
    gains: RankMove[];
    losses: RankMove[];
    ideas: { keyword: string; country: string; search_volume: number | null }[];
  };
}

export function useRankDigest(projectId: string | null | undefined) {
  return useQuery({
    queryKey: ['projects', 'rankings', projectId ?? '', 'digest'],
    queryFn: () => api.get<RankDigestPayload>(`/projects/${projectId}/rankings/digest`),
    enabled: Boolean(projectId),
  });
}

export function useSaveRankDigest(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { enabled: boolean; recipients: string[] }) => api.put<RankDigestSettings>(`/projects/${projectId}/rankings/digest`, body),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['projects', 'rankings', projectId, 'digest'] }),
  });
}

export function useSendRankDigest(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { recipients?: string[] }) => api.post<{ status: string; recipients: number; subject: string }>(`/projects/${projectId}/rankings/digest/send`, body),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['projects', 'rankings', projectId, 'digest'] }),
  });
}

// ------------------------------------------------------------------ backlinks
export interface BacklinkSummaryPayload extends Omit<ResearchMeta, 'market'> {
  domain: string;
  metrics: {
    backlinks: number | null;
    referring_domains: number | null;
    referring_main_domains: number | null;
    referring_ips: number | null;
    referring_subnets: number | null;
    domain_rank: number | null;
    broken_backlinks: number | null;
    broken_pages: number | null;
    spam_score: number | null;
    dofollow_share: number | null;
    first_seen: string | null;
    top_tlds: { tld: string; count: number }[];
  } | null;
  note: string;
}

export interface ReferringDomainRow {
  domain: string;
  domain_rank: number | null;
  backlinks: number | null;
  referring_pages: number | null;
  spam_score: number | null;
  first_seen: string | null;
  lost_date: string | null;
  nofollow_only: boolean;
}

export interface BacklinkRow {
  url_from: string;
  domain_from: string;
  url_to: string;
  anchor: string | null;
  dofollow: boolean;
  domain_rank: number | null;
  spam_score: number | null;
  first_seen: string | null;
  is_new: boolean;
  is_lost: boolean;
  is_broken: boolean;
}

export interface BacklinkGapPayload {
  status: string;
  reason: string | null;
  action?: MetricAction | null;
  domains: string[];
  counts: { prospects?: number; linking_to_all_competitors?: number; shared_with_you?: number };
  prospects: { domain: string; domain_rank: number | null; spam_score: number | null; links_to: Record<string, number | null>; competitor_count: number }[];
  skipped_competitors?: Record<string, string | null>;
  notes?: string[];
  method?: string;
}

export interface BacklinkDecision { decision: 'keep' | 'disavow' | 'review'; note: string | null; decided_by: string | null; decided_at: string }

export interface BacklinkAuditPayload {
  status: string;
  reason: string | null;
  action?: MetricAction | null;
  method?: string;
  rules?: { rule: string; severity: string; description: string }[];
  summary: { referring_domains_analysed: number; total_referring_domains: number | null; risk_counts: Record<string, number>; reviewed: number; disavowed: number } | null;
  domains: (ReferringDomainRow & { flags: { rule: string; severity: string; description: string }[]; risk: string; decision: BacklinkDecision | null })[];
  anchors: { distribution: Record<string, { referring_domains: number; share: number | null }>; exact_match_share: number | null; warning: string | null; method: string } | null;
}

export function useBacklinkSummary(projectId: string | null | undefined, domain: string) {
  return useQuery({
    queryKey: ['projects', 'bl-summary', projectId ?? '', domain],
    queryFn: () => api.get<BacklinkSummaryPayload>(`/projects/${projectId}/backlinks/summary`, domain ? { domain } : undefined),
    enabled: Boolean(projectId),
    staleTime: 10 * 60_000,
  });
}

export function useReferringDomains(projectId: string | null | undefined, domain: string, enabled: boolean) {
  return useQuery({
    queryKey: ['projects', 'bl-refdomains', projectId ?? '', domain],
    queryFn: () => api.get<{ status: string; reason: string | null; rows: ReferringDomainRow[]; total_count: number | null }>(
      `/projects/${projectId}/backlinks/referring-domains`, domain ? { domain } : undefined),
    enabled: Boolean(projectId) && enabled,
    staleTime: 10 * 60_000,
  });
}

export function useBacklinkList(projectId: string | null | undefined, domain: string, status: string, enabled: boolean) {
  return useQuery({
    queryKey: ['projects', 'bl-list', projectId ?? '', domain, status],
    queryFn: () => api.get<{ status: string; reason: string | null; rows: BacklinkRow[]; total_count: number | null }>(
      `/projects/${projectId}/backlinks/list`, { ...(domain ? { domain } : {}), status }),
    enabled: Boolean(projectId) && enabled,
    staleTime: 10 * 60_000,
  });
}

export function useBacklinkGap(projectId: string) {
  return useMutation({
    mutationFn: (body: { competitors: string[] }) => api.post<BacklinkGapPayload>(`/projects/${projectId}/backlinks/gap`, body),
  });
}

export function useBacklinkAudit(projectId: string | null | undefined, enabled: boolean) {
  return useQuery({
    queryKey: ['projects', 'bl-audit', projectId ?? ''],
    queryFn: () => api.get<BacklinkAuditPayload>(`/projects/${projectId}/backlinks/audit`),
    enabled: Boolean(projectId) && enabled,
  });
}

export function useBacklinkDecision(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { domains: string[]; decision: string | null; note?: string }) =>
      api.put<{ decisions: Record<string, BacklinkDecision> }>(`/projects/${projectId}/backlinks/decisions`, body),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['projects', 'bl-audit', projectId] }),
  });
}

// ------------------------------------------------------------------ AI Overviews & AI Mode
export interface AiSource { domain: string; url: string | null; title: string | null }
export interface AiCitedDomain { domain: string; answers: number; is_you: boolean; competitor: string | null }
export interface AiOverviewRow {
  keyword: string;
  country: string;
  checked: boolean;
  checked_at?: string;
  present?: boolean;
  cited?: boolean;
  mentioned?: boolean;
  your_urls?: string[];
  competitors_cited?: string[];
  organic_position?: number | null;
  sources?: AiSource[];
  excerpt?: string | null;
}
export interface AiModeRow {
  keyword: string;
  country: string;
  checked_at: string;
  present: boolean;
  cited: boolean;
  mentioned: boolean;
  competitors_cited: string[];
  sources: AiSource[];
  excerpt: string | null;
}
export interface AiSearchPayload {
  status: string;
  reason: string | null;
  days: number;
  competitors: string[];
  ai_overviews: {
    summary: { tracked: number; checked: number; with_ai_overview: number; cited: number; mentioned: number; presence_rate: number | null; citation_rate: number | null };
    top_cited_domains: AiCitedDomain[];
    competitor_citations: Record<string, number>;
    rows: AiOverviewRow[];
    opportunities: { keyword: string; country: string; organic_position: number | null; competitors_cited: string[]; why: string }[];
    source: string;
  };
  ai_mode: {
    summary: { checked: number; answered: number; cited: number; mentioned: number; citation_rate: number | null };
    top_cited_domains: AiCitedDomain[];
    competitor_citations: Record<string, number>;
    rows: AiModeRow[];
    source: string;
    max_per_check: number;
  };
  evidence: { class: string; note: string };
}

export function useAiSearch(projectId: string | null | undefined, days = 30) {
  return useQuery({
    queryKey: ['projects', 'ai-search', projectId ?? '', days],
    queryFn: () => api.get<AiSearchPayload>(`/projects/${projectId}/ai-search`, { days }),
    enabled: Boolean(projectId),
  });
}

export function useAiModeCheck(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (keywords: { keyword: string; country: string }[]) =>
      api.post<{ checked: { keyword: string; status: string; reason?: string }[]; blocked: { status: string; reason: string | null } | null }>(
        `/projects/${projectId}/ai-search/ai-mode`, { keywords }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['projects', 'ai-search', projectId] }),
  });
}

// ------------------------------------------------------------------ topic finder
export interface TopicSubtopic {
  name: string;
  pillar: string;
  keyword_count: number;
  total_volume: number;
  avg_difficulty: number | null;
  intent: string | null;
  efficiency: number;
  keywords: string[];
  questions: string[];
  covered_by: { url: string; title: string | null; match: number } | null;
}
export interface TopicFinderPayload {
  seed: string;
  status: string;
  reason: string | null;
  action?: MetricAction | null;
  subtopics: TopicSubtopic[];
  questions: Record<string, { question: string; search_volume: number | null; keyword_difficulty: number | null }[]>;
  serp: {
    status: string;
    reason: string | null;
    headlines: { position: number | null; title: string | null; url: string | null; domain: string | null }[];
    people_also_ask: string[];
    related_searches: string[];
    fetched_at: string | null;
  } | null;
  counts?: { keywords: number; subtopics: number; questions: number; covered: number; pages_considered: number };
  method?: string;
  crawl_audit?: string | null;
}

export function useTopicFinder(projectId: string | null | undefined, seed: string, country: string | null) {
  return useQuery({
    queryKey: ['projects', 'topics', projectId ?? '', seed, country],
    queryFn: () => api.post<TopicFinderPayload>(`/projects/${projectId}/content/topics`, { seed, country }),
    enabled: Boolean(projectId && seed.trim()),
    staleTime: 10 * 60_000,
  });
}

// ------------------------------------------------------------------ YouTube
export interface YoutubeVideo {
  position: number | null;
  video_id: string | null;
  title: string | null;
  url: string | null;
  channel_name: string | null;
  views: number | null;
  published: string | null;
  duration: string | null;
  is_short: boolean;
  keyword_in_title: boolean;
  is_you: boolean;
}
export interface YoutubeKeywordPayload {
  keyword: string;
  status: string;
  reason: string | null;
  action?: MetricAction | null;
  videos: YoutubeVideo[];
  summary?: {
    videos: number;
    median_views: number | null;
    top10_keyword_in_title_rate: number | null;
    shorts_in_top10: number;
    your_best_position: number | null;
    channel_configured: boolean;
    top_channels: { channel: string; videos_in_top10: number }[];
  };
  source?: string;
}
export interface YoutubeAuditPayload {
  video_id: string;
  status: string;
  reason: string | null;
  action?: MetricAction | null;
  target_keyword?: string | null;
  video: {
    title: string;
    channel_name: string | null;
    url: string;
    views: number | null;
    likes: number | null;
    comments: number | null;
    tags: string[];
    engagement_rate: number | null;
    description_excerpt: string;
  } | null;
  checks: { rule: string; status: 'pass' | 'fail' | 'not_applicable'; detail: string; weight: number }[];
  score?: number | null;
  score_method?: string;
}

export interface YoutubeAiCitation {
  video_id: string;
  url: string;
  title: string;
  citations: number;
  engines: string[];
  timestamps_seconds: number[];
  inline_timestamps: string[];
  observation_ids: string[];
  last_cited: string;
}

/** YouTube videos that AI answers cited for this project, with any moment (timestamp) they pointed at. */
export function useYoutubeAiCitations(projectId: string | null | undefined, days = 90) {
  return useQuery({
    queryKey: ['projects', 'yt-ai-citations', projectId ?? '', days],
    queryFn: () => api.get<{ days: number; total_videos: number; videos: YoutubeAiCitation[] }>(`/projects/${projectId}/youtube/citation-timestamps`, { days: String(days) }),
    enabled: Boolean(projectId),
  });
}

export function useYoutubeChannel(projectId: string | null | undefined) {
  return useQuery({
    queryKey: ['projects', 'yt-channel', projectId ?? ''],
    queryFn: () => api.get<{ channel: string | null }>(`/projects/${projectId}/youtube/channel`),
    enabled: Boolean(projectId),
  });
}

export function useSetYoutubeChannel(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (channel: string | null) => api.put<{ channel: string | null }>(`/projects/${projectId}/youtube/channel`, { channel }),
    onSuccess: (data) => qc.setQueryData(['projects', 'yt-channel', projectId], data),
  });
}

export function useYoutubeKeyword(projectId: string) {
  return useMutation({
    mutationFn: (body: { keyword: string; country?: string }) => api.post<YoutubeKeywordPayload>(`/projects/${projectId}/youtube/keyword`, body),
  });
}

export function useYoutubeAudit(projectId: string) {
  return useMutation({
    mutationFn: (body: { video: string; target_keyword?: string }) => api.post<YoutubeAuditPayload>(`/projects/${projectId}/youtube/video-audit`, body),
  });
}

// ------------------------------------------------------------------ GBP changes
export type GbpKind = 'post' | 'description' | 'review_reply';
export interface GbpChange {
  change_id: string;
  kind: GbpKind;
  location: string;
  payload: Record<string, unknown>;
  status: 'draft' | 'submitted' | 'approved' | 'published' | 'rejected' | 'failed' | 'rolled_back';
  created_by: string | null;
  created_at: string;
  approved_by: string | null;
  self_approved: boolean;
  rejected_reason: string | null;
  published_at: string | null;
  verified: boolean | null;
  verification_detail: string | null;
  before_state: Record<string, unknown> | null;
  error: string | null;
  warnings?: string[];
}

export function useGbpLocations(projectId: string | null | undefined) {
  return useQuery({
    queryKey: ['projects', 'gbp-locations', projectId ?? ''],
    queryFn: () => api.get<{ locations: { location: string; title: string | null; address: string }[] }>(`/projects/${projectId}/gbp/locations`),
    enabled: Boolean(projectId),
    retry: false,
  });
}

export function useGbpChanges(projectId: string | null | undefined) {
  return useQuery({
    queryKey: ['projects', 'gbp-changes', projectId ?? ''],
    queryFn: () => api.get<{ changes: GbpChange[] }>(`/projects/${projectId}/gbp/changes`),
    enabled: Boolean(projectId),
  });
}

export function useGbpAction(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (a: { kind: 'create'; body: { kind: GbpKind; location: string; payload: Record<string, unknown> } }
      | { kind: 'submit' | 'publish' | 'rollback'; id: string }
      | { kind: 'approve'; id: string; acknowledge_self_approval: boolean }
      | { kind: 'reject'; id: string; reason: string }
      | { kind: 'edit'; id: string; payload: Record<string, unknown> }) => {
      const base = `/projects/${projectId}/gbp/changes`;
      if (a.kind === 'create') return api.post<GbpChange>(base, a.body);
      if (a.kind === 'edit') return api.patch<GbpChange>(`${base}/${a.id}`, { payload: a.payload });
      if (a.kind === 'approve') return api.post<GbpChange>(`${base}/${a.id}/approve`, { acknowledge_self_approval: a.acknowledge_self_approval });
      if (a.kind === 'reject') return api.post<GbpChange>(`${base}/${a.id}/reject`, { reason: a.reason });
      return api.post<GbpChange>(`${base}/${a.id}/${a.kind}`, {});
    },
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['projects', 'gbp-changes', projectId] }),
  });
}

// ------------------------------------------------------------------ AI PR prospects
export interface PrProspect {
  domain: string;
  ai_citations: number;
  competitor_links: number;
  score: number;
  sources: string[];
  channel: boolean;
  on_campaign_board: boolean;
  domain_rank?: number | null;
  spam_score?: number | null;
  evidence: { source: string; detail: string; url: string | null }[];
}
export interface PrProspectsPayload {
  status: string;
  reason: string | null;
  prospects: PrProspect[];
  sources: Record<string, { status?: string; reason?: string | null }>;
  campaign_analysis_id: string | null;
  score_method: string;
}

export function usePrProspects(projectId: string | null | undefined) {
  return useQuery({
    queryKey: ['projects', 'pr-prospects', projectId ?? ''],
    queryFn: () => api.get<PrProspectsPayload>(`/projects/${projectId}/pr/prospects`),
    enabled: Boolean(projectId),
  });
}

export function usePrProspectsWithLinks(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.post<PrProspectsPayload>(`/projects/${projectId}/pr/prospects/discover`, {}),
    onSuccess: (data) => qc.setQueryData(['projects', 'pr-prospects', projectId], data),
  });
}

export function useAddProspects(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (prospects: { domain: string; url?: string | null; detail?: string; score?: number; sources?: string[] }[]) =>
      api.post<{ analysis_id: string; created: unknown[]; skipped: string[] }>(`/projects/${projectId}/pr/prospects/add`, { prospects }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['projects', 'pr-prospects', projectId] }),
  });
}

// ------------------------------------------------------------------ Media monitoring
export interface MediaMention {
  url: string;
  term: string;
  domain: string | null;
  title: string | null;
  snippet: string | null;
  author: string | null;
  page_types: string[];
  published_at: string | null;
  domain_rank: number | null;
  sentiment: 'positive' | 'neutral' | 'negative' | null;
  sentiment_scores: Record<string, number> | null;
  first_seen_at: string;
}
export interface MediaReport {
  status: string;
  reason: string | null;
  action?: MetricAction | null;
  terms: string[];
  checks: { check_id: string; status: string; reason: string | null; found: number; new: number; checked_at: string; terms: string }[];
  summary: {
    period_days: number;
    mentions_in_period: number;
    new_in_period: number;
    total_stored: number;
    by_page_type: Record<string, number>;
    sentiment: { positive: number; neutral: number; negative: number; with_estimate: number; without_estimate: number };
    top_sources: { domain: string; mentions: number; domain_rank: number | null }[];
    weekly: { week: string; mentions: number }[];
  } | null;
  mentions: MediaMention[];
  evidence?: { class: string; source: string; note: string };
}

export function useMediaReport(projectId: string | null | undefined, params: { days: number; page_type?: string; sentiment?: string }) {
  return useQuery({
    queryKey: ['projects', 'media', projectId ?? '', params],
    queryFn: () => api.get<MediaReport>(`/projects/${projectId}/media`, {
      days: params.days, ...(params.page_type ? { page_type: params.page_type } : {}), ...(params.sentiment ? { sentiment: params.sentiment } : {}),
    }),
    enabled: Boolean(projectId),
  });
}

export function useMediaCheck(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (terms: string[]) => api.post<{ status: string; found: number; new: number; reason?: string }>(`/projects/${projectId}/media/check`, { terms }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['projects', 'media', projectId] }),
  });
}

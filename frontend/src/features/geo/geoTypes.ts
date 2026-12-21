/**
 * Types mirroring the Enterprise GEO API (`backend/app/routers/geo_router.py`,
 * models in `backend/app/geo/models.py`). Every field is optional/nullable so that
 * an absent value renders as "Not measured" rather than a fabricated 0.
 */

export type GeoDataQualityState =
  | 'OBSERVED'
  | 'NOT_OBSERVED'
  | 'NOT_TESTED'
  | 'UNAVAILABLE'
  | 'NOT_CONFIGURED'
  | 'PARTIAL'
  | 'FAILED'
  | 'SIMULATION_ONLY'
  | 'VERIFIED';

export type GeoTestingMode =
  | 'API_MODEL_ONLY'
  | 'API_WITH_SEARCH'
  | 'LIVE_PRODUCT_TEST'
  | 'MANUAL_OBSERVATION'
  | 'SYNTHETIC_TEST';

export interface GeoAudit {
  audit_id: string;
  domain: string;
  website_url?: string;
  brand_name?: string;
  mode?: string;
  status?: string;
  publication_status?: string;
  observed_performance_score?: number | null;
  readiness_score?: number | null;
  qa_status?: string;
  spent_usd?: number;
  platforms_configured?: string[];
  platforms_tested?: string[];
  platforms_unconfigured?: string[];
  prompts_planned?: number;
  prompts_executed?: number;
  prompts_succeeded?: number;
  prompts_failed?: number;
  limitations?: string[];
  started_at?: string | null;
  completed_at?: string | null;
  created_at?: string;
  methodology_version?: string;
  data_quality_state?: GeoDataQualityState;
}

export interface GeoAuditListResponse {
  audits: GeoAudit[];
  count?: number;
}

export interface GeoDimensionScore {
  dimension_key: string;
  dimension_name: string;
  scorecard_group: 'observed_performance' | 'readiness_optimization' | string;
  proposed_weight_pct?: number;
  score?: number | null;
  grade?: string;
  status?: GeoDataQualityState;
  numerator?: number | null;
  denominator?: number | null;
  sample_size?: number;
  evidence_ids?: string[];
  notes?: string[];
}

export interface GeoCoverage {
  tested_platforms?: string[];
  unconfigured_platforms?: string[];
  successful_prompt_executions?: number;
  failed_prompt_executions?: number;
  total_planned_prompts?: number;
  branded_prompts_tested?: number;
  non_branded_prompts_tested?: number;
  repeat_test_count?: number;
  markets_covered?: string[];
  languages_covered?: string[];
  connector_availability?: Record<string, string>;
  data_freshness?: string;
  evidence_confidence?: number | null;
  methodology_version?: string;
}

export interface GeoObservedMetrics {
  brand_mention_rate_pct?: number | null;
  non_branded_mention_rate_pct?: number | null;
  branded_mention_rate_pct?: number | null;
  recommendation_rate_pct?: number | null;
  shortlist_rate_pct?: number | null;
  citation_observation_rate_pct?: number | null;
  total_citations_observed?: number | null;
  owned_citation_share_pct?: number | null;
  independent_citation_share_pct?: number | null;
  target_competitive_rank?: number | null;
  target_mention_share_pct?: number | null;
}

export interface GeoReadinessMetrics {
  entity_consistency_score?: number | null;
  content_quality_score?: number | null;
  external_reputation_score?: number | null;
  technical_readiness_score?: number | null;
  pages_analyzed?: number | null;
  search_retrieval_allowed?: boolean | null;
}

export interface GeoDualScorecard {
  audit_id?: string;
  methodology_version?: string;
  methodology_disclosure?: string;
  observed_performance_score?: number | null;
  observed_performance_grade?: string;
  observed_performance_status?: GeoDataQualityState;
  observed_metrics?: GeoObservedMetrics;
  readiness_score?: number | null;
  readiness_grade?: string;
  readiness_status?: GeoDataQualityState;
  readiness_metrics?: GeoReadinessMetrics;
  dimensions?: GeoDimensionScore[];
  coverage?: GeoCoverage;
}

export interface GeoAuditDetail {
  audit: GeoAudit;
  scorecard?: GeoDualScorecard | null;
  qa_report?: { status?: string; checks?: Array<{ check_id?: string; name?: string; passed?: boolean; detail?: string }> } | null;
  prompt_coverage?: Record<string, unknown> | null;
}

export interface GeoPlatform {
  platform_id: string;
  display_name?: string;
  active_model?: string;
  testing_mode?: GeoTestingMode;
  capabilities?: { auth_state?: string; search_grounded_response?: string; citation_metadata?: string };
  prompts_attempted?: number;
  prompts_succeeded?: number;
  prompts_failed?: number;
  mention_count?: number;
  recommendation_count?: number;
  citation_count?: number;
  mention_rate_pct?: number | null;
  recommendation_rate_pct?: number | null;
  citation_rate_pct?: number | null;
  sentiment_breakdown?: Record<string, number>;
  accuracy_rate_pct?: number | null;
  last_tested_at?: string | null;
  total_cost_usd?: number;
  limitations?: string[];
  data_quality_state?: GeoDataQualityState;
}

export interface GeoPlatformsResponse {
  platforms: GeoPlatform[];
}

export interface GeoPrompt {
  prompt_id: string;
  question: string;
  category?: string;
  intent?: string;
  is_branded?: boolean;
  topic?: string;
  relevant_competitors?: string[];
  market?: string;
  language?: string;
  importance?: string;
  version?: number;
  approval_status?: string;
  quality_flags?: string[];
}

export interface GeoPromptsResponse {
  prompts: GeoPrompt[];
  coverage?: Record<string, unknown> | null;
}

export interface GeoPromptRun {
  run_id: string;
  prompt_id: string;
  original_prompt?: string;
  platform_id: string;
  platform_name?: string;
  model_name?: string;
  model_version?: string;
  testing_mode?: GeoTestingMode;
  market?: string;
  language?: string;
  repetition_number?: number;
  status?: GeoDataQualityState;
  fallback_used?: boolean;
  latency_ms?: number;
  cost_usd?: number;
  error_message?: string | null;
  fallback_reason?: string | null;
  requested_model?: string | null;
  session_limitations?: string[];
  executed_at?: string;
}

export interface GeoResponse {
  response_id: string;
  run_id: string;
  prompt_id: string;
  platform_id: string;
  model_version?: string;
  testing_mode?: GeoTestingMode;
  response_text?: string;
  raw_citations?: string[];
  sentiment?: string;
  brand_positioning?: string;
  is_shortlisted?: boolean;
  is_comparative?: boolean;
  brand_mentioned?: boolean;
  brand_recommended?: boolean;
  brand_cited?: boolean;
  inaccurate_claims_count?: number;
  data_quality_state?: GeoDataQualityState;
  created_at?: string;
}

export interface GeoMention {
  mention_id: string;
  response_id: string;
  prompt_id?: string;
  platform_id: string;
  entity_name: string;
  entity_kind?: string;
  is_target_brand?: boolean;
  mention_type?: string;
  ordinal_position?: number | null;
  sentiment?: string;
  context_snippet?: string;
  inaccuracy_note?: string | null;
  confidence?: number;
}

export interface GeoResponsesPayload {
  responses: GeoResponse[];
  runs_by_id: Record<string, GeoPromptRun>;
  mentions: GeoMention[];
}

export interface GeoRateBlock {
  runs?: number;
  mentions?: number;
  recommendations?: number;
  shortlists?: number;
  citations?: number;
  mention_rate_pct?: number | null;
  recommendation_rate_pct?: number | null;
  shortlist_rate_pct?: number | null;
  citation_rate_pct?: number | null;
}

export interface GeoVisibilityPayload {
  visibility: {
    status?: GeoDataQualityState;
    tested_runs?: number;
    overall?: GeoRateBlock;
    branded?: GeoRateBlock;
    non_branded?: GeoRateBlock;
    by_platform?: Record<string, GeoRateBlock>;
    by_category?: Record<string, GeoRateBlock>;
    absent_topics?: string[];
    repeat_summary?: {
      status?: string;
      sample_size?: number;
      response_variation_pct?: number | null;
      note?: string;
    };
    historical_trend?: Array<{ audit_id?: string; created_at?: string; observed_performance_score?: number | null }>;
  };
  market_intent?: {
    by_market?: Record<string, GeoRateBlock>;
    by_language?: Record<string, GeoRateBlock>;
    by_intent?: Record<string, GeoRateBlock>;
  };
  mentions?: GeoMention[];
}

export interface GeoCitation {
  citation_id: string;
  response_id: string;
  prompt_id?: string;
  platform_id: string;
  cited_url: string;
  resolved_url?: string | null;
  domain: string;
  publisher?: string;
  source_ownership?: 'owned' | 'earned' | 'competitor' | 'independent' | 'unknown' | string;
  source_category?: string;
  supports_claim?: string;
  citation_position?: number;
  http_status?: number | null;
  competitors_associated?: string[];
  url_valid?: boolean;
  created_at?: string;
}

export interface GeoCitationOpportunity {
  source_id?: string;
  domain: string;
  url?: string | null;
  category?: string;
  citation_count?: number;
  platforms?: string[];
  competitors_present?: string[];
  brand_present?: boolean;
  why_it_matters?: string;
  recommended_action?: string;
}

export interface GeoCitationGraph {
  status?: GeoDataQualityState;
  summary?: {
    total_citations?: number;
    unique_domains?: number;
    owned_citations?: number;
    independent_citations?: number;
    competitor_citations?: number;
    owned_share_pct?: number | null;
    independent_share_pct?: number | null;
    platform_distribution?: Record<string, number>;
    ownership_distribution?: Record<string, number>;
  };
  top_domains?: Array<{
    domain: string;
    citation_count?: number;
    ownership?: string;
    category?: string;
    platforms?: string[];
    competitors_present?: string[];
    brand_present?: boolean;
    sample_urls?: string[];
  }>;
  opportunities?: GeoCitationOpportunity[];
  methodology_note?: string;
}

export interface GeoCitationsPayload {
  citations: GeoCitation[];
  citation_graph?: GeoCitationGraph;
}

export interface GeoEntity {
  entity_id: string;
  entity_type?: string;
  entity_name: string;
  attribute: string;
  value: unknown;
  source?: string;
  source_url?: string | null;
  confidence?: number;
  fact_status?: 'confirmed' | 'conflicting' | 'outdated' | 'unknown' | string;
  approved_by?: string | null;
  conflicting_ai_observations?: Array<Record<string, unknown>>;
}

export interface GeoEntitiesPayload {
  entities: GeoEntity[];
  summary?: {
    brand_name?: string;
    total_facts?: number;
    confirmed_facts?: number;
    conflicting_facts?: number;
    consistency_score?: number | null;
    schema_types?: string[];
    inconsistencies?: Array<{ source?: string; title?: string; detail?: string; severity?: string }>;
    ai_conflicts?: Array<{ response_id?: string; platform_id?: string; inaccurate_claims_count?: number; note?: string }>;
    entity_graph_summary?: string;
    relationships?: Array<{ from: string; relation: string; to: string }>;
  };
}

export interface GeoExternalSource {
  source_id: string;
  domain: string;
  url?: string | null;
  publisher?: string;
  source_category?: string;
  is_independent?: boolean;
  cited_in_ai_responses?: boolean;
  citation_count?: number;
  cites_competitors?: boolean;
  competitors_present?: string[];
  brand_present?: boolean;
  outreach_strategy?: string;
  opportunity_status?: string;
}

export interface GeoSourcesPayload {
  sources: GeoExternalSource[];
  reputation_summary?: {
    status?: GeoDataQualityState;
    reputation_score?: number | null;
    independent_sources_total?: number;
    independent_sources_with_brand?: number;
    negative_or_inaccurate_mentions?: number;
    by_category?: Record<string, number>;
    note?: string;
  };
}

export interface GeoCompetitorRow {
  entity_name: string;
  is_target_brand?: boolean;
  tested_responses?: number;
  mentioned_responses?: number;
  mention_rate_pct?: number | null;
  recommendations?: number;
  recommendation_rate_pct?: number | null;
  shortlist_inclusions?: number;
  cited_responses?: number;
  citation_rate_pct?: number | null;
  independent_sources_cited?: number;
  sentiment?: Record<string, number>;
  evidence_response_ids?: string[];
}

export interface GeoCompetitorsPayload {
  competitive: {
    status?: GeoDataQualityState;
    tested_responses?: number;
    target_rank?: number | null;
    leader_entity?: string | null;
    target_mention_share_pct?: number | null;
    competitive_score?: number | null;
    comparison_table?: GeoCompetitorRow[];
    disclaimer?: string;
  };
}

export interface GeoPageReadiness {
  page_id: string;
  url: string;
  page_type?: string;
  http_status?: number | null;
  title?: string;
  word_count?: number;
  overall_readiness_score?: number | null;
  extractability_score?: number | null;
  structure_score?: number | null;
  trust_score?: number | null;
  freshness_score?: number | null;
  schema_types?: string[];
  missing_questions?: string[];
  content_issues?: string[];
  has_faq_section?: boolean;
  has_pricing_info?: boolean;
  has_author_attribution?: boolean;
  has_updated_date?: boolean;
}

export interface GeoEvidencePayload {
  pages: GeoPageReadiness[];
  snapshots?: Array<Record<string, unknown>>;
}

export interface GeoCrawlerRow {
  bot_name: string;
  purpose?: 'SEARCH_RETRIEVAL' | 'USER_REQUESTED_FETCH' | 'MODEL_TRAINING' | 'GENERAL_WEB_INDEX' | string;
  is_allowed: boolean;
  restriction_source?: string | null;
  disallowed_paths?: string[];
  impact_note?: string;
}

export interface GeoCrawlerArtifact {
  status?: GeoDataQualityState;
  technical_readiness_score?: number | null;
  search_retrieval_allowed?: boolean | null;
  user_fetch_allowed?: boolean | null;
  model_training_allowed?: boolean | null;
  blocked_search_bots?: string[];
  blocked_training_bots?: string[];
  js_rendering_wall_detected?: boolean;
  http_error_urls?: string[];
  crawlers_evaluated?: GeoCrawlerRow[];
  disclaimer?: string;
}

export interface GeoBundlePayload {
  department_artifacts?: {
    department_e?: GeoCrawlerArtifact;
    [key: string]: unknown;
  };
  [key: string]: unknown;
}

export interface GeoRecommendation {
  recommendation_id: string;
  finding_ids?: string[];
  dimension?: string;
  title: string;
  rationale?: string;
  expected_impact?: string;
  effort?: string;
  confidence?: number | null;
  priority_score?: number;
  owner_department?: string;
  action_steps?: string[];
  risks?: string[];
}

export interface GeoRecommendationsPayload {
  recommendations: GeoRecommendation[];
}

export interface GeoFinding {
  finding_id: string;
  category?: string;
  title: string;
  description?: string;
  severity?: string;
  confidence?: number | null;
  recommendation?: string;
  is_hypothesis?: boolean;
  affected_platforms?: string[];
  evidence_ids?: string[];
}

export interface GeoFindingsPayload {
  findings: GeoFinding[];
}

export interface GeoHistoryRow {
  audit_id: string;
  domain?: string;
  created_at?: string;
  status?: string;
  methodology_version?: string;
  observed_performance_score?: number | null;
  readiness_score?: number | null;
  mention_rate_pct?: number | null;
  recommendation_rate_pct?: number | null;
  citation_rate_pct?: number | null;
  platforms_tested?: string[];
}

export interface GeoHistoryPayload {
  history: GeoHistoryRow[];
}

export interface GeoAlert {
  alert_id: string;
  domain?: string;
  alert_type: string;
  severity?: string;
  title: string;
  description?: string;
  platform_id?: string | null;
  acknowledged?: boolean;
  created_at?: string;
}

export interface GeoAlertsPayload {
  alerts: GeoAlert[];
}

export interface GeoSchedule {
  schedule_id: string;
  domain: string;
  cadence?: string;
  platforms?: string[];
  enabled?: boolean;
  last_run_at?: string | null;
  last_run_status?: string | null;
  last_run_detail?: string | null;
  last_audit_id?: string | null;
  next_run_at?: string | null;
}

export interface GeoSchedulesPayload {
  schedules: GeoSchedule[];
}

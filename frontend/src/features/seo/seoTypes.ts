import type { ForensicFinding } from '@/components/drawers/FindingDetailContent';

export interface SeoDimensionScore {
  dimension_id: string;
  name: string;
  configured_weight: number;
  effective_weight?: number | null;
  is_applicable?: boolean;
  is_measured?: boolean;
  score?: number | null;
  passed_checks_count?: number;
  executed_checks_count?: number;
  failed_checks_count?: number;
  interpretation?: string | null;
  notes?: string[];
}

export interface SeoScorecard {
  methodology_version?: string;
  overall_health_score?: number | null;
  measured_subset_score?: number | null;
  score_status?: string;
  overall_interpretation?: string;
  dimensions?: SeoDimensionScore[];
  measured_dimensions_count?: number;
  excluded_dimensions_count?: number;
  confidence_vectors?: {
    audit_coverage_pct?: number;
    evidence_confidence_pct?: number;
    data_freshness_hours?: number;
    connector_completeness_pct?: number;
    sampling_status?: string;
  };
  disclosures?: string[];
  sealed_at?: string;
}

export interface SeoEngineOverview {
  audit_id: string;
  domain: string;
  status: string;
  current_stage?: string;
  completed_tasks?: number;
  failed_tasks?: number;
  total_tasks?: number;
  elapsed_seconds?: number;
  scorecard?: SeoScorecard | null;
  qa_certification?: {
    status?: string;
    is_certified?: boolean;
    blocking_reasons?: string[];
  } | null;
  findings_count?: number;
  evidence_count?: number;
  tasks_count?: number;
}

export interface CrawledPageRow {
  url: string;
  status_code?: number;
  title?: string | null;
  meta_description?: string | null;
  h1?: string[] | string | null;
  word_count?: number;
  readability_score?: number;
  canonical_url?: string | null;
  canonical_status?: string;
  robots_meta?: string | null;
  x_robots_tag?: string | null;
  is_indexable?: boolean;
  viewport?: string | null;
  page_type?: string;
  ttfb_ms?: number;
  inlinks_count?: number;
  outlinks_internal_count?: number;
  outlinks_external_count?: number;
  total_images?: number;
  images_without_alt?: number;
  schema_types?: string[];
  hreflang_tags?: Record<string, string>;
  html_lang?: string | null;
  thin_content?: boolean;
  render_status?: string;
  rendering_discrepancy?: Record<string, unknown> | null;
  security_headers?: Record<string, string>;
  observed_at?: string | null;
}

export interface SeoUrlsResponse {
  audit_id: string;
  total: number;
  limit: number;
  offset: number;
  urls: CrawledPageRow[];
}

export interface SeoEngineFindingsResponse {
  audit_id: string;
  count: number;
  findings: ForensicFinding[];
}

export interface SeoRemediationTask {
  task_id: string;
  finding_id?: string | null;
  problem?: string;
  fix_type?: string;
  priority?: string;
  status?: string;
  approval_status?: string;
  owner?: string;
  department?: string;
  effort?: string;
  due_date?: string | null;
  acceptance_criteria?: string;
  verification_status?: string;
  affected_scope?: { sample_urls?: string[]; count?: number };
}

export interface SeoRecommendationsResponse {
  audit_id: string;
  count: number;
  recommendations: SeoRemediationTask[];
  tasks: SeoRemediationTask[];
}

export interface SeoHistoryRun {
  audit_id: string;
  status: string;
  overall_score?: number | null;
  completed_at?: string | null;
}

export interface SeoHistoryResponse {
  audit_id: string;
  domain: string;
  has_history: boolean;
  baseline_audit_id?: string | null;
  score_delta?: number | null;
  historical_runs: SeoHistoryRun[];
}

export interface LinkGraphNode {
  id: string;
  url: string;
  title?: string | null;
  page_type?: string | null;
  topic_cluster?: string | null;
  click_depth?: number | null;
  in_degree?: number;
  out_degree?: number;
  equity_score?: number | null;
  status?: 'healthy' | 'weak' | 'deep' | 'orphan' | string;
  has_broken_outlinks?: boolean;
  word_count?: number | null;
  http_status?: number | null;
}

/** Mirrors `build_internal_link_graph()` in app/seo/audit/internal_links/link_graph_engine.py. */
export interface LinkGraphPayload {
  domain?: string;
  homepage_url?: string;
  nodes?: LinkGraphNode[];
  edges?: Array<{ source?: string; target?: string; source_url?: string; target_url?: string; anchor?: string; is_broken?: boolean }>;
  clusters?: Array<{ cluster_id: string; name: string; node_count: number }>;
  suggested_links?: Array<{
    source_url: string;
    target_url: string;
    recommended_anchor?: string;
    reason?: string;
    equity_gain_est?: string;
  }>;
  broken_links?: Array<Record<string, unknown>>;
  summary?: {
    total_pages?: number;
    total_internal_links?: number;
    orphan_count?: number;
    deep_count?: number;
    weak_count?: number;
    broken_count?: number;
    max_click_depth?: number;
    avg_inlinks_per_page?: number;
  };
}

export interface TrackedKeywordItem {
  keyword_id: string;
  domain: string;
  keyword: string;
  target_url?: string | null;
  intent?: string | null;
  current_position?: number | null;
  previous_position?: number | null;
  position_delta?: number | null;
  search_volume?: number | null;
  serp_features?: string[];
  last_checked_at?: string | null;
}

export interface KeywordMovementSummary {
  total_tracked?: number;
  top_3_count?: number;
  page_1_count?: number;
  improved_count?: number;
  declined_count?: number;
  ai_overview_count?: number;
}

export interface ExternalAuthorityCoverageItem {
  provider?: string;
  domain?: string;
  status?: string;
  reason?: string;
  last_synced_at?: string | null;
}

export interface ExternalAuthorityReport {
  domain?: string;
  period_days?: number;
  coverage?: ExternalAuthorityCoverageItem[];
  backlinks?: {
    referring_domains?: number | null;
    total_backlinks?: number | null;
    dofollow_ratio?: number | null;
    top_referring_domains?: Array<{ domain: string; links?: number; authority?: number | null }>;
    anchor_distribution?: Array<{ anchor: string; count: number }>;
  } | null;
  findings?: Array<{ title?: string; severity?: string; detail?: string; recommendation?: string }>;
  summary?: string;
}

export interface SeoConnectorStatus {
  provider_id: string;
  label?: string;
  display_name?: string;
  category?: string;
  connected?: boolean;
  status?: string;
  credential_source?: string;
  env_available?: boolean;
  daily_quota_limit?: number;
  daily_quota_used?: number;
  last_sync?: string | null;
  last_sync_timestamp?: string | null;
  data_freshness_hours?: number | null;
  health_message?: string;
}

export interface AuditComparePayload {
  base_analysis_id?: string;
  target_analysis_id?: string;
  score_delta?: number | null;
  ttfb_median_delta_ms?: number | null;
  new_findings_count?: number;
  resolved_findings_count?: number;
  persistent_findings_count?: number;
  /** Site-level changes found by the comparison. */
  alerts?: Array<{
    alert_type?: string;
    url?: string | null;
    message?: string;
    severity?: string;
    previous_val?: string | number | null;
    current_val?: string | number | null;
  }>;
  page_changes?: {
    total: number;
    pages_changed: number;
    changes: Array<{
      url: string;
      field: string;
      previous: string | number | null;
      current: string | number | null;
      severity: string;
    }>;
  };
  regressions?: Array<{
    title?: string;
    metric?: string;
    previous?: string | number | null;
    current?: string | number | null;
    delta?: string | number | null;
    severity?: string;
  }>;
  summary?: string;
}

export interface SeoReportPayload {
  analysis_id?: string;
  domain?: string;
  created_at?: string;
  category_scores?: Record<string, number | null>;
  scores?: {
    overall?: number | null;
    category_scores?: Record<string, number | null>;
  };
  what_site_gets_right?: string[];
  what_is_holding_it_back?: string[];
  business_profile?: {
    primary_intent?: string | { label?: string; name?: string } | null;
    secondary_intents?: Array<string | { label?: string; name?: string }>;
  } | null;
  crawl_summary?: { pages_planned?: number; pages_fetched?: number; pages_failed?: number };
  crawl_manifest?: {
    domain?: string;
    total_pages_discovered?: number;
    total_pages_crawled?: number;
    sitemap_found?: boolean;
    sitemap_url?: string | null;
    sitemap_urls?: string[];
    robots_txt_found?: boolean;
    robots_txt_content?: string | null;
    orphan_urls?: string[];
    discovered_via_sitemap?: string[];
    exclusion_breakdown?: Record<string, number>;
    sampling_status?: string;
    url_coverage_pct?: number | null;
    redirect_chains?: Array<{ source?: string; target?: string; hops?: number; status_code?: number }>;
    ttfb_stats?: { mean_ms?: number; median_ms?: number; max_ms?: number; min_ms?: number } | null;
    pages?: CrawledPageRow[];
  } | null;
  http_status_breakdown?: {
    total_urls_checked?: number;
    count_2xx?: number;
    count_3xx?: number;
    count_4xx?: number;
    count_5xx?: number;
    status_health_score?: number;
    pages_4xx?: Array<{ url: string; status_code: number; status_text?: string; inlinks_count?: number }>;
    pages_5xx?: Array<{ url: string; status_code: number; status_text?: string; inlinks_count?: number }>;
    broken_links?: Array<{ source_url: string; target_url: string; anchor_text?: string; status_code: number }>;
    summary?: string;
  } | null;
  host_and_redirects?: {
    target_domain?: string;
    canonical_destination?: string;
    proper_301_consolidation?: boolean;
    has_chain_gt_1_hop?: boolean;
    has_redirect_loop?: boolean;
    redirects_to_4xx?: boolean;
    chains_recorded?: Array<{ origin?: string; destination?: string; hops?: number; status?: number }>;
    summary?: string;
  } | null;
  indexation_intelligence?: {
    total_pages_evaluated?: number;
    crawlable_count?: number;
    indexable_count?: number;
    indexed_count?: number;
    blocked_by_robots_count?: number;
    noindex_count?: number;
    x_robots_tag_count?: number;
    soft_404_count?: number;
    duplicate_count?: number;
    canonical_mismatch_count?: number;
    js_dependent_count?: number;
    pages?: Array<{
      url: string;
      indexable?: boolean;
      indexed_state?: string;
      canonical_declared?: string | null;
      canonical_match?: boolean;
      has_noindex?: boolean;
      robots_blocked?: boolean;
      is_soft_404?: boolean;
    }>;
    summary?: string;
  } | null;
  canonical_audit?: {
    total_pages_evaluated?: number;
    self_canonical_count?: number;
    canonicalized_count?: number;
    missing_canonical_count?: number;
    broken_canonical_count?: number;
    cross_domain_canonical_count?: number;
    canonical_health_score?: number;
    items?: Array<{
      url: string;
      canonical_url?: string | null;
      status: string;
      detail?: string;
      is_issue?: boolean;
      severity?: string;
    }>;
    summary?: string;
  } | null;
  meta_rollup?: {
    total_pages_evaluated?: number;
    missing_titles?: Array<{ url: string; text?: string | null; char_length?: number }>;
    too_short_titles?: Array<{ url: string; text?: string | null; char_length?: number }>;
    too_long_titles?: Array<{ url: string; text?: string | null; char_length?: number }>;
    duplicate_titles?: Array<{ url: string; text?: string | null; char_length?: number }>;
    missing_descriptions?: Array<{ url: string; text?: string | null; char_length?: number }>;
    duplicate_descriptions?: Array<{ url: string; text?: string | null; char_length?: number }>;
    truncated_pixel_titles?: Array<{ url: string; text?: string | null; pixel_length?: number }>;
    h1_title_collision_count?: number;
    title_issue_count?: number;
    description_issue_count?: number;
    title_summary?: string;
    description_summary?: string;
  } | null;
  heading_hierarchy?: {
    total_pages_evaluated?: number;
    missing_h1?: Array<{ url: string; detail?: string }>;
    multiple_h1?: Array<{ url: string; detail?: string }>;
    duplicate_h1?: Array<{ url: string; detail?: string }>;
    total_heading_issues?: number;
    h1_health_score?: number;
  } | null;
  serp_appearance?: {
    status?: string;
    total_urls_evaluated?: number;
    titles_truncated_count?: number;
    descriptions_truncated_count?: number;
    rich_snippets_supported_count?: number;
    rich_snippet_readiness_pct?: number;
    snippets?: Array<{
      url: string;
      desktop_title?: string;
      desktop_title_truncated?: boolean;
      meta_description_truncated?: boolean;
      rich_snippet_eligible?: boolean;
      rich_snippet_types?: string[];
    }>;
    summary?: string;
  } | null;
  search_demand?: Record<string, unknown> | null;
  topical_authority?: {
    status?: string;
    topical_coverage_score?: number;
    avg_information_gain?: number;
    total_original_data_points?: number;
    pages_with_expert_signals?: number;
    unbacked_claims_total?: number;
    search_intent_distribution?: Record<string, number>;
    cannibalization_clusters?: Array<{
      cluster_id: string;
      primary_topic: string;
      urls: string[];
      similarity_score: number;
      recommendation?: string;
    }>;
    pages?: Array<{
      url: string;
      word_count: number;
      information_gain_score: number;
      search_intent: string;
      intent_mismatch?: boolean;
      intent_notes?: string;
      topical_entities?: string[];
    }>;
    summary?: string;
  } | null;
  click_depth?: {
    total_pages_analyzed?: number;
    depth_1_count?: number;
    depth_2_count?: number;
    depth_3_count?: number;
    depth_4_plus_count?: number;
    max_click_depth?: number;
    high_depth_warning_count?: number;
    link_graph_edges?: number;
  } | null;
  orphan_pages?: {
    total_sitemap_urls?: number;
    total_crawled_urls?: number;
    orphan_urls?: string[];
    orphan_count?: number;
    orphan_percentage?: number;
    summary?: string;
    link_graph_edges?: number;
    status?: string;
  } | null;
  anchor_text_audit?: {
    total_links_analyzed?: number;
    generic_anchor_count?: number;
    flagged_anchor_instances?: Array<Record<string, string>>;
    summary?: string;
  } | null;
  google_performance?: {
    lab?: Record<string, number | string | null>;
    field?: Record<string, number | string | null>;
  } | null;
  schema_validation?: {
    total_pages_with_schema?: number;
    total_entities_detected?: number;
    valid_entities_count?: number;
    entities_with_errors_count?: number;
    entities_with_warnings_count?: number;
    detected_types?: string[];
    json_ld_blocks?: number;
    microdata_blocks?: number;
    syntax_valid?: boolean;
    semantic_validation?: string;
    issues?: Array<{
      url: string;
      schema_type: string;
      severity: string;
      field: string;
      message: string;
    }>;
    summary?: string;
  } | null;
  international_seo?: {
    status?: string;
    is_multilingual?: boolean;
    total_pages_with_hreflang?: number;
    locales_detected?: string[];
    has_x_default?: boolean;
    return_tags_healthy?: boolean;
    issues?: Array<{
      url: string;
      issue_type: string;
      severity: string;
      target_hreflang?: string | null;
      message: string;
    }>;
    matrix?: Array<{
      url: string;
      declared_lang?: string | null;
      alternates_count: number;
      has_x_default?: boolean;
      return_tags_valid?: boolean;
      canonical_aligned?: boolean;
    }>;
    summary?: string;
  } | null;
  media_assets?: {
    total_images_analyzed?: number;
    missing_alt_count?: number;
    empty_alt_count?: number;
    missing_dimensions_count?: number;
    modern_format_count?: number;
    non_modern_format_count?: number;
    mixed_content_count?: number;
    mixed_content_urls?: string[];
    missing_alt_images?: Array<{ url?: string; page_url?: string; src?: string }>;
    flagged_images?: Array<{
      url?: string;
      page_url?: string;
      image_url?: string;
      src?: string;
      issue?: string;
      format?: string;
      alt?: string | null;
      alt_text?: string | null;
      has_alt?: boolean;
      is_empty_alt?: boolean;
      has_dimensions?: boolean;
      is_modern_format?: boolean;
      is_insecure_http?: boolean;
    }>;
    summary?: string;
  } | null;
  visual_ux?: {
    inspected_at?: string;
    tested_devices?: string[];
    overall_visual_ux_score?: number | null;
    viewports?: Record<
      string,
      {
        device: string;
        width: number;
        height: number;
        detected_defects?: string[];
        screenshot_url?: string | null;
      }
    >;
  } | null;
  security_audit?: {
    target_domain?: string;
    score?: number | null;
    grade?: string | null;
    hsts_enabled?: boolean;
    hsts_header?: string | null;
    csp_enabled?: boolean;
    csp_header?: string | null;
    x_frame_options?: string | null;
    x_content_type_options?: string | null;
    referrer_policy?: string | null;
    permissions_policy?: string | null;
    information_disclosure_headers?: Array<Record<string, string>>;
    insecure_cookies?: string[];
    critical_findings?: string[];
    recommended_headers?: Record<string, string>;
    summary?: string;
  } | null;
  competitor_seo_parity?: {
    target_domain?: string;
    target_rank?: number;
    peer_avg_seo_score?: number | null;
    competitors?: Array<{
      domain: string;
      brand_name?: string;
      is_target?: boolean;
      pages_sampled?: number;
      technical_health_score?: number | null;
      onpage_score?: number | null;
      content_depth_score?: number | null;
      schema_score?: number | null;
      overall_seo_score?: number | null;
      avg_ttfb_ms?: number;
      avg_word_count?: number;
      schema_types_count?: number;
      summary_verdict?: string;
    }>;
    top_advantages?: string[];
    critical_deficits?: string[];
    strategic_takeaway?: string;
  } | null;
  external_authority?: ExternalAuthorityReport | null;
  regression_report?: {
    has_regression?: boolean;
    regression_count?: number;
    score_delta?: number;
    regressions?: Array<{
      metric?: string;
      title?: string;
      severity?: string;
      previous?: string | number | null;
      current?: string | number | null;
      delta?: string | number | null;
    }>;
    summary?: string;
    detected_at?: string;
  } | null;
  growth_opportunities?: Array<{
    title?: string;
    category?: string;
    impact?: string;
    effort?: string;
    description?: string;
  }>;
  roadmap_7_days?: Array<{ title?: string; description?: string; priority?: string; owner?: string }>;
  roadmap_30_days?: Array<{ title?: string; description?: string; priority?: string; owner?: string }>;
  roadmap_90_days?: Array<{ title?: string; description?: string; priority?: string; owner?: string }>;
}

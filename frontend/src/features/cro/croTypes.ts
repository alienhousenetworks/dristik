import type { SeoReportPayload } from '@/features/seo/seoTypes';
import type { PageReportPayload } from './CopywritingPanel';

export interface FormAuditItem {
  page_url: string;
  form_id?: string | null;
  form_action?: string | null;
  input_count: number;
  missing_labels_count: number;
  required_fields_count?: number;
  autofill_supported_count?: number;
  mobile_keyboard_optimized?: boolean;
  privacy_notice_present?: boolean;
  validation_messages_present?: boolean;
  has_confirmation_destination?: boolean;
  friction_risk: string;
}

export interface FormAuditReport {
  total_forms_detected: number;
  forms: FormAuditItem[];
  forms_with_missing_labels: number;
  forms_without_confirmation: number;
  cro_friction_grade: string;
  friction_score: number;
  actionable_remedies?: string[];
  forms_with_autofill_support?: number;
  forms_with_mobile_keyboards?: number;
  forms_with_privacy_notices?: number;
  controlled_test_disclaimer?: string;
}

export interface CtaAuditItem {
  page_url: string;
  cta_text: string;
  element_type?: string;
  target_url?: string | null;
  intent_category?: string;
  placement_zone?: string;
  is_passive_friction?: boolean;
  suggested_rewrite?: string | null;
  is_primary?: boolean;
  contrast_ratio?: number | null;
  is_accessible_touch_target?: boolean;
  destination_valid?: boolean;
}

export interface CroAuditReport {
  overall_cro_score?: number;
  cro_grade?: string;
  cta_analysis?: {
    total_ctas_detected?: number;
    high_intent_count?: number;
    exploratory_count?: number;
    passive_generic_count?: number;
    has_hero_cta?: boolean;
    hero_cta_text?: string | null;
    action_clarity_score?: number;
    contrast_pass_rate?: number;
    ctas?: CtaAuditItem[];
  };
  social_proof?: {
    total_testimonials?: number;
    client_logos_detected?: number;
    quantified_proof_claims?: string[];
    trust_badges_detected?: string[];
    has_privacy_policy?: boolean;
    has_terms_of_service?: boolean;
    trust_authority_score?: number;
    risk_level?: string;
  };
  pricing_psychology?: {
    pricing_page_detected?: boolean;
    pricing_url?: string | null;
    detected_tiers_count?: number;
    has_billing_toggle?: boolean;
    has_money_back_guarantee?: boolean;
    has_free_trial?: boolean;
    guarantee_signals?: string[];
    commercial_transparency_score?: number;
  };
  value_prop?: {
    hero_headline?: string | null;
    hero_subhead?: string | null;
    headline_word_count?: number;
    customer_centricity_ratio?: number;
    has_adjacent_cta?: boolean;
    clarity_grade?: string;
    observations?: string[];
  };
  form_friction?: FormAuditReport | null;
  actionable_remedies?: string[];
}

export interface WcagViolation {
  rule_id: string;
  wcag_criterion: string;
  level: string;
  principle: string;
  category: string;
  severity: string;
  description: string;
  selector?: string | null;
  url: string;
  recommendation: string;
}

export interface WcagAuditSummary {
  total_checks_performed: number;
  violations_count: number;
  passed_checks_count: number;
  compliance_score: number;
  conformance_status: string;
  violations: WcagViolation[];
  principle_scores?: Record<string, number>;
  category_breakdown?: Array<{
    category: string;
    name: string;
    passed: number;
    violations: number;
    score: number;
  }>;
}

export interface Ga4AttributionData {
  landing_pages?: Array<Record<string, unknown>>;
  engagement_rate?: number | null;
  conversion_rate?: number | null;
  funnels?: Array<Record<string, unknown>>;
  events?: Array<Record<string, unknown>>;
  traffic_sources?: Array<Record<string, unknown>>;
  is_connected?: boolean;
}

export interface CroReportPayload extends SeoReportPayload {
  cro_audit?: CroAuditReport | null;
  form_audit?: FormAuditReport | null;
  wcag_audit?: WcagAuditSummary | null;
  page_reports?: PageReportPayload[];
  lifecycle_revenue?: {
    ga4?: Ga4AttributionData | null;
  } | null;
  visual_ux?: {
    inspected_at?: string;
    tested_devices?: string[];
    overall_visual_ux_score?: number | null;
    critical_visual_defects?: Array<{ title?: string; device?: string; detail?: string; url?: string }>;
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
}

export interface CroConnectorItem {
  provider_id?: string;
  provider?: string;
  name?: string;
  connected?: boolean;
  status?: string;
  capabilities?: string[];
}

export interface CroExperimentItem {
  experiment_id?: string;
  id?: string;
  title: string;
  status?: string;
  experiment_type?: string;
  hypothesis_statement?: string;
  primary_metric?: string;
  baseline_rate_input?: number;
  minimum_detectable_effect?: number;
  planned_duration_days?: number;
  owner?: string;
}

export interface CroRemediationTask {
  task_id?: string;
  id?: string;
  title?: string;
  problem?: string;
  priority?: string;
  status?: string;
  owner?: string;
  expected_impact?: string;
  verification_status?: string;
}

/** CROAudit (app/cro/models.py), as GET /cro/audits and GET /cro/audits/{id} return it. */
export interface CroAudit {
  audit_id: string;
  domain: string;
  target_url: string;
  profile_id: string | null;
  mode: string;
  status: 'queued' | 'running' | 'paused' | 'completed' | 'partial' | 'failed' | 'cancelled' | string;
  current_stage: string;
  safe_mode: boolean;
  browser_testing_enabled: boolean;
  analytics_connected: boolean;
  /** The conversion-experience score (0-100). */
  experience_score: number | null;
  measurement_score: number | null;
  pages_audited: number;
  findings_count: number;
  critical_findings_count: number;
  scope_coverage_pct: number | null;
  test_coverage_pct: number | null;
  evidence_coverage_pct: number | null;
  qa_status: string;
  limitations: string[];
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
}

export type CroAuditListItem = CroAudit;

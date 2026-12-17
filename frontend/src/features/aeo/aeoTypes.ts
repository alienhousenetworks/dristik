import type { SeoReportPayload } from '@/features/seo/seoTypes';

export interface AeoMetricScore {
  name: string;
  code: string;
  value: number | null;
  unit: string;
  numerator?: number | null;
  denominator?: number | null;
  formula?: string;
  state: string;
  notes?: string | null;
}

export interface AeoContentReadinessPillar {
  question_coverage_pct?: number | null;
  answer_completeness_pct?: number | null;
  clarity_extractability_score?: number | null;
  factual_support_pct?: number | null;
  freshness_consistency_score?: number | null;
  composite_readiness_score?: number | null;
  state?: string;
  notes?: string | null;
}

export interface AeoTechnicalEligibilityPillar {
  crawlability_score?: number | null;
  indexability_score?: number | null;
  internal_discovery_score?: number | null;
  structured_data_validity_score?: number | null;
  url_stability_score?: number | null;
  composite_eligibility_score?: number | null;
  state?: string;
  notes?: string | null;
}

export interface AeoAnalyticsPayload {
  analysis_id?: string;
  domain?: string | null;
  pillar_a_content_readiness?: AeoContentReadinessPillar;
  pillar_b_technical_eligibility?: AeoTechnicalEligibilityPillar;
  core_metrics?: AeoMetricScore[];
  measurement_policy?: {
    version?: string;
    missing_values?: string;
    unified_total_score?: null;
    unified_total_score_reason?: string;
  };
  aeo_intelligence_summary?: AeoIntelligenceSummary | null;
}

export interface AeoIntelligenceSummary {
  total_questions: number;
  fully_answered_count: number;
  partially_answered_count: number;
  unanswered_count: number;
  competing_pages_count: number;
  avg_answer_completeness_pct?: number | null;
  avg_passage_extractability_score?: number | null;
  avg_conversational_readiness_score?: number | null;
  voice_testing_status?: string;
}

export interface BusinessQuestionItem {
  question_id: string;
  question_text: string;
  intent: string;
  topic_cluster: string;
  audience_persona: string;
  funnel_stage: string;
  business_importance: string;
  origin_stream: string;
  target_page_url?: string | null;
  priority_score?: number;
  entity_name?: string | null;
  entity_type?: string | null;
  question_category?: string | null;
}

export interface QuestionPageNode {
  question_id: string;
  question_text: string;
  target_url?: string | null;
  answer_passage?: string | null;
  supporting_evidence_id?: string | null;
  coverage_status: 'FULLY_ANSWERED' | 'PARTIALLY_ANSWERED' | 'UNANSWERED' | string;
  completeness_pct: number;
  factual_confidence: number;
  last_verified_at?: string;
  detected_anomalies?: string[];
  entity_name?: string | null;
  entity_type?: string | null;
  question_category?: string | null;
  evidence_excerpt?: string | null;
}

export interface EvaluatedAnswerCompleteness {
  question_id: string;
  question_text: string;
  target_url: string;
  answer_status: string;
  completeness_score_pct: number;
  is_direct_answer: boolean;
  is_ambiguous: boolean;
  context_preserved: boolean;
  missing_elements?: string[];
  remediation_note?: string | null;
}

export interface ExtractablePassageEvidence {
  evidence_id: string;
  url: string;
  heading_context?: string | null;
  passage_text: string;
  content_hash: string;
  word_count: number;
  is_self_contained: boolean;
  has_explicit_definition: boolean;
  factual_density_pct: number;
  source_attribution_found: boolean;
  extractability_grade: string;
  recommendation?: string | null;
}

export interface PassageExtractabilityReport {
  url: string;
  total_passages_analyzed: number;
  direct_answer_passages_count: number;
  average_factual_density: number;
  passages: ExtractablePassageEvidence[];
  overall_extractability_score: number;
}

export interface ConversationalVoiceReport {
  url?: string;
  conversational_readiness_score?: number;
  spoken_answer_count?: number;
  audits?: Array<{
    question?: string;
    spoken_passage?: string;
    word_count?: number;
    readability_pass?: boolean;
  }>;
}

export interface AeoIntelligencePayload {
  analysis_id?: string;
  domain?: string | null;
  status?: string;
  reason?: string;
  summary?: AeoIntelligenceSummary;
  question_universe?: {
    total_questions?: number;
    questions?: BusinessQuestionItem[];
  };
  question_page_graph?: {
    total_questions?: number;
    fully_answered_count?: number;
    partially_answered_count?: number;
    unanswered_count?: number;
    nodes?: QuestionPageNode[];
    competing_pages_detected?: Array<{ question_id?: string; question_text?: string; urls?: string[] }>;
    remediation_recommendations?: string[];
  };
  answer_completeness?: EvaluatedAnswerCompleteness[];
  passage_extractability?: PassageExtractabilityReport[];
  conversational_voice?: ConversationalVoiceReport[];
}

export interface AeoHistorySnapshot {
  analysis_id: string;
  domain: string;
  captured_at: string;
  formula_version: string;
  scorecard?: {
    pillar_a_content_readiness?: AeoContentReadinessPillar;
    pillar_b_technical_eligibility?: AeoTechnicalEligibilityPillar;
  };
}

export interface AeoHistoryPayload {
  analysis_id?: string;
  domain?: string | null;
  total_snapshots: number;
  history: AeoHistorySnapshot[];
  policy?: string;
}

export interface DynamicSandboxEvaluation {
  question_id: string;
  facet?: string;
  generated_question: string;
  buyer_intent?: string;
  is_answerable?: boolean;
  answerability_status?: string;
  crawled_answer?: string;
  /** Answer text; written by the main brain only when answer_source === 'ai_main_brain'. */
  rag_answer?: string | null;
  evidence_url?: string | null;
  evidence_snippet?: string | null;
  gap_analysis?: string | null;
  recommended_answer?: string | null;
  grounding_ratio?: number | null;
  answer_risk?: string | null;
  missing_aspects?: string[] | null;
  source_url?: string | null;
  target_update_page?: string | null;
  target_update_section?: string | null;
  section_update_recommendation?: string | null;
  requires_owner_confirmation?: boolean | null;
  owner_confirmation_brief?: string | null;
  /** ai_main_brain | template */
  question_source?: string | null;
  question_failure_reason?: string | null;
  /** ai_main_brain | deterministic */
  answer_source?: string | null;
  ai_failure_reason?: string | null;
  ai_provider?: string | null;
}

export interface CompetitorBakeoffResult {
  competitor_domain: string;
  status?: string;
  message?: string | null;
  target_wins: number;
  competitor_wins: number;
  ties: number;
  executive_takeaway?: string;
  evaluations?: Array<{
    question_key: string;
    question_title: string;
    target_answer: string;
    target_score?: number | null;
    target_status: string;
    competitor_answer: string;
    competitor_score?: number | null;
    competitor_status: string;
    winner: string;
    commercial_takeaway?: string;
    reason_competitor_won?: string | null;
    answerability_gap?: string | null;
  }>;
}

export interface AeoReportPayload extends SeoReportPayload {
  aeo_intelligence?: {
    aeo_readiness_score?: number | null;
    measurement_mode?: string | null;
  } | null;
  dynamic_sandbox_evaluations?: DynamicSandboxEvaluation[];
  competitor_bakeoff?: CompetitorBakeoffResult | null;
  resolved_entity?: {
    canonical_name?: string;
    entity_type?: string;
    same_as?: string[];
  } | null;
  page_reports?: Array<{
    url?: string;
    suggested_copy?: {
      faq_items?: Array<{ question: string; answer: string }>;
    } | null;
  }>;
}

export interface AeoRemediationProposal {
  proposal_id: string;
  tenant_id: string;
  analysis_id: string;
  finding_id: string;
  target_url: string;
  remediation_type: string;
  priority: string;
  original_content_hash: string;
  proposed_content: Record<string, unknown>;
  evidence_ids: string[];
  validation_status: string;
  approval_status: string;
  execution_status: string;
  approved_by?: string | null;
  execution_artifact?: Record<string, unknown> | null;
  created_at: string;
  executed_at?: string | null;
  verified_at?: string | null;
}

export interface AeoRemediationsPayload {
  analysis_id: string;
  total_proposals: number;
  proposals: AeoRemediationProposal[];
}

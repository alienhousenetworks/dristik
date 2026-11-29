import { useQuery } from '@tanstack/react-query';
import { api } from '@/api/client';
import type { AnalysisStatus, NarrativeMode, ScoreValue, Severity } from '@/api/types';

export interface AnalysisSummary {
  analysis_id: string;
  website_url: string;
  domain: string;
  status: AnalysisStatus | string;
  progress: number | null;
  score_overall: number | null;
  score_seo?: number | null;
  score_geo?: number | null;
  score_aeo?: number | null;
  score_band?: string | null;
  score_cro?: number | null;
  cro_score_status?: string | null;
  cro_score_reason?: string | null;
  started_at?: string | null;
  completed_at?: string | null;
  page_count?: number | null;
}

export interface PriorityAction {
  finding_id?: string;
  title: string;
  severity?: Severity;
  pillar?: string;
  impact?: string | null;
  effort?: string | null;
  affected_url_count?: number | null;
}

export interface ReportSummaryPayload {
  analysis_id?: string;
  domain?: string;
  narrative_mode?: NarrativeMode | null;
  narrative_unavailable_reason?: string | null;
  certification_status?: string | null;
  publication_status?: string | null;
  blockers?: unknown[];
  withheld_sections?: unknown[];
  integrity_repairs_log?: unknown[];
  honest_scores?: {
    human_score?: number | null;
    human_status?: string | null;
    human_reason?: string | null;
    google_score?: number | null;
    google_status?: string | null;
    google_reason?: string | null;
    google_search_reason?: string | null;
    ai_readiness_score?: number | null;
    ai_readiness_status?: string | null;
    ai_readiness_reason?: string | null;
    live_ai_citation_score?: number | null;
    ai_visibility_status?: string | null;
    ai_visibility_reason?: string | null;
    formula_version?: string | null;
    score_band?: string | null;
    confidence?: number | null;
    evidence_coverage?: number | null;
  } | null;
  top_10_actions?: PriorityAction[];
}

export function extractHonestScoreCards(report: ReportSummaryPayload | undefined) {
  const hs = report?.honest_scores;
  const formula = hs?.formula_version ?? null;
  const cov = hs?.evidence_coverage ?? null;

  const make = (
    score: number | null | undefined,
    status?: string | null,
    reason?: string | null,
  ): ScoreValue => ({
    score: typeof score === 'number' ? score : null,
    status:
      typeof score === 'number'
        ? 'MEASURED'
        : status === 'NOT_CONFIGURED'
          ? 'NOT_CONFIGURED'
          : status === 'DATA_UNAVAILABLE'
            ? 'DATA_UNAVAILABLE'
            : status === 'INSUFFICIENT_DATA'
              ? 'INSUFFICIENT_DATA'
              : 'NOT_MEASURED',
    reason: typeof score === 'number' ? null : (reason ?? null),
    formula_version: formula,
    evidence_coverage: cov,
  });

  return {
    human: make(hs?.human_score, hs?.human_status, hs?.human_reason),
    google: make(hs?.google_score, hs?.google_status, hs?.google_reason ?? hs?.google_search_reason),
    aiReadiness: make(hs?.ai_readiness_score, hs?.ai_readiness_status, hs?.ai_readiness_reason),
    aiVisibility: make(hs?.live_ai_citation_score, hs?.ai_visibility_status, hs?.ai_visibility_reason),
  };
}

export function useAnalysesList(limit = 50) {
  return useQuery({
    queryKey: ['analyses', 'list', limit],
    queryFn: () => api.get<AnalysisSummary[]>('/analyses', { limit }),
  });
}

export function useAnalysisReport(analysisId: string | null) {
  return useQuery({
    queryKey: ['analyses', 'report', analysisId],
    queryFn: () => api.get<ReportSummaryPayload>(`/analyses/${analysisId}/report`),
    enabled: Boolean(analysisId),
  });
}

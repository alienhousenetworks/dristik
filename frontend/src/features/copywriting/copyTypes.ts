import type {
  CopySectionItem,
  PageCopyAuditPayload,
  PageReportPayload,
  SuggestedCopyPayload,
} from '@/features/cro/CopywritingPanel';

export type CopyInsightSource = 'seo' | 'aeo' | 'geo' | 'cro' | 'content' | 'trust' | 'competitor';

export interface TracedCopySection extends CopySectionItem {
  /** Ids of audit findings this rewrite resolves (validated server-side against the brief). */
  addresses_findings?: string[];
  insight_sources?: CopyInsightSource[] | string[];
}

export interface TracedSuggestedCopy extends Omit<SuggestedCopyPayload, 'sections'> {
  sections?: TracedCopySection[];
}

export interface CopyAnalysisInputs {
  findings_total?: number;
  findings_by_pillar?: Record<string, number>;
  findings?: Array<{ id: string; pillar: string; severity: string; title: string; scope: 'page' | 'site' | string }>;
  aeo_unanswered_questions?: number;
  ai_answer_gaps?: number;
  competitors_considered?: string[];
  competitive_gaps?: number;
}

export interface CopyAuditPayload extends Omit<PageCopyAuditPayload, 'suggested' | 'ai_rewritten_copy'> {
  suggested?: TracedSuggestedCopy | null;
  ai_rewritten_copy?: TracedSuggestedCopy | null;
  seo_score?: number | null;
  geo_score?: number | null;
  specialist_insights?: Record<string, string>;
  extracted_content?: {
    title?: string;
    meta_description?: string;
    h1?: string[];
    h2?: string[];
    ctas?: string[];
    word_count?: number;
  };
  analysis_inputs?: CopyAnalysisInputs;
}

/** In-depth AI analysis of one page. A separate step from copywriting, with its own token limit. */
export interface PageAnalysisPayload {
  status?: string;
  reason?: string | null;
  score?: number | null;
  seo_score?: number | null;
  geo_score?: number | null;
  cro_score?: number | null;
  summary?: string;
  insights?: Record<string, string>;
  what_works?: string[];
  issues?: Array<{
    pillar: string;
    area: string;
    section?: string;
    severity: string;
    issue: string;
    quote?: string;
    why_it_matters?: string;
    fix?: string;
  }>;
  words_read?: number;
  words_total?: number;
}

export interface CopyPageReport extends Omit<PageReportPayload, 'copywriting'> {
  copywriting?: CopyAuditPayload | null;
  ai_analysis?: PageAnalysisPayload | null;
  word_count?: number;
  seo?: { title_status?: string; title_length?: number; meta_status?: string; meta_length?: number; h1_status?: string };
}

export interface CopyReportPayload {
  page_reports?: CopyPageReport[];
  page_reports_unavailable_reason?: string | null;
}

/** AI copy is only shown when the LLM rewrite actually completed. */
export function aiCopy(page: CopyPageReport | undefined): TracedSuggestedCopy | null {
  const cw = page?.copywriting;
  if (!cw || cw.llm_status !== 'ok') return null;
  return cw.ai_rewritten_copy ?? cw.suggested ?? null;
}

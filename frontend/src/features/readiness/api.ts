import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';

export type CheckStatus = 'pass' | 'warn' | 'fail' | 'not_applicable' | 'not_measured';
export type Band = 'strong' | 'fair' | 'weak' | 'poor' | 'not_scored';
export interface Check { id: string; label: string; status: CheckStatus; score: number | null; weight: number; detail: string; evidence: unknown }
export interface Dimension {
  key: string; label: string; about: string; weight: number; score: number | null; band: Band; checks: Check[];
  counts: Record<CheckStatus, number>;
}
export interface Passage { index: number; heading: string; text: string; words: number; score: number; strengths: string[]; weaknesses: string[] }
export interface GradeResult {
  scoring_version: string; extractor_version: string; page_type: string; overall: number | null; band: Band;
  dimensions: Record<string, Dimension>; quotable_passages: Passage[]; tokens: Record<string, number | null>; note: string;
}
export interface GradeLight {
  grade_id: string; url: string; url_key: string; owner: 'own' | 'competitor'; source: 'live' | 'crawl' | 'draft'; batch_id: string | null;
  scoring_version: string; content_sha256: string | null; html_sha256: string | null; status_code: number | null; overall: number | null;
  band: Band; page_type: string; title: string; created_at: string; created_by: string | null; dimensions: Record<string, number | null>;
}
export interface Grade extends GradeLight { result: GradeResult }
export interface Concept { key: 'readiness' | 'likelihood' | 'actual'; label: string; meaning: string }
export interface Meta {
  dimensions: Record<string, { label: string; weight: number; about: string }>; factors: Record<string, { label: string; weight: number }>;
  scoring_version: string; citation_version: string; model_version: string; concepts: Concept[]; queue_statuses: string[];
  requirements: Record<string, number>; acceptance: Record<string, number>; max_bulk: number;
}
export interface Batch {
  batch_id: string; source: string; status: 'running' | 'completed' | 'failed'; total: number; done: number; failed: number;
  urls: number | string[]; errors: { url: string; error: string }[]; created_at: string; finished_at: string | null; created_by: string | null; trigger: string;
  summary: { pages: number; average: number | null; bands: Record<string, number>; dimensions: Record<string, number>;
    lowest: { url: string; overall: number; grade_id: string }[]; error?: string } | null;
  grades?: GradeLight[];
}
export interface Overview {
  pages_graded: number; average: number | null; bands: Record<string, number>;
  dimensions: { key: string; label: string; weight: number; average: number | null }[];
  lowest: { grade_id: string; url: string; overall: number; band: Band; page_type: string; created_at: string }[];
  queue: { by_status: Record<string, number>; open_by_priority: Record<string, number> }; batch: Batch | null;
  actual_citations: { runs_30d: number; runs_citing_you: number; rate: number | null };
  model: { status: string; reason: string | null }; scoring_version: string; weights: Record<string, number>; concepts: Concept[];
}
export interface Factor { key: string; label: string; weight: number; score: number | null; detail: string; evidence: unknown; basis: string | null }
export interface EnginePrediction {
  available: boolean; likelihood?: number; reason?: string; engine?: string; meaning?: string;
  calibration_bin?: { from: number; to: number; count: number; mean_predicted: number; observed_rate: number } | null;
}
export interface Prediction { available: boolean; reason?: string; model_id?: string; trained_at?: string; by_engine?: Record<string, EnginePrediction> }
export interface CitationResult {
  citation_version: string; prompt: string; url: string; score: number | null; band: Band; factors: Factor[];
  best_passages: { index: number; heading: string; text: string; bm25: number; term_coverage: number }[]; compared_with: string[]; note: string;
  observed?: { runs: number; this_page_cited: number; any_own_page_cited: number; engines: Record<string, number> };
  competitor_fetch_failures?: { url: string; error: string }[]; prediction?: Prediction;
}
export interface Assessment {
  assessment_id: string; grade_id: string; url: string; url_key: string; prompt_id: string | null; prompt_text: string; score: number | null;
  created_at: string; created_by: string | null; competitor_grade_ids: string[]; result?: CitationResult;
}
export interface PromptRow {
  prompt_id: string | null; prompt_text: string; tracked: boolean;
  readiness: { score: number | null; url: string; assessment_id: string; at: string } | null;
  actual: { runs: number; runs_citing_you: number; rate: number | null }; likelihood: Prediction | null;
}
export interface CitationDashboard {
  prompts: PromptRow[]; concepts: Concept[];
  model: { status: string; reason: string | null; model_id: string | null; metrics: ModelMetrics | null };
}
export interface Profile {
  answer_structure: Record<string, number | string | null>; evidence: Record<string, number | string | null>;
  freshness: { latest_date: string | null; age_days: number | null }; schema: string[]; readiness: number | null;
}
export interface CompareColumn {
  role: 'you' | 'cited_competitor'; url: string; title: string; grade_id: string; times_cited: number; engines?: string[];
  citation: CitationResult; profile: Profile;
}
export interface Comparison {
  comparison_id: string; prompt_id: string | null; prompt_text: string; created_at: string;
  result: {
    status: 'compared' | 'no_observations' | 'no_cited_competitors'; reason?: string; prompt_text: string;
    observed: { runs: number; engines: Record<string, number>; own_cited_runs: number }; own_pages_cited: Record<string, number>;
    columns?: CompareColumn[]; missing_entities?: string[]; missing_subtopics?: string[];
    factor_gaps?: { factor: string; label: string; you: number; best_cited: number; gap: number; fix: string }[];
    structure_and_evidence_gaps?: string[]; failures?: { url: string; error: string }[]; recommendations?: Rec[]; note?: string;
  };
}
export interface ModelMetrics {
  auc: number | null; brier: number; brier_base_rate: number; brier_skill: number; log_loss: number; ece: number;
  train_rows: number; calibration_rows: number; test_rows: number; train_base_rate: number; test_cited_rate: number;
  split: { train_to: string; calibration_to: string | null; test_from: string | null };
}
export interface CoverageRow { value: string; rows: number; cited: number; cited_rate: number }
export interface ModelRecord {
  model_id: string; status: 'insufficient_data' | 'not_reliable' | 'validated'; reason: string; trained_at: string; rows: number;
  metrics?: ModelMetrics; reliability?: { from: number; to: number; count: number; mean_predicted: number; observed_rate: number }[];
  top_weights?: { feature: string; weight: number }[]; engines?: string[]; dataset_sha256: string;
}
export interface ModelOverview {
  current: ModelRecord | null; in_use: string | null; history: Pick<ModelRecord, 'model_id' | 'status' | 'reason' | 'trained_at' | 'rows' | 'metrics'>[];
  dataset: { sufficiency: { have: Record<string, number>; need: Record<string, number>; short: Record<string, { have: number; need: number }>; sufficient: boolean };
    coverage: { engine: CoverageRow[]; topic: CoverageRow[]; market: CoverageRow[]; week: CoverageRow[]; page_owner: CoverageRow[]; from: string | null; to: string | null } };
  requirements: Record<string, number>; acceptance: Record<string, number>; concepts: Concept[];
}
export interface Rec {
  rec_id: string; rec_key: string; kind: 'readiness' | 'citation'; check_id: string; dimension: string | null; status: string;
  finding: string; url: string; url_key: string; prompt_id: string | null; prompt_text: string | null;
  evidence: { grade_id?: string; assessment_id?: string; check?: string; factor?: string; status?: string; data: unknown; graded_at?: string; basis?: string | null };
  business_impact: string; suggested_correction: string; priority: 'P1' | 'P2' | 'P3'; priority_score: number; expected_outcome: string;
  validation: string; assignee: string | null; note: string | null; verified_grade_id: string | null;
  history: { at: string; event: string; by: string; note?: string; evidence?: string }[]; created_at: string; updated_at: string;
}
export interface Evidence extends Grade {
  extraction: {
    main_method: string; headings: { level: number; text: string }[]; jsonld: { index: number; ok: boolean; error: string | null; chars: number; items: unknown[]; excerpt?: string }[];
    faq: { q: string; a: string; markup: string }[]; tables: unknown[]; stats: Record<string, number | null>; external_links: { href: string; text: string }[];
    dates: unknown; byline: unknown; blocks: { type: string; text: string; level?: number }[]; canonicals: string[]; metas: Record<string, string>;
  };
  context: Record<string, unknown>; html_chars: number; html_truncated: boolean;
}
export interface Reproduce {
  grade_id: string; identical: boolean | null; reason?: string; overall?: { stored: number | null; recomputed: number | null };
  differences?: { dimension: string; check: string; stored: unknown[]; now: unknown[] }[]; scoring_version: string;
}
export interface DraftResult {
  grade: Grade; prompts: CitationResult[];
  live: { grade_id: string; overall: number | null; dimensions: Record<string, number | null>; created_at: string; delta: Record<string, number | null> } | null;
}

const KEY = 'readiness';
export const base = (pid: string) => `/projects/${pid}/readiness`;
function useR<T>(pid: string | undefined, path: string, query?: Record<string, string | undefined>, enabled = true, refetchInterval?: number | false) {
  const q = query ? Object.fromEntries(Object.entries(query).filter(([, v]) => v !== undefined && v !== '')) as Record<string, string> : undefined;
  return useQuery({ queryKey: [KEY, pid, path, q], queryFn: () => api.get<T>(`${base(pid!)}${path}`, q), enabled: Boolean(pid) && enabled, refetchInterval });
}
export function useRMutation<B, R = unknown>(pid: string, method: 'post' | 'patch', path: (b: B) => string, body?: (b: B) => unknown) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (b: B) => api[method]<R>(`${base(pid)}${path(b)}`, body ? body(b) : b),
    onSuccess: () => void qc.invalidateQueries({ queryKey: [KEY, pid] }),
  });
}

export const useMeta = (pid?: string) => useR<Meta>(pid, '/meta');
export const useOverview = (pid?: string) => useR<Overview>(pid, '/overview');
export const usePages = (pid?: string) => useR<GradeLight[]>(pid, '/pages');
export const useGrades = (pid?: string, url?: string) => useR<GradeLight[]>(pid, '/grades', { url }, true);
export const useGrade = (pid?: string, id?: string | null) => useR<Grade>(pid, `/grades/${id}`, undefined, Boolean(id));
export const useEvidence = (pid?: string, id?: string | null) => useR<Evidence>(pid, `/grades/${id}/evidence`, undefined, Boolean(id));
export const useBatches = (pid?: string, poll = false) => useR<Batch[]>(pid, '/bulk', undefined, true, poll ? 3000 : false);
export const useBatch = (pid?: string, id?: string | null, poll = false) => useR<Batch>(pid, `/bulk/${id}`, undefined, Boolean(id), poll ? 3000 : false);
export const useCitation = (pid?: string) => useR<CitationDashboard>(pid, '/citation');
export const useAssessment = (pid?: string, id?: string | null) => useR<Assessment>(pid, `/citation/assessments/${id}`, undefined, Boolean(id));
export const useComparisons = (pid?: string) => useR<{ comparison_id: string; prompt_id: string | null; prompt_text: string; created_at: string }[]>(pid, '/compare');
export const useComparison = (pid?: string, id?: string | null) => useR<Comparison>(pid, `/compare/${id}`, undefined, Boolean(id));
export const useModel = (pid?: string) => useR<ModelOverview>(pid, '/model');
export const useTrends = (pid?: string, url?: string) => useR<{ series: TrendRow[]; citation?: { at: string; prompt: string; score: number | null; assessment_id: string }[] }>(pid, '/trends', { url });
export const useQueue = (pid?: string, filters: Record<string, string | undefined> = {}) => useR<{ items: Rec[]; counts: Overview['queue'] }>(pid, '/queue', filters);
export interface TrendRow {
  grade_id?: string; batch_id?: string; created_at?: string; at?: string; overall?: number | null; average?: number | null; source: string;
  dimensions: Record<string, number | null> | null; pages?: number; scoring_version?: string;
}

export const DIM_ORDER = ['crawlability', 'parseability', 'structured_data', 'token_efficiency', 'trust', 'quotability'] as const;
export const DIM_LABEL: Record<string, string> = {
  crawlability: 'Crawlability', parseability: 'Parseability', structured_data: 'Structured data', token_efficiency: 'Token efficiency',
  trust: 'Trust and evidence', quotability: 'Quotability',
};
export const fmt = (s: string | null | undefined) => (s ? new Date(s).toLocaleString() : '—');

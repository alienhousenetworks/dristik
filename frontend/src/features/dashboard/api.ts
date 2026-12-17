import { useQuery } from '@tanstack/react-query';
import { api } from '@/api/client';
import type { AnalysisStatus, NarrativeMode, ScoreValue, Severity } from '@/api/types';
import { useUrlProjectId } from '@/stores/projectSelection';

export interface AnalysisSummary {
  project_id?: string | null;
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
  /** HIGH | MEDIUM | LOW: how much of the score was measured and over how many URLs. */
  score_confidence?: 'HIGH' | 'MEDIUM' | 'LOW' | string | null;
  /** SAMPLE | FULL_SITE: whether scores describe a sample of URLs or the whole site. */
  score_basis?: 'SAMPLE' | 'FULL_SITE' | string | null;
  pillar_confidence?: Record<string, string>;
  /** "inspected/discovered", e.g. "5/19". */
  url_coverage?: string | null;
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

/** Backend sends ExecutiveTopActionsPlan `{ actions: [...] }`, not a bare array. */
export interface TopActionsPlan {
  actions?: unknown[];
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
  top_10_actions?: PriorityAction[] | TopActionsPlan | null;
}

const SEVERITIES = new Set<Severity>(['CRITICAL', 'HIGH', 'MEDIUM', 'LOW', 'INFO']);

const PRIORITY_SEVERITY: Record<string, Severity> = {
  P0: 'CRITICAL',
  P1: 'HIGH',
  P2: 'MEDIUM',
  P3: 'LOW',
};

function asRecord(value: unknown): Record<string, unknown> | null {
  if (value && typeof value === 'object' && !Array.isArray(value)) {
    return value as Record<string, unknown>;
  }
  return null;
}

function asSeverity(value: unknown): Severity | undefined {
  if (typeof value !== 'string') return undefined;
  const upper = value.toUpperCase();
  return SEVERITIES.has(upper as Severity) ? (upper as Severity) : undefined;
}

/**
 * The report endpoint returns `top_10_actions` as a plan object with an
 * `actions` list. Older callers assumed a bare array. Both shapes are accepted.
 */
export function extractPriorityActions(
  report: { top_10_actions?: unknown } | null | undefined,
): PriorityAction[] {
  const raw = report?.top_10_actions;
  const plan = asRecord(raw);
  const rows = Array.isArray(raw) ? raw : Array.isArray(plan?.actions) ? plan.actions : [];

  const actions: PriorityAction[] = [];
  for (const row of rows) {
    const rec = asRecord(row);
    if (!rec) continue;
    const title = typeof rec.title === 'string' ? rec.title : typeof rec.action === 'string' ? rec.action : '';
    if (!title) continue;
    const findingId =
      typeof rec.finding_id === 'string'
        ? rec.finding_id
        : typeof rec.related_finding_id === 'string'
          ? rec.related_finding_id
          : undefined;
    const priority = typeof rec.priority === 'string' ? rec.priority.toUpperCase() : '';
    const pillar =
      typeof rec.pillar === 'string' ? rec.pillar : typeof rec.category === 'string' ? rec.category : undefined;
    actions.push({
      title,
      finding_id: findingId,
      severity: asSeverity(rec.severity) ?? PRIORITY_SEVERITY[priority],
      pillar,
      impact: typeof rec.impact === 'string' ? rec.impact : null,
      effort: typeof rec.effort === 'string' ? rec.effort : null,
      affected_url_count: typeof rec.affected_url_count === 'number' ? rec.affected_url_count : null,
    });
  }
  return actions;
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

/** Pipeline stages that mean the audit is still in progress. The API never returns the literal status "running". */
export const ACTIVE_AUDIT_STATUSES = new Set([
  'queued',
  'ingesting',
  'deterministic_analysis',
  'planning',
  'specialist_execution',
  'adversarial_verification',
  'scoring',
  'executive_synthesis',
  'running',
]);

export function isRunningAudit(status: string | null | undefined): boolean {
  return ACTIVE_AUDIT_STATUSES.has(String(status ?? '').toLowerCase());
}

const TERMINAL_AUDIT_LABELS: Record<string, string> = {
  completed: 'Completed',
  failed: 'Failed',
  paused: 'Paused',
  stopped: 'Stopped',
};

export function auditStatusLabel(status: string | null | undefined): string {
  const value = String(status ?? '').toLowerCase();
  if (isRunningAudit(value)) return `Running · ${value.replaceAll('_', ' ')}`;
  if (TERMINAL_AUDIT_LABELS[value]) return TERMINAL_AUDIT_LABELS[value];
  if (!value) return 'Unknown';
  return value.replaceAll('_', ' ');
}

export type AnalysesRefetchInterval =
  | number
  | false
  | ((query: { state: { data?: AnalysisSummary[] } }) => number | false);

/**
 * Audits shown on the current page: the URL project's audits on project pages, every audit of
 * the organization on workspace pages (portfolio, organisation).
 */
export function useAnalysesList(limit = 50, options?: { refetchInterval?: AnalysesRefetchInterval }) {
  const projectId = useUrlProjectId();
  return useQuery({
    queryKey: ['analyses', 'list', projectId ?? 'organization', limit],
    queryFn: () => api.get<AnalysisSummary[]>('/analyses', { limit, project_id: projectId ?? undefined }),
    refetchInterval: options?.refetchInterval ?? false,
    refetchIntervalInBackground: false,
  });
}

export function useAnalysisReport(analysisId: string | null) {
  return useQuery({
    queryKey: ['analyses', 'report', analysisId],
    queryFn: () => api.get<ReportSummaryPayload>(`/analyses/${analysisId}/report`),
    enabled: Boolean(analysisId),
  });
}

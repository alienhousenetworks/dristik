import {
  AnalysisRun,
  AnalysisSummary,
  AuditQuote,
  AuditTiersResponse,
  CreditBalanceResponse,
  PlansCatalog,
  PipelineGraphState,
  RunAllQuote,
} from '../types';
import { api, readError } from './http';

export { readError };

export async function listAnalyses(limit: number = 25): Promise<AnalysisSummary[]> {
  try {
    return await api<AnalysisSummary[]>(`/api/v1/analyses?limit=${limit}`, {}, 'Could not list audits');
  } catch {
    return [];
  }
}

export async function startAnalysis(
  websiteUrl: string,
  maxCrawlPages: number,
  siteType?: string,
  declaredNotes?: string,
  targetPillars?: string[],
  auditTier: string = 'basic',
  crawlProfile?: string,
  jsRenderMode?: string,
  excludedPaths?: string[],
  maxPaginationDepth?: number,
  crawlDepth?: number,
): Promise<AnalysisRun> {
  return api<AnalysisRun>(
    '/api/v1/analyses',
    {
      method: 'POST',
      body: JSON.stringify({
        website_url: websiteUrl,
        max_crawl_pages: maxCrawlPages,
        audit_tier: auditTier,
        site_type: siteType || undefined,
        industry: siteType || undefined,
        declared_site_type_notes: declaredNotes || undefined,
        target_pillars: targetPillars && targetPillars.length > 0 ? targetPillars : undefined,
        crawl_profile: crawlProfile || undefined,
        js_render_mode: jsRenderMode || undefined,
        excluded_paths: excludedPaths && excludedPaths.length > 0 ? excludedPaths : undefined,
        max_pagination_depth: maxPaginationDepth,
        crawl_depth: crawlDepth,
      }),
    },
    'Could not start the audit',
  );
}

export async function runPillar(
  analysisId: string,
  pillarKey: string
): Promise<{ success: boolean; section_id: string; title: string }> {
  return api(
    `/api/v1/analyses/${analysisId}/pillars/${pillarKey}/run`,
    { method: 'POST' },
    `Could not execute pillar '${pillarKey}'`,
  );
}

export async function deleteAnalysis(analysisId: string): Promise<void> {
  await api(`/api/v1/analyses/${analysisId}`, { method: 'DELETE' }, 'Could not delete the audit');
}

export interface CopilotResponse {
  analysis_id: string;
  domain: string;
  answer: string;
  cited_evidence_ids: string[];
  matched_findings: Array<{
    finding_id: string;
    title: string;
    severity: string;
    recommendation: string;
    affected_urls: string[];
    evidence_refs: string[];
  }>;
  mode: string;
}

export async function askAuditCopilot(
  analysisId: string,
  question: string,
  pageUrl?: string
): Promise<CopilotResponse> {
  return api<CopilotResponse>(
    `/api/v1/analyses/${analysisId}/copilot`,
    {
      method: 'POST',
      body: JSON.stringify({ question, page_url: pageUrl || undefined }),
    },
    'Copilot query failed',
  );
}

export async function fetchPatchPackFiles(
  analysisId: string
): Promise<{ domain: string; files: Record<string, string>; file_names: string[] }> {
  return api(
    `/api/v1/analyses/${analysisId}/patch-pack/files`,
    {},
    'Could not load patch pack files',
  );
}

export async function getAnalysis(analysisId: string): Promise<AnalysisRun> {
  return api<AnalysisRun>(`/api/v1/analyses/${analysisId}`, {}, 'Could not load the audit');
}

export async function getPlans(): Promise<PlansCatalog> {
  return api<PlansCatalog>('/api/v1/payments/plans', {}, 'Could not load plans');
}

export async function getAuditTiers(): Promise<AuditTiersResponse> {
  return api<AuditTiersResponse>('/api/v1/payments/tiers', {}, 'Could not load audit tiers');
}

export async function getCreditBalance(): Promise<CreditBalanceResponse> {
  return api<CreditBalanceResponse>('/api/v1/payments/credits/balance', {}, 'Could not load credit balance');
}

export async function getAuditQuote(tierId: string, pages: number): Promise<AuditQuote> {
  return api<AuditQuote>(
    `/api/v1/payments/quote?tier_id=${encodeURIComponent(tierId)}&pages=${encodeURIComponent(String(pages))}`,
    {},
    'Could not calculate audit quote',
  );
}

export function openAnalysisStream(analysisId: string): EventSource {
  return new EventSource(`/api/v1/analyses/${analysisId}/stream`);
}

export async function getExecutionGraph(analysisId: string): Promise<PipelineGraphState> {
  return api<PipelineGraphState>(`/api/v1/analyses/${analysisId}/graph`, {}, 'Could not fetch execution graph');
}

export async function pauseAnalysis(analysisId: string): Promise<{ status: string; analysis_id: string }> {
  return api(`/api/v1/analyses/${analysisId}/pause`, { method: 'POST' }, 'Could not pause the audit');
}

export async function resumeAnalysis(analysisId: string): Promise<{ status: string; analysis_id: string }> {
  return api(`/api/v1/analyses/${analysisId}/resume`, { method: 'POST' }, 'Could not resume the audit');
}

export async function runGraphNode(
  analysisId: string,
  nodeId: string
): Promise<{ success: boolean; node_id: string; status: string }> {
  return api(
    `/api/v1/analyses/${analysisId}/nodes/${nodeId}/run`,
    { method: 'POST' },
    `Could not execute step '${nodeId}'`,
  );
}

export async function getRunAllQuote(analysisId: string): Promise<RunAllQuote> {
  return api<RunAllQuote>(
    `/api/v1/analyses/${analysisId}/run-all/quote`,
    {},
    'Could not price a full re-run',
  );
}

/** Re-run the complete audit pipeline (fresh crawl, all phases, report, patches) with the original settings. */
export async function runFullPipeline(
  analysisId: string
): Promise<{ success: boolean; status: string; job_id: string; credits_charged: number }> {
  return api(
    `/api/v1/analyses/${analysisId}/run-all`,
    { method: 'POST' },
    'Could not start a full re-run',
  );
}

export async function runGraphSection(
  analysisId: string,
  sectionId: string
): Promise<{ success: boolean; section_id: string; title: string }> {
  return api(
    `/api/v1/analyses/${analysisId}/sections/${sectionId}/run`,
    { method: 'POST' },
    `Could not execute section '${sectionId}'`,
  );
}

export async function getAgentWorkforce(
  analysisId: string
): Promise<{ analysis_id: string; total_agents: number; agents: any[] }> {
  return api(
    `/api/v1/analyses/${analysisId}/agent-workforce`,
    {},
    'Could not fetch agent workforce state',
  );
}

export function getSectionPdfUrl(analysisId: string, sectionKey: string): string {
  return `/api/v1/reports/${analysisId}/sections/${sectionKey}/pdf`;
}

export function getSectionPptxUrl(analysisId: string, sectionKey: string): string {
  return `/api/v1/reports/${analysisId}/sections/${sectionKey}/pptx`;
}

export interface ProgressiveReportItem {
  run_id: string;
  phase_id: string;
  subphase_id?: string;
  title?: string;
  phase_name?: string;
  status: string;
  confidence?: string;
  findings_count?: number;
  content_hash?: string;
  pdf_ready: boolean;
  download_url: string;
  json_url?: string;
}

export interface ProgressiveReportCatalog {
  run_id: string;
  total_subphase_reports: number;
  ready_subphase_pdfs: number;
  total_phase_reports: number;
  ready_phase_pdfs: number;
  phases: ProgressiveReportItem[];
  subphases: ProgressiveReportItem[];
}

export async function getProgressiveReportCatalog(analysisId: string): Promise<ProgressiveReportCatalog> {
  return api(
    `/api/v1/analyses/${analysisId}/reports/catalog`,
    {},
    'Could not load progressive reports catalog'
  );
}

export function getSubphasePdfUrl(analysisId: string, phaseId: string, subphaseId: string): string {
  return `/api/v1/analyses/${analysisId}/phases/${phaseId}/subphases/${subphaseId}/pdf`;
}

export function getSubphaseJsonUrl(analysisId: string, phaseId: string, subphaseId: string): string {
  return `/api/v1/analyses/${analysisId}/phases/${phaseId}/subphases/${subphaseId}/json`;
}

export function getPhasePdfUrl(analysisId: string, phaseId: string): string {
  return `/api/v1/analyses/${analysisId}/phases/${phaseId}/pdf`;
}


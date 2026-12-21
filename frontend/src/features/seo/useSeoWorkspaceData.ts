import { useQuery } from '@tanstack/react-query';
import { api } from '@/api/client';
import type { RankingsPayload } from '@/features/projects/api';
import { useActiveProject } from '@/stores/projectStore';
import type { ForensicFinding } from '@/components/drawers/FindingDetailContent';
import type { SeoSectionId } from './seoSections';
import type {
  AuditComparePayload,
  ExternalAuthorityReport,
  KeywordMovementSummary,
  LinkGraphPayload,
  SeoConnectorStatus,
  SeoEngineFindingsResponse,
  SeoEngineOverview,
  SeoHistoryResponse,
  SeoRecommendationsResponse,
  SeoReportPayload,
  SeoScorecard,
  SeoUrlsResponse,
  TrackedKeywordItem,
} from './seoTypes';

export interface UrlFilterParams {
  status_filter?: string;
  indexability?: string;
  search?: string;
  sort_by?: string;
}

export function useSeoWorkspaceData(opts: {
  auditId: string | null;
  domain: string | null;
  engineMode: 'Core' | 'SEO Engine';
  section: SeoSectionId;
  urlFilters: UrlFilterParams;
}) {
  const { auditId, domain, engineMode, section, urlFilters } = opts;
  const hasAudit = Boolean(auditId);
  const isSeoEngine = engineMode === 'SEO Engine';

  const reportQuery = useQuery({
    queryKey: ['seo', 'report', auditId],
    queryFn: () => api.get<SeoReportPayload>(`/analyses/${auditId}/report`),
    enabled: hasAudit,
  });

  const coreFindingsQuery = useQuery({
    queryKey: ['seo', 'core-findings', auditId],
    queryFn: () => api.get<ForensicFinding[]>(`/analyses/${auditId}/findings`),
    enabled: hasAudit,
  });

  const engineOverviewQuery = useQuery({
    queryKey: ['seo', 'engine-overview', auditId],
    queryFn: () => api.get<SeoEngineOverview>(`/seo/audits/${auditId}`),
    enabled: hasAudit && isSeoEngine,
    retry: false,
  });

  const engineScoresQuery = useQuery({
    queryKey: ['seo', 'engine-scores', auditId],
    queryFn: () => api.get<SeoScorecard>(`/seo/audits/${auditId}/scores`),
    enabled: hasAudit && isSeoEngine,
    retry: false,
  });

  const engineFindingsQuery = useQuery({
    queryKey: ['seo', 'engine-findings', auditId],
    queryFn: () => api.get<SeoEngineFindingsResponse>(`/seo/audits/${auditId}/findings`),
    enabled: hasAudit && (isSeoEngine || section === 'issues'),
    retry: false,
  });

  const urlsQuery = useQuery({
    queryKey: ['seo', 'urls', auditId, urlFilters],
    queryFn: () =>
      api.get<SeoUrlsResponse>(`/seo/audits/${auditId}/urls`, {
        limit: 100,
        status_filter: urlFilters.status_filter || undefined,
        indexability: urlFilters.indexability || undefined,
        search: urlFilters.search || undefined,
        sort_by: urlFilters.sort_by || 'url',
      }),
    enabled: hasAudit && section === 'crawl',
    retry: false,
  });

  const linkGraphQuery = useQuery({
    queryKey: ['seo', 'link-graph', auditId],
    queryFn: () => api.get<LinkGraphPayload>(`/seo/orchestrator/audits/${auditId}/link-graph`),
    enabled: hasAudit && section === 'links',
    retry: false,
  });

  // One rank tracker: keyword rows and movement come from Position Tracking for the active project.
  const { project } = useActiveProject();
  const projectId = project?.project_id;
  const rankingsKey = ['projects', 'rankings', projectId ?? '', 30];
  const fetchRankings = () => api.get<RankingsPayload>(`/projects/${projectId}/rankings`, { days: 30 });
  const keywordsQuery = useQuery({
    queryKey: rankingsKey,
    queryFn: fetchRankings,
    enabled: hasAudit && section === 'keywords' && Boolean(projectId),
    retry: false,
    select: (d: RankingsPayload): TrackedKeywordItem[] =>
      d.rows.map((r) => ({
        keyword_id: `${r.keyword}|${r.country}`,
        domain: project?.primary_domain ?? '',
        keyword: r.keyword,
        target_url: r.url,
        current_position: r.position,
        previous_position: r.history.length > 1 ? (r.history[r.history.length - 2]?.position ?? null) : null,
        position_delta: r.change,
        search_volume: null,
        serp_features: r.features,
        last_checked_at: r.checked_at,
      })),
  });

  const keywordMovementQuery = useQuery({
    queryKey: rankingsKey,
    queryFn: fetchRankings,
    enabled: hasAudit && section === 'keywords' && Boolean(projectId),
    retry: false,
    select: (d: RankingsPayload): KeywordMovementSummary => ({
      total_tracked: d.summary.tracked,
      top_3_count: d.summary.distribution.top3,
      page_1_count: d.summary.distribution.top3 + d.summary.distribution.top10,
      improved_count: d.summary.improved,
      declined_count: d.summary.declined,
      ai_overview_count: d.summary.ai_overviews.present,
    }),
  });

  const externalAuthorityQuery = useQuery({
    queryKey: ['seo', 'external-authority', domain],
    queryFn: () =>
      api.get<ExternalAuthorityReport>('/external-authority/report', {
        domain: domain ?? '',
        period_days: 28,
      }),
    enabled: Boolean(domain) && section === 'backlinks',
    retry: false,
  });

  const connectorsQuery = useQuery({
    queryKey: ['seo', 'connectors'],
    queryFn: () => api.get<SeoConnectorStatus[]>('/seo/connectors'),
    enabled:
      hasAudit &&
      (section === 'overview' ||
        section === 'keywords' ||
        section === 'performance' ||
        section === 'indexation' ||
        section === 'backlinks'),
    retry: false,
  });

  const recommendationsQuery = useQuery({
    queryKey: ['seo', 'recommendations', auditId],
    queryFn: () => api.get<SeoRecommendationsResponse>(`/seo/audits/${auditId}/recommendations`),
    enabled: hasAudit && (section === 'issues' || isSeoEngine),
    retry: false,
  });

  const historyQuery = useQuery({
    queryKey: ['seo', 'history', auditId],
    queryFn: () => api.get<SeoHistoryResponse>(`/seo/audits/${auditId}/history`),
    enabled: hasAudit,
    retry: false,
  });

  const baselineId = historyQuery.data?.baseline_audit_id ?? null;
  const compareQuery = useQuery({
    queryKey: ['seo', 'compare', baselineId, auditId],
    queryFn: () => api.get<AuditComparePayload>(`/analyses/${baselineId}/compare/${auditId}`),
    enabled: hasAudit && Boolean(baselineId) && section === 'changes',
    retry: false,
  });

  return {
    reportQuery,
    coreFindingsQuery,
    engineOverviewQuery,
    engineScoresQuery,
    engineFindingsQuery,
    urlsQuery,
    linkGraphQuery,
    keywordsQuery,
    keywordMovementQuery,
    externalAuthorityQuery,
    connectorsQuery,
    recommendationsQuery,
    historyQuery,
    compareQuery,
  };
}

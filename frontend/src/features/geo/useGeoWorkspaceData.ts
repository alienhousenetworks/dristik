import { useQuery } from '@tanstack/react-query';
import { api } from '@/api/client';
import type { GeoSectionId } from './geoSections';
import type {
  GeoAlertsPayload,
  GeoAuditDetail,
  GeoAuditListResponse,
  GeoBundlePayload,
  GeoCitationsPayload,
  GeoCompetitorsPayload,
  GeoEntitiesPayload,
  GeoEvidencePayload,
  GeoFindingsPayload,
  GeoHistoryPayload,
  GeoPlatformsResponse,
  GeoPromptsResponse,
  GeoRecommendationsPayload,
  GeoResponsesPayload,
  GeoSchedulesPayload,
  GeoSourcesPayload,
  GeoVisibilityPayload,
} from './geoTypes';

/** Optional Core-report enrichment (on-page readiness signals from the main audit). */
export interface GeoCoreReportPayload {
  geo_readiness?: {
    llms_txt_status?: string;
    ai_crawler_access?: string;
    extractability_score?: number | null;
    schema_types?: string[];
  } | null;
  per_engine_geo?: {
    ai_bot_directives?: {
      robots_txt_status?: string;
      robots_measured?: boolean;
      gptbot_allowed?: boolean;
      perplexitybot_allowed?: boolean;
      claudebot_allowed?: boolean;
      google_extended_allowed?: boolean;
      llms_txt_found?: boolean;
      llms_txt_url?: string | null;
    } | null;
  } | null;
}

const has = (section: GeoSectionId, ids: GeoSectionId[]) => ids.includes(section);

export function useGeoAuditList() {
  return useQuery({
    queryKey: ['geo', 'audits'],
    queryFn: () => api.get<GeoAuditListResponse>('/geo/audits', { limit: 50 }),
    retry: false,
  });
}

/**
 * One query per Enterprise GEO endpoint, each enabled only for the sections that
 * read it (mirrors `useSeoWorkspaceData`). Observed and readiness data are fetched
 * from separate endpoints and never merged into a single number.
 */
export function useGeoWorkspaceData(opts: {
  auditId: string | null;
  domain: string | null;
  coreAnalysisId: string | null;
  section: GeoSectionId;
}) {
  const { auditId, domain, coreAnalysisId, section } = opts;
  const on = Boolean(auditId);
  const base = `/geo/audits/${auditId}`;

  const detailQuery = useQuery({
    queryKey: ['geo', 'detail', auditId],
    queryFn: () => api.get<GeoAuditDetail>(base),
    enabled: on,
    retry: false,
  });

  const evidenceQuery = useQuery({
    queryKey: ['geo', 'evidence', auditId],
    queryFn: () => api.get<GeoEvidencePayload>(`${base}/evidence`),
    enabled: on && has(section, ['readiness', 'content-influence']),
    retry: false,
  });

  const visibilityQuery = useQuery({
    queryKey: ['geo', 'visibility', auditId],
    queryFn: () => api.get<GeoVisibilityPayload>(`${base}/visibility`),
    enabled: on && has(section, ['overview', 'visibility']),
    retry: false,
  });

  const responsesQuery = useQuery({
    queryKey: ['geo', 'responses', auditId],
    queryFn: () => api.get<GeoResponsesPayload>(`${base}/responses`),
    // Always loaded: the AI status panel needs every run's exact error_message.
    enabled: on,
    retry: false,
  });

  const platformsQuery = useQuery({
    queryKey: ['geo', 'platforms', auditId],
    queryFn: () => api.get<GeoPlatformsResponse>(`${base}/platforms`),
    // Always loaded: the AI status panel shows per-platform AI status on every section.
    enabled: on,
    retry: false,
  });

  const promptsQuery = useQuery({
    queryKey: ['geo', 'prompts', auditId],
    queryFn: () => api.get<GeoPromptsResponse>(`${base}/prompts`),
    enabled: on && has(section, ['prompts', 'citation-gaps', 'visibility', 'share-of-voice']),
    retry: false,
  });

  const citationsQuery = useQuery({
    queryKey: ['geo', 'citations', auditId],
    queryFn: () => api.get<GeoCitationsPayload>(`${base}/citations`),
    enabled: on && has(section, ['citations', 'citation-gaps', 'content-influence', 'knowledge-graph']),
    retry: false,
  });

  const entitiesQuery = useQuery({
    queryKey: ['geo', 'entities', auditId],
    queryFn: () => api.get<GeoEntitiesPayload>(`${base}/entities`),
    enabled: on && has(section, ['entities', 'knowledge-graph']),
    retry: false,
  });

  const competitorsQuery = useQuery({
    queryKey: ['geo', 'competitors', auditId],
    queryFn: () => api.get<GeoCompetitorsPayload>(`${base}/competitors`),
    enabled: on && has(section, ['competitors', 'share-of-voice', 'sentiment']),
    retry: false,
  });

  const sourcesQuery = useQuery({
    queryKey: ['geo', 'sources', auditId],
    queryFn: () => api.get<GeoSourcesPayload>(`${base}/sources`),
    enabled: on && has(section, ['source-authority']),
    retry: false,
  });

  const bundleQuery = useQuery({
    queryKey: ['geo', 'bundle', auditId],
    queryFn: () => api.get<GeoBundlePayload>(`${base}/bundle`),
    enabled: on && has(section, ['crawler-access']),
    retry: false,
  });

  const recommendationsQuery = useQuery({
    queryKey: ['geo', 'recommendations', auditId],
    queryFn: () => api.get<GeoRecommendationsPayload>(`${base}/recommendations`),
    enabled: on && has(section, ['overview', 'recommendations']),
    retry: false,
  });

  const findingsQuery = useQuery({
    queryKey: ['geo', 'findings', auditId],
    queryFn: () => api.get<GeoFindingsPayload>(`${base}/findings`),
    enabled: on && has(section, ['recommendations']),
    retry: false,
  });

  const historyQuery = useQuery({
    queryKey: ['geo', 'history', domain],
    queryFn: () => api.get<GeoHistoryPayload>('/geo/monitoring/history', { domain: domain ?? '', limit: 30 }),
    enabled: Boolean(domain) && has(section, ['changes', 'history']),
    retry: false,
  });

  const alertsQuery = useQuery({
    queryKey: ['geo', 'alerts', domain],
    queryFn: () => api.get<GeoAlertsPayload>('/geo/monitoring/alerts', { domain: domain ?? '' }),
    enabled: Boolean(domain) && has(section, ['changes']),
    retry: false,
  });

  const schedulesQuery = useQuery({
    queryKey: ['geo', 'schedules', domain],
    queryFn: () => api.get<GeoSchedulesPayload>('/geo/monitoring/schedules', { domain: domain ?? '' }),
    enabled: Boolean(domain) && has(section, ['changes']),
    retry: false,
  });

  const coreReportQuery = useQuery({
    queryKey: ['geo', 'core-report', coreAnalysisId],
    queryFn: () => api.get<GeoCoreReportPayload>(`/analyses/${coreAnalysisId}/report`),
    enabled: Boolean(coreAnalysisId) && has(section, ['readiness', 'crawler-access']),
    retry: false,
  });

  return {
    detailQuery,
    evidenceQuery,
    visibilityQuery,
    responsesQuery,
    platformsQuery,
    promptsQuery,
    citationsQuery,
    entitiesQuery,
    competitorsQuery,
    sourcesQuery,
    bundleQuery,
    recommendationsQuery,
    findingsQuery,
    historyQuery,
    alertsQuery,
    schedulesQuery,
    coreReportQuery,
  };
}

export type GeoWorkspaceData = ReturnType<typeof useGeoWorkspaceData>;

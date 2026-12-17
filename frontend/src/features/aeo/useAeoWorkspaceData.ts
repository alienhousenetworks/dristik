import { useQuery } from '@tanstack/react-query';
import { api } from '@/api/client';
import type { ForensicFinding } from '@/components/drawers/FindingDetailContent';
import type { AeoSectionId } from './aeoSections';
import type {
  AeoAnalyticsPayload,
  AeoHistoryPayload,
  AeoIntelligencePayload,
  AeoRemediationsPayload,
  AeoReportPayload,
} from './aeoTypes';

export function useAeoWorkspaceData(opts: {
  auditId: string | null;
  section: AeoSectionId;
}) {
  const { auditId, section } = opts;
  const hasAudit = Boolean(auditId);

  const reportQuery = useQuery({
    queryKey: ['aeo', 'report', auditId],
    queryFn: () => api.get<AeoReportPayload>(`/analyses/${auditId}/report`),
    enabled: hasAudit,
  });

  const findingsQuery = useQuery({
    queryKey: ['aeo', 'findings', auditId],
    queryFn: () => api.get<ForensicFinding[]>(`/analyses/${auditId}/findings`),
    enabled: hasAudit,
  });

  const analyticsQuery = useQuery({
    queryKey: ['aeo', 'analytics', auditId],
    queryFn: () => api.get<AeoAnalyticsPayload>(`/reports/${auditId}/aeo-analytics`),
    enabled: hasAudit,
    retry: false,
  });

  const intelligenceQuery = useQuery({
    queryKey: ['aeo', 'intelligence', auditId],
    queryFn: () => api.get<AeoIntelligencePayload>(`/reports/${auditId}/aeo-intelligence`),
    enabled: hasAudit,
    retry: false,
  });

  const historyQuery = useQuery({
    queryKey: ['aeo', 'history', auditId],
    queryFn: () => api.get<AeoHistoryPayload>(`/reports/${auditId}/aeo-analytics/history`),
    enabled: hasAudit && (section === 'overview' || section === 'history'),
    retry: false,
  });

  const remediationsQuery = useQuery({
    queryKey: ['aeo', 'remediations', auditId],
    queryFn: () => api.get<AeoRemediationsPayload>(`/reports/${auditId}/aeo-remediations`),
    enabled: hasAudit && section === 'recommendations',
    retry: false,
  });

  return {
    reportQuery,
    findingsQuery,
    analyticsQuery,
    intelligenceQuery,
    historyQuery,
    remediationsQuery,
  };
}

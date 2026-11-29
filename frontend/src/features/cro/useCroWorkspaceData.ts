import { useQuery } from '@tanstack/react-query';
import { api } from '@/api/client';
import type { ForensicFinding } from '@/components/drawers/FindingDetailContent';
import type { CroSectionId } from './croSections';
import type {
  CroAuditListItem,
  CroConnectorItem,
  CroExperimentItem,
  CroRemediationTask,
  CroReportPayload,
} from './croTypes';

export function useCroWorkspaceData(opts: {
  auditId: string | null;
  domain: string | null;
  section: CroSectionId;
}) {
  const { auditId, domain, section } = opts;
  const hasAudit = Boolean(auditId);

  const reportQuery = useQuery({
    queryKey: ['cro', 'report', auditId],
    queryFn: () => api.get<CroReportPayload>(`/analyses/${auditId}/report`),
    enabled: hasAudit,
  });

  const findingsQuery = useQuery({
    queryKey: ['cro', 'findings', auditId],
    queryFn: () => api.get<ForensicFinding[]>(`/analyses/${auditId}/findings`),
    enabled: hasAudit,
  });

  const connectorsQuery = useQuery({
    queryKey: ['cro', 'analytics-connectors'],
    queryFn: () =>
      api.get<{ connectors?: CroConnectorItem[]; items?: CroConnectorItem[] }>(
        '/cro/analytics/connectors',
      ),
    enabled: hasAudit && (section === 'overview' || section === 'behavioural' || section === 'funnels'),
    retry: false,
  });

  const funnelsQuery = useQuery({
    queryKey: ['cro', 'analytics-funnels', auditId],
    queryFn: () =>
      api.get<{ items?: Array<Record<string, unknown>> }>('/cro/analytics/funnels', {
        audit_id: auditId ?? undefined,
      }),
    enabled: hasAudit && section === 'funnels',
    retry: false,
  });

  const eventsQuery = useQuery({
    queryKey: ['cro', 'analytics-events', auditId],
    queryFn: () =>
      api.get<{ items?: Array<Record<string, unknown>> }>('/cro/analytics/events', {
        audit_id: auditId ?? undefined,
      }),
    enabled: hasAudit && section === 'behavioural',
    retry: false,
  });

  const experimentsQuery = useQuery({
    queryKey: ['cro', 'experiments', auditId],
    queryFn: () =>
      api.get<{ items?: CroExperimentItem[] }>('/cro/experiments', {
        audit_id: auditId ?? undefined,
      }),
    enabled: hasAudit && (section === 'overview' || section === 'experiments'),
    retry: false,
  });

  const tasksQuery = useQuery({
    queryKey: ['cro', 'remediation-tasks', auditId],
    queryFn: () =>
      api.get<{ items?: CroRemediationTask[] }>('/cro/remediation/tasks', {
        audit_id: auditId ?? undefined,
      }),
    enabled: hasAudit && section === 'recommendations',
    retry: false,
  });

  const croAuditsQuery = useQuery({
    queryKey: ['cro', 'audits-list', domain],
    queryFn: () =>
      api.get<{ items?: CroAuditListItem[] }>('/cro/audits', {
        domain: domain ?? undefined,
        limit: 30,
      }),
    enabled: hasAudit && (section === 'history' || section === 'exports' || section === 'benchmarks'),
    retry: false,
  });

  return {
    reportQuery,
    findingsQuery,
    connectorsQuery,
    funnelsQuery,
    eventsQuery,
    experimentsQuery,
    tasksQuery,
    croAuditsQuery,
  };
}

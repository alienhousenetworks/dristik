import { useCallback, useEffect, useMemo } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useAnalysesList, type AnalysesRefetchInterval, type AnalysisSummary } from '@/features/dashboard/api';
import { useUiStore } from '@/stores/uiStore';

/**
 * Single source of truth for the active audit across all workspace views.
 * Priority: explicitId (route param) -> ?audit= query param -> persisted uiStore.context.auditId -> latest completed -> first audit.
 *
 * A requested audit (route or query) that is not in the list resolves to no summary, never to a
 * different audit. The persisted id counts only while it is in this project's list: it may be the
 * last project's, or another account's.
 */
export function useActiveAudit(explicitId?: string | null, limit = 50, options?: { refetchInterval?: AnalysesRefetchInterval }) {
  const [params, setParams] = useSearchParams();
  const queryAuditId = params.get('audit');
  const storedAuditId = useUiStore((s) => s.context.auditId);
  const selectAuditInStore = useUiStore((s) => s.selectAudit);

  const analysesQuery = useAnalysesList(limit, options);
  const analyses = useMemo(() => analysesQuery.data ?? [], [analysesQuery.data]);

  const resolvedAudit: AnalysisSummary | null = useMemo(() => {
    if (analyses.length === 0) return null;
    const requestedId = explicitId || queryAuditId;
    if (requestedId) return analyses.find((a) => a.analysis_id === requestedId) ?? null;
    if (storedAuditId) {
      const hit = analyses.find((a) => a.analysis_id === storedAuditId);
      if (hit) return hit;
    }
    return (
      analyses.find((a) => String(a.status).toLowerCase() === 'completed') ??
      analyses[0] ??
      null
    );
  }, [analyses, explicitId, queryAuditId, storedAuditId]);

  const auditId = explicitId || queryAuditId || resolvedAudit?.analysis_id || null;

  useEffect(() => {
    if (!resolvedAudit) return;
    if (
      storedAuditId !== resolvedAudit.analysis_id ||
      useUiStore.getState().context.domain !== resolvedAudit.domain ||
      useUiStore.getState().context.auditStatus !== String(resolvedAudit.status)
    ) {
      selectAuditInStore({
        analysis_id: resolvedAudit.analysis_id,
        domain: resolvedAudit.domain,
        status: String(resolvedAudit.status),
      });
    }
  }, [resolvedAudit, storedAuditId, selectAuditInStore]);

  const setActiveAuditId = useCallback(
    (nextId: string) => {
      const target = analyses.find((a) => a.analysis_id === nextId);
      if (target) {
        selectAuditInStore({
          analysis_id: target.analysis_id,
          domain: target.domain,
          status: String(target.status),
        });
      } else {
        useUiStore.getState().setContext({ auditId: nextId });
      }
      if (params.has('audit')) {
        const next = new URLSearchParams(params);
        next.set('audit', nextId);
        setParams(next, { replace: true });
      }
    },
    [analyses, params, selectAuditInStore, setParams],
  );

  return {
    auditId,
    audit: resolvedAudit,
    analyses,
    analysesQuery,
    isLoading: analysesQuery.isLoading,
    error: analysesQuery.error,
    setActiveAuditId,
  };
}

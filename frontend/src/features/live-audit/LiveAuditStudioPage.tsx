import { useEffect, useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { api } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { DeleteAuditButton } from '@/features/audits/DeleteAuditButton';
import { useLiveAuditStore } from '@/stores/liveAuditStore';
import { useUiStore } from '@/stores/uiStore';
import { useLiveAuditSession } from './hooks/useLiveAuditSession';
import { PipelineStageLadder } from './components/PipelineStageLadder';
import { LiveExecutionConsole } from './components/LiveExecutionConsole';
import { LiveWebsiteInspector } from './components/LiveWebsiteInspector';
import { LiveEvidenceInspector } from './components/LiveEvidenceInspector';

export function LiveAuditStudioPage() {
  const { id } = useParams<{ id: string }>();
  const [selectedFindingId, setSelectedFindingId] = useState<string | null>(null);
  const setContext = useUiStore((s) => s.setContext);
  const connectionStatus = useLiveAuditStore((s) => s.connectionStatus);
  const liveStatus = useLiveAuditStore((s) => s.executionStatus);
  const selectPageManually = useLiveAuditStore((s) => s.selectPageManually);

  const { statusQuery, findingsQuery } = useLiveAuditSession(id);

  const pauseMutation = useMutation({
    mutationFn: () => api.post(`/analyses/${id}/pause`),
    onSuccess: () => void statusQuery.refetch(),
  });
  const resumeMutation = useMutation({
    mutationFn: () => api.post(`/analyses/${id}/resume`),
    onSuccess: () => void statusQuery.refetch(),
  });

  useEffect(() => {
    if (id && statusQuery.data) {
      setContext({
        auditId: id,
        domain: statusQuery.data.website_url ?? null,
        auditStatus: liveStatus ?? statusQuery.data.status ?? null,
      });
    }
  }, [id, statusQuery.data, liveStatus, setContext]);

  if (statusQuery.isLoading) return <LoadingSkeleton rows={6} />;
  if (statusQuery.error) {
    return <ErrorState error={statusQuery.error} onRetry={() => void statusQuery.refetch()} />;
  }

  const effectiveStatus = liveStatus ?? statusQuery.data?.status ?? null;
  const findings = findingsQuery.data ?? [];

  return (
    <div className="space-y-4">
      <PageHeader
        title={`Live Audit Studio · ${statusQuery.data?.website_url ?? id}`}
        description="Synchronized three-panel execution console, Playwright visual inspector, and live evidence."
        actions={
          <>
            {effectiveStatus && !['completed', 'failed', 'paused'].includes(String(effectiveStatus).toLowerCase()) ? (
              <button
                type="button"
                disabled={pauseMutation.isPending}
                onClick={() => pauseMutation.mutate()}
                className="rounded-control border border-line-subtle bg-surface px-3 py-1.5 text-[12px] font-medium text-ink-secondary hover:bg-elevated disabled:opacity-50"
              >
                {pauseMutation.isPending ? 'Pausing…' : 'Pause'}
              </button>
            ) : null}
            {String(effectiveStatus ?? '').toLowerCase() === 'paused' ? (
              <button
                type="button"
                disabled={resumeMutation.isPending}
                onClick={() => resumeMutation.mutate()}
                className="rounded-control border border-accent bg-accent-soft px-3 py-1.5 text-[12px] font-medium text-accent hover:bg-elevated disabled:opacity-50"
              >
                {resumeMutation.isPending ? 'Resuming…' : 'Resume'}
              </button>
            ) : null}
            <Link
              to={`/audits/${id}/overview`}
              className="rounded-control border border-line-subtle bg-surface px-3 py-1.5 text-[12px] font-medium text-ink-primary hover:bg-elevated"
            >
              Audit Overview
            </Link>
            <Link
              to={`/reports/${id}`}
              className="rounded-control bg-accent px-3 py-1.5 text-[12px] font-medium text-white hover:bg-accent-hover"
            >
              Open Report
            </Link>
            {id ? (
              <DeleteAuditButton
                analysisId={id}
                label={statusQuery.data?.website_url || id}
                redirectTo="/audits"
              />
            ) : null}
          </>
        }
      />

      {statusQuery.data?.error ? (
        <div
          role="alert"
          className="rounded-card border border-[var(--sev-critical)]/30 bg-[var(--sev-critical-bg)] px-4 py-3 font-mono text-[12px] text-[var(--sev-critical)]"
        >
          Execution error: {statusQuery.data.error}
        </div>
      ) : null}

      <PipelineStageLadder
        status={effectiveStatus}
        progress={statusQuery.data?.progress_percentage}
        connectionStatus={connectionStatus}
      />

      <div className="grid grid-cols-1 gap-4 lg:h-[calc(100vh-250px)] lg:min-h-[560px] lg:grid-cols-12">
        <div className="min-h-0 lg:col-span-4">
          <LiveExecutionConsole
            onSelectEvent={(ev) => {
              if (ev.page_hash) selectPageManually(ev.page_hash);
              if (ev.finding_id) setSelectedFindingId(ev.finding_id);
            }}
          />
        </div>
        <div className="min-h-0 lg:col-span-5">
          {id ? (
            <LiveWebsiteInspector
              analysisId={id}
              findings={findings}
              selectedFindingId={selectedFindingId}
              onSelectFinding={(fid) => setSelectedFindingId(fid)}
            />
          ) : null}
        </div>
        <div className="min-h-0 lg:col-span-3">
          <LiveEvidenceInspector
            findings={findings}
            selectedFindingId={selectedFindingId}
            onSelectFinding={(fid) => {
              setSelectedFindingId(fid);
              const match = findings.find((f) => (f.finding_id ?? f.id) === fid);
              if (match?.visual_anchor?.page_hash) {
                selectPageManually(match.visual_anchor.page_hash);
              }
            }}
          />
        </div>
      </div>
    </div>
  );
}

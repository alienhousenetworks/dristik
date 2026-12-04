import { useEffect, useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { ExternalLink, Globe, Pause, Play, Radio, Square } from 'lucide-react';
import { api } from '@/api/client';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { DeleteAuditButton } from '@/features/audits/DeleteAuditButton';
import { useLiveAuditStore } from '@/stores/liveAuditStore';
import { useUiStore } from '@/stores/uiStore';
import { cn } from '@/lib/cn';
import { useLiveAuditSession } from './hooks/useLiveAuditSession';
import { PipelineStageLadder } from './components/PipelineStageLadder';
import { AgentManagerPanel } from './components/AgentManagerPanel';
import { ExecutionTracePanel } from './components/ExecutionTracePanel';
import { LiveWebsiteInspector } from './components/LiveWebsiteInspector';
import { LiveEvidenceInspector } from './components/LiveEvidenceInspector';
import { ExecutionTerminalDock } from './components/ExecutionTerminalDock';

export function LiveAuditStudioPage() {
  const { id } = useParams<{ id: string }>();
  const [selectedFindingId, setSelectedFindingId] = useState<string | null>(null);
  const setContext = useUiStore((s) => s.setContext);
  const connectionStatus = useLiveAuditStore((s) => s.connectionStatus);
  const liveStatus = useLiveAuditStore((s) => s.executionStatus);
  const capturedPagesCount = useLiveAuditStore((s) => Object.keys(s.capturedPages).length);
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
  const stopMutation = useMutation({
    mutationFn: () => api.post(`/analyses/${id}/stop`),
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
  const normalizedStatus = String(effectiveStatus ?? '').toLowerCase();
  const isTerminal = ['completed', 'failed', 'stopped', 'cancelled'].includes(normalizedStatus);
  const isPaused = normalizedStatus === 'paused';
  const findings = findingsQuery.data ?? [];
  const websiteUrl = statusQuery.data?.website_url ?? '';

  const handleSelectFinding = (fid: string) => {
    setSelectedFindingId(fid);
    const match = findings.find((f) => (f.finding_id ?? f.id) === fid);
    if (match?.visual_anchor?.page_hash) {
      selectPageManually(match.visual_anchor.page_hash);
    }
  };

  return (
    <div className="space-y-3">
      {/* Top Execution Header */}
      <header className="flex flex-wrap items-center justify-between gap-3 rounded-card border border-line-subtle bg-surface px-4 py-3">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <h1 className="truncate text-[16px] font-semibold text-ink-primary">
              {websiteUrl || id} Audit
            </h1>
            {websiteUrl ? (
              <a
                href={websiteUrl.startsWith('http') ? websiteUrl : `https://${websiteUrl}`}
                target="_blank"
                rel="noreferrer"
                className="text-ink-muted hover:text-accent"
                title="Open audited website"
              >
                <ExternalLink className="h-3.5 w-3.5" />
              </a>
            ) : null}
          </div>
          <p className="mt-0.5 font-mono text-[11px] text-ink-muted">
            Audit ID: {id}
            {statusQuery.data?.current_step ? ` · ${statusQuery.data.current_step}` : ''}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1.5 rounded-control border border-line-subtle bg-canvas px-2.5 py-1 font-mono text-[10.5px] text-ink-secondary">
            <Radio
              className={cn(
                'h-3 w-3',
                connectionStatus === 'connected'
                  ? 'text-[var(--status-ok)]'
                  : connectionStatus === 'reconnecting'
                    ? 'text-[var(--status-degraded)]'
                    : 'text-ink-muted',
              )}
            />
            SSE {connectionStatus.toUpperCase()}
          </span>

          <span className="inline-flex items-center gap-1.5 rounded-control border border-line-subtle bg-canvas px-2.5 py-1 font-mono text-[10.5px] text-ink-secondary">
            <Globe
              className={cn(
                'h-3 w-3',
                capturedPagesCount > 0 ? 'text-[var(--status-ok)]' : 'text-ink-muted',
              )}
            />
            {capturedPagesCount > 0 ? `BROWSER LIVE (${capturedPagesCount})` : 'BROWSER IDLE'}
          </span>

          {!isTerminal && !isPaused ? (
            <button
              type="button"
              disabled={pauseMutation.isPending}
              onClick={() => pauseMutation.mutate()}
              className="inline-flex items-center gap-1.5 rounded-control border border-line-subtle bg-elevated px-3 py-1.5 text-[12px] font-medium text-ink-primary hover:bg-canvas disabled:opacity-50"
            >
              <Pause className="h-3.5 w-3.5" />
              {pauseMutation.isPending ? 'Pausing…' : 'Pause'}
            </button>
          ) : null}

          {isPaused ? (
            <button
              type="button"
              disabled={resumeMutation.isPending}
              onClick={() => resumeMutation.mutate()}
              className="inline-flex items-center gap-1.5 rounded-control border border-accent bg-accent-soft px-3 py-1.5 text-[12px] font-medium text-accent hover:bg-elevated disabled:opacity-50"
            >
              <Play className="h-3.5 w-3.5" />
              {resumeMutation.isPending ? 'Resuming…' : 'Resume'}
            </button>
          ) : null}

          {!isTerminal ? (
            <button
              type="button"
              disabled={stopMutation.isPending}
              onClick={() => stopMutation.mutate()}
              className="inline-flex items-center gap-1.5 rounded-control border border-[var(--sev-critical)]/40 bg-[var(--sev-critical-bg)] px-3 py-1.5 text-[12px] font-medium text-[var(--sev-critical)] hover:opacity-90 disabled:opacity-50"
            >
              <Square className="h-3 w-3 fill-current" />
              {stopMutation.isPending ? 'Stopping…' : 'Stop'}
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
              label={websiteUrl || id}
              redirectTo="/audits"
            />
          ) : null}
        </div>
      </header>

      {statusQuery.data?.error ? (
        <div
          role="alert"
          className="rounded-card border border-[var(--sev-critical)]/30 bg-[var(--sev-critical-bg)] px-4 py-2.5 font-mono text-[12px] text-[var(--sev-critical)]"
        >
          Execution error: {statusQuery.data.error}
        </div>
      ) : null}

      {/* Horizontal 9-Phase Execution Pipeline */}
      <PipelineStageLadder
        status={effectiveStatus}
        progress={statusQuery.data?.progress_percentage}
        connectionStatus={connectionStatus}
      />

      {/* 3-Column Command Center Workspace */}
      <div className="grid grid-cols-1 gap-3 lg:h-[calc(100vh-360px)] lg:min-h-[480px] lg:grid-cols-12">
        <div className="min-h-0 lg:col-span-3">
          <AgentManagerPanel />
        </div>

        <div className="min-h-0 lg:col-span-4">
          <ExecutionTracePanel
            findings={findings}
            onSelectFinding={handleSelectFinding}
          />
        </div>

        <div className="flex min-h-0 flex-col gap-3 lg:col-span-5">
          <div className="min-h-0 flex-[3]">
            {id ? (
              <LiveWebsiteInspector
                analysisId={id}
                findings={findings}
                selectedFindingId={selectedFindingId}
                onSelectFinding={handleSelectFinding}
              />
            ) : null}
          </div>
          <div className="min-h-0 flex-[2]">
            <LiveEvidenceInspector
              findings={findings}
              selectedFindingId={selectedFindingId}
              onSelectFinding={handleSelectFinding}
            />
          </div>
        </div>
      </div>

      {/* Bottom Collapsible Execution Terminal */}
      <ExecutionTerminalDock
        onJumpToEvent={(ev) => {
          if (ev.page_hash) selectPageManually(ev.page_hash);
          if (ev.finding_id) handleSelectFinding(ev.finding_id);
        }}
      />
    </div>
  );
}

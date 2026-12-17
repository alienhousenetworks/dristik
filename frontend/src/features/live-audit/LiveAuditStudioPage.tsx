import { useEffect, useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { Link } from '@/lib/projectRouting';
import { Activity, Cpu, ExternalLink, Globe, Layers, Pause, Play, Radio, Square, Users } from 'lucide-react';
import { api } from '@/api/client';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { DeleteAuditButton } from '@/features/audits/DeleteAuditButton';
import { useLiveAuditStore } from '@/stores/liveAuditStore';
import { useUiStore } from '@/stores/uiStore';
import { cn } from '@/lib/cn';
import { useLiveAuditSession } from './hooks/useLiveAuditSession';
import { PipelineStageLadder } from './components/PipelineStageLadder';
import { PhaseExecutionTree } from './components/PhaseExecutionTree';
import { LLMCallInspector } from './components/LLMCallInspector';
import { AgentManagerPanel } from './components/AgentManagerPanel';
import { ExecutionTracePanel } from './components/ExecutionTracePanel';
import { LiveWebsiteInspector } from './components/LiveWebsiteInspector';
import { LiveEvidenceInspector } from './components/LiveEvidenceInspector';
import { ExecutionTerminalDock } from './components/ExecutionTerminalDock';

export function LiveAuditStudioPage() {
  const { id } = useParams<{ id: string }>();
  const [selectedFindingId, setSelectedFindingId] = useState<string | null>(null);
  const [leftTab, setLeftTab] = useState<'phases' | 'agents'>('phases');
  const [rightTab, setRightTab] = useState<'llm' | 'website' | 'trace' | 'evidence'>('llm');
  const setContext = useUiStore((s) => s.setContext);
  const connectionStatus = useLiveAuditStore((s) => s.connectionStatus);
  const liveStatus = useLiveAuditStore((s) => s.executionStatus);
  const capturedPagesCount = useLiveAuditStore((s) => Object.keys(s.capturedPages).length);
  const llmCallCount = useLiveAuditStore((s) => s.llmCallOrder.length);
  const phases = useLiveAuditStore((s) => s.phases);
  const phaseOrder = useLiveAuditStore((s) => s.phaseOrder);
  const selectPageManually = useLiveAuditStore((s) => s.selectPageManually);
  const setActiveHighlight = useLiveAuditStore((s) => s.setActiveHighlight);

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

          <Link
            to={`/execution/${id}/canvas`}
            className="rounded-control border border-line-subtle bg-elevated px-3 py-1.5 text-[12px] font-medium text-ink-primary hover:bg-canvas"
          >
            Pipeline Canvas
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

      {pauseMutation.error || resumeMutation.error || stopMutation.error ? (
        <ErrorState error={pauseMutation.error ?? resumeMutation.error ?? stopMutation.error} />
      ) : null}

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

      {/* Antigravity-Style 2-Area Execution Workspace */}
      <div className="grid grid-cols-1 gap-3 lg:h-[calc(100vh-340px)] lg:min-h-[540px] lg:grid-cols-12">
        {/* Left: Phase Execution Tree / Agent Manager */}
        <div className="flex min-h-0 flex-col gap-2 lg:col-span-4">
          <div className="flex items-center justify-between rounded-control border border-line-subtle bg-surface px-2 py-1.5">
            <div className="inline-flex gap-1">
              <button
                type="button"
                onClick={() => setLeftTab('phases')}
                className={cn(
                  'inline-flex items-center gap-1.5 rounded px-2.5 py-1 text-[11.5px] font-medium',
                  leftTab === 'phases' ? 'bg-accent text-white' : 'text-ink-secondary hover:text-ink-primary',
                )}
              >
                <Layers className="h-3.5 w-3.5" />
                Phases ({phaseOrder.length})
              </button>
              <button
                type="button"
                onClick={() => setLeftTab('agents')}
                className={cn(
                  'inline-flex items-center gap-1.5 rounded px-2.5 py-1 text-[11.5px] font-medium',
                  leftTab === 'agents' ? 'bg-accent text-white' : 'text-ink-secondary hover:text-ink-primary',
                )}
              >
                <Users className="h-3.5 w-3.5" />
                Agents
              </button>
            </div>
            <span className="font-mono text-[10.5px] text-ink-muted">
              {phaseOrder.filter((pid) => phases[pid]?.status === 'completed').length} done
            </span>
          </div>

          <div className="min-h-0 flex-1">
            {leftTab === 'phases' ? (
              <PhaseExecutionTree
                onSelectCall={() => setRightTab('llm')}
                onInspectPage={(pageUrl, label) => {
                  setActiveHighlight({ pageUrl, label, selector: 'main, h1, header', color: '#3b82f6' });
                  setRightTab('website');
                }}
              />
            ) : (
              <AgentManagerPanel />
            )}
          </div>
        </div>

        {/* Right: Switchable LLM Inspector | Live Website Iframe | Execution Trace | Evidence */}
        <div className="flex min-h-0 flex-col gap-2 lg:col-span-8">
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-control border border-line-subtle bg-surface px-2 py-1.5">
            <div className="inline-flex flex-wrap gap-1">
              <button
                type="button"
                onClick={() => setRightTab('llm')}
                className={cn(
                  'inline-flex items-center gap-1.5 rounded px-2.5 py-1 text-[11.5px] font-medium',
                  rightTab === 'llm' ? 'bg-accent text-white' : 'text-ink-secondary hover:text-ink-primary',
                )}
              >
                <Cpu className="h-3.5 w-3.5" />
                LLM Inspector ({llmCallCount})
              </button>
              <button
                type="button"
                onClick={() => setRightTab('website')}
                className={cn(
                  'inline-flex items-center gap-1.5 rounded px-2.5 py-1 text-[11.5px] font-medium',
                  rightTab === 'website' ? 'bg-accent text-white' : 'text-ink-secondary hover:text-ink-primary',
                )}
              >
                <Globe className="h-3.5 w-3.5" />
                Live Website
              </button>
              <button
                type="button"
                onClick={() => setRightTab('trace')}
                className={cn(
                  'inline-flex items-center gap-1.5 rounded px-2.5 py-1 text-[11.5px] font-medium',
                  rightTab === 'trace' ? 'bg-accent text-white' : 'text-ink-secondary hover:text-ink-primary',
                )}
              >
                <Activity className="h-3.5 w-3.5" />
                Event Trace
              </button>
              <button
                type="button"
                onClick={() => setRightTab('evidence')}
                className={cn(
                  'inline-flex items-center gap-1.5 rounded px-2.5 py-1 text-[11.5px] font-medium',
                  rightTab === 'evidence' ? 'bg-accent text-white' : 'text-ink-secondary hover:text-ink-primary',
                )}
              >
                Findings ({findings.length})
              </button>
            </div>
          </div>

          <div className="min-h-0 flex-1">
            {rightTab === 'llm' ? (
              <LLMCallInspector />
            ) : rightTab === 'website' && id ? (
              <LiveWebsiteInspector
                analysisId={id}
                websiteUrl={websiteUrl}
                findings={findings}
                selectedFindingId={selectedFindingId}
                onSelectFinding={handleSelectFinding}
              />
            ) : rightTab === 'trace' ? (
              <ExecutionTracePanel
                findings={findings}
                onSelectFinding={handleSelectFinding}
              />
            ) : (
              <LiveEvidenceInspector
                auditId={id}
                findings={findings}
                selectedFindingId={selectedFindingId}
                onSelectFinding={handleSelectFinding}
              />
            )}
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

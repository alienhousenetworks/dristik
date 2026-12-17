import { useCallback, useEffect, useMemo, useState } from 'react';
import { useParams } from 'react-router-dom';
import { AlertTriangle, ChevronDown, ChevronRight, ChevronUp, Eye, Radio, Terminal, Workflow, X } from 'lucide-react';
import { ApiError } from '@/api/client';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { Link } from '@/lib/projectRouting';
import { useActiveAudit } from '@/lib/useActiveAudit';
import { cn } from '@/lib/cn';
import { isCanvasLive, useCanvas, useRunTarget, useTrace, type CanvasPayload, type RunTarget, type TraceEvent } from './api';
import { CanvasGraph, type CanvasActions, type Level, type Selection } from './CanvasGraph';
import { Inspector, TerminalView } from './Inspector';
import { TONE_COLOR, shortAgentId, toTerminalLines } from './format';

function errorText(err: unknown): string {
  if (err instanceof ApiError) return err.detail;
  if (err instanceof Error) return err.message;
  return String(err);
}

function targetKey(t: RunTarget): string {
  return t.kind === 'plan' ? `plan:${t.id}:${t.mode}` : `${t.kind}:${t.id}`;
}

function jobLabel(job: string, data: CanvasPayload): string {
  const [kind, ...rest] = job.split(':');
  const target = rest.join(':');
  if (kind === 'node') return `step “${data.graph.nodes[target]?.title ?? target}”`;
  if (kind === 'agent') return `agent “${data.agents[target]?.agent_name ?? target}”`;
  if (kind === 'section') return `phase “${data.graph.sections.find((s) => s.section_id === target)?.title ?? target}”`;
  if (kind === 'plan') {
    const [mode, nodeId = ''] = target.split(':');
    return `${mode === 'upstream' ? 'run up to' : 'run from'} “${data.graph.nodes[nodeId]?.title ?? nodeId}”`;
  }
  return job;
}

export function PipelineCanvasPage() {
  const { id: routeId } = useParams<{ id: string }>();
  const { auditId, isLoading: auditsLoading } = useActiveAudit(routeId ?? null);
  const canvas = useCanvas(auditId);
  const data = canvas.data;
  const live = isCanvasLive(data);

  const [level, setLevel] = useState<Level>({ kind: 'phases' });
  const [selection, setSelection] = useState<Selection>(null);
  const [pendingKey, setPendingKey] = useState<string | null>(null);
  const [runError, setRunError] = useState<string | null>(null);
  const [dockOpen, setDockOpen] = useState(true);

  useEffect(() => {
    setLevel({ kind: 'phases' });
    setSelection(null);
  }, [auditId]);

  const { events: globalEvents } = useTrace(auditId, {}, live, 500);
  const run = useRunTarget(auditId);

  const fire = useCallback(
    (target: RunTarget) => {
      setRunError(null);
      setPendingKey(targetKey(target));
      run.mutate(target, {
        onError: (err) => setRunError(errorText(err)),
        onSettled: () => setPendingKey(null),
      });
    },
    [run],
  );

  const handleSelect = useCallback(
    (sel: Selection) => {
      setSelection(sel);
      if (!sel || !data) return;
      // Bring the selected item onto the canvas when it lives on another level.
      if (level.kind === 'waves' && (sel.kind === 'agent' || sel.kind === 'phase')) return;
      if (sel.kind === 'agent') {
        const nodeId = data.agents[sel.id]?.node_id;
        if (nodeId && !(level.kind === 'step' && level.nodeId === nodeId)) setLevel({ kind: 'step', nodeId });
      } else if (sel.kind === 'step') {
        const sectionId = data.graph.nodes[sel.id]?.section_id;
        if (sectionId && !(level.kind === 'phase' && level.sectionId === sectionId) && !(level.kind === 'step' && level.nodeId === sel.id)) {
          setLevel({ kind: 'phase', sectionId });
        }
      }
    },
    [data, level],
  );

  const actions: CanvasActions = useMemo(
    () => ({
      canExecute: Boolean(data?.can_execute),
      pendingKey,
      onSelect: handleSelect,
      onOpen: (next) => {
        setLevel(next);
        if (next.kind === 'phase') setSelection({ kind: 'phase', id: next.sectionId });
        if (next.kind === 'step') setSelection({ kind: 'step', id: next.nodeId });
      },
      onRun: (kind, id) => fire({ kind, id } as RunTarget),
      onRunPlan: (id, mode) => fire({ kind: 'plan', id, mode }),
    }),
    [data?.can_execute, pendingKey, handleSelect, fire],
  );

  const terminalLines = useMemo(
    () =>
      toTerminalLines(globalEvents as TraceEvent[], (e) =>
        e.agent_id ? shortAgentId(e.agent_id) : (data?.graph.nodes[e.node_id ?? '']?.title ?? e.node_id ?? 'pipeline'),
      ),
    [globalEvents, data],
  );

  if (auditsLoading || (canvas.isLoading && auditId)) return <LoadingSkeleton rows={8} />;
  if (!auditId) {
    return (
      <EmptyState
        title="No audit selected"
        description="Pick an audit in the selector above, or start a new audit, to see its pipeline."
      />
    );
  }
  if (canvas.error || !data) return <ErrorState error={canvas.error} onRetry={() => void canvas.refetch()} />;

  const section = level.kind === 'phase' ? data.graph.sections.find((s) => s.section_id === level.sectionId) : undefined;
  const stepNode = level.kind === 'step' ? data.graph.nodes[level.nodeId] : undefined;
  const stepSection = stepNode ? data.graph.sections.find((s) => s.section_id === stepNode.section_id) : undefined;
  const jobs = data.graph.jobs;
  const lastFailed = jobs.last_result && !jobs.last_result.success ? jobs.last_result : null;

  return (
    <div className="flex h-[calc(100vh-112px)] min-h-[640px] flex-col gap-2">
      {/* Header */}
      <header className="flex flex-wrap items-center justify-between gap-3 rounded-card border border-line-subtle bg-surface px-4 py-2.5">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <Workflow className="h-4 w-4 text-accent" />
            <h1 className="text-[15px] font-semibold text-ink-primary">Pipeline Canvas</h1>
            <span className="truncate text-[13px] text-ink-secondary">· {data.website_url}</span>
          </div>
          <p className="mt-0.5 font-mono text-[10.5px] text-ink-muted">
            {data.graph.sections.length} phases · {data.graph.total_nodes} steps · {data.total_agents} agents in {data.total_waves} waves · {data.total_workers ?? 0} workers · audit {data.analysis_id}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-2 rounded-control border border-line-subtle bg-canvas px-2.5 py-1">
            <div className="h-1.5 w-28 overflow-hidden rounded-full bg-elevated">
              <div className="h-full rounded-full bg-[var(--status-ok)] transition-all" style={{ width: `${data.graph.progress_percentage}%` }} />
            </div>
            <span className="font-mono text-[10.5px] text-ink-secondary">
              {data.graph.completed_nodes}/{data.graph.total_nodes} steps
            </span>
          </div>
          <span className="inline-flex items-center gap-1.5 rounded-control border border-line-subtle bg-canvas px-2.5 py-1 font-mono text-[10.5px] text-ink-secondary">
            <Radio className={cn('h-3 w-3', live ? 'animate-pulse text-[var(--status-info)]' : 'text-ink-muted')} />
            {live ? 'LIVE' : 'IDLE'} · {String(data.run_status).toUpperCase()}
          </span>
          {!data.can_execute ? (
            <span className="inline-flex items-center gap-1 rounded-control border border-line-subtle bg-canvas px-2.5 py-1 text-[11px] text-ink-secondary" title="Running steps needs the mission:create permission">
              <Eye className="h-3 w-3" /> View only
            </span>
          ) : null}
          <Link to={`/execution/${data.analysis_id}`} className="rounded-control border border-line-subtle bg-elevated px-2.5 py-1 text-[11.5px] text-ink-primary hover:border-accent">
            Live Audit Studio
          </Link>
        </div>
      </header>

      {/* Jobs + errors */}
      {jobs.active || jobs.queued.length || jobs.full_run_active ? (
        <div className="flex items-center gap-2 rounded-control border border-[var(--status-info)] bg-status-info-bg px-3 py-1.5 text-[12px] text-ink-primary">
          <Radio className="h-3.5 w-3.5 animate-pulse text-[var(--status-info)]" />
          {jobs.full_run_active ? 'A full pipeline run is in progress. ' : null}
          {jobs.active ? <>Running {jobLabel(jobs.active, data)}. </> : null}
          {jobs.queued.length ? <>Queued: {jobs.queued.map((j) => jobLabel(j, data)).join(', ')}.</> : null}
        </div>
      ) : null}
      {runError ? (
        <div className="flex items-start justify-between gap-2 rounded-control border border-[var(--status-failed)] bg-status-failed-bg px-3 py-1.5 text-[12px] text-[var(--status-failed)]">
          <span className="flex items-start gap-1.5">
            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" /> {runError}
          </span>
          <button type="button" onClick={() => setRunError(null)} aria-label="Dismiss">
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      ) : lastFailed && !live ? (
        <div className="flex items-start gap-1.5 rounded-control border border-[var(--status-degraded)] bg-status-degraded-bg px-3 py-1.5 text-[12px] text-ink-primary">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[var(--status-degraded)]" />
          Last run ({jobLabel(lastFailed.job, data)}) failed: {lastFailed.error}
        </div>
      ) : null}

      {/* Canvas + inspector */}
      <div className="grid min-h-0 flex-1 grid-cols-1 gap-2 lg:grid-cols-[minmax(0,1fr)_420px]">
        <div className="relative flex min-h-[420px] flex-col overflow-hidden rounded-card border border-line-subtle bg-canvas">
          <nav className="flex items-center gap-1 border-b border-line-subtle bg-surface px-3 py-2 text-[12px]" aria-label="Canvas level">
            <div className="mr-2 inline-flex overflow-hidden rounded-control border border-line-subtle" role="group" aria-label="Canvas view">
              {(
                [
                  ['phases', 'Phases & steps'],
                  ['waves', `Agent waves (${data.total_waves})`],
                ] as const
              ).map(([kind, label]) => {
                const active = kind === 'waves' ? level.kind === 'waves' : level.kind !== 'waves';
                return (
                  <button
                    key={kind}
                    type="button"
                    aria-pressed={active}
                    onClick={() => {
                      setLevel({ kind });
                      setSelection(null);
                    }}
                    className={cn('px-2 py-0.5 text-[11.5px]', active ? 'bg-accent text-white' : 'bg-elevated text-ink-secondary hover:text-ink-primary')}
                  >
                    {label}
                  </button>
                );
              })}
            </div>
            {level.kind === 'waves' ? (
              <span className="text-[11.5px] text-ink-muted">
                All {data.total_agents} specialists in the order they run · click one to see what it depends on
              </span>
            ) : (
            <>
            <button
              type="button"
              onClick={() => {
                setLevel({ kind: 'phases' });
                setSelection(null);
              }}
              className={cn('rounded px-1.5 py-0.5', level.kind === 'phases' ? 'font-semibold text-ink-primary' : 'text-accent hover:underline')}
            >
              All phases
            </button>
            {section || stepSection ? (
              <>
                <ChevronRight className="h-3.5 w-3.5 text-ink-muted" />
                <button
                  type="button"
                  onClick={() => {
                    const s = (section ?? stepSection)!;
                    setLevel({ kind: 'phase', sectionId: s.section_id });
                    setSelection({ kind: 'phase', id: s.section_id });
                  }}
                  className={cn('rounded px-1.5 py-0.5', level.kind === 'phase' ? 'font-semibold text-ink-primary' : 'text-accent hover:underline')}
                >
                  {(section ?? stepSection)!.title}
                </button>
              </>
            ) : null}
            {stepNode ? (
              <>
                <ChevronRight className="h-3.5 w-3.5 text-ink-muted" />
                <span className="px-1.5 py-0.5 font-semibold text-ink-primary">{stepNode.title}</span>
              </>
            ) : null}
            </>
            )}
            <div className="ml-auto hidden items-center gap-3 text-[10.5px] text-ink-muted md:flex">
              {(
                [
                  ['completed', 'ok'],
                  ['running', 'running'],
                  ['partial / unavailable', 'warn'],
                  ['failed', 'failed'],
                  ['not run', 'idle'],
                ] as const
              ).map(([label, tone]) => (
                <span key={label} className="inline-flex items-center gap-1">
                  <span className="h-2 w-2 rounded-full" style={{ background: TONE_COLOR[tone] }} />
                  {label}
                </span>
              ))}
            </div>
          </nav>
          <div className="min-h-0 flex-1">
            <CanvasGraph data={data} level={level} selection={selection} actions={actions} />
          </div>
          <p className="pointer-events-none absolute left-1/2 top-12 -translate-x-1/2 rounded bg-surface/80 px-2 py-0.5 text-[10.5px] text-ink-muted">
            Click to inspect · double-click to open · ▶ runs it once its upstream work is finished
          </p>
        </div>

        <aside className="min-h-[420px] overflow-hidden rounded-card border border-line-subtle bg-surface">
          <Inspector data={data} selection={selection} auditId={auditId} live={live} actions={actions} globalEvents={globalEvents} />
        </aside>
      </div>

      {/* Terminal dock */}
      <div className="overflow-hidden rounded-card border border-line-subtle bg-surface">
        <button
          type="button"
          onClick={() => setDockOpen((v) => !v)}
          className="flex w-full items-center justify-between px-3 py-1.5 text-[12px] text-ink-secondary hover:text-ink-primary"
        >
          <span className="inline-flex items-center gap-1.5">
            <Terminal className="h-3.5 w-3.5" /> Pipeline terminal · {terminalLines.length} lines
          </span>
          {dockOpen ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronUp className="h-3.5 w-3.5" />}
        </button>
        {dockOpen ? <TerminalView lines={terminalLines} height="h-[170px]" /> : null}
      </div>
    </div>
  );
}

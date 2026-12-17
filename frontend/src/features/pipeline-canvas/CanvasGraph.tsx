import { memo, useMemo, type ReactNode } from 'react';
import {
  Background,
  Controls,
  Handle,
  MarkerType,
  MiniMap,
  Position,
  ReactFlow,
  ReactFlowProvider,
  type Edge,
  type Node,
  type NodeProps,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import { ArrowUpRight, Bot, Code2, Cpu, FastForward, Layers, Loader2, Lock, Play, SkipForward, Wrench } from 'lucide-react';
import { cn } from '@/lib/cn';
import type { CanvasAgent, CanvasNode, CanvasPayload, CanvasWorker } from './api';
import { TONE_COLOR, formatMs, shortAgentId, statusLabel, statusTone, type StatusTone } from './format';

/* ------------------------------------------------------------------ model */

export type Level = { kind: 'phases' } | { kind: 'waves' } | { kind: 'phase'; sectionId: string } | { kind: 'step'; nodeId: string };
export type Selection = { kind: 'phase' | 'step' | 'agent' | 'worker'; id: string } | null;

export interface CanvasActions {
  canExecute: boolean;
  pendingKey: string | null;
  onSelect: (sel: Selection) => void;
  onOpen: (level: Level) => void;
  onRun: (kind: 'section' | 'node' | 'agent', id: string) => void;
  onRunPlan: (nodeId: string, mode: 'upstream' | 'downstream') => void;
}

interface PipeData extends Record<string, unknown> {
  kind: 'phase' | 'step' | 'agent' | 'worker' | 'executor' | 'ghost';
  id: string;
  title: string;
  subtitle: string;
  status: string;
  tone: StatusTone;
  meta: string[];
  icon: 'phase' | 'step' | 'model' | 'hybrid' | 'code' | 'ghost' | 'worker';
  progress?: number;
  runnable: boolean;
  blockedReason?: string;
  canDrill: boolean;
  selected: boolean;
  pending: boolean;
  actions: CanvasActions;
  drill?: Level;
  ghostTarget?: Level;
  /** Workers run through their step: the Run button runs this step. */
  runStepId?: string;
  /** Names listed on the card (a step's agents). */
  chips?: string[];
  compact?: boolean;
}

/* ------------------------------------------------------------------ node card */

const ICONS = { phase: Layers, step: Cpu, model: Bot, hybrid: Bot, code: Code2, ghost: ArrowUpRight, worker: Wrench };

const PipeNode = memo(function PipeNode({ data }: NodeProps<Node<PipeData>>) {
  const d = data;
  const color = TONE_COLOR[d.tone];
  const Icon = ICONS[d.icon];
  const isGhost = d.kind === 'ghost';
  const runKind = d.kind === 'phase' ? 'section' : d.kind === 'agent' ? 'agent' : 'node';
  const runId = d.runStepId ?? d.id;
  const runTitle = d.kind === 'worker' ? 'Run this worker (runs its step)' : `Run this ${d.kind}`;

  return (
    <div
      className={cn(
        'group relative rounded-[10px] border bg-surface text-left shadow-sm transition-shadow',
        d.compact ? 'w-[230px]' : 'w-[248px]',
        d.selected ? 'ring-2 ring-accent ring-offset-1 ring-offset-canvas' : 'hover:shadow-md',
        isGhost && 'border-dashed opacity-70',
        d.kind === 'worker' && 'rounded-[6px]',
      )}
      style={{ borderColor: isGhost ? 'var(--border-strong)' : color }}
      onDoubleClick={(e) => {
        e.stopPropagation();
        if (d.canDrill && d.drill) d.actions.onOpen(d.drill);
        if (isGhost && d.ghostTarget) d.actions.onOpen(d.ghostTarget);
      }}
    >
      <Handle type="target" position={Position.Left} className="!h-2 !w-2 !border-0" style={{ background: color }} />
      <div className="h-1 rounded-t-[10px]" style={{ background: isGhost ? 'transparent' : color, opacity: d.tone === 'idle' ? 0.35 : 1 }} />
      <div className="px-3 pb-2.5 pt-2">
        <div className="flex items-start gap-2">
          <span
            className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-md"
            style={{ background: `color-mix(in srgb, ${color} 14%, transparent)`, color }}
          >
            {d.tone === 'running' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Icon className="h-3.5 w-3.5" />}
          </span>
          <div className="min-w-0 flex-1">
            <div className="truncate text-[12.5px] font-semibold leading-tight text-ink-primary" title={d.title}>
              {d.title}
            </div>
            <div className="truncate font-mono text-[10px] text-ink-muted" title={d.subtitle}>
              {d.subtitle}
            </div>
          </div>
          {!isGhost && d.kind !== 'executor' ? (
            <div className="flex shrink-0 items-center gap-0.5 opacity-80 group-hover:opacity-100">
              {d.kind === 'step' && d.actions.canExecute ? (
                <>
                  <IconButton
                    title="Run up to here (unfinished upstream steps, then this one)"
                    onClick={() => d.actions.onRunPlan(d.id, 'upstream')}
                    disabled={d.pending}
                  >
                    <SkipForward className="h-3 w-3" />
                  </IconButton>
                  <IconButton
                    title="Run from here (this step and everything downstream)"
                    onClick={() => d.actions.onRunPlan(d.id, 'downstream')}
                    disabled={d.pending || !d.runnable}
                  >
                    <FastForward className="h-3 w-3" />
                  </IconButton>
                </>
              ) : null}
              {d.actions.canExecute ? (
                d.runnable ? (
                  <IconButton title={runTitle} onClick={() => d.actions.onRun(runKind, runId)} disabled={d.pending} primary>
                    {d.pending ? <Loader2 className="h-3 w-3 animate-spin" /> : <Play className="h-3 w-3" />}
                  </IconButton>
                ) : (
                  <span title={d.blockedReason} className="flex h-6 w-6 items-center justify-center text-ink-muted">
                    <Lock className="h-3 w-3" />
                  </span>
                )
              ) : null}
            </div>
          ) : null}
        </div>

        <div className="mt-2 flex flex-wrap items-center gap-1">
          {!isGhost ? (
            <span
              className="rounded px-1.5 py-[1px] font-mono text-[9.5px] font-semibold uppercase tracking-wide"
              style={{ color, background: `color-mix(in srgb, ${color} 12%, transparent)` }}
            >
              {statusLabel(d.status)}
            </span>
          ) : null}
          {d.meta.map((m) => (
            <span key={m} className="rounded bg-canvas px-1.5 py-[1px] font-mono text-[9.5px] text-ink-secondary">
              {m}
            </span>
          ))}
        </div>

        {d.chips?.length ? (
          <ul className="mt-1.5 space-y-[1px] border-t border-line-subtle pt-1.5">
            {d.chips.slice(0, 8).map((c) => (
              <li key={c} className="truncate text-[10.5px] leading-snug text-ink-secondary" title={c}>
                • {c}
              </li>
            ))}
            {d.chips.length > 8 ? <li className="text-[10px] text-ink-muted">+{d.chips.length - 8} more · double-click to open</li> : null}
          </ul>
        ) : null}

        {typeof d.progress === 'number' ? (
          <div className="mt-2 h-1 overflow-hidden rounded-full bg-canvas">
            <div className="h-full rounded-full transition-all" style={{ width: `${d.progress}%`, background: color }} />
          </div>
        ) : null}

        {d.canDrill ? (
          <div className="mt-1.5 text-[9.5px] text-ink-muted opacity-0 transition-opacity group-hover:opacity-100">
            Double-click to open
          </div>
        ) : null}
      </div>
      <Handle type="source" position={Position.Right} className="!h-2 !w-2 !border-0" style={{ background: color }} />
    </div>
  );
});

function IconButton({
  children,
  title,
  onClick,
  disabled,
  primary,
}: {
  children: ReactNode;
  title: string;
  onClick: () => void;
  disabled?: boolean;
  primary?: boolean;
}) {
  return (
    <button
      type="button"
      title={title}
      aria-label={title}
      disabled={disabled}
      onClick={(e) => {
        e.stopPropagation();
        onClick();
      }}
      onDoubleClick={(e) => e.stopPropagation()}
      className={cn(
        'nodrag flex h-6 w-6 items-center justify-center rounded-md border transition-colors disabled:cursor-not-allowed disabled:opacity-40',
        primary
          ? 'border-accent bg-accent text-white hover:bg-accent-hover'
          : 'border-line-subtle bg-elevated text-ink-secondary hover:border-accent hover:text-accent',
      )}
    >
      {children}
    </button>
  );
}

const nodeTypes = { pipe: PipeNode };

/* ------------------------------------------------------------------ aggregation */

export function aggregateStatus(statuses: string[]): string {
  if (statuses.length === 0) return 'pending';
  const tones = statuses.map(statusTone);
  if (tones.includes('running')) return 'running';
  if (tones.includes('failed')) return 'failed';
  if (tones.every((t) => t === 'ok')) return 'completed';
  if (tones.some((t) => t === 'ok' || t === 'warn')) return 'partial';
  const s = statuses.map((x) => x.toLowerCase());
  if (s.every((x) => x === 'skipped')) return 'skipped';
  return 'pending';
}

function sectionStats(data: CanvasPayload, sectionId: string) {
  const sec = data.graph.sections.find((s) => s.section_id === sectionId);
  const nodes = (sec?.node_ids ?? []).map((id) => data.graph.nodes[id]).filter((n): n is CanvasNode => Boolean(n));
  const done = nodes.filter((n) => ['completed', 'skipped'].includes(n.status)).length;
  const agents = nodes.reduce((acc, n) => acc + (data.node_agents[n.node_id]?.length ?? 0), 0);
  const workers = nodes.reduce((acc, n) => acc + (data.node_workers?.[n.node_id]?.length ?? 0), 0);
  return { nodes, done, agents, workers, status: aggregateStatus(nodes.map((n) => n.status)) };
}

/** Longest-path depth of each id among `ids`, following deps that are inside the set. */
function depthWithin(ids: string[], depsOf: (id: string) => string[]): Map<string, number> {
  const set = new Set(ids);
  const memo = new Map<string, number>();
  const visit = (id: string, guard: Set<string>): number => {
    const known = memo.get(id);
    if (known !== undefined) return known;
    if (guard.has(id)) return 0;
    guard.add(id);
    const deps = depsOf(id).filter((d) => set.has(d));
    const depth = deps.length ? Math.max(...deps.map((d) => visit(d, guard) + 1)) : 0;
    guard.delete(id);
    memo.set(id, depth);
    return depth;
  };
  ids.forEach((id) => visit(id, new Set()));
  return memo;
}

/* ------------------------------------------------------------------ layouts */

const COL_W = 300;
const ROW_H = 132;
type XY = { x: number; y: number };

function groupBy(ids: string[], colOf: (id: string) => number): Map<number, string[]> {
  const cols = new Map<number, string[]>();
  ids.forEach((id) => {
    const c = colOf(id);
    cols.set(c, [...(cols.get(c) ?? []), id]);
  });
  return cols;
}

function columnLayout(columns: Map<number, string[]>, offsetCol = 0): Map<string, XY> {
  const pos = new Map<string, XY>();
  const tallest = Math.max(1, ...Array.from(columns.values()).map((c) => c.length));
  const sortedCols = Array.from(columns.keys()).sort((a, b) => a - b);
  sortedCols.forEach((col, ci) => {
    const items = columns.get(col) ?? [];
    const yOffset = ((tallest - items.length) * ROW_H) / 2;
    items.forEach((id, row) => pos.set(id, { x: (ci + offsetCol) * COL_W, y: yOffset + row * ROW_H }));
  });
  return pos;
}

const at = (pos: Map<string, XY>, id: string): XY => pos.get(id) ?? { x: 0, y: 0 };

function edgeFor(source: string, target: string, sourceStatus: string, targetStatus: string): Edge {
  const tone = statusTone(sourceStatus);
  const running = statusTone(targetStatus) === 'running';
  const color = running ? TONE_COLOR.running : tone === 'ok' ? TONE_COLOR.ok : 'var(--border-strong)';
  return {
    id: `${source}->${target}`,
    source,
    target,
    type: 'smoothstep',
    animated: running,
    style: { stroke: color, strokeWidth: running ? 2 : 1.4 },
    markerEnd: { type: MarkerType.ArrowClosed, color, width: 16, height: 16 },
  };
}

function stepBlockedReason(n: CanvasNode, nodes: Record<string, CanvasNode>): string | undefined {
  if (n.pipeline_only) return 'Runs only inside a full pipeline execution (Run All).';
  if (n.missing_dependencies.length) return `Waiting for: ${n.missing_dependencies.map((m) => nodes[m]?.title ?? m).join(', ')}`;
  if (n.status === 'running') return 'Already running';
  return undefined;
}

function buildGraph(data: CanvasPayload, level: Level, selection: Selection, actions: CanvasActions) {
  const nodes: Node<PipeData>[] = [];
  const edges: Edge[] = [];
  const g = data.graph;
  const isSel = (kind: string, id: string) => selection?.kind === kind && selection.id === id;
  const pending = (key: string) => actions.pendingKey === key;

  if (level.kind === 'phases') {
    const sections = [...g.sections].sort((a, b) => a.order - b.order);
    const sectionOf = new Map<string, string>();
    sections.forEach((s) => s.node_ids.forEach((n) => sectionOf.set(n, s.section_id)));
    const phaseDeps = new Map<string, Set<string>>();
    sections.forEach((s) => {
      const deps = new Set<string>();
      s.node_ids.forEach((nid) =>
        (g.nodes[nid]?.dependencies ?? []).forEach((d) => {
          const ds = sectionOf.get(d);
          if (ds && ds !== s.section_id) deps.add(ds);
        }),
      );
      phaseDeps.set(s.section_id, deps);
    });
    const ids = sections.map((s) => s.section_id);
    const depth = depthWithin(ids, (id) => Array.from(phaseDeps.get(id) ?? []));
    const pos = columnLayout(groupBy(ids, (id) => depth.get(id) ?? 0));
    const stats = new Map(sections.map((s) => [s.section_id, sectionStats(data, s.section_id)]));
    sections.forEach((s) => {
      const st = stats.get(s.section_id) ?? sectionStats(data, s.section_id);
      nodes.push({
        id: s.section_id,
        type: 'pipe',
        position: at(pos, s.section_id),
        data: {
          kind: 'phase',
          id: s.section_id,
          title: s.title,
          subtitle: s.description,
          status: st.status,
          tone: statusTone(st.status),
          meta: [`${st.done}/${st.nodes.length} steps`, `${st.agents} agents`, ...(st.workers ? [`${st.workers} workers`] : [])],
          icon: 'phase',
          chips: st.nodes.map((n) => `${n.title} — ${data.node_agents[n.node_id]?.length ?? 0} agents`),
          progress: st.nodes.length ? Math.round((st.done / st.nodes.length) * 100) : 0,
          runnable: true,
          canDrill: true,
          drill: { kind: 'phase', sectionId: s.section_id },
          selected: isSel('phase', s.section_id),
          pending: pending(`section:${s.section_id}`),
          actions,
        },
      });
    });
    // Draw only direct hand-offs: skip d -> s when s already reaches d through another dependency,
    // so e.g. Ingestion -> SEO is implied by Ingestion -> Business -> SEO.
    const reaches = (from: string, target: string, seen = new Set<string>()): boolean => {
      if (from === target) return true;
      if (seen.has(from)) return false;
      seen.add(from);
      return Array.from(phaseDeps.get(from) ?? []).some((d) => reaches(d, target, seen));
    };
    sections.forEach((s) => {
      const deps = Array.from(phaseDeps.get(s.section_id) ?? []);
      deps
        .filter((d) => !deps.some((o) => o !== d && reaches(o, d)))
        .forEach((d) =>
          edges.push(edgeFor(d, s.section_id, stats.get(d)?.status ?? 'pending', stats.get(s.section_id)?.status ?? 'pending')),
        );
    });
    return { nodes, edges };
  }

  if (level.kind === 'waves') return buildWaves(data, selection, actions);

  if (level.kind === 'phase') {
    const sec = g.sections.find((s) => s.section_id === level.sectionId);
    const steps = (sec?.node_ids ?? []).map((id) => g.nodes[id]).filter((n): n is CanvasNode => Boolean(n));
    const ids = steps.map((n) => n.node_id);
    const external = Array.from(new Set(steps.flatMap((n) => n.dependencies).filter((d) => !ids.includes(d))))
      .map((d) => g.nodes[d])
      .filter((n): n is CanvasNode => Boolean(n));
    const depth = depthWithin(ids, (id) => g.nodes[id]?.dependencies ?? []);
    const pos = columnLayout(groupBy(ids, (id) => depth.get(id) ?? 0), external.length ? 1 : 0);
    const extPos = columnLayout(new Map([[0, external.map((n) => n.node_id)]]));

    external.forEach((n) => {
      nodes.push({
        id: n.node_id,
        type: 'pipe',
        position: at(extPos, n.node_id),
        data: {
          kind: 'ghost',
          id: n.node_id,
          title: n.title,
          subtitle: `from ${n.section_title}`,
          status: n.status,
          tone: statusTone(n.status),
          meta: [statusLabel(n.status)],
          icon: 'ghost',
          runnable: false,
          canDrill: false,
          ghostTarget: { kind: 'phase', sectionId: n.section_id },
          selected: isSel('step', n.node_id),
          pending: false,
          actions,
        },
      });
    });

    steps.forEach((n) => {
      const agentCount = data.node_agents[n.node_id]?.length ?? 0;
      const workerCount = data.node_workers?.[n.node_id]?.length ?? 0;
      nodes.push({
        id: n.node_id,
        type: 'pipe',
        position: at(pos, n.node_id),
        data: {
          kind: 'step',
          id: n.node_id,
          title: n.title,
          subtitle: n.agent_name,
          status: n.status,
          tone: statusTone(n.status),
          meta: [
            ...(agentCount ? [`${agentCount} agents`] : []),
            ...(workerCount ? [`${workerCount} workers`] : []),
            ...(!agentCount && !workerCount ? ['code step'] : []),
            ...(n.claims_count ? [`${n.claims_count} claims`] : []),
            ...(n.duration_ms ? [formatMs(n.duration_ms)] : []),
            ...(n.pipeline_only ? ['run-all only'] : []),
          ],
          icon: agentCount ? 'step' : 'code',
          chips: [
            ...(data.node_agents[n.node_id] ?? []).map((a) => data.agents[a]?.agent_name ?? a),
            ...(data.node_workers?.[n.node_id] ?? []).map((w) => `${data.workers?.[w]?.name ?? w} (worker)`),
          ],
          runnable: n.can_run_separately,
          blockedReason: stepBlockedReason(n, g.nodes),
          canDrill: true,
          drill: { kind: 'step', nodeId: n.node_id },
          selected: isSel('step', n.node_id),
          pending: pending(`node:${n.node_id}`),
          actions,
        },
      });
    });
    steps.forEach((n) =>
      n.dependencies.forEach((d) => {
        const dep = g.nodes[d];
        if (dep) edges.push(edgeFor(d, n.node_id, dep.status, n.status));
      }),
    );
    return { nodes, edges };
  }

  // level.kind === 'step'
  const step = g.nodes[level.nodeId];
  if (!step) return { nodes, edges };
  const agents = (data.node_agents[level.nodeId] ?? []).map((a) => data.agents[a]).filter((a): a is CanvasAgent => Boolean(a));
  const workers = workersOf(data, level.nodeId);

  if (agents.length === 0 && workers.length === 0) {
    nodes.push({
      id: `exec:${step.node_id}`,
      type: 'pipe',
      position: { x: 0, y: 0 },
      data: {
        kind: 'executor',
        id: step.node_id,
        title: step.agent_name,
        subtitle: 'Code executor — no AI specialists in this step',
        status: step.status,
        tone: statusTone(step.status),
        meta: [step.output_summary ?? 'no output yet'],
        icon: 'code',
        runnable: false,
        canDrill: false,
        selected: isSel('step', step.node_id),
        pending: false,
        actions,
      },
    });
    return { nodes, edges };
  }

  if (agents.length === 0) {
    addWorkerLane(nodes, edges, data, step, workers, 0, selection, actions);
    return { nodes, edges };
  }

  const ids = agents.map((a) => a.agent_id);
  const external = Array.from(new Set(agents.flatMap((a) => a.dependencies).filter((d) => !ids.includes(d))))
    .map((d) => data.agents[d])
    .filter((a): a is CanvasAgent => Boolean(a));
  const pos = columnLayout(groupBy(ids, (id) => data.agents[id]?.wave ?? 0), external.length ? 1 : 0);
  const extPos = columnLayout(new Map([[0, external.map((a) => a.agent_id)]]));

  external.forEach((ag) => {
    const owner = ag.node_id ? g.nodes[ag.node_id] : undefined;
    nodes.push({
      id: ag.agent_id,
      type: 'pipe',
      position: at(extPos, ag.agent_id),
      data: {
        kind: 'ghost',
        id: ag.agent_id,
        title: ag.agent_name,
        subtitle: `from ${owner?.title ?? ag.node_id ?? 'another step'}`,
        status: ag.status,
        tone: statusTone(ag.status),
        meta: [statusLabel(ag.status)],
        icon: 'ghost',
        runnable: false,
        canDrill: false,
        ghostTarget: ag.node_id ? { kind: 'step', nodeId: ag.node_id } : undefined,
        selected: isSel('agent', ag.agent_id),
        pending: false,
        actions,
      },
    });
  });

  agents.forEach((ag) => {
    nodes.push({
      id: ag.agent_id,
      type: 'pipe',
      position: at(pos, ag.agent_id),
      data: {
        kind: 'agent',
        id: ag.agent_id,
        title: ag.agent_name,
        subtitle: shortAgentId(ag.agent_id),
        status: ag.status,
        tone: statusTone(ag.status),
        meta: [
          `wave ${(ag.wave ?? 0) + 1}`,
          ag.execution_mode === 'deterministic' ? 'code' : ag.execution_mode === 'hybrid' ? 'code + AI' : 'AI',
          ...(ag.claims_count ? [`${ag.claims_count} claims`] : []),
        ],
        icon: ag.execution_mode === 'deterministic' ? 'code' : ag.execution_mode === 'hybrid' ? 'hybrid' : 'model',
        runnable: ag.can_run_separately,
        blockedReason:
          ag.status === 'running' ? 'Already running' : ag.missing_dependencies.length ? `Waiting for: ${ag.missing_dependencies.join(', ')}` : undefined,
        canDrill: false,
        selected: isSel('agent', ag.agent_id),
        pending: pending(`agent:${ag.agent_id}`),
        actions,
      },
    });
  });
  agents.forEach((ag) =>
    ag.dependencies.forEach((d) => {
      const dep = data.agents[d];
      if (dep) edges.push(edgeFor(d, ag.agent_id, dep.status, ag.status));
    }),
  );
  if (workers.length) {
    const bottom = Math.max(0, ...Array.from(pos.values()).map((p) => p.y), ...Array.from(extPos.values()).map((p) => p.y));
    addWorkerLane(nodes, edges, data, step, workers, bottom + ROW_H * 1.4, selection, actions);
  }
  return { nodes, edges };
}

/** Short phase label: the acronym in brackets, else the title without its number. */
export function phaseLabel(title: string): string {
  const paren = /\(([^)]+)\)/.exec(title);
  if (paren?.[1]) return paren[1].split(/\s/)[0] ?? paren[1];
  return title.replace(/^\d+\.\s*/, '').split(/\s+[&,]\s+|,/)[0] ?? title;
}

const WAVE_ROW_H = 104;

/**
 * The real execution flow: phases with no specialists before the agents, all specialists in their
 * dependency waves (left to right), then the phases that run after them. Selecting an agent draws
 * its upstream and downstream dependencies.
 */
function buildWaves(data: CanvasPayload, selection: Selection, actions: CanvasActions) {
  const nodes: Node<PipeData>[] = [];
  const edges: Edge[] = [];
  const g = data.graph;
  const sections = [...g.sections].sort((a, b) => a.order - b.order);
  const sectionOfNode = new Map<string, (typeof sections)[number]>();
  sections.forEach((s) => s.node_ids.forEach((n) => sectionOfNode.set(n, s)));
  const agents = Object.values(data.agents);
  const sectionOf = (a: CanvasAgent) => (a.node_id ? sectionOfNode.get(a.node_id) : undefined);
  const agentSections = new Set(agents.map((a) => sectionOf(a)?.section_id).filter(Boolean));
  const maxAgentOrder = Math.max(0, ...agents.map((a) => sectionOf(a)?.order ?? 0));
  const before = sections.filter((s) => !agentSections.has(s.section_id) && s.order < maxAgentOrder && s.order === Math.min(...sections.map((x) => x.order)));
  const after = sections.filter((s) => !agentSections.has(s.section_id) && s.order > maxAgentOrder);

  const waveCols = new Map<number, CanvasAgent[]>();
  agents.forEach((a) => {
    const w = a.wave ?? 0;
    waveCols.set(w, [...(waveCols.get(w) ?? []), a]);
  });
  const waveIds = Array.from(waveCols.keys()).sort((a, b) => a - b);
  const tallest = Math.max(1, ...Array.from(waveCols.values()).map((c) => c.length));
  const midY = ((tallest - 1) * WAVE_ROW_H) / 2;

  const phaseCard = (s: (typeof sections)[number], col: number) => {
    const st = sectionStats(data, s.section_id);
    nodes.push({
      id: s.section_id,
      type: 'pipe',
      position: { x: col * COL_W, y: midY },
      data: {
        kind: 'phase',
        id: s.section_id,
        title: s.title,
        subtitle: 'no specialist agents · double-click to open',
        status: st.status,
        tone: statusTone(st.status),
        meta: [`${st.nodes.length} steps`, `${st.workers} workers`],
        icon: 'phase',
        chips: st.nodes.map((n) => n.title),
        runnable: true,
        canDrill: true,
        drill: { kind: 'phase', sectionId: s.section_id },
        selected: selection?.kind === 'phase' && selection.id === s.section_id,
        pending: actions.pendingKey === `section:${s.section_id}`,
        actions,
      },
    });
  };

  let col = 0;
  const chain: string[] = [];
  before.forEach((s) => {
    phaseCard(s, col++);
    chain.push(s.section_id);
  });
  waveIds.forEach((w) => {
    const list = (waveCols.get(w) ?? []).sort(
      (a, b) => (sectionOf(a)?.order ?? 99) - (sectionOf(b)?.order ?? 99) || a.agent_name.localeCompare(b.agent_name),
    );
    const head = `wave:${w}`;
    const phases = Array.from(new Set(list.map((a) => phaseLabel(sectionOf(a)?.title ?? '?'))));
    nodes.push({
      id: head,
      type: 'pipe',
      position: { x: col * COL_W, y: -WAVE_ROW_H * 1.5 },
      data: {
        kind: 'executor',
        id: head,
        title: `Wave ${w + 1} of ${waveIds.length}`,
        subtitle: `${list.length} agents run in parallel`,
        status: aggregateStatus(list.map((a) => a.status)),
        tone: statusTone(aggregateStatus(list.map((a) => a.status))),
        meta: phases.slice(0, 4),
        icon: 'step',
        runnable: false,
        canDrill: false,
        selected: false,
        pending: false,
        actions,
        compact: true,
      },
    });
    const yOff = ((tallest - list.length) * WAVE_ROW_H) / 2;
    list.forEach((a, row) => {
      const sec = sectionOf(a);
      nodes.push({
        id: a.agent_id,
        type: 'pipe',
        position: { x: col * COL_W, y: yOff + row * WAVE_ROW_H },
        data: {
          kind: 'agent',
          id: a.agent_id,
          title: a.agent_name,
          subtitle: shortAgentId(a.agent_id),
          status: a.status,
          tone: statusTone(a.status),
          meta: [phaseLabel(sec?.title ?? '?'), a.execution_mode === 'deterministic' ? 'code' : a.execution_mode === 'hybrid' ? 'code + AI' : 'AI'],
          icon: a.execution_mode === 'deterministic' ? 'code' : a.execution_mode === 'hybrid' ? 'hybrid' : 'model',
          runnable: a.can_run_separately,
          blockedReason: a.status === 'running' ? 'Already running' : a.missing_dependencies.length ? `Waiting for: ${a.missing_dependencies.join(', ')}` : undefined,
          canDrill: false,
          selected: selection?.kind === 'agent' && selection.id === a.agent_id,
          pending: actions.pendingKey === `agent:${a.agent_id}`,
          actions,
          compact: true,
        },
      });
    });
    chain.push(head);
    col++;
  });
  after.forEach((s) => {
    phaseCard(s, col++);
    chain.push(s.section_id);
  });
  // The overall flow: phase → wave 1 → … → wave N → later phases.
  chain.forEach((id, i) => {
    const prev = chain[i - 1];
    if (prev) edges.push({ ...edgeFor(prev, id, 'pending', 'pending'), style: { stroke: 'var(--border-strong)', strokeWidth: 1.2, strokeDasharray: '5 4' } });
  });
  // Dependencies of the selected agent (upstream and downstream).
  if (selection?.kind === 'agent' && data.agents[selection.id]) {
    const sel = data.agents[selection.id]!;
    sel.dependencies.forEach((d) => {
      const dep = data.agents[d];
      if (dep) edges.push(edgeFor(d, sel.agent_id, dep.status, sel.status));
    });
    agents
      .filter((a) => a.dependencies.includes(sel.agent_id))
      .forEach((a) => edges.push(edgeFor(sel.agent_id, a.agent_id, sel.status, a.status)));
  }
  return { nodes, edges };
}

export function workersOf(data: CanvasPayload, nodeId: string): CanvasWorker[] {
  return (data.node_workers?.[nodeId] ?? [])
    .map((w) => data.workers?.[w])
    .filter((w): w is CanvasWorker => Boolean(w))
    .sort((a, b) => a.order - b.order);
}

const WORKER_MODE_LABEL: Record<CanvasWorker['mode'], string> = { code: 'code', ai: 'AI', hybrid: 'code + AI' };

/** The step's pipeline workers as a left-to-right chain, in the order the pipeline runs them. */
function addWorkerLane(
  nodes: Node<PipeData>[],
  edges: Edge[],
  data: CanvasPayload,
  step: CanvasNode,
  workers: CanvasWorker[],
  y: number,
  selection: Selection,
  actions: CanvasActions,
) {
  const stepBlocked = stepBlockedReason(step, data.graph.nodes);
  workers.forEach((w, i) => {
    nodes.push({
      id: w.worker_id,
      type: 'pipe',
      position: { x: i * COL_W, y },
      data: {
        kind: 'worker',
        id: w.worker_id,
        title: w.name,
        subtitle: w.worker_id,
        status: w.status,
        tone: statusTone(w.status),
        meta: [
          `#${i + 1} in step`,
          WORKER_MODE_LABEL[w.mode] ?? w.mode,
          ...(w.duration_ms ? [formatMs(w.duration_ms)] : []),
        ],
        icon: w.mode === 'code' ? 'code' : w.mode === 'ai' ? 'model' : 'worker',
        runnable: step.can_run_separately,
        blockedReason: stepBlocked ? `Runs inside “${step.title}”. ${stepBlocked}` : undefined,
        canDrill: false,
        selected: selection?.kind === 'worker' && selection.id === w.worker_id,
        pending: actions.pendingKey === `node:${step.node_id}`,
        actions,
        runStepId: step.node_id,
      },
    });
    const prev = workers[i - 1];
    if (prev) edges.push(edgeFor(prev.worker_id, w.worker_id, prev.status, w.status));
  });
}

/* ------------------------------------------------------------------ component */

export function CanvasGraph({
  data,
  level,
  selection,
  actions,
}: {
  data: CanvasPayload;
  level: Level;
  selection: Selection;
  actions: CanvasActions;
}) {
  const { nodes, edges } = useMemo(() => buildGraph(data, level, selection, actions), [data, level, selection, actions]);
  const levelKey = level.kind === 'phases' || level.kind === 'waves' ? level.kind : level.kind === 'phase' ? level.sectionId : level.nodeId;

  return (
    <ReactFlowProvider>
      <ReactFlow
        key={levelKey}
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        fitView
        fitViewOptions={{ padding: 0.2, maxZoom: 1.1 }}
        minZoom={0.15}
        maxZoom={1.8}
        nodesConnectable={false}
        nodesDraggable
        elementsSelectable={false}
        onNodeClick={(_, node) => {
          const d = node.data as PipeData;
          if (d.kind === 'phase') actions.onSelect({ kind: 'phase', id: d.id });
          else if (d.kind === 'agent') actions.onSelect({ kind: 'agent', id: d.id });
          else if (d.kind === 'worker') actions.onSelect({ kind: 'worker', id: d.id });
          else if (d.kind === 'ghost') actions.onSelect(level.kind === 'step' ? { kind: 'agent', id: d.id } : { kind: 'step', id: d.id });
          else if (d.kind === 'executor' && level.kind === 'waves') return;
          else actions.onSelect({ kind: 'step', id: d.id });
        }}
        onPaneClick={() => actions.onSelect(null)}
        proOptions={{ hideAttribution: true }}
      >
        <Background gap={22} size={1.2} color="var(--border-subtle)" />
        <Controls showInteractive={false} position="bottom-left" />
        <MiniMap
          pannable
          zoomable
          position="bottom-right"
          className="!bg-surface"
          nodeColor={(n) => TONE_COLOR[(n.data as PipeData).tone]}
          maskColor="color-mix(in srgb, var(--bg-canvas) 70%, transparent)"
        />
      </ReactFlow>
    </ReactFlowProvider>
  );
}

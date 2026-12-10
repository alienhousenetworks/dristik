import { Background, Controls, Handle, MarkerType, Position, ReactFlow, type Edge, type Node, type NodeProps } from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import { cn } from '@/lib/cn';
import type { GEdge, GNode, Meta, NodeRun } from './api';
import { NODE_COLOR, StatusBadge } from './ui';

export interface StepData extends Record<string, unknown> {
  g: GNode;
  meta: Meta;
  errors: number;
  warnings: number;
  run?: NodeRun;
}
export type StepNode = Node<StepData, 'step'>;

function StepCard({ data, selected }: NodeProps<StepNode>) {
  const t = data.meta.node_types[data.g.type];
  const ports = t?.ports ?? ['out'];
  return (
    <div className={cn('min-w-[170px] max-w-[220px] rounded-md border bg-surface px-3 py-2 text-left shadow-sm', selected ? 'ring-2 ring-accent' : '',
      data.errors ? 'border-red-500' : 'border-line-subtle')} data-testid={`step-${data.g.id}`}>
      {!t?.start && <Handle type="target" position={Position.Left} />}
      <div className="flex items-center gap-1.5">
        <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: NODE_COLOR[t?.category ?? 'data'] }} />
        <span className="text-[10px] uppercase tracking-wide text-ink-muted">{t?.label ?? data.g.type}</span>
      </div>
      <div className="mt-0.5 truncate text-[12px] font-medium">{data.g.name || data.g.id}</div>
      {data.run && (
        <div className="mt-1 flex items-center gap-1">
          <StatusBadge status={data.run.status} />
          {data.run.attempt > 1 && <span className="text-[10px] text-ink-muted">try {data.run.attempt}</span>}
        </div>
      )}
      {!data.run && (data.errors > 0 || data.warnings > 0) && (
        <div className="mt-1 text-[10px]">
          {data.errors > 0 && <span className="text-red-600">{data.errors} problem{data.errors > 1 ? 's' : ''} </span>}
          {data.warnings > 0 && <span className="text-amber-600">{data.warnings} warning{data.warnings > 1 ? 's' : ''}</span>}
        </div>
      )}
      {ports.map((p, i) => (
        <Handle key={p} id={p} type="source" position={Position.Right} style={{ top: ports.length === 1 ? '50%' : `${((i + 1) * 100) / (ports.length + 1)}%` }}>
          {ports.length > 1 && <span className="pointer-events-none absolute left-2 -top-2 whitespace-nowrap text-[9px] text-ink-muted">{p}</span>}
        </Handle>
      ))}
    </div>
  );
}
export const nodeTypes = { step: StepCard };

export function toFlowEdge(e: GEdge, runStatus?: Record<string, NodeRun>): Edge {
  const active = runStatus ? runStatus[e.source]?.status === 'succeeded' && runStatus[e.source]?.port === e.port : undefined;
  return {
    id: e.id, source: e.source, target: e.target, sourceHandle: e.port, label: e.port !== 'out' ? e.port : undefined,
    markerEnd: { type: MarkerType.ArrowClosed }, animated: runStatus ? runStatus[e.target]?.status === 'running' : false,
    style: active === false ? { opacity: 0.35, strokeDasharray: '4 3' } : undefined,
  };
}

/** Read-only canvas showing each step's state in a run. */
export function RunCanvas({ meta, nodes, edges, states, selected, onSelect }: {
  meta: Meta; nodes: GNode[]; edges: GEdge[]; states: Record<string, NodeRun>; selected: string | null; onSelect: (id: string) => void;
}) {
  const fnodes: StepNode[] = nodes.map((g) => ({ id: g.id, type: 'step', position: g.position ?? { x: 0, y: 0 }, selected: g.id === selected,
    data: { g, meta, errors: 0, warnings: 0, run: states[g.id] } }));
  return (
    <div className="h-[420px] rounded-md border border-line-subtle" aria-label="Run graph">
      <ReactFlow nodes={fnodes} edges={edges.map((e) => toFlowEdge(e, states))} nodeTypes={nodeTypes} fitView nodesDraggable={false} nodesConnectable={false}
        onNodeClick={(_, n) => onSelect(n.id)} proOptions={{ hideAttribution: true }}>
        <Background /><Controls showInteractive={false} />
      </ReactFlow>
    </div>
  );
}


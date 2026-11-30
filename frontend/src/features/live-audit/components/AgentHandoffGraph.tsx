import { useMemo } from 'react';
import {
  Background,
  Controls,
  MarkerType,
  ReactFlow,
  ReactFlowProvider,
  type Edge,
  type Node,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import type { ExecutionEvent } from '@/api/types';
import type { AgentLiveState } from '@/stores/liveAuditStore';

function statusStyle(status: string) {
  const s = status.toLowerCase();
  if (s === 'completed') return { border: '#22c55e', bg: 'rgba(34,197,94,0.12)', text: '#4ade80', label: 'COMPLETED' };
  if (s === 'running') return { border: '#38bdf8', bg: 'rgba(56,189,248,0.12)', text: '#38bdf8', label: 'RUNNING' };
  if (s.includes('budget')) return { border: '#ef4444', bg: 'rgba(239,68,68,0.16)', text: '#f87171', label: 'BUDGET EXHAUSTED' };
  if (s === 'failed') return { border: '#ef4444', bg: 'rgba(239,68,68,0.14)', text: '#f87171', label: 'FAILED' };
  if (s === 'blocked') return { border: '#f59e0b', bg: 'rgba(245,158,11,0.14)', text: '#fbbf24', label: 'BLOCKED' };
  if (s === 'skipped' || s === 'unavailable') return { border: '#94a3b8', bg: 'rgba(148,163,184,0.12)', text: '#cbd5e1', label: 'SKIPPED' };
  return { border: '#475569', bg: '#1e293b', text: '#cbd5e1', label: s.toUpperCase() };
}

export function AgentHandoffGraph({
  agents,
  feed,
}: {
  agents: AgentLiveState[];
  feed: ExecutionEvent[];
}) {
  const { nodes, edges } = useMemo(() => {
    const budgetExhaustedActors = new Set<string>();
    for (const ev of feed) {
      const hay = `${ev.event_type} ${ev.message ?? ''}`.toLowerCase();
      if (hay.includes('budget') && (hay.includes('exhaust') || hay.includes('exceed'))) {
        if (ev.agent_id) budgetExhaustedActors.add(ev.agent_id);
        if (ev.agent_name) budgetExhaustedActors.add(ev.agent_name);
      }
    }

    const byPillar = new Map<string, AgentLiveState[]>();
    for (const a of agents) {
      const key = a.pillar || 'orchestration';
      const list = byPillar.get(key) ?? [];
      list.push(a);
      byPillar.set(key, list);
    }

    const flowNodes: Node[] = [];
    let col = 0;
    for (const [pillar, list] of byPillar.entries()) {
      list.forEach((a, row) => {
        const effStatus =
          budgetExhaustedActors.has(a.agentId) || budgetExhaustedActors.has(a.name)
            ? 'budget_exhausted'
            : a.status;
        const st = statusStyle(effStatus);
        flowNodes.push({
          id: a.agentId,
          position: { x: 24 + col * 240, y: 24 + row * 92 },
          data: {
            label: (
              <div className="text-left font-mono">
                <div className="text-[9px] font-semibold uppercase" style={{ color: st.text }}>
                  {st.label} · {pillar}
                </div>
                <div className="mt-0.5 truncate text-[11px] font-semibold text-slate-100">
                  {a.name}
                </div>
              </div>
            ),
          },
          style: {
            width: 205,
            backgroundColor: st.bg,
            border: `1.5px solid ${st.border}`,
            borderRadius: 8,
            padding: '6px 10px',
            color: '#f1f5f9',
          },
        });
      });
      col += 1;
    }

    // Build real sequential handoff edges from the execution feed
    const validIds = new Set(agents.map((a) => a.agentId));
    const seenEdges = new Set<string>();
    const flowEdges: Edge[] = [];
    let prevId: string | null = null;
    for (const ev of feed) {
      if (!ev.agent_id || !validIds.has(ev.agent_id)) continue;
      if (prevId && prevId !== ev.agent_id) {
        const key = `${prevId}->${ev.agent_id}`;
        if (!seenEdges.has(key)) {
          seenEdges.add(key);
          flowEdges.push({
            id: key,
            source: prevId,
            target: ev.agent_id,
            animated: true,
            style: { stroke: '#38bdf8', strokeWidth: 1.5 },
            markerEnd: { type: MarkerType.ArrowClosed, color: '#38bdf8' },
          });
        }
      }
      prevId = ev.agent_id;
    }

    return { nodes: flowNodes, edges: flowEdges };
  }, [agents, feed]);

  if (nodes.length === 0) {
    return (
      <div className="flex h-[380px] items-center justify-center bg-[#0B0F17] font-mono text-[12px] text-slate-500">
        $ waiting for specialist agent handoffs...
      </div>
    );
  }

  return (
    <div className="h-[420px] w-full bg-[#0B0F17]">
      <ReactFlowProvider>
        <ReactFlow
          nodes={nodes}
          edges={edges}
          fitView
          minZoom={0.25}
          maxZoom={1.8}
          proOptions={{ hideAttribution: true }}
        >
          <Background gap={20} size={1} color="#1e293b" />
          <Controls showInteractive={false} />
        </ReactFlow>
      </ReactFlowProvider>
    </div>
  );
}

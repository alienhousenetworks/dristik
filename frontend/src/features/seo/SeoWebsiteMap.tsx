import { useMemo, useState } from 'react';
import {
  Background,
  Controls,
  Handle,
  MarkerType,
  MiniMap,
  Position,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  type Edge,
  type Node,
  type NodeProps,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import { ExternalLink, Maximize2, Search, Unlink } from 'lucide-react';
import { EmptyState } from '@/components/states/DataStates';
import type { LinkGraphNode, LinkGraphPayload } from './seoTypes';

type ViewMode = 'hierarchy' | 'network' | 'orphans';
type LayoutMode = 'hierarchical' | 'force' | 'radial';

interface PageNodeData extends Record<string, unknown> {
  page: LinkGraphNode;
  path: string;
  isOrphan: boolean;
  isSelected: boolean;
  onSelect: (id: string) => void;
}

function extractPath(url: string): string {
  try {
    return new URL(url).pathname || '/';
  } catch {
    return url;
  }
}

function healthColors(status?: string) {
  switch (status) {
    case 'healthy':
      return {
        border: 'var(--status-ok)',
        bg: 'var(--bg-surface)',
        badgeBg: 'rgba(21, 128, 61, 0.12)',
        badgeText: 'var(--status-ok)',
        label: 'Healthy',
      };
    case 'orphan':
      return {
        border: 'var(--sev-critical)',
        bg: 'var(--sev-critical-bg)',
        badgeBg: 'rgba(180, 35, 24, 0.14)',
        badgeText: 'var(--sev-critical)',
        label: 'Orphan',
      };
    case 'weak':
    case 'deep':
      return {
        border: 'var(--sev-high)',
        bg: 'var(--sev-high-bg)',
        badgeBg: 'rgba(220, 104, 3, 0.14)',
        badgeText: 'var(--sev-high)',
        label: status === 'deep' ? 'Deep' : 'Weak',
      };
    default:
      return {
        border: 'var(--border-strong)',
        bg: 'var(--bg-surface)',
        badgeBg: 'var(--bg-elevated)',
        badgeText: 'var(--text-secondary)',
        label: status ?? 'Unknown',
      };
  }
}

function PageGraphNode({ data }: NodeProps<Node<PageNodeData>>) {
  const { page, path, isSelected, onSelect } = data;
  const colors = healthColors(page.status);
  const inlinks = page.in_degree ?? 0;
  const outlinks = page.out_degree ?? 0;
  // Scale node width slightly with internal inlinks
  const width = Math.min(240, Math.max(176, 176 + Math.min(inlinks, 16) * 3));

  return (
    <div
      onClick={() => onSelect(page.id)}
      style={{
        width,
        borderColor: isSelected ? 'var(--accent-primary)' : colors.border,
        backgroundColor: colors.bg,
        boxShadow: isSelected ? '0 0 0 2px var(--accent-primary)' : undefined,
      }}
      className="cursor-pointer rounded-lg border-2 px-2.5 py-2 text-left transition-shadow"
    >
      <Handle type="target" position={Position.Top} className="!h-2 !w-2 !bg-ink-muted" />
      <div className="flex items-center justify-between gap-1.5">
        <span
          className="rounded px-1.5 py-0.5 font-mono text-[9px] font-semibold uppercase"
          style={{ backgroundColor: colors.badgeBg, color: colors.badgeText }}
        >
          {colors.label}
        </span>
        {page.http_status ? (
          <span className="font-mono text-[10px] text-ink-muted">{page.http_status}</span>
        ) : null}
      </div>
      <div className="mt-1 truncate font-mono text-[11px] font-semibold text-ink-primary" title={page.url}>
        {path}
      </div>
      {page.title && page.title !== 'Untitled' ? (
        <div className="truncate text-[10px] text-ink-secondary">{page.title}</div>
      ) : null}
      <div className="mt-1.5 flex items-center justify-between font-mono text-[10px] text-ink-muted">
        <span title="Click depth from homepage">Depth {page.click_depth ?? '∞'}</span>
        <span>
          ↓{inlinks} · ↑{outlinks}
        </span>
      </div>
      <Handle type="source" position={Position.Bottom} className="!h-2 !w-2 !bg-ink-muted" />
    </div>
  );
}

const NODE_TYPES = { pageNode: PageGraphNode };

function ZoomFitButton() {
  const { fitView } = useReactFlow();
  return (
    <button
      type="button"
      onClick={() => void fitView({ padding: 0.2, duration: 250 })}
      className="inline-flex items-center gap-1 rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 text-[11px] font-medium text-ink-primary hover:bg-elevated"
    >
      <Maximize2 className="h-3.5 w-3.5" />
      Zoom to fit
    </button>
  );
}

function layoutNodes(
  pages: LinkGraphNode[],
  layout: LayoutMode,
  selectedId: string | null,
  onSelect: (id: string) => void,
): Node<PageNodeData>[] {
  const connected = pages.filter((p) => p.status !== 'orphan' && p.click_depth !== null && p.click_depth !== undefined);
  const orphans = pages.filter((p) => p.status === 'orphan' || p.click_depth === null || p.click_depth === undefined);

  const flowNodes: Node<PageNodeData>[] = [];
  let maxConnectedX = 0;

  if (layout === 'radial') {
    const byDepth = new Map<number, LinkGraphNode[]>();
    for (const p of connected) {
      const d = p.click_depth ?? 0;
      const arr = byDepth.get(d) ?? [];
      arr.push(p);
      byDepth.set(d, arr);
    }
    const cx = 420;
    const cy = 280;
    for (const [depth, list] of byDepth.entries()) {
      const radius = depth === 0 ? 0 : depth * 210;
      list.forEach((p, idx) => {
        const angle = (idx / Math.max(1, list.length)) * Math.PI * 2 - Math.PI / 2;
        const x = cx + Math.cos(angle) * radius;
        const y = cy + Math.sin(angle) * radius;
        maxConnectedX = Math.max(maxConnectedX, x + 260);
        flowNodes.push({
          id: p.id,
          type: 'pageNode',
          position: { x, y },
          data: { page: p, path: extractPath(p.url), isOrphan: false, isSelected: p.id === selectedId, onSelect },
        });
      });
    }
  } else if (layout === 'force') {
    // Deterministic ring/cluster placement grouped by page_type
    const byType = new Map<string, LinkGraphNode[]>();
    for (const p of connected) {
      const t = p.page_type || 'page';
      const arr = byType.get(t) ?? [];
      arr.push(p);
      byType.set(t, arr);
    }
    let col = 0;
    for (const [, list] of byType.entries()) {
      list.forEach((p, idx) => {
        const x = col * 260 + (idx % 2) * 35;
        const y = idx * 125;
        maxConnectedX = Math.max(maxConnectedX, x + 260);
        flowNodes.push({
          id: p.id,
          type: 'pageNode',
          position: { x, y },
          data: { page: p, path: extractPath(p.url), isOrphan: false, isSelected: p.id === selectedId, onSelect },
        });
      });
      col += 1;
    }
  } else {
    // Hierarchical by click_depth (default)
    const byDepth = new Map<number, LinkGraphNode[]>();
    for (const p of connected) {
      const d = p.click_depth ?? 0;
      const arr = byDepth.get(d) ?? [];
      arr.push(p);
      byDepth.set(d, arr);
    }
    const depths = [...byDepth.keys()].sort((a, b) => a - b);
    const colGap = 240;
    const rowGap = 145;
    for (const d of depths) {
      const list = byDepth.get(d) ?? [];
      const rowWidth = list.length * colGap;
      const startX = Math.max(40, 480 - rowWidth / 2);
      list.forEach((p, idx) => {
        const x = startX + idx * colGap;
        const y = 30 + d * rowGap;
        maxConnectedX = Math.max(maxConnectedX, x + 260);
        flowNodes.push({
          id: p.id,
          type: 'pageNode',
          position: { x, y },
          data: { page: p, path: extractPath(p.url), isOrphan: false, isSelected: p.id === selectedId, onSelect },
        });
      });
    }
  }

  // Visually isolate orphan pages in a separate right-hand zone with no incoming edges
  const orphanStartX = Math.max(maxConnectedX + 120, 760);
  orphans.forEach((p, idx) => {
    const col = idx % 2;
    const row = Math.floor(idx / 2);
    flowNodes.push({
      id: p.id,
      type: 'pageNode',
      position: { x: orphanStartX + col * 240, y: 40 + row * 130 },
      data: { page: p, path: extractPath(p.url), isOrphan: true, isSelected: p.id === selectedId, onSelect },
    });
  });

  return flowNodes;
}

function WebsiteMapInner({ graph }: { graph: LinkGraphPayload }) {
  const allNodes = useMemo(() => graph.nodes ?? [], [graph.nodes]);
  const allEdges = useMemo(() => graph.edges ?? [], [graph.edges]);

  const [viewMode, setViewMode] = useState<ViewMode>('hierarchy');
  const [layoutMode, setLayoutMode] = useState<LayoutMode>('hierarchical');
  const [search, setSearch] = useState('');
  const [healthFilter, setHealthFilter] = useState<string>('all');
  const [typeFilter, setTypeFilter] = useState<string>('all');
  const [depthFilter, setDepthFilter] = useState<string>('all');
  const [showOrphans, setShowOrphans] = useState(true);
  const [selectedId, setSelectedId] = useState<string | null>(allNodes[0]?.id ?? null);

  const pageTypes = useMemo(() => {
    const set = new Set<string>();
    for (const n of allNodes) {
      if (n.page_type) set.add(n.page_type);
    }
    return [...set].sort();
  }, [allNodes]);

  const filteredNodes = useMemo(() => {
    return allNodes.filter((n) => {
      const isOrphan = n.status === 'orphan' || n.click_depth === null || n.click_depth === undefined;
      if (viewMode === 'orphans' && !isOrphan && n.status !== 'weak') return false;
      if (!showOrphans && isOrphan) return false;
      if (healthFilter !== 'all' && n.status !== healthFilter) return false;
      if (typeFilter !== 'all' && (n.page_type ?? '') !== typeFilter) return false;
      if (depthFilter !== 'all') {
        if (depthFilter === 'inf' && !isOrphan) return false;
        if (depthFilter !== 'inf' && String(n.click_depth ?? '') !== depthFilter) return false;
      }
      if (search.trim()) {
        const q = search.trim().toLowerCase();
        if (!n.url.toLowerCase().includes(q) && !(n.title ?? '').toLowerCase().includes(q)) return false;
      }
      return true;
    });
  }, [allNodes, viewMode, showOrphans, healthFilter, typeFilter, depthFilter, search]);

  const visibleIds = useMemo(() => new Set(filteredNodes.map((n) => n.id)), [filteredNodes]);

  const flowNodes = useMemo(
    () => layoutNodes(filteredNodes, layoutMode, selectedId, setSelectedId),
    [filteredNodes, layoutMode, selectedId],
  );

  // Only verified internal-link edges from the crawl dataset — never artificial category edges
  const flowEdges = useMemo<Edge[]>(() => {
    const urlToId = new Map(allNodes.map((n) => [n.url, n.id]));
    const result: Edge[] = [];
    allEdges.forEach((e, idx) => {
      const src = e.source ?? (e.source_url ? urlToId.get(e.source_url) : undefined);
      const tgt = e.target ?? (e.target_url ? urlToId.get(e.target_url) : undefined);
      if (!src || !tgt || !visibleIds.has(src) || !visibleIds.has(tgt) || src === tgt) return;
      const isHighlighted = selectedId && (src === selectedId || tgt === selectedId);
      // In hierarchy mode, keep edges subtle unless selected; in network mode, show all clearly
      result.push({
        id: `e-${idx}-${src}-${tgt}`,
        source: src,
        target: tgt,
        label: isHighlighted && e.anchor ? e.anchor.slice(0, 24) : undefined,
        animated: Boolean(isHighlighted),
        style: {
          stroke: e.is_broken
            ? 'var(--sev-critical)'
            : isHighlighted
              ? 'var(--accent-primary)'
              : 'var(--border-strong)',
          strokeWidth: isHighlighted ? 2 : 1.1,
          opacity: viewMode === 'network' || isHighlighted ? 0.9 : 0.45,
        },
        markerEnd: {
          type: MarkerType.ArrowClosed,
          color: e.is_broken
            ? 'var(--sev-critical)'
            : isHighlighted
              ? 'var(--accent-primary)'
              : 'var(--border-strong)',
        },
      });
    });
    return result.slice(0, 400);
  }, [allEdges, allNodes, visibleIds, selectedId, viewMode]);

  const selectedPage = useMemo(
    () => allNodes.find((n) => n.id === selectedId) ?? filteredNodes[0] ?? null,
    [allNodes, filteredNodes, selectedId],
  );

  const { incomingEdges, outgoingEdges, opportunities } = useMemo(() => {
    if (!selectedPage) return { incomingEdges: [], outgoingEdges: [], opportunities: [] };
    const idToUrl = new Map(allNodes.map((n) => [n.id, n.url]));
    const inc = allEdges
      .filter((e) => e.target === selectedPage.id || e.target_url === selectedPage.url)
      .map((e) => ({
        url: e.source_url ?? (e.source ? idToUrl.get(e.source) : undefined) ?? 'Unknown',
        anchor: e.anchor,
      }));
    const out = allEdges
      .filter((e) => e.source === selectedPage.id || e.source_url === selectedPage.url)
      .map((e) => ({
        url: e.target_url ?? (e.target ? idToUrl.get(e.target) : undefined) ?? 'Unknown',
        anchor: e.anchor,
      }));
    const opps = (graph.suggested_links ?? []).filter(
      (s) => s.target_url === selectedPage.url || s.source_url === selectedPage.url,
    );
    return { incomingEdges: inc, outgoingEdges: out, opportunities: opps };
  }, [selectedPage, allEdges, allNodes, graph.suggested_links]);

  // Bottom statistics strip
  const stats = useMemo(() => {
    const healthy = allNodes.filter((n) => n.status === 'healthy').length;
    const weak = allNodes.filter((n) => n.status === 'weak' || n.status === 'deep').length;
    const orphan = allNodes.filter(
      (n) => n.status === 'orphan' || n.click_depth === null || n.click_depth === undefined,
    ).length;
    const reachable = allNodes.filter((n) => typeof n.click_depth === 'number');
    const avgDepth =
      reachable.length > 0
        ? (reachable.reduce((sum, n) => sum + (n.click_depth ?? 0), 0) / reachable.length).toFixed(2)
        : '—';
    return { total: allNodes.length, healthy, weak, orphan, avgDepth };
  }, [allNodes]);

  return (
    <div className="space-y-3" role="region" aria-label="Internal Link Architecture Explorer">
      {/* A. Graph Toolbar */}
      <div className="flex flex-wrap items-center gap-2 rounded-card border border-line-subtle bg-surface p-3">
        <div className="inline-flex rounded-control border border-line-subtle bg-elevated p-0.5 text-[11px]">
          {(
            [
              ['hierarchy', 'Hierarchy'],
              ['network', 'Link Network'],
              ['orphans', 'Orphan & Weak'],
            ] as const
          ).map(([id, label]) => (
            <button
              key={id}
              type="button"
              onClick={() => setViewMode(id)}
              className={`rounded px-2.5 py-1 font-medium ${
                viewMode === id ? 'bg-surface text-accent shadow-sm' : 'text-ink-secondary'
              }`}
            >
              {label}
            </button>
          ))}
        </div>

        <div className="relative min-w-[180px] flex-1">
          <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink-muted" />
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search URL or title..."
            className="w-full rounded-control border border-line-subtle bg-elevated py-1.5 pl-8 pr-2.5 text-[12px] text-ink-primary"
          />
        </div>

        <select
          aria-label="Filter by health status"
          value={healthFilter}
          onChange={(e) => setHealthFilter(e.target.value)}
          className="rounded-control border border-line-subtle bg-elevated px-2.5 py-1.5 text-[11px] text-ink-primary"
        >
          <option value="all">Health: All</option>
          <option value="healthy">Healthy</option>
          <option value="weak">Weak</option>
          <option value="deep">Deep</option>
          <option value="orphan">Orphan</option>
        </select>

        {pageTypes.length > 0 ? (
          <select
            aria-label="Filter by page type"
            value={typeFilter}
            onChange={(e) => setTypeFilter(e.target.value)}
            className="rounded-control border border-line-subtle bg-elevated px-2.5 py-1.5 text-[11px] text-ink-primary"
          >
            <option value="all">Type: All</option>
            {pageTypes.map((t) => (
              <option key={t} value={t}>
                {t}
              </option>
            ))}
          </select>
        ) : null}

        <select
          aria-label="Filter by depth"
          value={depthFilter}
          onChange={(e) => setDepthFilter(e.target.value)}
          className="rounded-control border border-line-subtle bg-elevated px-2.5 py-1.5 text-[11px] text-ink-primary"
        >
          <option value="all">Depth: All</option>
          <option value="0">Depth 0 (Root)</option>
          <option value="1">Depth 1</option>
          <option value="2">Depth 2</option>
          <option value="3">Depth 3+</option>
          <option value="inf">Depth ∞ (Orphan)</option>
        </select>

        <select
          aria-label="Graph layout"
          value={layoutMode}
          onChange={(e) => setLayoutMode(e.target.value as LayoutMode)}
          className="rounded-control border border-line-subtle bg-elevated px-2.5 py-1.5 text-[11px] text-ink-primary"
        >
          <option value="hierarchical">Layout: Hierarchical</option>
          <option value="force">Layout: Force-Cluster</option>
          <option value="radial">Layout: Radial</option>
        </select>

        <label className="inline-flex cursor-pointer items-center gap-1.5 text-[11px] text-ink-secondary">
          <input
            type="checkbox"
            checked={showOrphans}
            onChange={(e) => setShowOrphans(e.target.checked)}
            className="rounded border-line-subtle"
          />
          Orphans
        </label>

        <ZoomFitButton />
      </div>

      {/* B. Main Graph (75%) + C. Right-Side Inspection Panel (25%) */}
      <div className="grid grid-cols-1 gap-3 lg:grid-cols-12">
        <div
          className="relative h-[540px] overflow-hidden rounded-card border border-line-subtle bg-canvas lg:col-span-9"
          aria-label="Website crawl graph canvas"
        >
          <ReactFlow
            nodes={flowNodes}
            edges={flowEdges}
            nodeTypes={NODE_TYPES}
            fitView
            minZoom={0.2}
            maxZoom={2}
            proOptions={{ hideAttribution: true }}
          >
            <Background gap={20} size={1} color="var(--border-subtle)" />
            <Controls showInteractive={false} />
            <MiniMap
              nodeColor={(n) => healthColors((n.data as PageNodeData).page.status).border}
              maskColor="rgba(0,0,0,0.08)"
            />
          </ReactFlow>
          {stats.orphan > 0 && showOrphans ? (
            <div className="pointer-events-none absolute right-3 top-3 inline-flex items-center gap-1.5 rounded-control border border-[var(--sev-critical)]/40 bg-[var(--sev-critical-bg)] px-2.5 py-1 text-[11px] font-medium text-[var(--sev-critical)]">
              <Unlink className="h-3.5 w-3.5" />
              {stats.orphan} Orphan{stats.orphan === 1 ? '' : 's'} isolated (Depth ∞ · 0 inlinks)
            </div>
          ) : null}
        </div>

        {/* C. Right-Side Inspection Panel */}
        <aside className="flex h-[540px] flex-col overflow-y-auto rounded-card border border-line-subtle bg-surface p-4 lg:col-span-3">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
            Page Inspection
          </div>
          {!selectedPage ? (
            <p className="mt-3 text-[12px] text-ink-muted">Click any node in the graph to inspect its links.</p>
          ) : (
            <div className="mt-2 space-y-4">
              <div>
                <span
                  className="inline-block rounded px-2 py-0.5 font-mono text-[10px] font-semibold uppercase"
                  style={{
                    backgroundColor: healthColors(selectedPage.status).badgeBg,
                    color: healthColors(selectedPage.status).badgeText,
                  }}
                >
                  {healthColors(selectedPage.status).label}
                </span>
                <div className="mt-1.5 break-all font-mono text-[12px] font-semibold text-ink-primary">
                  {extractPath(selectedPage.url)}
                </div>
                {selectedPage.title ? (
                  <div className="mt-0.5 text-[12px] text-ink-secondary">{selectedPage.title}</div>
                ) : null}
              </div>

              <dl className="grid grid-cols-2 gap-2 text-[12px]">
                <div className="rounded-control bg-elevated p-2">
                  <dt className="text-[10px] text-ink-muted">Internal Inlinks</dt>
                  <dd className="mt-0.5 font-mono text-[15px] font-semibold text-ink-primary">
                    {selectedPage.in_degree ?? 0}
                  </dd>
                </div>
                <div className="rounded-control bg-elevated p-2">
                  <dt className="text-[10px] text-ink-muted">Internal Outlinks</dt>
                  <dd className="mt-0.5 font-mono text-[15px] font-semibold text-ink-primary">
                    {selectedPage.out_degree ?? 0}
                  </dd>
                </div>
                <div className="rounded-control bg-elevated p-2">
                  <dt className="text-[10px] text-ink-muted">Click Depth</dt>
                  <dd className="mt-0.5 font-mono text-[15px] font-semibold text-ink-primary">
                    {selectedPage.click_depth ?? '∞'}
                  </dd>
                </div>
                <div className="rounded-control bg-elevated p-2">
                  <dt className="text-[10px] text-ink-muted">HTTP Status</dt>
                  <dd className="mt-0.5 font-mono text-[15px] font-semibold text-ink-primary">
                    {selectedPage.http_status ?? '—'}
                  </dd>
                </div>
              </dl>

              <a
                href={selectedPage.url}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1 text-[12px] font-medium text-accent hover:underline"
              >
                Open page URL <ExternalLink className="h-3 w-3" />
              </a>

              <div>
                <div className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
                  Incoming Links ({incomingEdges.length})
                </div>
                {incomingEdges.length === 0 ? (
                  <p className="mt-1 text-[11px] text-ink-muted">
                    No discovered incoming internal links.
                  </p>
                ) : (
                  <ul className="mt-1.5 space-y-1 text-[11px]">
                    {incomingEdges.slice(0, 8).map((e, i) => (
                      <li key={i} className="truncate rounded bg-elevated px-2 py-1 font-mono text-ink-secondary" title={e.url}>
                        {extractPath(e.url)}
                        {e.anchor ? <span className="ml-1 text-ink-muted">“{e.anchor}”</span> : null}
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              <div>
                <div className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
                  Outgoing Links ({outgoingEdges.length})
                </div>
                {outgoingEdges.length === 0 ? (
                  <p className="mt-1 text-[11px] text-ink-muted">No outgoing internal edges in graph payload.</p>
                ) : (
                  <ul className="mt-1.5 space-y-1 text-[11px]">
                    {outgoingEdges.slice(0, 8).map((e, i) => (
                      <li key={i} className="truncate rounded bg-elevated px-2 py-1 font-mono text-ink-secondary" title={e.url}>
                        {extractPath(e.url)}
                        {e.anchor ? <span className="ml-1 text-ink-muted">“{e.anchor}”</span> : null}
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              {opportunities.length > 0 ? (
                <div>
                  <div className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
                    Linking Opportunities ({opportunities.length})
                  </div>
                  <ul className="mt-1.5 space-y-1.5 text-[11px]">
                    {opportunities.slice(0, 5).map((o, i) => (
                      <li key={i} className="rounded border border-line-subtle bg-elevated p-2">
                        <div className="font-mono text-ink-primary">{extractPath(o.source_url)} → {extractPath(o.target_url)}</div>
                        {o.recommended_anchor ? (
                          <div className="text-ink-secondary">Anchor: “{o.recommended_anchor}”</div>
                        ) : null}
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}
            </div>
          )}
        </aside>
      </div>

      {/* D. Bottom Statistics Strip */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-card border border-line-subtle bg-surface px-4 py-2.5 text-[12px]">
        <div className="flex flex-wrap items-center gap-4 font-mono">
          <span className="text-ink-primary">
            Total discovered pages: <strong>{stats.total}</strong>
          </span>
          <span className="text-[var(--status-ok)]">
            Healthy: <strong>{stats.healthy}</strong>
          </span>
          <span className="text-[var(--sev-high)]">
            Weak: <strong>{stats.weak}</strong>
          </span>
          <span className="text-[var(--sev-critical)]">
            Orphan: <strong>{stats.orphan}</strong>
          </span>
        </div>
        <div className="font-mono text-[11px] text-ink-muted">
          Average crawl depth: <strong className="text-ink-primary">{stats.avgDepth}</strong> (reachable pages)
        </div>
      </div>
    </div>
  );
}

/** Interactive Website Crawl Graph / Internal Link Architecture Explorer. */
export function SeoWebsiteMap({ graph }: { graph: LinkGraphPayload | undefined }) {
  const nodes = graph?.nodes ?? [];

  if (nodes.length === 0) {
    return (
      <EmptyState
        title="No website map available"
        description="The backend returned 0 crawled pages for this audit, so no site structure could be built."
      />
    );
  }

  return (
    <ReactFlowProvider>
      <WebsiteMapInner graph={graph!} />
    </ReactFlowProvider>
  );
}

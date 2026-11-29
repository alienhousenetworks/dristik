import { useMemo, useState } from 'react';
import { ChevronDown, ChevronRight, FileText, Folder } from 'lucide-react';
import { EmptyState } from '@/components/states/DataStates';
import type { LinkGraphNode, LinkGraphPayload } from './seoTypes';

interface TreeNode {
  segment: string;
  path: string;
  page?: LinkGraphNode;
  children: Map<string, TreeNode>;
}

const STATUS_STYLE: Record<string, string> = {
  healthy: 'text-[var(--status-ok)]',
  weak: 'text-[var(--sev-medium)]',
  deep: 'text-[var(--sev-high)]',
  orphan: 'text-[var(--sev-critical)]',
};

function buildTree(nodes: LinkGraphNode[]): TreeNode {
  const root: TreeNode = { segment: '/', path: '/', children: new Map() };
  for (const n of nodes) {
    let pathname = '/';
    try {
      pathname = new URL(n.url).pathname || '/';
    } catch {
      pathname = n.url;
    }
    const segs = pathname.split('/').filter(Boolean);
    let cur = root;
    let acc = '';
    for (const seg of segs) {
      acc += `/${seg}`;
      let next = cur.children.get(seg);
      if (!next) {
        next = { segment: seg, path: acc, children: new Map() };
        cur.children.set(seg, next);
      }
      cur = next;
    }
    cur.page = n;
  }
  return root;
}

function countPages(t: TreeNode): number {
  let c = t.page ? 1 : 0;
  for (const ch of t.children.values()) c += countPages(ch);
  return c;
}

function Row({ node, level }: { node: TreeNode; level: number }) {
  const [open, setOpen] = useState(level < 2);
  const kids = [...node.children.values()].sort((a, b) => a.segment.localeCompare(b.segment));
  const p = node.page;
  return (
    <li>
      <div
        className="flex items-center gap-2 rounded px-2 py-1 text-[12px] hover:bg-elevated"
        style={{ paddingLeft: `${level * 16 + 8}px` }}
      >
        {kids.length > 0 ? (
          <button
            type="button"
            aria-label={open ? `Collapse ${node.path}` : `Expand ${node.path}`}
            onClick={() => setOpen((o) => !o)}
            className="text-ink-muted"
          >
            {open ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
          </button>
        ) : (
          <span className="w-3.5" />
        )}
        {p ? <FileText className="h-3.5 w-3.5 text-ink-muted" /> : <Folder className="h-3.5 w-3.5 text-ink-muted" />}
        <span className="font-mono text-ink-primary">{node.segment}</span>
        {p ? (
          <>
            <span className="truncate text-ink-secondary">{p.title && p.title !== 'Untitled' ? `— ${p.title}` : ''}</span>
            <span className="ml-auto flex shrink-0 items-center gap-3 font-mono text-[11px] text-ink-muted">
              <span title="Click depth from homepage">d{p.click_depth ?? '∞'}</span>
              <span title="Inlinks">↓{p.in_degree ?? 0}</span>
              <span title="Outlinks">↑{p.out_degree ?? 0}</span>
              {p.http_status ? <span>{p.http_status}</span> : null}
              <span className={STATUS_STYLE[p.status ?? ''] ?? ''}>{p.status ?? '—'}</span>
            </span>
          </>
        ) : (
          <span className="ml-auto font-mono text-[11px] text-ink-muted">{countPages(node)} pages</span>
        )}
      </div>
      {open && kids.length > 0 ? (
        <ul>
          {kids.map((k) => (
            <Row key={k.path} node={k} level={level + 1} />
          ))}
        </ul>
      ) : null}
    </li>
  );
}

/** Website map: URL-hierarchy tree of crawled pages with depth, link and health data from the link graph. */
export function SeoWebsiteMap({ graph }: { graph: LinkGraphPayload | undefined }) {
  const nodes = useMemo(() => graph?.nodes ?? [], [graph]);
  const tree = useMemo(() => buildTree(nodes), [nodes]);

  if (nodes.length === 0) {
    return (
      <EmptyState
        title="No website map available"
        description="The backend returned 0 crawled pages for this audit, so no site structure could be built."
      />
    );
  }

  return (
    <div className="space-y-4">
      <div className="rounded-card border border-line-subtle bg-surface p-3">
        <div className="mb-2 flex items-center justify-between px-2 text-[11px] text-ink-muted">
          <span>
            {graph?.domain} · {nodes.length} pages · d = click depth, ↓ inlinks, ↑ outlinks
          </span>
        </div>
        <ul role="tree" aria-label="Website map">
          <Row node={tree} level={0} />
        </ul>
      </div>
      {(graph?.clusters ?? []).length > 0 ? (
        <div className="flex flex-wrap gap-2">
          {graph!.clusters!.map((c) => (
            <span
              key={c.cluster_id}
              className="rounded-control border border-line-subtle bg-surface px-2.5 py-1 font-mono text-[11px] text-ink-secondary"
            >
              {c.name} · {c.node_count}
            </span>
          ))}
        </div>
      ) : null}
    </div>
  );
}

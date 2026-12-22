import { useMemo, useState } from 'react';
import { ChevronDown, ChevronRight, ExternalLink, Search, Wrench } from 'lucide-react';
import { Link } from '@/lib/projectRouting';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { cn } from '@/lib/cn';
import { useActiveAudit } from '@/lib/useActiveAudit';
import { useActiveProject } from '@/stores/projectStore';
import type { WorkContext } from './context';
import { useCapabilities } from './ExplorePage';
import { MethodBadge, OperationPanel } from './OperationPanel';

export interface ScopedToolsPanelProps {
  title: string;
  description?: string;
  /** Route path prefixes in capabilities.json (e.g. `['/geo-pipeline/', '/geo/']`). */
  prefixes: string[];
  scope?: 'project' | 'workspace';
  defaultOpen?: boolean;
}

/**
 * Lazy-loaded collapsible panel embedding the live OpenAPI-backed tools from Explore
 * directly inside their dedicated feature page — zero duplicate forms, zero eager load.
 */
export function ScopedToolsPanel({
  title,
  description = 'Advanced backend operations powered by the live API schema. Inputs are prefilled from your active project and audit.',
  prefixes,
  scope = 'project',
  defaultOpen = false,
}: ScopedToolsPanelProps) {
  const [open, setOpen] = useState(defaultOpen);
  const [query, setQuery] = useState('');
  const [selectedId, setSelectedId] = useState<string | null>(null);

  return (
    <section className="rounded-card border border-line-subtle bg-surface" aria-label={title}>
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center justify-between gap-3 px-4 py-3 text-left hover:bg-elevated/50"
      >
        <div className="flex items-center gap-2">
          {open ? (
            <ChevronDown className="h-4 w-4 text-ink-muted" />
          ) : (
            <ChevronRight className="h-4 w-4 text-ink-muted" />
          )}
          <Wrench className="h-4 w-4 text-accent" />
          <span className="text-[13px] font-semibold text-ink-primary">{title}</span>
        </div>
        <span className="text-[11px] text-ink-muted">{open ? 'Hide tools' : 'Expand tools'}</span>
      </button>

      {open ? (
        <ScopedToolsBody
          description={description}
          prefixes={prefixes}
          scope={scope}
          query={query}
          setQuery={setQuery}
          selectedId={selectedId}
          setSelectedId={setSelectedId}
        />
      ) : null}
    </section>
  );
}

function ScopedToolsBody({
  description,
  prefixes,
  scope,
  query,
  setQuery,
  selectedId,
  setSelectedId,
}: {
  description: string;
  prefixes: string[];
  scope: 'project' | 'workspace';
  query: string;
  setQuery: (v: string) => void;
  selectedId: string | null;
  setSelectedId: (v: string | null) => void;
}) {
  const manifest = useCapabilities();
  const { project } = useActiveProject();
  const { auditId } = useActiveAudit(null, 50);

  const ctx: WorkContext = useMemo(
    () =>
      scope === 'project' && project
        ? {
            projectId: project.project_id,
            domain: project.primary_domain,
            brandName: project.brand?.brand_name || project.name,
            competitors: (project.competitors ?? []).map((c) => c.hostname),
            auditId,
          }
        : { projectId: null, domain: null, brandName: null, competitors: [], auditId: null },
    [scope, project, auditId],
  );

  const ops = useMemo(() => {
    const all = manifest.data?.operations ?? [];
    const matched = all.filter((o) => prefixes.some((p) => o.path.startsWith(p)));
    const q = query.trim().toLowerCase();
    if (!q) return matched;
    return matched.filter((o) =>
      `${o.summary} ${o.path} ${o.tag}`.toLowerCase().includes(q),
    );
  }, [manifest.data, prefixes, query]);

  const activeOp = ops.find((o) => o.id === selectedId) ?? ops[0] ?? null;

  if (manifest.isLoading) {
    return (
      <div className="border-t border-line-subtle p-4">
        <LoadingSkeleton rows={4} />
      </div>
    );
  }
  if (manifest.isError) {
    return (
      <div className="border-t border-line-subtle p-4">
        <ErrorState error={manifest.error} onRetry={() => void manifest.refetch()} />
      </div>
    );
  }

  return (
    <div className="space-y-3 border-t border-line-subtle p-4">
      <p className="text-[12px] text-ink-secondary">{description}</p>
      <div className="grid gap-4 lg:grid-cols-[minmax(0,320px)_minmax(0,1fr)]">
        <div className="space-y-2">
          <label className="flex items-center gap-2 rounded-control border border-line-subtle bg-elevated px-2.5 py-1.5">
            <Search className="h-3.5 w-3.5 text-ink-muted" aria-hidden />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder={`Filter ${ops.length} operations`}
              className="w-full bg-transparent text-[12px] text-ink-primary placeholder:text-ink-muted focus:outline-none"
            />
          </label>
          <div className="max-h-96 space-y-1 overflow-y-auto pr-1">
            {ops.map((o) => (
              <button
                key={o.id}
                type="button"
                onClick={() => setSelectedId(o.id)}
                className={cn(
                  'flex w-full items-start gap-2 rounded-control border px-2.5 py-2 text-left text-[12px] transition',
                  activeOp?.id === o.id
                    ? 'border-accent bg-accent/10 text-ink-primary'
                    : 'border-line-subtle bg-elevated/40 text-ink-secondary hover:bg-elevated',
                )}
              >
                <MethodBadge method={o.method} />
                <div className="min-w-0 flex-1">
                  <div className="truncate font-medium text-ink-primary">{o.summary}</div>
                  <div className="truncate font-mono text-[10px] text-ink-muted">{o.path}</div>
                </div>
              </button>
            ))}
            {ops.length === 0 ? (
              <div className="py-4 text-center text-[12px] text-ink-muted">No matching operations.</div>
            ) : null}
          </div>
        </div>
        <div className="min-w-0 space-y-2">
          {activeOp ? (
            <>
              <div className="flex justify-end">
                <Link
                  to={`${scope === 'project' ? '/explore' : '/workspace/explore'}/tool/${encodeURIComponent(activeOp.id)}`}
                  className="inline-flex items-center gap-1.5 rounded-control border border-line-subtle bg-elevated px-2.5 py-1 text-[12px] font-medium text-accent hover:bg-surface"
                >
                  <ExternalLink className="h-3.5 w-3.5" />
                  Open dedicated screen
                </Link>
              </div>
              <OperationPanel key={activeOp.id} op={activeOp} ctx={ctx} />
            </>
          ) : (
            <div className="rounded-control border border-line-subtle p-4 text-[12px] text-ink-muted">
              Select an operation to configure and run it.
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

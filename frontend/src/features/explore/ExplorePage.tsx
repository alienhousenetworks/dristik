import { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useSearchParams } from 'react-router-dom';
import { Search, ExternalLink } from 'lucide-react';
import { Link } from '@/lib/projectRouting';
import { isSystemAdmin } from '@/api/types';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { useAuth } from '@/features/auth-public/useAuth';
import { cn } from '@/lib/cn';
import { useActiveAudit } from '@/lib/useActiveAudit';
import { useActiveProject } from '@/stores/projectStore';
import type { WorkContext } from './context';
import { MethodBadge, OperationPanel } from './OperationPanel';
import type { CapabilityArea, CapabilityManifest, Operation } from './types';

/** The manifest is large; it loads only when this page opens and is cached for the session. */
export function useCapabilities() {
  return useQuery({
    queryKey: ['explore', 'manifest'],
    queryFn: async () => (await import('./capabilities.json')).default as unknown as CapabilityManifest,
    staleTime: Infinity,
    gcTime: Infinity,
  });
}

function matches(op: Operation, q: string): boolean {
  if (!q) return true;
  const hay = `${op.summary} ${op.description} ${op.path} ${op.tag}`.toLowerCase();
  return q.split(/\s+/).every((t) => hay.includes(t));
}

function useWorkContext(scope: 'project' | 'workspace'): WorkContext {
  const { project } = useActiveProject();
  const { auditId } = useActiveAudit(null, 50);
  return useMemo(
    () =>
      scope === 'project' && project
        ? {
            projectId: project.project_id,
            domain: project.primary_domain,
            brandName: project.brand?.brand_name || project.name,
            competitors: project.competitors.map((c) => c.hostname),
            auditId,
          }
        : { projectId: null, domain: null, brandName: null, competitors: [], auditId: null },
    [scope, project, auditId],
  );
}

/**
 * Every backend capability that has no dedicated screen, organised by product area, with
 * generated forms and result views. Project scope: `/p/:id/explore`; workspace: `/workspace/explore`.
 */
export function ExplorePage({ scope }: { scope: 'project' | 'workspace' }) {
  const manifest = useCapabilities();
  const { user } = useAuth();
  const staff = isSystemAdmin(user);
  const ctx = useWorkContext(scope);
  const [params, setParams] = useSearchParams();
  const [query, setQuery] = useState('');

  const areas: CapabilityArea[] = useMemo(
    () => (manifest.data?.areas ?? []).filter((a) => a.scope === scope && (!a.staff_only || staff)),
    [manifest.data, scope, staff],
  );
  const areaIds = useMemo(() => new Set(areas.map((a) => a.id)), [areas]);
  const ops = useMemo(() => (manifest.data?.operations ?? []).filter((o) => areaIds.has(o.area)), [manifest.data, areaIds]);
  const q = query.trim().toLowerCase();

  const areaId = params.get('area') && areaIds.has(params.get('area')!) ? params.get('area')! : areas[0]?.id ?? null;
  const area = areas.find((a) => a.id === areaId) ?? null;
  const listed = ops.filter((o) => (q ? true : o.area === areaId) && matches(o, q));
  const selected = ops.find((o) => o.id === params.get('op')) ?? null;

  const select = (next: { area?: string; op?: string | null }) => {
    const sp = new URLSearchParams(params);
    if (next.area) sp.set('area', next.area);
    if (next.op === null) sp.delete('op');
    else if (next.op) sp.set('op', next.op);
    setParams(sp, { replace: false });
  };

  const byTag = useMemo(() => {
    const groups = new Map<string, Operation[]>();
    for (const o of listed) groups.set(o.tag, [...(groups.get(o.tag) ?? []), o]);
    return [...groups.entries()];
  }, [listed]);

  const title = scope === 'project' ? 'More capabilities' : 'Workspace capabilities';
  const description =
    scope === 'project'
      ? 'Every analysis, engine and control the platform offers for this project beyond the main pages. Inputs are filled in from the current project and audit.'
      : 'Connections, data sources and administration for the whole organisation.';

  if (manifest.isLoading) return <LoadingSkeleton rows={8} />;
  if (manifest.isError) return <ErrorState error={manifest.error} onRetry={() => void manifest.refetch()} />;
  if (!areas.length) {
    return (
      <>
        <PageHeader title={title} description={description} />
        <EmptyState title="Nothing here for your role" description="These capabilities need a staff account." />
      </>
    );
  }

  return (
    <div className="space-y-5">
      <PageHeader title={title} description={description} />
      <div className="grid gap-5 lg:grid-cols-[230px_minmax(0,340px)_minmax(0,1fr)]">
        <nav aria-label="Capability areas" className="space-y-1">
          <label className="mb-2 flex items-center gap-2 rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 focus-within:border-accent">
            <Search className="h-3.5 w-3.5 text-ink-muted" aria-hidden />
            <span className="sr-only">Search capabilities</span>
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder={`Search ${ops.length} capabilities`}
              className="w-full bg-transparent text-[13px] text-ink-primary placeholder:text-ink-muted focus:outline-none focus:shadow-none"
            />
          </label>
          {areas.map((a) => {
            const count = ops.filter((o) => o.area === a.id).length;
            const active = !q && a.id === areaId;
            return (
              <button
                key={a.id}
                type="button"
                onClick={() => {
                  setQuery('');
                  select({ area: a.id, op: null });
                }}
                aria-current={active ? 'true' : undefined}
                className={cn(
                  'flex w-full items-center justify-between rounded-control px-2.5 py-1.5 text-left text-[13px]',
                  active ? 'bg-accent-soft font-medium text-accent' : 'text-ink-secondary hover:bg-elevated hover:text-ink-primary',
                )}
              >
                <span className="truncate">{a.label}</span>
                <span className="ml-2 font-mono text-[11px] text-ink-muted">{count}</span>
              </button>
            );
          })}
        </nav>

        <div className="min-w-0 space-y-3">
          {!q && area ? <p className="text-[12px] leading-relaxed text-ink-secondary">{area.description}</p> : null}
          {q ? <p className="text-[12px] text-ink-muted">{listed.length} matches across all areas</p> : null}
          {byTag.length === 0 ? <p className="text-[13px] text-ink-muted">No capabilities match “{query}”.</p> : null}
          <div className="max-h-[70vh] space-y-4 overflow-y-auto pr-1">
            {byTag.map(([tag, items]) => (
              <div key={tag}>
                <h3 className="mb-1 text-[12px] font-medium text-ink-muted">{tag}</h3>
                <ul className="space-y-0.5">
                  {items.map((o) => (
                    <li key={o.id}>
                      <button
                        type="button"
                        onClick={() => select({ area: o.area, op: o.id })}
                        aria-current={selected?.id === o.id ? 'true' : undefined}
                        className={cn(
                          'flex w-full items-start gap-2 rounded-control px-2 py-1.5 text-left',
                          selected?.id === o.id ? 'bg-elevated' : 'hover:bg-elevated/60',
                        )}
                      >
                        <MethodBadge method={o.method} />
                        <span className="min-w-0">
                          <span className="block truncate text-[13px] text-ink-primary">{o.summary}</span>
                          <span className="block truncate font-mono text-[10px] text-ink-muted">{o.path}</span>
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        </div>

        <div className="min-w-0 space-y-2">
          {selected ? (
            <>
              <div className="flex justify-end">
                <Link
                  to={`${scope === 'project' ? '/explore' : '/workspace/explore'}/tool/${encodeURIComponent(selected.id)}`}
                  className="inline-flex items-center gap-1.5 rounded-control border border-line-subtle bg-surface px-2.5 py-1 text-[12px] font-medium text-accent hover:bg-elevated"
                >
                  <ExternalLink className="h-3.5 w-3.5" />
                  Open dedicated screen
                </Link>
              </div>
              <OperationPanel key={`${selected.id}:${ctx.projectId ?? ''}:${ctx.auditId ?? ''}`} op={selected} ctx={ctx} />
            </>
          ) : (
            <EmptyState title="Choose a capability" description="Pick one from the list to see what it needs and run it." />
          )}
        </div>
      </div>
    </div>
  );
}

import { useEffect, useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import { ChevronRight } from 'lucide-react';
import { useLocation } from 'react-router-dom';
import { api } from '@/api/client';
import type { EngineSource } from '@/api/types';
import { useUiStore } from '@/stores/uiStore';
import { EngineChip } from '@/components/trust/IntegrityStrip';
import { formatAuditDateTime } from '@/lib/exactReason';
import { useActiveAudit } from '@/lib/useActiveAudit';
import { toLogicalPath } from '@/app/projectScope';
import { useActiveProject, useUrlProjectId } from '@/stores/projectStore';

interface WorkspaceItem {
  id?: string;
  workspace_id?: string;
  name?: string;
}

function resolveActiveEngine(pathname: string): EngineSource {
  if (pathname.startsWith('/seo')) return 'SEO Engine';
  if (pathname.startsWith('/aeo')) return 'AEO Enterprise';
  if (
    pathname.startsWith('/geo/visibility') ||
    pathname.startsWith('/geo/platforms') ||
    pathname.startsWith('/geo/prompts') ||
    pathname.startsWith('/geo/citations') ||
    pathname.startsWith('/geo/live-citations')
  ) {
    return 'GEO Pipeline';
  }
  if (pathname.startsWith('/geo')) return 'GEO Enterprise';
  if (
    pathname.startsWith('/cro/behavioural') ||
    pathname.startsWith('/cro/funnels') ||
    pathname.startsWith('/cro/segments')
  ) {
    return 'Behavioural';
  }
  if (pathname.startsWith('/cro')) return 'CRO Enterprise';
  return 'Core';
}

export function ContextBar() {
  const { pathname } = useLocation();
  const context = useUiStore((s) => s.context);
  const setContext = useUiStore((s) => s.setContext);
  const activeEngine = resolveActiveEngine(toLogicalPath(pathname));
  const onProjectPage = Boolean(useUrlProjectId());
  const { project } = useActiveProject();
  const { audit } = useActiveAudit(null, 50);

  const workspacesQuery = useQuery({
    queryKey: ['workspaces', 'list'],
    queryFn: () => api.get<WorkspaceItem[] | { workspaces?: WorkspaceItem[] }>('/workspaces'),
    staleTime: 60_000,
    retry: false,
  });

  const workspaces: WorkspaceItem[] = useMemo(
    () =>
      Array.isArray(workspacesQuery.data)
        ? workspacesQuery.data
        : workspacesQuery.data?.workspaces ?? [],
    [workspacesQuery.data],
  );

  useEffect(() => {
    const first = workspaces[0];
    if (!context.workspaceId && first) {
      const wid = first.workspace_id || first.id || null;
      const wname = first.name || null;
      if (wid || wname) {
        setContext({ workspaceId: wid, workspaceName: wname });
      }
    }
  }, [context.workspaceId, workspaces, setContext]);

  return (
    <div
      aria-label="Active workspace context"
      className="flex flex-wrap items-center justify-between gap-2 border-b border-line-subtle bg-elevated/60 px-4 py-2 text-[12px] lg:px-6"
    >
      <div className="flex flex-wrap items-center gap-2 text-ink-secondary">
        <span className="text-[11px] text-ink-muted">Workspace:</span>
        {workspaces.length > 1 ? (
          <select
            aria-label="Active workspace"
            value={context.workspaceId ?? ''}
            onChange={(e) => {
              const found = workspaces.find((w) => (w.workspace_id || w.id) === e.target.value);
              setContext({
                workspaceId: e.target.value || null,
                workspaceName: found?.name ?? null,
              });
            }}
            className="rounded-control border border-line-subtle bg-surface px-2 py-0.5 text-[11px] font-medium text-ink-primary"
          >
            {workspaces.map((w) => {
              const id = w.workspace_id || w.id || '';
              return (
                <option key={id} value={id}>
                  {w.name || id}
                </option>
              );
            })}
          </select>
        ) : (
          <span className="font-medium text-ink-primary">
            {context.workspaceName ?? context.organizationName ?? 'Active workspace'}
          </span>
        )}

        {onProjectPage && project ? (
          <>
            <ChevronRight className="h-3.5 w-3.5 text-ink-muted" />
            <span className="text-[11px] text-ink-muted">Project:</span>
            <span className="font-medium text-ink-primary">{project.name}</span>
            <span className="font-mono text-[11px] text-ink-muted">{project.primary_domain}</span>
          </>
        ) : null}
        {onProjectPage && audit ? (
          <>
            <ChevronRight className="h-3.5 w-3.5 text-ink-muted" />
            <span className="font-medium text-ink-primary break-all">{audit.website_url || audit.domain}</span>
            <span className="font-mono text-[11px] text-ink-muted">{formatAuditDateTime(audit)}</span>
            <span className="font-mono text-[11px] text-ink-primary">{audit.analysis_id}</span>
            <span className="rounded border border-line-subtle bg-surface px-2 py-0.5 font-mono text-[11px] text-ink-secondary">
              {String(audit.status)}
            </span>
          </>
        ) : null}
      </div>

      <div className="flex items-center gap-2">
        <span className="text-[11px] text-ink-muted">Engine:</span>
        <EngineChip engine={activeEngine} />
      </div>
    </div>
  );
}

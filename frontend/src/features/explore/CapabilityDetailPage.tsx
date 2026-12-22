import { useMemo } from 'react';
import { useParams } from 'react-router-dom';
import { ArrowLeft } from 'lucide-react';
import { Link } from '@/lib/projectRouting';
import { isSystemAdmin } from '@/api/types';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { useAuth } from '@/features/auth-public/useAuth';
import { useActiveAudit } from '@/lib/useActiveAudit';
import { useActiveProject } from '@/stores/projectStore';
import type { WorkContext } from './context';
import { useCapabilities } from './ExplorePage';
import { MethodBadge, OperationPanel } from './OperationPanel';

/** Deterministic, URL-safe slug for any operation ID (e.g. `POST /geo-pipeline/citation-gap`). */
export function operationSlug(opId: string): string {
  return encodeURIComponent(opId);
}

/**
 * Dedicated full-screen page for any single capability/API operation from `capabilities.json`.
 * Routes: `/p/:projectId/explore/tool/:slug` (project) and `/workspace/explore/tool/:slug` (workspace).
 */
export function CapabilityDetailPage({ scope }: { scope: 'project' | 'workspace' }) {
  const { slug = '' } = useParams<{ slug: string }>();
  const opId = useMemo(() => {
    try {
      return decodeURIComponent(slug);
    } catch {
      return slug;
    }
  }, [slug]);

  const manifest = useCapabilities();
  const { user } = useAuth();
  const staff = isSystemAdmin(user);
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

  const backTo = scope === 'project' ? '/explore' : '/workspace/explore';

  if (manifest.isLoading) return <LoadingSkeleton rows={6} />;
  if (manifest.isError) return <ErrorState error={manifest.error} onRetry={() => void manifest.refetch()} />;

  const op = (manifest.data?.operations ?? []).find((o) => o.id === opId) ?? null;
  const area = op ? (manifest.data?.areas ?? []).find((a) => a.id === op.area) ?? null : null;

  if (!op || (area?.staff_only && !staff)) {
    return (
      <div className="space-y-4">
        <Link
          to={backTo}
          className="inline-flex items-center gap-1.5 text-[12px] text-ink-secondary hover:text-ink-primary"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          Back to {scope === 'project' ? 'More capabilities' : 'Workspace capabilities'}
        </Link>
        <EmptyState
          title="Capability not found"
          description="This operation does not exist or requires a staff account."
        />
      </div>
    );
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-2 text-[12px] text-ink-muted">
        <Link
          to={backTo}
          className="inline-flex items-center gap-1 text-ink-secondary hover:text-accent"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          {scope === 'project' ? 'More capabilities' : 'Workspace capabilities'}
        </Link>
        {area ? (
          <>
            <span>/</span>
            <Link to={`${backTo}?area=${encodeURIComponent(area.id)}`} className="hover:text-accent">
              {area.label}
            </Link>
          </>
        ) : null}
        <span>/</span>
        <span className="text-ink-primary">{op.tag}</span>
      </div>

      <PageHeader
        title={op.summary}
        description={op.description || `Run ${op.method} ${op.path} with live project context.`}
        actions={
          <div className="flex items-center gap-2 rounded-control border border-line-subtle bg-elevated px-2.5 py-1.5">
            <MethodBadge method={op.method} />
            <span className="font-mono text-[11px] text-ink-primary">{op.path}</span>
          </div>
        }
      />

      <OperationPanel
        key={`${op.id}:${ctx.projectId ?? ''}:${ctx.auditId ?? ''}`}
        op={op}
        ctx={ctx}
      />
    </div>
  );
}

import { useEffect } from 'react';
import { Navigate, Outlet, useLocation, useNavigate, useParams } from 'react-router-dom';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { useProjects } from '@/features/projects/api';
import { useActiveProject, useProjectStore } from '@/stores/projectStore';
import { PROJECT_HOME, toProjectPath } from './projectScope';

function Frame({ children }: { children: React.ReactNode }) {
  return <div className="mx-auto max-w-workspace">{children}</div>;
}

/**
 * Guards `/p/:projectId/*`: the project must belong to the signed-in organization. Keyed by
 * project so every page below starts fresh when the project changes (no state from the last
 * project is ever shown under the new one).
 */
export function ProjectScope() {
  const { projectId } = useParams<{ projectId: string }>();
  const navigate = useNavigate();
  const { data, isLoading, error, refetch } = useProjects(false);
  const setActive = useProjectStore((s) => s.setActiveProject);
  const activeId = useProjectStore((s) => s.activeProjectId);
  const project = data?.projects.find((p) => p.project_id === projectId) ?? null;

  useEffect(() => {
    if (project && project.project_id !== activeId) setActive(project.project_id);
  }, [project, activeId, setActive]);

  if (isLoading) {
    return (
      <Frame>
        <LoadingSkeleton rows={6} />
      </Frame>
    );
  }
  if (error) {
    return (
      <Frame>
        <ErrorState error={error} onRetry={() => void refetch()} />
      </Frame>
    );
  }
  if (!project) {
    return (
      <Frame>
        <EmptyState
          title="Project not found"
          description="This project does not exist, was archived, or belongs to another organization. Choose one of your projects to continue."
          actionLabel="Go to projects"
          onAction={() => navigate('/projects', { replace: true })}
        />
      </Frame>
    );
  }
  return <Outlet key={project.project_id} />;
}

/**
 * Old project URLs without `/p/:projectId` (bookmarks, links in emails, code that still writes
 * logical paths) open in the active project, keeping the rest of the URL.
 */
export function LegacyProjectRedirect() {
  const { pathname, search, hash } = useLocation();
  const { project, projects, isLoading, error } = useActiveProject();

  if (isLoading) return <LoadingSkeleton rows={6} />;
  if (error) return <ErrorState error={error} />;
  if (!project) {
    return <Navigate to={projects.length ? '/projects' : '/projects?new=1'} replace />;
  }
  return <Navigate to={toProjectPath(`${pathname}${search}${hash}`, project.project_id)} replace />;
}

/** `/`: the active project's home, or project setup when there is none yet. */
export function HomeRedirect() {
  const { project, isLoading, error } = useActiveProject();
  if (isLoading) return <LoadingSkeleton rows={6} />;
  if (error) return <ErrorState error={error} />;
  if (!project) return <Navigate to="/projects?new=1" replace />;
  return <Navigate to={toProjectPath(PROJECT_HOME, project.project_id)} replace />;
}

/** `/projects/:id` (old settings URL) -> `/p/:id/settings`. */
export function ProjectSettingsRedirect() {
  const { id } = useParams<{ id: string }>();
  const { search, hash } = useLocation();
  return <Navigate to={`${toProjectPath('/settings', id ?? null)}${search}${hash}`} replace />;
}

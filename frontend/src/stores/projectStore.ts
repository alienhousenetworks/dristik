import { useEffect } from 'react';
import { useProjects, type Project } from '@/features/projects/api';
import { useProjectStore, useUrlProjectId } from './projectSelection';

export { useActiveProjectId, useProjectStore, useUrlProjectId } from './projectSelection';

/**
 * Resolves the active project against the server list. On project pages the URL decides
 * (an unknown id resolves to null and the route shows "project not found"); elsewhere the last
 * used project, then the default project, then the first one.
 */
export function useActiveProject(): {
  project: Project | null;
  projects: Project[];
  isLoading: boolean;
  error: unknown;
  marketCountry: string | null;
} {
  const { data, isLoading, error } = useProjects(false);
  const urlId = useUrlProjectId();
  const activeId = useProjectStore((s) => s.activeProjectId);
  const setActive = useProjectStore((s) => s.setActiveProject);
  const marketCountry = useProjectStore((s) => s.marketCountry);
  const projects = data?.projects ?? [];
  const resolved = urlId
    ? projects.find((p) => p.project_id === urlId) ?? null
    : projects.find((p) => p.project_id === activeId) ?? projects.find((p) => p.is_default) ?? projects[0] ?? null;

  useEffect(() => {
    // Remember the project in use; an unknown URL id never overwrites the stored one.
    if (isLoading || error) return;
    const next = resolved?.project_id ?? (urlId ? activeId : null);
    if (next !== activeId) setActive(next);
  }, [isLoading, error, resolved?.project_id, urlId, activeId, setActive]);

  const defaultCountry = resolved?.markets.find((m) => m.is_default)?.country ?? null;
  return { project: resolved, projects, isLoading, error, marketCountry: marketCountry ?? defaultCountry };
}

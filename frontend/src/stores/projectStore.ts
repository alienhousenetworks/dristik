import { useEffect } from 'react';
import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import { useProjects, type Project } from '@/features/projects/api';

/**
 * The active project and market, shared by every workspace. Only ids are stored on the device;
 * the project itself always comes from the server, so a project from another organization can
 * never be shown after an account switch (its id simply does not resolve).
 */
interface ProjectState {
  activeProjectId: string | null;
  /** ISO country override for research tools; null means "use the project's default market". */
  marketCountry: string | null;
  setActiveProject: (id: string | null) => void;
  setMarketCountry: (code: string | null) => void;
}

export const useProjectStore = create<ProjectState>()(
  persist(
    (set) => ({
      activeProjectId: null,
      marketCountry: null,
      setActiveProject: (id) => set({ activeProjectId: id, marketCountry: null }),
      setMarketCountry: (code) => set({ marketCountry: code }),
    }),
    { name: 'dristik-active-project' },
  ),
);

/** Resolves the active project against the server list, falling back to the default project. */
export function useActiveProject(): {
  project: Project | null;
  projects: Project[];
  isLoading: boolean;
  error: unknown;
  marketCountry: string | null;
} {
  const { data, isLoading, error } = useProjects(false);
  const activeId = useProjectStore((s) => s.activeProjectId);
  const setActive = useProjectStore((s) => s.setActiveProject);
  const marketCountry = useProjectStore((s) => s.marketCountry);
  const projects = data?.projects ?? [];
  const resolved = projects.find((p) => p.project_id === activeId) ?? projects.find((p) => p.is_default) ?? projects[0] ?? null;

  useEffect(() => {
    if (!isLoading && (resolved?.project_id ?? null) !== activeId) {
      setActive(resolved?.project_id ?? null);
    }
  }, [isLoading, resolved?.project_id, activeId, setActive]);

  const defaultCountry = resolved?.markets.find((m) => m.is_default)?.country ?? null;
  return { project: resolved, projects, isLoading, error, marketCountry: marketCountry ?? defaultCountry };
}

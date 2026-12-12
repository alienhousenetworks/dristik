import { useLocation } from 'react-router-dom';
import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import { parseProjectUrl } from '@/app/projectScope';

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

/** The project in the current URL (`/p/:projectId/...`), or null on workspace pages. */
export function useUrlProjectId(): string | null {
  const { pathname } = useLocation();
  return parseProjectUrl(pathname)?.projectId ?? null;
}

/**
 * The project id the app is working in: the URL's project on project pages, otherwise the last
 * project used on this device. Not validated against the server; use `useActiveProject` for that.
 */
export function useActiveProjectId(): string | null {
  const urlId = useUrlProjectId();
  const storedId = useProjectStore((s) => s.activeProjectId);
  return urlId ?? storedId;
}

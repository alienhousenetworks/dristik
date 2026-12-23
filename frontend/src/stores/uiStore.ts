import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import type { AppMode } from '@/components/shell/modes';
import type { DensityMode, EngineSource, ThemeMode } from '@/api/types';

export interface ActiveContext {
  organizationName: string | null;
  workspaceId: string | null;
  workspaceName: string | null;
  domain: string | null;
  auditId: string | null;
  auditStatus: string | null;
  engine: EngineSource;
}

export interface LocalSavedView {
  id: string;
  scope: string;
  name: string;
  queryString: string;
  createdAt: string;
}

interface UiState {
  theme: ThemeMode;
  density: DensityMode;
  sidebarCollapsed: boolean;
  /** Mode of the last page that had one; shared pages keep showing its menu. */
  appMode: AppMode;
  expandedGroups: Record<string, boolean>;
  commandPaletteOpen: boolean;
  context: ActiveContext;
  /** Strictly device-local until backend persistence exists */
  savedViews: LocalSavedView[];

  setTheme: (theme: ThemeMode) => void;
  setDensity: (density: DensityMode) => void;
  toggleSidebar: () => void;
  setAppMode: (mode: AppMode) => void;
  toggleGroup: (groupId: string) => void;
  /** Explicit open/closed state, for menus whose default depends on the current page. */
  setGroupOpen: (groupId: string, open: boolean) => void;
  setCommandPaletteOpen: (open: boolean) => void;
  setContext: (partial: Partial<ActiveContext>) => void;
  selectAudit: (audit: { analysis_id: string; domain: string; status: string }) => void;
  clearAudit: () => void;
  addSavedView: (view: Omit<LocalSavedView, 'id' | 'createdAt'>) => void;
  removeSavedView: (id: string) => void;
}

export const useUiStore = create<UiState>()(
  persist(
    (set) => ({
      theme: 'light',
      density: 'comfortable',
      sidebarCollapsed: false,
      appMode: 'audit',
      expandedGroups: {
        overview: true,
        audits: true,
        execution: true,
        findings: true,
      },
      commandPaletteOpen: false,
      context: {
        organizationName: null,
        workspaceId: null,
        workspaceName: null,
        domain: null,
        auditId: null,
        auditStatus: null,
        engine: 'Core',
      },
      savedViews: [],

      setTheme: (theme) => {
        document.documentElement.setAttribute('data-theme', theme);
        set({ theme });
      },
      setDensity: (density) => {
        document.documentElement.setAttribute('data-density', density);
        set({ density });
      },
      toggleSidebar: () =>
        set((s) => ({ sidebarCollapsed: !s.sidebarCollapsed })),
      setAppMode: (appMode) => set({ appMode }),
      toggleGroup: (groupId) =>
        set((s) => ({
          expandedGroups: {
            ...s.expandedGroups,
            [groupId]: !s.expandedGroups[groupId],
          },
        })),
      setGroupOpen: (groupId, open) =>
        set((s) => ({ expandedGroups: { ...s.expandedGroups, [groupId]: open } })),
      setCommandPaletteOpen: (open) => set({ commandPaletteOpen: open }),
      setContext: (partial) =>
        set((s) => ({ context: { ...s.context, ...partial } })),
      selectAudit: (audit) =>
        set((s) => ({
          context: {
            ...s.context,
            auditId: audit.analysis_id,
            domain: audit.domain,
            auditStatus: audit.status,
          },
        })),
      clearAudit: () =>
        set((s) => ({
          context: {
            ...s.context,
            auditId: null,
            domain: null,
            auditStatus: null,
          },
        })),
      addSavedView: (view) =>
        set((s) => ({
          savedViews: [
            ...s.savedViews,
            {
              ...view,
              id: `local-${Date.now()}`,
              createdAt: new Date().toISOString(),
            },
          ],
        })),
      removeSavedView: (id) =>
        set((s) => ({
          savedViews: s.savedViews.filter((v) => v.id !== id),
        })),
    }),
    {
      name: 'dristik-ui-preferences',
      partialize: (state) => ({
        theme: state.theme,
        density: state.density,
        sidebarCollapsed: state.sidebarCollapsed,
        appMode: state.appMode,
        expandedGroups: state.expandedGroups,
        context: state.context,
        savedViews: state.savedViews,
      }),
    },
  ),
);

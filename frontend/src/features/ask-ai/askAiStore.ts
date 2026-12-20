import { create } from 'zustand';
import { createJSONStorage, persist } from 'zustand/middleware';
import type { AgentAction } from './api';

/** A chat step waiting for the user to come back from a provider's sign-in page. */
export interface PendingConnect {
  projectId: string;
  provider: string;
  label: string;
  action: AgentAction;
  at: number;
}

/** Older than this, the user has moved on: do not reopen the chat by surprise. */
const PENDING_MAX_AGE_MS = 20 * 60 * 1000;

interface AskAiState {
  panelOpen: boolean;
  /** The open conversation per project, shared by the page and the side panel. */
  sessions: Record<string, string | null>;
  pendingConnect: PendingConnect | null;
  /** A step for the chat to send as soon as it is on screen. Not stored. */
  autoSend: { projectId: string; message: string; action: AgentAction } | null;
  setPanelOpen: (open: boolean) => void;
  setSession: (projectId: string, sessionId: string | null) => void;
  setPendingConnect: (pending: PendingConnect | null) => void;
  /** The provider sign-in finished: reopen the chat and, if it worked, continue the waiting step. */
  resumeAfterConnect: (connected: boolean) => void;
  takeAutoSend: (projectId: string) => AskAiState['autoSend'];
}

export const useAskAiStore = create<AskAiState>()(
  persist(
    (set, get) => ({
      panelOpen: false,
      sessions: {},
      pendingConnect: null,
      autoSend: null,
      setPanelOpen: (panelOpen) => set({ panelOpen }),
      setSession: (projectId, sessionId) => set((s) => ({ sessions: { ...s.sessions, [projectId]: sessionId } })),
      setPendingConnect: (pendingConnect) => set({ pendingConnect }),
      resumeAfterConnect: (connected) => {
        const pending = get().pendingConnect;
        if (!pending) return;
        if (Date.now() - pending.at > PENDING_MAX_AGE_MS) {
          set({ pendingConnect: null });
          return;
        }
        set({
          pendingConnect: null,
          panelOpen: true,
          autoSend: connected
            ? { projectId: pending.projectId, message: `${pending.label} is connected`, action: pending.action }
            : null,
        });
      },
      takeAutoSend: (projectId) => {
        const next = get().autoSend;
        if (!next || next.projectId !== projectId) return null;
        set({ autoSend: null });
        return next;
      },
    }),
    {
      name: 'dristik-ask-ai',
      storage: createJSONStorage(() => sessionStorage),
      partialize: (s) => ({ panelOpen: s.panelOpen, sessions: s.sessions, pendingConnect: s.pendingConnect }),
    },
  ),
);

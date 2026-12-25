import type { QueryClient } from '@tanstack/react-query';
import type { UserIdentity } from '@/api/types';
import { useAskAiStore } from '@/features/ask-ai/askAiStore';
import { useProjectStore } from '@/stores/projectSelection';
import { useUiStore } from '@/stores/uiStore';

const OWNER_KEY = 'dristik-session-owner';

function ownerOf(user: UserIdentity): string {
  return `${user.user_id ?? user.id}:${user.org_id ?? user.organization_id ?? ''}`;
}

/** Forgets the audit, workspace, project and chats the last account had open on this device. */
function resetDeviceContext(): void {
  useUiStore.getState().setContext({
    organizationName: null, workspaceId: null, workspaceName: null, domain: null, auditId: null, auditStatus: null,
  });
  useProjectStore.getState().setActiveProject(null);
  useAskAiStore.setState({ panelOpen: false, sessions: {}, pendingConnect: null, autoSend: null });
}

/** Drops every cached response except who is signed in and the public list of sign-in providers. */
export function clearAccountCache(queryClient: QueryClient): void {
  queryClient.removeQueries({
    predicate: ({ queryKey: [scope, name] }) => !(scope === 'auth' && (name === 'me' || name === 'providers')),
  });
}

/**
 * Ties the stored selections to the signed-in account. When another account (or the same person in
 * another organization) signs in on this device, whichever way they signed in, the old ones are dropped.
 */
export function claimDevice(user: UserIdentity): void {
  const owner = ownerOf(user);
  try {
    const previous = localStorage.getItem(OWNER_KEY);
    if (previous === owner) return;
    if (previous) resetDeviceContext();
    localStorage.setItem(OWNER_KEY, owner);
  } catch {
    // Storage is blocked: nothing persists between accounts either.
  }
}

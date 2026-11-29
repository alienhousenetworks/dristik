import { create } from 'zustand';
import type { AnalysisStatus, ExecutionEvent, VisualCaptureManifest } from '@/api/types';
import type { SseConnectionStatus } from '@/api/sse';

export interface AgentLiveState {
  agentId: string;
  name: string;
  pillar?: string | null;
  status: 'queued' | 'running' | 'completed' | 'failed' | 'unavailable';
  lastMessage?: string | null;
  updatedAt: string;
}

export interface VisualFocus {
  pageHash: string;
  captureId?: string;
  sectionId?: string;
  agentName?: string;
}

export interface LiveAuditState {
  analysisId: string | null;
  executionStatus: AnalysisStatus | null;
  currentStage: string | null;
  agents: Record<string, AgentLiveState>;
  activityFeed: ExecutionEvent[];
  seenEventIds: Record<string, true>;
  capturedPages: Record<string, VisualCaptureManifest>;
  activeVisualFocus: VisualFocus | null;
  selectedPageHash: string | null;
  followLiveAgent: boolean;
  lastSequence: number;
  connectionStatus: SseConnectionStatus;
}

const MAX_FEED_EVENTS = 500;

export function createInitialLiveAuditState(analysisId: string | null = null): LiveAuditState {
  return {
    analysisId,
    executionStatus: null,
    currentStage: null,
    agents: {},
    activityFeed: [],
    seenEventIds: {},
    capturedPages: {},
    activeVisualFocus: null,
    selectedPageHash: null,
    followLiveAgent: true,
    lastSequence: 0,
    connectionStatus: 'disconnected',
  };
}

/**
 * Pure event reducer for Live Audit Studio:
 * - Deduplicates by event_id
 * - Enforces monotonic sequence ordering
 * - Updates stage, agent state, bounded activity feed, and active visual focus
 */
export function applyStreamEvent(
  state: LiveAuditState,
  event: ExecutionEvent,
): LiveAuditState {
  if (!event || !event.event_id) return state;
  if (state.seenEventIds[event.event_id]) return state;

  const nextSeen = { ...state.seenEventIds, [event.event_id]: true as const };
  const nextSeq = Math.max(state.lastSequence, event.sequence ?? 0);

  const nextFeed = [...state.activityFeed, event]
    .sort((a, b) => a.sequence - b.sequence)
    .slice(-MAX_FEED_EVENTS);

  const nextAgents = { ...state.agents };
  if (event.agent_id) {
    let status: AgentLiveState['status'] = nextAgents[event.agent_id]?.status ?? 'running';
    if (event.event_type === 'agent_completed') status = 'completed';
    else if (event.event_type === 'agent_failed') status = 'failed';
    else if (event.event_type === 'agent_started' || event.event_type === 'agent_progress') status = 'running';

    nextAgents[event.agent_id] = {
      agentId: event.agent_id,
      name: event.agent_name ?? nextAgents[event.agent_id]?.name ?? event.agent_id,
      pillar: event.pillar ?? nextAgents[event.agent_id]?.pillar ?? null,
      status,
      lastMessage: event.message ?? nextAgents[event.agent_id]?.lastMessage ?? null,
      updatedAt: event.timestamp,
    };
  }

  let nextFocus = state.activeVisualFocus;
  if (event.page_hash) {
    nextFocus = {
      pageHash: event.page_hash,
      captureId: event.capture_id ?? nextFocus?.captureId,
      sectionId: event.section_id ?? nextFocus?.sectionId,
      agentName: event.agent_name ?? nextFocus?.agentName,
    };
  }

  let nextExecutionStatus = state.executionStatus;
  if (event.event_type === 'audit_completed') nextExecutionStatus = 'completed';
  else if (event.event_type === 'audit_failed') nextExecutionStatus = 'failed';

  return {
    ...state,
    executionStatus: nextExecutionStatus,
    currentStage: event.stage ?? state.currentStage,
    agents: nextAgents,
    activityFeed: nextFeed,
    seenEventIds: nextSeen,
    activeVisualFocus: nextFocus,
    selectedPageHash: state.followLiveAgent && nextFocus ? nextFocus.pageHash : state.selectedPageHash,
    lastSequence: nextSeq,
  };
}

interface LiveAuditStore extends LiveAuditState {
  initAudit: (analysisId: string) => void;
  ingestEvent: (event: ExecutionEvent) => void;
  ingestBatch: (events: ExecutionEvent[]) => void;
  setConnectionStatus: (status: SseConnectionStatus) => void;
  selectPageManually: (pageHash: string) => void;
  setFollowLiveAgent: (follow: boolean) => void;
  upsertCapturedPage: (manifest: VisualCaptureManifest) => void;
}

export const useLiveAuditStore = create<LiveAuditStore>((set) => ({
  ...createInitialLiveAuditState(null),

  initAudit: (analysisId) => set(createInitialLiveAuditState(analysisId)),
  ingestEvent: (event) => set((state) => applyStreamEvent(state, event)),
  ingestBatch: (events) =>
    set((state) => events.reduce<LiveAuditState>((acc, ev) => applyStreamEvent(acc, ev), state)),
  setConnectionStatus: (connectionStatus) => set({ connectionStatus }),
  selectPageManually: (pageHash) =>
    set({ selectedPageHash: pageHash, followLiveAgent: false }),
  setFollowLiveAgent: (followLiveAgent) =>
    set((s) => ({
      followLiveAgent,
      selectedPageHash:
        followLiveAgent && s.activeVisualFocus
          ? s.activeVisualFocus.pageHash
          : s.selectedPageHash,
    })),
  upsertCapturedPage: (manifest) =>
    set((s) => ({
      capturedPages: { ...s.capturedPages, [manifest.page_hash]: manifest },
    })),
}));

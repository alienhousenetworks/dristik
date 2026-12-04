import { create } from 'zustand';
import type {
  AnalysisStatus,
  ExecutionEvent,
  ExecutionEventToolMeta,
  TerminalStreamKind,
  VisualCaptureManifest,
} from '@/api/types';
import type { SseConnectionStatus } from '@/api/sse';

export type LifecycleStatus =
  | 'queued'
  | 'running'
  | 'waiting'
  | 'paused'
  | 'completed'
  | 'failed'
  | 'retrying'
  | 'cancelled'
  | 'unavailable';

export interface AgentTaskRecord {
  taskId: string;
  name: string;
  status: LifecycleStatus;
  startedAt?: string;
  completedAt?: string;
  durationMs?: number | null;
  summary?: string | null;
  error?: string | null;
}

export interface AgentToolCallRecord {
  id: string;
  name: string;
  operation?: string | null;
  target?: string | null;
  status: LifecycleStatus;
  startedAt: string;
  durationMs?: number | null;
  summary?: string | null;
}

export interface AgentLiveState {
  agentId: string;
  name: string;
  pillar?: string | null;
  status: LifecycleStatus;
  modelProvider?: string | null;
  modelId?: string | null;
  lastMessage?: string | null;
  currentTask?: string | null;
  currentPageUrl?: string | null;
  activeTool?: ExecutionEventToolMeta | null;
  startedAt: string;
  updatedAt: string;
  tasks: AgentTaskRecord[];
  toolCalls: AgentToolCallRecord[];
  findingsCount: number;
  evidenceCount: number;
  errorCount: number;
  lastError?: string | null;
}

export interface VisualFocus {
  pageHash: string;
  captureId?: string;
  sectionId?: string;
  agentName?: string;
  pageUrl?: string;
}

export interface LiveAuditState {
  analysisId: string | null;
  executionStatus: AnalysisStatus | null;
  currentStage: string | null;
  agents: Record<string, AgentLiveState>;
  selectedAgentId: string | null;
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
const MAX_AGENT_TOOLS = 40;

export function inferEventStream(event: ExecutionEvent): TerminalStreamKind {
  const explicit = String(event.stream ?? '').toUpperCase();
  if (
    explicit === 'SYSTEM' ||
    explicit === 'MODEL' ||
    explicit === 'AGENT' ||
    explicit === 'TOOL' ||
    explicit === 'STDOUT' ||
    explicit === 'STDERR' ||
    explicit === 'FINDINGS' ||
    explicit === 'VERIFICATION'
  ) {
    return explicit;
  }
  const t = (event.event_type ?? '').toLowerCase();
  if (t.startsWith('terminal.stderr') || t.includes('stderr')) return 'STDERR';
  if (t.startsWith('terminal.stdout') || t.includes('stdout')) return 'STDOUT';
  if (t.startsWith('model.') || t.includes('llm')) return 'MODEL';
  if (t.startsWith('tool.') || t.startsWith('browser.')) return 'TOOL';
  if (t.startsWith('finding') || t.startsWith('evidence')) return 'FINDINGS';
  if (t.startsWith('verification')) return 'VERIFICATION';
  if (t.startsWith('agent')) return 'AGENT';
  return 'SYSTEM';
}

export function createInitialLiveAuditState(analysisId: string | null = null): LiveAuditState {
  return {
    analysisId,
    executionStatus: null,
    currentStage: null,
    agents: {},
    selectedAgentId: null,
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

function mapEventToAgentStatus(eventType: string, prev: LifecycleStatus): LifecycleStatus {
  const t = eventType.toLowerCase();
  if (t === 'agent_completed' || t === 'agent.completed') return 'completed';
  if (t === 'agent_failed' || t === 'agent.failed') return 'failed';
  if (t === 'agent.waiting') return 'waiting';
  if (t === 'agent.created') return 'queued';
  if (t === 'agent_started' || t === 'agent.started' || t === 'agent_progress' || t === 'agent.progress') {
    return 'running';
  }
  return prev;
}

/**
 * Pure event reducer for Live Audit Command Center:
 * - Deduplicates by event_id
 * - Enforces monotonic sequence ordering
 * - Tracks per-agent status, model metadata, tasks, tool calls, findings/errors, and visual focus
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

  const payload = (event.payload ?? event.data ?? {}) as Record<string, unknown>;
  const modelMeta = event.model ?? (payload.model as ExecutionEvent['model']) ?? null;
  const toolMeta = event.tool ?? (payload.tool as ExecutionEvent['tool']) ?? null;
  const pageUrl =
    event.page_url ??
    (typeof payload.page_url === 'string' ? payload.page_url : null) ??
    (typeof payload.active_page_url === 'string' ? payload.active_page_url : null);

  const nextAgents = { ...state.agents };
  let nextSelectedAgentId = state.selectedAgentId;

  if (event.agent_id) {
    const existing = nextAgents[event.agent_id];
    const prevStatus: LifecycleStatus = existing?.status ?? 'running';
    const status = mapEventToAgentStatus(event.event_type, prevStatus);
    const t = event.event_type.toLowerCase();

    const tasks = [...(existing?.tasks ?? [])];
    const taskId = event.task_id ?? (typeof payload.task_id === 'string' ? payload.task_id : null);
    if (taskId) {
      const idx = tasks.findIndex((tk) => tk.taskId === taskId);
      const taskStatus: LifecycleStatus =
        t.includes('completed') ? 'completed' : t.includes('failed') ? 'failed' : 'running';
      const prevTask = idx >= 0 ? tasks[idx] : undefined;
      if (prevTask) {
        tasks[idx] = {
          ...prevTask,
          status: taskStatus,
          summary: event.message ?? prevTask.summary,
          completedAt: taskStatus === 'completed' || taskStatus === 'failed' ? event.timestamp : prevTask.completedAt,
          error: taskStatus === 'failed' ? (event.message ?? prevTask.error) : prevTask.error,
        };
      } else {
        tasks.push({
          taskId,
          name: (typeof payload.task_name === 'string' ? payload.task_name : null) ?? event.message ?? taskId,
          status: taskStatus,
          startedAt: event.timestamp,
          summary: event.message ?? null,
        });
      }
    }

    const toolCalls = [...(existing?.toolCalls ?? [])];
    let activeTool = existing?.activeTool ?? null;
    if (toolMeta?.name) {
      const toolStatus: LifecycleStatus =
        t === 'tool.completed' ? 'completed' : t === 'tool.failed' ? 'failed' : 'running';
      activeTool = toolStatus === 'running' ? toolMeta : null;
      toolCalls.push({
        id: event.event_id,
        name: toolMeta.name,
        operation: toolMeta.operation ?? null,
        target: toolMeta.target ?? pageUrl,
        status: toolStatus,
        startedAt: event.timestamp,
        durationMs: toolMeta.duration_ms ?? null,
        summary: event.message ?? null,
      });
    }

    const isFinding = t.startsWith('finding') || Boolean(event.finding_id);
    const isEvidence = t.startsWith('evidence') || Boolean(event.evidence_ids?.length);
    const isError = t.includes('failed') || t.includes('stderr');

    nextAgents[event.agent_id] = {
      agentId: event.agent_id,
      name: event.agent_name ?? existing?.name ?? event.agent_id,
      pillar: event.pillar ?? existing?.pillar ?? null,
      status,
      modelProvider: modelMeta?.provider ?? existing?.modelProvider ?? null,
      modelId: modelMeta?.model_id ?? existing?.modelId ?? null,
      lastMessage: event.message ?? existing?.lastMessage ?? null,
      currentTask: (typeof payload.task_name === 'string' ? payload.task_name : null) ?? existing?.currentTask ?? null,
      currentPageUrl: pageUrl ?? existing?.currentPageUrl ?? null,
      activeTool,
      startedAt: existing?.startedAt ?? event.timestamp,
      updatedAt: event.timestamp,
      tasks,
      toolCalls: toolCalls.slice(-MAX_AGENT_TOOLS),
      findingsCount: (existing?.findingsCount ?? 0) + (isFinding ? 1 : 0),
      evidenceCount: (existing?.evidenceCount ?? 0) + (isEvidence ? 1 : 0),
      errorCount: (existing?.errorCount ?? 0) + (isError ? 1 : 0),
      lastError: isError ? (event.message ?? existing?.lastError ?? null) : existing?.lastError ?? null,
    };

    if (!nextSelectedAgentId) {
      nextSelectedAgentId = event.agent_id;
    }
  }

  let nextFocus = state.activeVisualFocus;
  if (event.page_hash) {
    nextFocus = {
      pageHash: event.page_hash,
      captureId: event.capture_id ?? nextFocus?.captureId,
      sectionId: event.section_id ?? nextFocus?.sectionId,
      agentName: event.agent_name ?? nextFocus?.agentName,
      pageUrl: pageUrl ?? nextFocus?.pageUrl,
    };
  }

  let nextExecutionStatus = state.executionStatus;
  const et = event.event_type.toLowerCase();
  if (et === 'audit_completed' || et === 'audit.completed') nextExecutionStatus = 'completed';
  else if (et === 'audit_failed' || et === 'audit.failed') nextExecutionStatus = 'failed';
  else if (et === 'audit.paused' || event.stage === 'paused') nextExecutionStatus = 'paused';
  else if (et === 'audit.stopped' || event.stage === 'stopped') nextExecutionStatus = 'stopped';

  return {
    ...state,
    executionStatus: nextExecutionStatus,
    currentStage: event.phase_id ?? event.stage ?? state.currentStage,
    agents: nextAgents,
    selectedAgentId: nextSelectedAgentId,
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
  selectAgent: (agentId: string | null) => void;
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
  selectAgent: (selectedAgentId) => set({ selectedAgentId }),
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

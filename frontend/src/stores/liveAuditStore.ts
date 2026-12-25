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

export interface LiveLLMCall {
  callId: string;
  phaseId?: string | null;
  subPhaseId?: string | null;
  agentId?: string | null;
  agentName?: string | null;
  provider: string;
  model: string;
  temperature?: number | null;
  maxTokens?: number | null;
  systemPrompt: string;
  userPrompt: string;
  thinking: string;
  content: string;
  status: 'running' | 'completed' | 'failed';
  promptTokens: number;
  completionTokens: number;
  totalTokens: number;
  durationMs?: number | null;
  error?: string | null;
  startedAt: string;
  completedAt?: string | null;
}

export interface SubPhaseLiveState {
  subPhaseId: string;
  label: string;
  status: LifecycleStatus;
  agentName?: string | null;
  latestSummary?: string | null;
  callIds: string[];
  pageUrl?: string | null;
  startedAt: string;
  completedAt?: string | null;
}

export interface PhaseLiveState {
  phaseId: string;
  label: string;
  status: LifecycleStatus;
  startedAt: string;
  completedAt?: string | null;
  latestSummary?: string | null;
  subPhases: Record<string, SubPhaseLiveState>;
  subPhaseOrder: string[];
  callIds: string[];
}

export interface ActiveHighlight {
  pageUrl?: string | null;
  pageHash?: string | null;
  selector?: string | null;
  sectionId?: string | null;
  label?: string | null;
  color?: string | null;
}

export interface LiveAuditState {
  analysisId: string | null;
  executionStatus: AnalysisStatus | null;
  currentStage: string | null;
  agents: Record<string, AgentLiveState>;
  selectedAgentId: string | null;
  phases: Record<string, PhaseLiveState>;
  phaseOrder: string[];
  llmCalls: Record<string, LiveLLMCall>;
  llmCallOrder: string[];
  selectedCallId: string | null;
  followLiveCall: boolean;
  activeHighlight: ActiveHighlight | null;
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
    phases: {},
    phaseOrder: [],
    llmCalls: {},
    llmCallOrder: [],
    selectedCallId: null,
    followLiveCall: true,
    activeHighlight: null,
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
  return reduceEvent(state, event, { ...state.seenEventIds });
}

/** Applies many events, copying the seen-id map once instead of once per event. */
export function applyStreamEvents(state: LiveAuditState, events: ExecutionEvent[]): LiveAuditState {
  const seen = { ...state.seenEventIds };
  return events.reduce((acc, event) => reduceEvent(acc, event, seen), state);
}

/**
 * Adds stored history. When live events arrived first, both are replayed in order, so an old
 * "running" event cannot overwrite a newer "completed" one.
 */
export function applyHistory(state: LiveAuditState, history: ExecutionEvent[]): LiveAuditState {
  if (state.activityFeed.length === 0) return applyStreamEvents(state, history);
  const inOrder = [...history, ...state.activityFeed].sort((a, b) => a.sequence - b.sequence);
  return {
    ...applyStreamEvents(createInitialLiveAuditState(state.analysisId), inOrder),
    capturedPages: state.capturedPages,
    connectionStatus: state.connectionStatus,
    ...(state.followLiveCall ? {} : { followLiveCall: false, selectedCallId: state.selectedCallId }),
    ...(state.followLiveAgent ? {} : { followLiveAgent: false, selectedPageHash: state.selectedPageHash }),
    ...(state.selectedAgentId ? { selectedAgentId: state.selectedAgentId } : {}),
  };
}

/** `seen` belongs to the caller and is updated in place. */
function reduceEvent(state: LiveAuditState, event: ExecutionEvent, seen: Record<string, true>): LiveAuditState {
  if (!event || !event.event_id) return state;
  if (seen[event.event_id]) return state;
  seen[event.event_id] = true;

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

  // --- LLM Call lifecycle ---
  const nextLlmCalls = { ...state.llmCalls };
  const nextLlmCallOrder = [...state.llmCallOrder];
  let nextSelectedCallId = state.selectedCallId;
  const callId = typeof payload.call_id === 'string' ? payload.call_id : null;

  if (callId && et.startsWith('llm_call.')) {
    const prevCall = nextLlmCalls[callId];
    if (!nextLlmCallOrder.includes(callId)) {
      nextLlmCallOrder.push(callId);
    }
    if (et === 'llm_call.started') {
      nextLlmCalls[callId] = {
        callId,
        phaseId: (typeof payload.phase_id === 'string' ? payload.phase_id : event.phase_id ?? event.stage) ?? null,
        subPhaseId: (typeof payload.sub_phase_id === 'string' ? payload.sub_phase_id : null),
        agentId: (typeof payload.agent_id === 'string' ? payload.agent_id : event.agent_id) ?? null,
        agentName: (typeof payload.agent_name === 'string' ? payload.agent_name : event.agent_name) ?? null,
        provider: String(payload.provider ?? prevCall?.provider ?? 'unknown'),
        model: String(payload.model ?? prevCall?.model ?? 'unknown'),
        temperature: typeof payload.temperature === 'number' ? payload.temperature : null,
        maxTokens: typeof payload.max_tokens === 'number' ? payload.max_tokens : null,
        systemPrompt: String(payload.system_prompt ?? ''),
        userPrompt: String(payload.user_prompt ?? ''),
        thinking: prevCall?.thinking ?? '',
        content: prevCall?.content ?? '',
        status: 'running',
        promptTokens: 0,
        completionTokens: 0,
        totalTokens: 0,
        durationMs: null,
        error: null,
        startedAt: event.timestamp,
        completedAt: null,
      };
      if (state.followLiveCall || !nextSelectedCallId) {
        nextSelectedCallId = callId;
      }
    } else if (et === 'llm_call.delta' && prevCall) {
      nextLlmCalls[callId] = {
        ...prevCall,
        thinking: prevCall.thinking + String(payload.thinking_delta ?? ''),
        content: prevCall.content + String(payload.content_delta ?? ''),
      };
    } else if (et === 'llm_call.completed') {
      nextLlmCalls[callId] = {
        ...(prevCall ?? {
          callId,
          provider: String(payload.provider ?? 'unknown'),
          model: String(payload.model ?? 'unknown'),
          systemPrompt: '',
          userPrompt: '',
          thinking: '',
          content: '',
          promptTokens: 0,
          completionTokens: 0,
          totalTokens: 0,
          startedAt: event.timestamp,
        }),
        phaseId: (typeof payload.phase_id === 'string' ? payload.phase_id : prevCall?.phaseId ?? event.phase_id ?? event.stage) ?? null,
        provider: String(payload.provider ?? prevCall?.provider ?? 'unknown'),
        model: String(payload.model ?? prevCall?.model ?? 'unknown'),
        thinking: typeof payload.thinking === 'string' && payload.thinking ? payload.thinking : (prevCall?.thinking ?? ''),
        content: typeof payload.content === 'string' ? payload.content : (prevCall?.content ?? ''),
        status: 'completed',
        promptTokens: Number(payload.prompt_tokens ?? prevCall?.promptTokens ?? 0),
        completionTokens: Number(payload.completion_tokens ?? prevCall?.completionTokens ?? 0),
        totalTokens: Number(payload.total_tokens ?? prevCall?.totalTokens ?? 0),
        durationMs: typeof payload.duration_ms === 'number' ? payload.duration_ms : prevCall?.durationMs ?? null,
        completedAt: event.timestamp,
      };
      if (state.followLiveCall && !nextSelectedCallId) {
        nextSelectedCallId = callId;
      }
    } else if (et === 'llm_call.failed') {
      nextLlmCalls[callId] = {
        ...(prevCall ?? {
          callId,
          provider: String(payload.provider ?? 'unknown'),
          model: String(payload.model ?? 'unknown'),
          systemPrompt: '',
          userPrompt: '',
          thinking: '',
          content: '',
          promptTokens: 0,
          completionTokens: 0,
          totalTokens: 0,
          startedAt: event.timestamp,
        }),
        status: 'failed',
        error: String(payload.error ?? event.message ?? 'LLM call failed'),
        durationMs: typeof payload.duration_ms === 'number' ? payload.duration_ms : null,
        completedAt: event.timestamp,
      };
    }
  }

  // --- Phase & Sub-phase tree ---
  const nextPhases = { ...state.phases };
  const nextPhaseOrder = [...state.phaseOrder];
  const rawPhaseId = String(payload.phase_id ?? event.phase_id ?? event.stage ?? '').trim();
  if (rawPhaseId && !['paused', 'stopped'].includes(rawPhaseId.toLowerCase())) {
    const prevStage = state.currentStage;
    if (prevStage && prevStage !== rawPhaseId && nextPhases[prevStage]?.status === 'running') {
      nextPhases[prevStage] = {
        ...nextPhases[prevStage],
        status: 'completed',
        completedAt: nextPhases[prevStage].completedAt ?? event.timestamp,
      };
    }
    if (!nextPhaseOrder.includes(rawPhaseId)) {
      nextPhaseOrder.push(rawPhaseId);
    }
    const existingPhase = nextPhases[rawPhaseId];
    const phaseLabel =
      (typeof payload.phase_name === 'string' && payload.phase_name) ||
      existingPhase?.label ||
      rawPhaseId.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());

    const subPhases = { ...(existingPhase?.subPhases ?? {}) };
    const subPhaseOrder = [...(existingPhase?.subPhaseOrder ?? [])];
    const rawSubId =
      (typeof payload.sub_phase_id === 'string' && payload.sub_phase_id) ||
      event.agent_id ||
      event.task_id ||
      null;

    if (rawSubId) {
      if (!subPhaseOrder.includes(rawSubId)) subPhaseOrder.push(rawSubId);
      const prevSub = subPhases[rawSubId];
      const subCallIds = prevSub ? [...prevSub.callIds] : [];
      if (callId && !subCallIds.includes(callId)) subCallIds.push(callId);
      const subStatus: LifecycleStatus = et.includes('failed')
        ? 'failed'
        : et.includes('completed')
          ? 'completed'
          : 'running';
      subPhases[rawSubId] = {
        subPhaseId: rawSubId,
        label:
          (typeof payload.sub_phase_name === 'string' && payload.sub_phase_name) ||
          event.agent_name ||
          prevSub?.label ||
          rawSubId,
        status: subStatus,
        agentName: event.agent_name ?? prevSub?.agentName ?? null,
        latestSummary: event.message ?? prevSub?.latestSummary ?? null,
        callIds: subCallIds,
        pageUrl: pageUrl ?? prevSub?.pageUrl ?? null,
        startedAt: prevSub?.startedAt ?? event.timestamp,
        completedAt: subStatus === 'completed' || subStatus === 'failed' ? event.timestamp : prevSub?.completedAt ?? null,
      };
    }

    const phaseCallIds = existingPhase ? [...existingPhase.callIds] : [];
    if (callId && !phaseCallIds.includes(callId)) phaseCallIds.push(callId);

    const phaseStatus: LifecycleStatus =
      nextExecutionStatus === 'completed'
        ? 'completed'
        : nextExecutionStatus === 'failed'
          ? 'failed'
          : et === 'phase.completed'
            ? 'completed'
            : et === 'phase.failed'
              ? 'failed'
              : 'running';

    nextPhases[rawPhaseId] = {
      phaseId: rawPhaseId,
      label: phaseLabel,
      status: phaseStatus,
      startedAt: existingPhase?.startedAt ?? event.timestamp,
      completedAt: phaseStatus === 'completed' || phaseStatus === 'failed' ? event.timestamp : existingPhase?.completedAt ?? null,
      latestSummary: event.message ?? existingPhase?.latestSummary ?? null,
      subPhases,
      subPhaseOrder,
      callIds: phaseCallIds,
    };
  }

  // --- Live website highlight ---
  let nextHighlight = state.activeHighlight;
  const selector =
    (typeof payload.section_selector === 'string' ? payload.section_selector : null) ??
    (typeof payload.selector === 'string' ? payload.selector : null);
  if (pageUrl || selector || event.section_id) {
    const pillarKey = String(event.pillar ?? rawPhaseId ?? '').toLowerCase();
    const color = pillarKey.includes('geo')
      ? '#8b5cf6'
      : pillarKey.includes('aeo')
        ? '#06b6d4'
        : pillarKey.includes('cro')
          ? '#f59e0b'
          : pillarKey.includes('crawl') || pillarKey.includes('ingest')
            ? '#10b981'
            : '#3b82f6';
    nextHighlight = {
      pageUrl: pageUrl ?? nextHighlight?.pageUrl ?? null,
      pageHash: event.page_hash ?? nextHighlight?.pageHash ?? null,
      selector: selector ?? nextHighlight?.selector ?? 'main, h1, header',
      sectionId: event.section_id ?? nextHighlight?.sectionId ?? null,
      label: [event.agent_name ?? rawPhaseId, event.message?.slice(0, 48)].filter(Boolean).join(' · '),
      color,
    };
  }

  return {
    ...state,
    executionStatus: nextExecutionStatus,
    currentStage: event.phase_id ?? event.stage ?? state.currentStage,
    agents: nextAgents,
    selectedAgentId: nextSelectedAgentId,
    phases: nextPhases,
    phaseOrder: nextPhaseOrder,
    llmCalls: nextLlmCalls,
    llmCallOrder: nextLlmCallOrder,
    selectedCallId: nextSelectedCallId,
    activeHighlight: nextHighlight,
    activityFeed: nextFeed,
    seenEventIds: seen,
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
  selectCall: (callId: string | null) => void;
  setFollowLiveCall: (follow: boolean) => void;
  setActiveHighlight: (highlight: ActiveHighlight | null) => void;
  selectPageManually: (pageHash: string) => void;
  setFollowLiveAgent: (follow: boolean) => void;
  upsertCapturedPage: (manifest: VisualCaptureManifest) => void;
}

export const useLiveAuditStore = create<LiveAuditStore>((set) => ({
  ...createInitialLiveAuditState(null),

  initAudit: (analysisId) => set(createInitialLiveAuditState(analysisId)),
  ingestEvent: (event) => set((state) => applyStreamEvent(state, event)),
  ingestBatch: (events) =>
    set((state) => applyHistory(state, events)),
  setConnectionStatus: (connectionStatus) => set({ connectionStatus }),
  selectAgent: (selectedAgentId) => set({ selectedAgentId }),
  selectCall: (selectedCallId) => set({ selectedCallId, followLiveCall: false }),
  setFollowLiveCall: (followLiveCall) =>
    set((s) => ({
      followLiveCall,
      selectedCallId:
        followLiveCall && s.llmCallOrder.length > 0
          ? s.llmCallOrder[s.llmCallOrder.length - 1]
          : s.selectedCallId,
    })),
  setActiveHighlight: (activeHighlight) => set({ activeHighlight }),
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

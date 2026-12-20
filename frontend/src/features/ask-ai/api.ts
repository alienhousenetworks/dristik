import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';

export type DataState =
  | 'MEASURED'
  | 'NOT_MEASURED'
  | 'NOT_CONNECTED'
  | 'DATA_UNAVAILABLE'
  | 'STALE'
  | 'PARTIAL'
  | 'ESTIMATED'
  | 'VERIFIED';

export interface ExecutionStep {
  stage: string;
  status: 'completed' | 'skipped' | 'fallback' | 'failed';
  detail: string;
  duration_ms: number;
}

export interface GlossaryItem {
  term: string;
  simple_explanation: string;
}

export interface DataCoverageItem {
  source: string;
  status: DataState;
  detail: string;
  last_updated?: string | null;
}

export interface MetricContract {
  id: string;
  label: string;
  value: number | string | null;
  unit: string;
  delta?: string | null;
  status: 'good' | 'warn' | 'critical' | 'neutral';
  data_state: DataState;
  source: string;
  explanation: string;
}

export interface ChartSeries {
  key: string;
  label: string;
  color?: string | null;
}

export interface ChartWidget {
  id: string;
  type: 'line' | 'area' | 'bar' | 'donut';
  title: string;
  description: string;
  x_key: string;
  series: ChartSeries[];
  data: Record<string, unknown>[];
}

export interface TableWidget {
  id: string;
  title: string;
  description: string;
  columns: { key: string; label: string }[];
  rows: Record<string, unknown>[];
}

export interface ActionItem {
  id: string;
  priority: 'P0' | 'P1' | 'P2' | 'P3';
  title: string;
  plain_explanation: string;
  impact: string;
  effort: string;
  category: string;
  finding_id?: string | null;
  timeframe?: string | null;
}

export interface WorkingBreakdown {
  working_well: string[];
  not_working: string[];
  uncertain: string[];
  not_important_now: string[];
}

export interface ArtifactSpec {
  artifact_id?: string | null;
  type: 'dashboard' | 'report' | 'roadmap' | 'table';
  title: string;
  subtitle: string;
  audience: string;
  version: number;
  executive_summary: string;
  working_breakdown: WorkingBreakdown;
  kpis: MetricContract[];
  charts: ChartWidget[];
  tables: TableWidget[];
  actions: ActionItem[];
  data_coverage: DataCoverageItem[];
  provenance: Record<string, unknown>;
}

export interface AgentAction {
  name: string;
  params: Record<string, string>;
}

export interface AgentOption {
  id: string;
  label: string;
  description: string;
  style: 'primary' | 'secondary';
  action?: AgentAction | null;
  message?: string | null;
  href?: string | null;
  provider?: string | null;
  disabled_reason?: string | null;
}

export interface AgentPrompt {
  kind: string;
  options: AgentOption[];
  provider?: string | null;
  resume?: AgentAction | null;
  analysis_ids: string[];
  required_credits?: number | null;
  available_credits?: number | null;
}

export interface AskAiChatResponse {
  session_id: string;
  message_id: string;
  answer_markdown: string;
  intents: string[];
  mode: 'ai' | 'deterministic';
  simple_terms_glossary: GlossaryItem[];
  follow_up_suggestions: string[];
  data_coverage: DataCoverageItem[];
  execution_steps: ExecutionStep[];
  artifact?: ArtifactSpec | null;
  agent?: AgentPrompt | null;
  intent_ir?: Record<string, unknown>;
  execution_plan?: ExecutionPlan | null;
  blocks?: ResponseBlock[];
}

export type ExecutionPreference = 'AUTOMATIC' | 'GUIDED' | 'ADVANCED';

export interface ResponseBlock {
  type: string;
  [key: string]: unknown;
}

export interface ExecutionPlan {
  plan_id: string;
  intent: string;
  operation: string;
  tier_id?: string;
  project_id?: string | null;
  website?: string | null;
  execution_preference: ExecutionPreference;
  capability_status: string;
  estimated_credits: number;
  available_credits: number;
  remaining_credits: number;
  requires_approval: boolean;
  can_execute_now: boolean;
  missing_integrations?: IntegrationStatus[];
  steps: { id: string; label: string; status: string }[];
  limitations?: string[];
}

export interface IntegrationStatus {
  provider: string;
  name: string;
  connected: boolean;
  required: boolean;
  description: string;
  permissions: string[];
  connect_url: string;
  settings_path: string;
}

export interface AuditOptionCard {
  id: string;
  tier_id: string;
  name: string;
  tagline: string;
  availability: string;
  plan_eligible: boolean;
  permission_granted: boolean;
  credits: { available: number; estimated_required: number; remaining_after: number };
  execution_ready: boolean;
  reason?: string;
  max_pages?: number;
  highlights?: string[];
}

export interface CapabilitiesResponse {
  org_id: string;
  project_id: string | null;
  plan: string;
  available_credits: number;
  capabilities: Record<string, unknown>;
  audit_options: AuditOptionCard[];
  integrations: IntegrationStatus[];
}

export interface AskAiSessionSummary {
  session_id: string;
  title: string;
  created_at: string;
  updated_at: string;
  message_count: number;
}

export interface AskAiStoredMessage {
  message_id: string;
  role: 'user' | 'assistant';
  content: string;
  payload: Partial<AskAiChatResponse>;
  created_at: string;
}

export interface AskAiSessionDetail extends AskAiSessionSummary {
  messages: AskAiStoredMessage[];
}

export interface SavedArtifactRecord {
  artifact_id: string;
  type: string;
  title: string;
  version: number;
  spec: ArtifactSpec;
  created_at?: string;
  updated_at: string;
}

export interface SpecialistAgentInfo {
  agent_id: string;
  name: string;
  pillar: string;
  capabilities: string[];
  dependencies: string[];
  allowed_models: string[];
  timeout_sec: number;
}

export function useAskAiSessions(projectId: string | null) {
  return useQuery({
    queryKey: ['ask-ai', 'sessions', projectId],
    enabled: Boolean(projectId),
    queryFn: () => api.get<{ sessions: AskAiSessionSummary[] }>(`/projects/${projectId}/ask-ai/sessions`),
  });
}

export function useAskAiSession(projectId: string | null, sessionId: string | null) {
  return useQuery({
    queryKey: ['ask-ai', 'session', projectId, sessionId],
    enabled: Boolean(projectId && sessionId),
    queryFn: () => api.get<AskAiSessionDetail>(`/projects/${projectId}/ask-ai/sessions/${sessionId}`),
    retry: false,
  });
}

export interface AskAiAttachment {
  name: string;
  mime_type: string;
  content_text: string;
}

export function useAskAiChat(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      message: string;
      action?: AgentAction;
      page_path?: string;
      session_id?: string | null;
      simple_mode?: boolean;
      active_artifact_id?: string | null;
      audience?: string;
      attachments?: AskAiAttachment[];
      execution_preference?: ExecutionPreference;
      audit_id?: string | null;
      finding_id?: string | null;
      preferred_tier?: string | null;
    }) => api.post<AskAiChatResponse>(`/projects/${projectId}/ask-ai/chat`, body),
    onSuccess: (res) => {
      void qc.invalidateQueries({ queryKey: ['ask-ai', 'sessions', projectId] });
      void qc.invalidateQueries({ queryKey: ['ask-ai', 'session', projectId, res.session_id] });
    },
  });
}

export function useAskAiArtifacts(projectId: string | null) {
  return useQuery({
    queryKey: ['ask-ai', 'artifacts', projectId],
    enabled: Boolean(projectId),
    queryFn: () => api.get<{ artifacts: SavedArtifactRecord[] }>(`/projects/${projectId}/ask-ai/artifacts`),
  });
}

export function useSaveAskAiArtifact(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { title?: string; spec: ArtifactSpec }) =>
      api.post<SavedArtifactRecord>(`/projects/${projectId}/ask-ai/artifacts`, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['ask-ai', 'artifacts', projectId] });
    },
  });
}

export function useRefreshAskAiArtifact(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (artifactId: string) =>
      api.post<SavedArtifactRecord>(`/projects/${projectId}/ask-ai/artifacts/${artifactId}/refresh`, {}),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['ask-ai', 'artifacts', projectId] });
    },
  });
}

export function useDeleteAskAiArtifact(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (artifactId: string) =>
      api.delete<{ deleted: boolean }>(`/projects/${projectId}/ask-ai/artifacts/${artifactId}`),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['ask-ai', 'artifacts', projectId] });
    },
  });
}

export function useAskAiAgents(projectId: string | null) {
  return useQuery({
    queryKey: ['ask-ai', 'agents', projectId],
    enabled: Boolean(projectId),
    queryFn: () => api.get<{ count: number; agents: SpecialistAgentInfo[] }>(`/projects/${projectId}/ask-ai/agents`),
  });
}

export interface AgentExecutionRecord {
  execution_id: string;
  goal: string;
  status: string;
  agents: { agent_id: string; name: string; pillar: string; status: string; matched_findings_count: number; highlights: string[] }[];
  result: { summary: string };
  created_at: string;
}

export interface ApprovalRecord {
  approval_id: string;
  action_type: string;
  title: string;
  description: string;
  permission_level: string;
  status: 'pending' | 'approved' | 'rejected';
  decision_note?: string | null;
  decided_by?: string | null;
  created_at: string;
}

export interface MonitoringRuleRecord {
  rule_id: string;
  name: string;
  metric: string;
  operator: string;
  threshold: number;
  cadence: string;
  enabled: boolean;
}

export interface ProactiveAlert {
  id: string;
  severity: 'high' | 'medium' | 'info';
  title: string;
  detail: string;
  recommended_action: string;
}

export function useAskAiExecutions(projectId: string | null) {
  return useQuery({
    queryKey: ['ask-ai', 'executions', projectId],
    enabled: Boolean(projectId),
    queryFn: () => api.get<{ executions: AgentExecutionRecord[] }>(`/projects/${projectId}/ask-ai/executions`),
  });
}

export function useRunAgentDelegation(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { goal: string; pillars?: string[]; max_agents?: number }) =>
      api.post<AgentExecutionRecord>(`/projects/${projectId}/ask-ai/executions`, body),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['ask-ai', 'executions', projectId] }),
  });
}

export function useAskAiApprovals(projectId: string | null) {
  return useQuery({
    queryKey: ['ask-ai', 'approvals', projectId],
    enabled: Boolean(projectId),
    queryFn: () => api.get<{ approvals: ApprovalRecord[] }>(`/projects/${projectId}/ask-ai/approvals`),
  });
}

export function useCreateApproval(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { action_type: string; title: string; description?: string; permission_level?: string }) =>
      api.post<ApprovalRecord>(`/projects/${projectId}/ask-ai/approvals`, body),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['ask-ai', 'approvals', projectId] }),
  });
}

export function useDecideApproval(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, decision }: { id: string; decision: 'approve' | 'reject' }) =>
      api.post<ApprovalRecord>(`/projects/${projectId}/ask-ai/approvals/${id}/${decision}`, {}),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['ask-ai', 'approvals', projectId] }),
  });
}

export function useAskAiInsights(projectId: string | null) {
  return useQuery({
    queryKey: ['ask-ai', 'insights', projectId],
    enabled: Boolean(projectId),
    queryFn: () => api.get<{ captured_at: string; alerts: ProactiveAlert[]; rules: MonitoringRuleRecord[] }>(`/projects/${projectId}/ask-ai/insights`),
  });
}

export function useCreateMonitoringRule(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { name: string; metric: string; operator: string; threshold: number; cadence: string }) =>
      api.post<MonitoringRuleRecord>(`/projects/${projectId}/ask-ai/monitoring`, body),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['ask-ai', 'insights', projectId] }),
  });
}

export function useDeleteMonitoringRule(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (ruleId: string) => api.delete<{ deleted: boolean }>(`/projects/${projectId}/ask-ai/monitoring/${ruleId}`),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['ask-ai', 'insights', projectId] }),
  });
}

export function useAskAiCapabilities(projectId: string | null) {
  return useQuery({
    queryKey: ['ask-ai', 'capabilities', projectId],
    enabled: Boolean(projectId),
    queryFn: () => api.get<CapabilitiesResponse>(`/projects/${projectId}/ask-ai/capabilities`),
  });
}

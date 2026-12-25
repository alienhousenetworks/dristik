export type ThemeMode = 'light' | 'dark' | 'high-contrast';
export type DensityMode = 'comfortable' | 'compact';

export type Severity = 'CRITICAL' | 'HIGH' | 'MEDIUM' | 'LOW' | 'INFO';

export type EpistemicClass =
  | 'PYTHON_VERIFIED'
  | 'EXTERNALLY_VERIFIED'
  | 'AI_INFERRED'
  | 'HYPOTHESIS'
  | 'RECOMMENDATION'
  | 'NOT_MEASURED';

export type MeasurementStatus =
  | 'MEASURED'
  | 'NOT_MEASURED'
  | 'NOT_CONFIGURED'
  | 'DATA_UNAVAILABLE'
  | 'INSUFFICIENT_DATA';

export type NarrativeMode =
  | 'ai_generated'
  | 'deterministic_fallback'
  | 'unavailable'
  | 'excluded';

export type EngineSource =
  | 'Core'
  | 'SEO Engine'
  | 'AEO Enterprise'
  | 'GEO Enterprise'
  | 'GEO Pipeline'
  | 'CRO Enterprise'
  | 'Behavioural';

export const ANALYSIS_STAGES = [
  'queued',
  'ingesting',
  'deterministic_analysis',
  'planning',
  'specialist_execution',
  'adversarial_verification',
  'scoring',
  'executive_synthesis',
  'completed',
  'failed',
  'paused',
  'stopped',
] as const;

export type AnalysisStatus = (typeof ANALYSIS_STAGES)[number];

export interface UserIdentity {
  id: string;
  /** Backend identity id (the API returns user_id). */
  user_id?: string;
  email: string;
  full_name?: string | null;
  role?: string | null;
  is_staff?: boolean;
  is_system_admin?: boolean;
  /** Backend flag for platform system users. */
  is_system?: boolean;
  org_id?: string | null;
  organization_id?: string | null;
  organization_name?: string | null;
  org_name?: string | null;
  auth_provider?: string | null;
  permissions?: string[];
  /** Two-factor sign-in is on for this user. */
  mfa_enabled?: boolean;
  /** The organisation requires two-factor and this user has not set it up yet. */
  mfa_setup_required?: boolean;
  /** Whether the user has verified their email address. */
  email_verified?: boolean;
}

export function isSystemAdmin(user: UserIdentity | null | undefined): boolean {
  return Boolean(user?.is_system || user?.is_staff || user?.is_system_admin || user?.role === 'system_admin');
}

export interface ScoreValue {
  score: number | null;
  grade?: string | null;
  band?: string | null;
  health_label?: string | null;
  status?: MeasurementStatus;
  reason?: string | null;
  formula_version?: string | null;
  confidence?: number | null;
  evidence_coverage?: number | null;
}

export interface HonestScores {
  human: ScoreValue;
  google: ScoreValue;
  ai_readiness: ScoreValue;
  ai_visibility: ScoreValue;
}

export type TerminalStreamKind =
  | 'SYSTEM'
  | 'MODEL'
  | 'AGENT'
  | 'TOOL'
  | 'STDOUT'
  | 'STDERR'
  | 'FINDINGS'
  | 'VERIFICATION';

export interface ExecutionEventModelMeta {
  provider?: string | null;
  model_id?: string | null;
  input_tokens?: number | null;
  output_tokens?: number | null;
  latency_ms?: number | null;
}

export interface ExecutionEventToolMeta {
  name?: string | null;
  operation?: string | null;
  duration_ms?: number | null;
  status?: string | null;
  target?: string | null;
}

export interface ExecutionEvent {
  event_id: string;
  sequence: number;
  event_type: string;
  timestamp: string;
  stage?: string | null;
  phase_id?: string | null;
  pillar?: string | null;
  agent_id?: string | null;
  agent_name?: string | null;
  task_id?: string | null;
  status?: string | null;
  stream?: TerminalStreamKind | string | null;
  message?: string | null;
  progress?: number | null;
  page_url?: string | null;
  page_hash?: string | null;
  capture_id?: string | null;
  section_id?: string | null;
  finding_id?: string | null;
  evidence_ids?: string[] | null;
  model?: ExecutionEventModelMeta | null;
  tool?: ExecutionEventToolMeta | null;
  payload?: Record<string, unknown>;
  data?: Record<string, unknown>;
}

export interface VisualSectionBox {
  section_id: string;
  label?: string;
  selector?: string;
  x: number;
  y: number;
  width: number;
  height: number;
  screenshot_url?: string;
}

export interface VisualCaptureManifest {
  capture_id: string;
  page_hash: string;
  url: string;
  captured_at: string;
  capture_status: 'completed' | 'partial' | 'failed' | 'unavailable';
  viewport_width: number;
  viewport_height: number;
  full_page_width?: number;
  full_page_height?: number;
  viewport_url?: string;
  full_page_url?: string;
  sections: VisualSectionBox[];
}

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, ApiError } from '@/api/client';

// ------------------------------------------------------------------------------ content studio
export type ContentStatus = 'DRAFT' | 'IN_REVIEW' | 'CHANGES_REQUESTED' | 'APPROVED' | 'REJECTED' | 'PUBLISHED' | 'PUBLISH_FAILED' | 'ARCHIVED';
export type GateStatus = 'pass' | 'warn' | 'fail' | 'not_run' | 'pending';
export interface Finding { severity: 'fail' | 'warn' | 'info'; message: string; [k: string]: unknown }
export interface Gate { status: GateStatus; summary: string; findings: Finding[]; score?: number | null; manual_checks?: string[]; used_terms?: string[];
  counts?: EvidenceCounts; method?: string; factors?: { key: string; label: string; score: number | null }[]; dimensions?: Record<string, number | null>; [k: string]: unknown }
export interface EvidenceCounts { checked: number; supported: number; unsupported: number; needs_verification: number; customer_facts: number; external: number }
export interface GateRun {
  version: number; sha256: string; run_at: string; run_by: string; gates: Record<string, Gate>; blocking: string[]; advisory_failures: string[];
  ready_for_review: boolean; order: string[]; labels: Record<string, string>;
}
export interface Support { ref: string; type: 'customer_fact' | 'external' | 'customer_page'; subject?: string; statement?: string; title?: string; url?: string; evidence?: string[] }
export interface Statement { text: string; raw: string; kinds: string[]; state: 'supported' | 'unsupported' | 'needs_verification'; severity: 'fail' | 'warn' | null;
  support: Support[]; origin: string[]; problems: string[]; verification_requests: string[] }
export interface Version {
  content_id: string; version: number; markdown: string; schema_jsonld: string; sha256: string; source: 'generated' | 'edited'; note: string;
  created_by: string; created_at: string; gates_run_at: string | null; gates: GateRun | Record<string, never>; evidence: Statement[] | Record<string, never>;
  generation: { model?: string; provider?: string; input_tokens?: number; output_tokens?: number; cost_usd?: number | null; profile_version?: number; research_id?: string };
}
export interface Source { id: string; kind: string; title: string; url: string | null; text: string; origin: 'external' | 'customer' }
export interface Block { status: string; reason?: string | null; [k: string]: unknown }
export interface Claim { claim_id: string; category: string; subject?: string; statement: string; value?: string; evidence?: { kind: string; url?: string; quote?: string }[] }
export interface Research {
  prompt: string; keyword: string; market: { country?: string; language?: string }; format: string; target_url: string | null;
  blocks: Record<string, Block> & { brand: Block & { claims?: Claim[]; profile?: Record<string, unknown> | null; profile_version?: number } };
  sources: Source[]; summary: Record<string, string>; corpus_pages?: { url: string; origin: string; chars: number }[];
}
export interface Review { review_id: string; version: number; sha256: string; action: string; from_status: string; to_status: string; actor: string; note: string; at: string }
export interface Publish {
  publish_id: string; content_id: string; version: number; integration_id: string; provider: string; operation: string; status: string;
  scheduled_for: string | null; published_url: string | null; message: string | null; rollback_supported: number; credits_charged: number;
  verification: { status?: string; detail?: string; checked_at?: string } | null; created_by: string; created_at: string; executed_at: string | null;
  rolled_back_at: string | null; rolled_back_by: string | null;
}
export interface FormatSpec { key: string; label: string; words: number; schema: string[]; structure: string }
export interface ContentItem {
  content_id: string; title: string; format: string; target_prompt: string; target_keyword: string; market: string; target_url: string | null;
  mode: 'create' | 'update'; status: ContentStatus; current_version: number | null; approved_version: number | null; published_version: number | null;
  research_id: string | null; published_url: string | null; published_at: string | null; created_by: string; created_at: string; updated_at: string;
  gate_summary?: Record<string, GateStatus | undefined> | null;
}
export interface ContentDetail extends ContentItem {
  versions: { version: number; sha256: string; source: string; note: string; created_by: string; created_at: string; gates_run_at: string | null; chars: number }[];
  current: Version | null; research: Research | null; reviews: Review[]; publishes: Publish[]; format_spec: FormatSpec | null;
}
export interface Integration { integration_id: string; name: string; provider: string; target_url: string | null; status: string; native: boolean; settings: Record<string, string> }
export interface ModelOption { id: string; label: string; available: boolean }
export interface StudioMeta {
  formats: FormatSpec[]; statuses: ContentStatus[]; gates: { key: string; label: string; hard: boolean }[]; integrations: Integration[];
  models: ModelOption[]; publish_credits: number;
}
export interface QueueItem extends ContentItem { gates: Record<string, GateStatus>; advisory_failures: string[]; submitted_by: string | null; submitted_at: string | null }
export interface Metric { status: 'measured' | 'not_measured'; reason?: string; [k: string]: unknown }
export interface Performance { status: 'measured' | 'not_published'; reason?: string; published_at?: string; url?: string; window_days?: number; days_since?: number; note?: string;
  metrics?: Record<string, Metric>; next_actions?: string[] }
export interface Diff { from: number; to: number; diff: string[]; added: number; removed: number; schema_changed: boolean }
export interface Preview { provider: string; integration: string; action: string; slug: string; title: string; html: string; markdown: string; words: number }

// ------------------------------------------------------------------------------ outreach
export type ProspectStatus = 'DISCOVERED' | 'QUALIFIED' | 'DRAFTED' | 'AWAITING_APPROVAL' | 'APPROVED' | 'SENT' | 'RESPONDED' | 'PUBLISHED' | 'REJECTED' | 'CLOSED';
export interface Factor { score: number | null; detail: string }
export interface Prospect {
  prospect_id: string; domain: string; url: string | null; title: string; kind: string; status: ProspectStatus; score: number | null; campaign_id: string | null;
  factors: { discovery?: { ai_citations?: number; competitor_links?: number; sources?: string[]; domain_rank?: number }; factors?: Record<string, Factor>;
    eligibility?: { eligible: boolean; blockers: string[] } };
  reasons: string[]; evidence: { source: string; detail: string; url: string | null }[]; contacts: { email: string; name?: string; source: string; basis: string }[];
  inspection: { status: string; url?: string; title?: string; byline?: string | null; emails?: string[]; contact_pages?: { url: string; text: string }[];
    links_to_you?: { url: string; anchor: string; dofollow: boolean }[]; mentions_brand?: boolean; competitor_links?: Record<string, number>; reason?: string; checked_at?: string } | null;
  our_url: string | null; published_url: string | null; do_not_contact: number;
  verification: { status: string; detail?: string; url?: string; links_to_you?: { url: string; anchor: string; dofollow: boolean }[]; mentions_brand?: boolean;
    ai_citations?: number; ai_engines?: string[]; checked_at?: string } | null;
  discovered_at: string; updated_at: string;
}
export interface Message {
  message_id: string; prospect_id: string; campaign_id: string | null; kind: 'initial' | 'follow_up'; outreach_type: string; subject: string; body: string;
  status: 'DRAFTED' | 'AWAITING_APPROVAL' | 'APPROVED' | 'SENT' | 'REJECTED' | 'CANCELLED'; to_email: string | null; approved_by: string | null; approved_at: string | null;
  sent_at: string | null; delivery_status: string | null; delivery_detail: string | null; follow_up_at: string | null; created_by: string; created_at: string;
  validation: { status?: string; problems?: string[]; statements?: { text: string; state: string }[]; note?: string };
  domain?: string; score?: number | null;
}
export interface HistoryEvent { event_id: string; kind: string; summary: string; actor: string; at: string; detail: Record<string, unknown> }
export interface ProspectDetail extends Prospect { messages: Message[]; history: HistoryEvent[] }
export interface CampaignPerf {
  prospects: number; by_status: Record<string, number>; messages_sent: number; follow_ups_sent: number; delivery_not_configured: number; delivery_failed: number;
  contacted: number; responded: number; response_rate: number | null; published: number; verified_backlinks: number; ai_citations_of_published: number;
}
export interface Campaign {
  campaign_id: string; name: string; goal: string; outreach_type: string; type_label: string; our_url: string | null; status: string; follow_up_days: number;
  max_follow_ups: number; created_by: string; created_at: string; closed_at: string | null; closed_reason: string | null; performance: CampaignPerf;
}
export interface Authorisation { auth_id: string; authorised_by: string; sender_name: string; reply_to: string; postal_address: string; outreach_types: string[];
  daily_limit: number; statement: string; authorised_at: string }
export interface OutreachMeta {
  types: Record<string, { label: string; goal: string }>; statuses: ProspectStatus[]; models: ModelOption[];
  score_method: { factors: { key: string; label: string; weight: number }[]; rule: string }; authorisation: Authorisation | null;
}

// ------------------------------------------------------------------------------ hooks
const KEY = 'geo-studio';
export const studio = (pid: string) => `/projects/${pid}/studio`;
export const outreachBase = (pid: string) => `/projects/${pid}/outreach`;

function useG<T>(pid: string | undefined, path: string, query?: Record<string, string | undefined>, enabled = true) {
  const q = query ? Object.fromEntries(Object.entries(query).filter(([, v]) => v !== undefined && v !== '')) as Record<string, string> : undefined;
  return useQuery({ queryKey: [KEY, pid, path, q], queryFn: () => api.get<T>(`/projects/${pid}${path}`, q), enabled: Boolean(pid) && enabled });
}
export function useGMutation<B, R = unknown>(pid: string, method: 'post' | 'put' | 'delete', path: (b: B) => string, body?: (b: B) => unknown) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (b: B) => (method === 'delete' ? api.delete<R>(`/projects/${pid}${path(b)}`) : api[method]<R>(`/projects/${pid}${path(b)}`, body ? body(b) : b)),
    onSuccess: () => void qc.invalidateQueries({ queryKey: [KEY, pid] }),
  });
}

export const useStudioMeta = (pid?: string) => useG<StudioMeta>(pid, '/studio/meta');
export const useContentList = (pid?: string, status?: string) => useG<ContentItem[]>(pid, '/studio/content', { status });
export const useContent = (pid?: string, cid?: string | null) => useG<ContentDetail>(pid, `/studio/content/${cid}`, undefined, Boolean(cid));
export const useReviewQueue = (pid?: string) => useG<QueueItem[]>(pid, '/studio/review-queue');
export const usePublishes = (pid?: string) => useG<Publish[]>(pid, '/studio/publishes');
export const usePerformance = (pid?: string, cid?: string | null) => useG<Performance>(pid, `/studio/content/${cid}/performance`, undefined, Boolean(cid));
export const useDiff = (pid?: string, cid?: string | null, a?: number, b?: number) =>
  useG<Diff>(pid, `/studio/content/${cid}/diff`, { a: String(a), b: String(b) }, Boolean(cid && a && b && a !== b));
export const usePreview = (pid?: string, cid?: string | null, iid?: string) =>
  useG<Preview>(pid, `/studio/content/${cid}/preview`, { integration_id: iid }, Boolean(cid && iid));

export const useOutreachMeta = (pid?: string) => useG<OutreachMeta>(pid, '/outreach/meta');
export const useProspects = (pid?: string, q: { status?: string; campaign_id?: string; kind?: string } = {}) => useG<Prospect[]>(pid, '/outreach/prospects', q);
export const useProspect = (pid?: string, prid?: string | null) => useG<ProspectDetail>(pid, `/outreach/prospects/${prid}`, undefined, Boolean(prid));
export const useCampaigns = (pid?: string) => useG<Campaign[]>(pid, '/outreach/campaigns');
export const useOutreachApprovals = (pid?: string) => useG<Message[]>(pid, '/outreach/approvals');
export const useOutreachResults = (pid?: string) => useG<{ overall: CampaignPerf; prospects: Prospect[] }>(pid, '/outreach/results');

// ------------------------------------------------------------------------------ formatting
export function errText(err: unknown): string {
  if (err instanceof ApiError) {
    const raw = (err.rawBody as { detail?: unknown } | undefined)?.detail;
    if (raw && typeof raw === 'object' && 'message' in raw) return String((raw as { message: string }).message);
    return err.detail;
  }
  return err instanceof Error ? err.message : String(err);
}
export const when = (s: string | null | undefined) => (s ? new Date(s).toLocaleString() : '—');
export const label = (s: string) => s.replace(/_/g, ' ').toLowerCase().replace(/^\w/, (c) => c.toUpperCase());
export const isGateRun = (g: Version['gates'] | undefined | null): g is GateRun => Boolean(g && 'gates' in g);
export const statements = (v: Version | null | undefined): Statement[] => (Array.isArray(v?.evidence) ? v.evidence : []);

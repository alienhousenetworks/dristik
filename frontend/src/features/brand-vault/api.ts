import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';

export type ClaimStatus = 'proposed' | 'approved' | 'rejected' | 'superseded' | 'retired';
export type Validity = 'current' | 'not_yet_valid' | 'expired' | 'review_overdue' | 'inactive';
export type FactStatus = 'VERIFIED' | 'CONTRADICTED' | 'OUTDATED' | 'PARTIALLY_SUPPORTED' | 'UNVERIFIABLE' | 'OMITTED' | 'IMPERSONATION_RISK';
export const FACT_STATUSES: FactStatus[] = ['VERIFIED', 'CONTRADICTED', 'OUTDATED', 'PARTIALLY_SUPPORTED', 'UNVERIFIABLE', 'OMITTED', 'IMPERSONATION_RISK'];

export interface Rate { value: number | null; numerator: number; denominator: number; status: 'MEASURED' | 'NOT_MEASURED' }
export type ProfileData = Record<string, unknown>;
export interface ProfileVersion {
  version: number; status: 'draft' | 'approved' | 'superseded'; data: ProfileData; note: string;
  created_by: string; created_at: string; approved_by: string | null; approved_at: string | null;
}
export interface ProfileView {
  approved: ProfileVersion | null; draft: ProfileVersion | null; defaults: ProfileData | null;
  registry: { competitors: { domain: string; name: string }[]; geographic_markets: unknown[] }; fields: string[];
  history: Omit<ProfileVersion, 'data'>[];
}
export interface Evidence {
  evidence_id?: string; kind: 'url' | 'document_chunk' | 'note' | 'document_removed' | string; url?: string | null;
  doc_id?: string | null; chunk_id?: string | null; quote?: string; added_by?: string; added_at?: string; document?: string | null;
}
export interface BrandClaim {
  claim_id: string; lineage_id: string; version: number; category: string; subject: string; statement: string; value: string;
  disallowed_values: string[]; entity: string; status: ClaimStatus; source_type: string; is_exhaustive: boolean; key_fact: boolean;
  valid_from: string | null; valid_until: string | null; review_interval_days: number; last_verified_at: string | null;
  created_by: string; created_at: string; approved_by: string | null; approved_at: string | null; superseded_by: string | null;
  note: string; evidence: Evidence[]; review_due_at: string | null; validity: Validity; replaces?: BrandClaim | null;
}
export interface ClaimEvent { event_id: string; claim_id: string; action: string; actor: string; at: string; note: string; snapshot: Partial<BrandClaim> }
export interface BrandDocument {
  doc_id: string; kind: string; title: string; source_ref: string; sha256: string; size_bytes: number; status: string;
  error: string | null; metadata: Record<string, unknown>; sections: number; chunks: number; claims_proposed: number;
  embeddings: string; created_by: string; created_at: string; duplicate?: boolean;
}
export interface Chunk { chunk_id: string; doc_id: string; section: string; ordinal: number; text: string; char_start: number; char_end: number; page: number | null }
export interface AiValue { type: string; raw: string; norm: string; outcome?: string; reason?: string }
export interface FactResult {
  result_id: string; observation_id: string; engine_key: string; location_key: string; observed_at: string; prompt_text: string;
  statement: string | null; span_start: number | null; span_end: number | null; category: string | null; issue_type: string | null;
  status: FactStatus; claim_ids: string[]; ai_values: AiValue[]; explanation: string; confidence: number; method: string;
}
export interface FactDashboard {
  days: number; results: number; answers_checked: number; statuses: Record<FactStatus, number>; accuracy: Rate; error_rate: Rate;
  unverifiable_share: Rate; accuracy_basis: string; issues: { issue_type: string; label: string; count: number }[];
  engines: { engine_key: string; statuses: Partial<Record<FactStatus, number>>; accuracy: Rate }[];
  most_contested_claims: { claim_id: string; subject: string | null; statement: string | null; results: number }[];
  recent_problems: FactResult[];
}
export interface FactAlert {
  key: string; status_type: FactStatus; issue_type: string | null; issue_label: string | null; severity: 'critical' | 'high' | 'medium';
  claim: Pick<BrandClaim, 'claim_id' | 'subject' | 'statement' | 'value' | 'status' | 'version'> | null; ai_values: AiValue[];
  explanation: string; answers: number; engines: string[]; first_seen: string; last_seen: string; results: FactResult[];
  status: 'open' | 'acknowledged' | 'resolved' | 'dismissed'; status_detail: { note: string; actor: string; updated_at: string } | null;
}
export interface Candidate {
  candidate_id: string; kind: 'domain' | 'product_page' | 'social' | string; target: string; sources: { type: string; detail?: string; observation_id?: string }[];
  similarity: { score?: number; reason?: string }; checked_at: string | null;
  check: { verdict: string; risk: string; signals: string[]; explanation: string; final_url?: string } | null;
  verdict: string; risk: 'high' | 'medium' | 'low' | 'none' | 'unknown'; review_status: 'open' | 'confirmed' | 'dismissed' | 'official' | 'competitor';
  review_note: string; reviewed_by: string | null; reviewed_at: string | null; first_seen: string;
}
export interface Overview {
  profile: { approved_version: number | null; approved_at: string | null; draft_pending: boolean };
  claims: { by_status: Record<ClaimStatus, number>; approved_by_category: Record<string, number>; validity: Record<string, number>; awaiting_review: number; review_overdue: number; expired: number };
  documents: { count: number; chunks: number; claims_proposed: number; embeddings: Record<string, number> };
  factcheck: Pick<FactDashboard, 'answers_checked' | 'statuses' | 'accuracy' | 'error_rate'>;
  impersonation: { candidates: number; high: number; medium: number; unchecked: number };
  consumers: Record<string, number>;
}
export interface ProductItem { name: string; type: 'product' | 'service'; approved_claims: BrandClaim[]; proposed_claims: BrandClaim[]; reference: { chunk_id: string; document: string | null; section: string; text: string }[] }

const KEY = 'brand-vault';
const base = (pid: string) => `/projects/${pid}/brand-vault`;

function useBv<T>(pid: string | undefined, path: string, query?: Record<string, string | number | undefined>, enabled = true) {
  return useQuery({
    queryKey: [KEY, pid, path, query],
    queryFn: () => api.get<T>(`${base(pid!)}${path}`, query as Record<string, string>),
    enabled: Boolean(pid) && enabled,
  });
}

export function useBvMutation<B, R = unknown>(pid: string, method: 'post' | 'patch' | 'put' | 'delete', path: (b: B) => string, body?: (b: B) => unknown) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (b: B) => {
      const url = `${base(pid)}${path(b)}`;
      if (method === 'delete') return api.delete<R>(url);
      return api[method]<R>(url, body ? body(b) : b);
    },
    onSuccess: () => void qc.invalidateQueries({ queryKey: [KEY, pid] }),
  });
}

export const useOverview = (pid?: string, days = 30) => useBv<Overview>(pid, '/overview', { days });
export const useProfile = (pid?: string) => useBv<ProfileView>(pid, '/profile');
export const useDocuments = (pid?: string) =>
  useBv<{ documents: BrandDocument[]; kinds: string[]; max_bytes: number; notion: { configured: boolean; detail: string } }>(pid, '/documents');
export const useDocument = (pid: string | undefined, id: string | null) =>
  useBv<{ document: BrandDocument; chunks: Chunk[]; claims: BrandClaim[] }>(pid, `/documents/${id}`, undefined, Boolean(id));
export const useProducts = (pid?: string) =>
  useBv<{ profile_status: string; items: ProductItem[]; unlinked_claims: BrandClaim[] }>(pid, '/products');
export const useClaims = (pid?: string, status?: string, category?: string) =>
  useBv<{ claims: BrandClaim[]; categories: { key: string; label: string }[] }>(pid, '/claims', { status, category });
export const useClaimHistory = (pid: string | undefined, id: string | null) =>
  useBv<{ versions: BrandClaim[]; events: ClaimEvent[] }>(pid, `/claims/${id}/history`, undefined, Boolean(id));
export const useReview = (pid?: string) =>
  useBv<{ proposed_claims: BrandClaim[]; profile_draft: ProfileVersion | null; due_for_reverification: BrandClaim[] }>(pid, '/review');
export const useFactDashboard = (pid?: string, days = 30) => useBv<FactDashboard>(pid, '/factcheck', { days });
export const useFactResults = (pid: string | undefined, days: number, status?: string) =>
  useBv<{ results: FactResult[]; total: number }>(pid, '/factcheck/results', { days, status });
export const useFactAlerts = (pid: string | undefined, kind: 'contradictions' | 'outdated', days = 30) =>
  useBv<{ alerts: FactAlert[]; open: number }>(pid, `/alerts/${kind}`, { days });
export const useImpersonation = (pid?: string, days = 30) =>
  useBv<{ candidates: Candidate[]; ai_answer_findings: FactResult[]; method: string }>(pid, '/impersonation', { days });
export const useAccessLog = (pid?: string) =>
  useBv<{ access: { consumer: string; actor: string; profile_version: number | null; claims: number; registry_hash: string; at: string }[]; consumers: string[] }>(pid, '/access-log');

export const CATEGORY_LABELS: Record<string, string> = {
  company: 'Company information', founder: 'Founder information', product_specification: 'Product specifications',
  pricing: 'Pricing', certification: 'Certifications', award: 'Awards', customer_statistics: 'Customer statistics',
  performance: 'Performance claims', geographic_coverage: 'Geographic coverage', policy: 'Policies', partnership: 'Partnerships',
};
export const STATUS_LABELS: Record<FactStatus, string> = {
  VERIFIED: 'Verified', CONTRADICTED: 'Contradicted', OUTDATED: 'Outdated', PARTIALLY_SUPPORTED: 'Partly supported',
  UNVERIFIABLE: 'Unverifiable', OMITTED: 'Omitted', IMPERSONATION_RISK: 'Impersonation risk',
};

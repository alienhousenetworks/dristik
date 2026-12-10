import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, ApiError } from '@/api/client';

export type PitchStatus = 'ACTIVE' | 'EXPIRED' | 'PURGED' | 'CONVERTED';
export type EvidenceClass = 'MEASURED' | 'DERIVED' | 'ESTIMATED' | 'NOT_MEASURED';
export type QuotaKey = 'max_prompts' | 'max_engines' | 'max_pages' | 'crawl_budget' | 'max_reports' | 'max_concurrent_jobs' | 'max_cost_usd' | 'retention_days';
export type Quotas = Record<QuotaKey, number>;
export type JobKind = 'ai_visibility' | 'audit' | 'ai_readiness' | 'citation_opportunities';

export interface Capability { key: string; label: string; summary: string; requires: string[]; uses_audit: boolean }
export interface Catalog {
  capabilities: Capability[]; quota_labels: Record<QuotaKey, string>; platform_max: Record<string, number>; default_caps: Record<string, number>;
  duration_days: number; cost_per_answer_usd: number; cost_per_page_usd: number;
}
export interface Engine { id: string; name: string; configured: boolean }
export interface Branding {
  agency_name: string; logo_url: string; primary_color: string; accent_color: string; contact_name: string; contact_email: string; contact_phone: string;
  website: string; footer_text: string; hide_platform_branding: boolean;
}
export interface PitchSummary {
  pitch_id: string; project_id: string; prospect_name: string; website: string; contact_name: string; contact_email: string; notes: string; status: PitchStatus;
  capabilities: string[]; engines: string[]; quotas: Quotas; prompts: string[]; competitors: string[]; analysis_ids: string[];
  created_by: string; created_at: string; expires_at: string; expired_at: string | null; purge_after: string | null; purged_at: string | null;
  converted_at: string | null; days_left?: number;
  usage_summary?: { cost_usd: number; pages: number; reports: number; running_jobs: number };
}
export interface QuotaRow { key: QuotaKey; label: string; limit: number; used: number | null; kind: 'setting' | 'consumable'; pct?: number | null; estimate?: boolean }
export interface Usage { quotas: QuotaRow[]; used: Record<string, number>; by_kind: Record<string, { units: number; cost_usd: number }>; cost_note: string }
export interface Job {
  job_id: string; capability: JobKind; status: 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled'; params: Record<string, unknown>;
  result: Record<string, unknown> | null; error: string | null; est_cost_usd: number; pages: number; created_by: string; created_at: string;
  started_at: string | null; finished_at: string | null;
}
export interface ReportRow {
  report_id: string; title: string; prospect_name: string; branding: Branding; expires_at: string; revoked_at: string | null; revoked_reason: string | null;
  views: number; last_viewed_at: string | null; created_by: string; created_at: string; link_active: boolean;
}
export interface PitchEvent { action: string; actor: string; at: string; detail: Record<string, unknown> }
export interface Conversion { plan: string; deal_value: number | null; currency: string; notes: string; kept: Record<string, number>; converted_by: string; at: string }
export interface PitchDetail extends PitchSummary {
  usage: Usage; jobs: Job[]; reports: ReportRow[]; events: PitchEvent[]; conversion: Conversion | null; capability_labels: Record<string, string>;
}
export interface Kpi { label: string; value: number | string | null; unit: string; evidence_class: EvidenceClass; basis: string }
export interface Table { title: string; columns: string[]; rows: (string | number | null)[][] }
export interface Section {
  key: string; title: string; evidence_class: EvidenceClass; reason: string; kpis: Kpi[]; tables: Table[]; findings: string[]; method: string; as_of: string | null;
}
export interface ReportDetail extends ReportRow { sections: Section[]; legend: Record<EvidenceClass, string>; token: string | null }
export interface PublicReport {
  title: string; prospect_name: string; branding: Branding; sections: Section[]; legend: Record<EvidenceClass, string>; generated_at: string; expires_at: string;
}
export interface ConversionSummary {
  by_status: Partial<Record<PitchStatus, number>>; pitches: number; converted: number; conversion_rate: number | null; deal_value: Record<string, number>; note: string;
  conversions?: (Conversion & { pitch_id: string; prospect_name: string; website: string; days_to_convert: number | null })[];
}
export interface Overview {
  agency: { mode: 'STANDARD' | 'AGENCY'; caps: Record<string, number> }; branding: Branding; active: number;
  expiring_soon: { pitch_id: string; prospect_name: string; expires_at: string }[]; running_jobs: number; estimated_cost_usd: number; report_views: number;
  conversion: ConversionSummary; recent: PitchSummary[]; catalog: Catalog; engines: Engine[];
}

export const JOB_LABELS: Record<JobKind, string> = {
  ai_visibility: 'AI visibility (prompts × engines)', audit: 'Website audit (SEO, GEO, website intelligence)', ai_readiness: 'Per-page AI readiness',
  citation_opportunities: 'Citation opportunities',
};
export const JOB_CAPS: Record<JobKind, string[]> = {
  ai_visibility: ['ai_visibility'], audit: ['seo_audit', 'geo_audit', 'website_intelligence'], ai_readiness: ['ai_readiness'],
  citation_opportunities: ['citation_opportunities'],
};

export function errText(err: unknown): string {
  if (err instanceof ApiError) {
    const raw = (err.rawBody as { detail?: unknown } | undefined)?.detail;
    if (raw && typeof raw === 'object' && 'message' in raw) return String((raw as { message: string }).message);
    return err.detail;
  }
  return err instanceof Error ? err.message : String(err);
}

export const shareUrl = (token: string) => `${window.location.origin}/r/pitch/${token}`;

const K = ['agency'] as const;
export const useOverview = () => useQuery({ queryKey: [...K, 'overview'], queryFn: () => api.get<Overview>('/agency/overview') });
export const usePitches = () => useQuery({ queryKey: [...K, 'pitches'], queryFn: () => api.get<PitchSummary[]>('/agency/pitches') });
export const usePitch = (id: string | null) => useQuery({
  queryKey: [...K, 'pitch', id], enabled: !!id, queryFn: () => api.get<PitchDetail>(`/agency/pitches/${id}`),
  refetchInterval: (q) => (q.state.data?.jobs.some((j) => j.status === 'queued' || j.status === 'running') ? 5000 : false),
});
export const useBranding = () => useQuery({ queryKey: [...K, 'branding'], queryFn: () => api.get<{ branding: Branding; saved: Partial<Branding> }>('/agency/branding') });
export const useConversions = () => useQuery({ queryKey: [...K, 'conversions'], queryFn: () => api.get<ConversionSummary>('/agency/conversions') });
export const useReportPreview = (id: string | null) => useQuery({
  queryKey: [...K, 'preview', id], enabled: !!id, queryFn: () => api.get<{ sections: Section[]; branding: Branding; legend: Record<EvidenceClass, string> }>(`/agency/pitches/${id}/report-preview`),
});
export const useReport = (pitch: string | null, report: string | null) => useQuery({
  queryKey: [...K, 'report', pitch, report], enabled: !!pitch && !!report, queryFn: () => api.get<ReportDetail>(`/agency/pitches/${pitch}/reports/${report}`),
});

function useAgencyMutation<V, R>(fn: (v: V) => Promise<R>) {
  const qc = useQueryClient();
  return useMutation({ mutationFn: fn, onSuccess: () => qc.invalidateQueries({ queryKey: K }) });
}

export const useSetMode = () => useAgencyMutation((mode: 'STANDARD' | 'AGENCY') => api.put('/agency/mode', { mode }));
export const useSetCaps = () => useAgencyMutation((caps: Record<string, number>) => api.put('/agency/caps', { caps }));
export const useSetBranding = () => useAgencyMutation((branding: Partial<Branding>) => api.put('/agency/branding', { branding }));
export interface NewPitch {
  prospect_name: string; website: string; contact_name: string; contact_email: string; notes: string; country: string; capabilities: string[];
  engines: string[]; prompts: string[]; competitors: string[]; quotas: Partial<Quotas>;
}
export const useCreatePitch = () => useAgencyMutation((body: NewPitch) => api.post<PitchDetail>('/agency/pitches', body));
export const useUpdatePrompts = (id: string) => useAgencyMutation((b: { prompts: string[]; competitors?: string[] }) => api.put(`/agency/pitches/${id}/prompts`, b));
export const useStartJob = (id: string) => useAgencyMutation((b: { kind: JobKind; pages?: number }) => api.post<Job>(`/agency/pitches/${id}/jobs`, b));
export const useCancelJob = (id: string) => useAgencyMutation((job: string) => api.post(`/agency/pitches/${id}/jobs/${job}/cancel`, {}));
export const useExpire = (id: string) => useAgencyMutation(() => api.post(`/agency/pitches/${id}/expire`, {}));
export const useConvert = (id: string) => useAgencyMutation((b: { plan: string; deal_value: number | null; currency: string; notes: string; project_name?: string }) =>
  api.post<PitchDetail>(`/agency/pitches/${id}/convert`, b));
export const useCreateReport = (id: string) => useAgencyMutation((b: { title: string; prospect_name: string; expires_days: number; branding: Partial<Branding> }) =>
  api.post<ReportDetail>(`/agency/pitches/${id}/reports`, b));
export const useRevoke = (id: string) => useAgencyMutation((rid: string) => api.post<ReportDetail>(`/agency/pitches/${id}/reports/${rid}/revoke`, {}));
export const useRotate = (id: string) => useAgencyMutation((rid: string) => api.post<ReportDetail>(`/agency/pitches/${id}/reports/${rid}/rotate`, {}));

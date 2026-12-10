import { useQuery } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { api, API_BASE, ApiError } from '@/api/client';
import type { PublicReport } from './api';
import { BrandFooter, BrandHeader, Legend, Sections } from './ReportView';

/** Read-only, white-label pitch report opened from a share link. No sign-in; shows only the frozen snapshot. */
export function PublicPitchReportPage() {
  const { token = '' } = useParams<{ token: string }>();
  const q = useQuery({ queryKey: ['public-pitch-report', token], enabled: !!token, retry: false,
    queryFn: () => api.get<PublicReport>(`/public/pitch-reports/${encodeURIComponent(token)}`) });
  if (q.isLoading) return <main className="mx-auto max-w-4xl p-8 text-[13px] text-ink-muted">Loading report…</main>;
  if (q.error || !q.data) {
    const gone = q.error instanceof ApiError && q.error.status === 410;
    return (
      <main className="mx-auto max-w-xl p-8 text-center">
        <h1 className="text-[18px] font-semibold text-ink-primary">{gone ? 'This report link is no longer available' : 'Report not found'}</h1>
        <p role="alert" className="mt-2 text-[13px] text-ink-secondary">
          {gone ? (q.error as ApiError).detail : 'Check the link, or ask the agency that sent it for a new one.'}
        </p>
      </main>
    );
  }
  const r = q.data;
  return (
    <main className="mx-auto max-w-4xl space-y-4 bg-canvas p-6">
      <BrandHeader branding={r.branding} title={r.title} prospect={r.prospect_name} date={r.generated_at} />
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Legend legend={r.legend} />
        <a className="rounded-control bg-accent px-3 py-1 text-[12px] font-medium text-white" style={{ background: r.branding.primary_color }}
          href={`${API_BASE}/public/pitch-reports/${encodeURIComponent(token)}/pdf`}>Download PDF</a>
      </div>
      <Sections sections={r.sections} color={r.branding.primary_color} />
      <p className="text-[11px] text-ink-muted">
        Snapshot from {new Date(r.generated_at).toLocaleDateString()}. This read-only link expires {new Date(r.expires_at).toLocaleDateString()}.
      </p>
      <BrandFooter branding={r.branding} />
    </main>
  );
}

import { useState, type FormEvent } from 'react';
import { useMutation } from '@tanstack/react-query';
import { ApiError, api } from '@/api/client';
import { ErrorState } from '@/components/states/DataStates';

/**
 * Client-ready SEO reports for one audit. Each report passes an independent quality check before it
 * is published; a report that fails is kept as a draft and the reasons are shown.
 */

const PROFILES: [string, string][] = [
  ['executive', 'Executive brief'],
  ['complete_book', 'Complete audit book'],
  ['technical', 'Technical and architecture'],
  ['content', 'Content and keywords'],
  ['remediation', 'Developer fix plan'],
  ['verification', 'Verification and QA'],
  ['evidence', 'Evidence register'],
];

interface Publication {
  publication_id: string;
  status: string;
  qa_status: string;
  download_pdf_url: string;
  download_html_url: string;
}
interface Monthly {
  report_id: string;
  period_label: string;
  download_pdf_url: string;
  download_html_url: string;
  download_csv_url: string;
  download_xlsx_url: string;
}
interface Blocked {
  error: string;
  publication_id: string;
  blocking_reasons: string[];
}

const blockedDetail = (e: unknown): Blocked | null => {
  if (!(e instanceof ApiError) || e.status !== 422) return null;
  const raw = e.rawBody;
  const d = raw && typeof raw === 'object' && 'detail' in raw ? (raw as { detail: unknown }).detail : null;
  return d && typeof d === 'object' && (d as Blocked).error === 'PUBLICATION_BLOCKED_BY_QA_GATE' ? (d as Blocked) : null;
};

export function SeoReportsPanel({ auditId, domain }: { auditId: string; domain: string | null }) {
  const [profile, setProfile] = useState('executive');
  const publish = useMutation({ mutationFn: (allowDraft: boolean) => api.post<Publication>(`/seo/audits/${encodeURIComponent(auditId)}/reports`, { profile, allow_draft_on_qa_block: allowDraft }) });
  const [preparedFor, setPreparedFor] = useState('');
  const [preparedBy, setPreparedBy] = useState('');
  const monthly = useMutation({
    mutationFn: () =>
      api.post<Monthly>(`/seo/audits/${encodeURIComponent(auditId)}/monthly-report`, {
        brand: { prepared_for: preparedFor || undefined, client_domain: domain ?? undefined, prepared_by: preparedBy || undefined },
      }),
  });
  const blocked = blockedDetail(publish.error);
  const p = publish.data;
  const m = monthly.data;
  return (
    <section className="rounded-card border border-line-subtle bg-surface p-5" aria-label="SEO client reports">
      <h2 className="text-[14px] font-semibold text-ink-primary">Client reports</h2>
      <div className="mt-3 grid grid-cols-1 gap-6 lg:grid-cols-2">
        <div className="text-[13px]">
          <h3 className="font-medium text-ink-primary">Audit report</h3>
          <form
            className="mt-2 flex flex-wrap items-end gap-2"
            onSubmit={(e: FormEvent) => {
              e.preventDefault();
              publish.mutate(false);
            }}
          >
            <select className="min-w-[200px] flex-1 rounded-control border border-line-subtle bg-surface px-2 py-1.5" aria-label="Report type" value={profile} onChange={(e) => setProfile(e.target.value)}>
              {PROFILES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
            </select>
            <button type="submit" className="rounded-control bg-accent px-3 py-1.5 font-medium text-white hover:bg-accent-hover disabled:opacity-50" disabled={publish.isPending}>{publish.isPending ? 'Checking and writing…' : 'Publish'}</button>
          </form>
          {blocked ? (
            <div className="mt-2 rounded-control bg-status-degraded-bg p-3 text-[12px]">
              <p className="font-medium text-ink-primary">Held back by the quality check</p>
              <ul className="mt-1 list-disc pl-5 text-ink-secondary">{blocked.blocking_reasons.map((r) => <li key={r}>{r}</li>)}</ul>
              <a className="mt-1 inline-block text-accent hover:underline" href={`/api/v1/seo/reports/${encodeURIComponent(blocked.publication_id)}?format=html`} target="_blank" rel="noreferrer">Open the draft</a>
              <span className="text-ink-muted"> (marked as draft; it cannot be exported as a PDF)</span>
            </div>
          ) : publish.error ? (
            <ErrorState error={publish.error} />
          ) : null}
          {p ? (
            <p className="mt-2 text-[12px]">
              <span className={p.status === 'PUBLISHED' ? 'text-status-ok' : 'text-status-degraded'}>{p.status === 'PUBLISHED' ? 'Published' : p.status === 'PARTIAL_PUBLISHED' ? 'Published with gaps disclosed' : 'Draft'}</span>{' '}
              <a className="text-accent hover:underline" href={p.download_pdf_url}>PDF</a> · <a className="text-accent hover:underline" href={p.download_html_url} target="_blank" rel="noreferrer">Web page</a>
            </p>
          ) : null}
        </div>
        <div className="text-[13px]">
          <h3 className="font-medium text-ink-primary">Monthly report</h3>
          <p className="text-[12px] text-ink-secondary">A 13-page monthly update, branded with your agency's name.</p>
          <form
            className="mt-2 flex flex-wrap items-end gap-2"
            onSubmit={(e: FormEvent) => {
              e.preventDefault();
              monthly.mutate();
            }}
          >
            <input className="min-w-[140px] flex-1 rounded-control border border-line-subtle bg-surface px-2 py-1.5" aria-label="Prepared for" placeholder="Prepared for (client)" value={preparedFor} onChange={(e) => setPreparedFor(e.target.value)} />
            <input className="min-w-[140px] flex-1 rounded-control border border-line-subtle bg-surface px-2 py-1.5" aria-label="Prepared by" placeholder="Prepared by (agency)" value={preparedBy} onChange={(e) => setPreparedBy(e.target.value)} />
            <button type="submit" className="rounded-control border border-line-subtle px-3 py-1.5 hover:bg-elevated disabled:opacity-50" disabled={monthly.isPending}>{monthly.isPending ? 'Building…' : 'Build'}</button>
          </form>
          {monthly.error ? <ErrorState error={monthly.error} /> : null}
          {m ? (
            <p className="mt-2 text-[12px]">
              {m.period_label}: <a className="text-accent hover:underline" href={m.download_pdf_url}>PDF</a> · <a className="text-accent hover:underline" href={m.download_html_url} target="_blank" rel="noreferrer">Web page</a> ·{' '}
              <a className="text-accent hover:underline" href={m.download_xlsx_url}>Excel</a> · <a className="text-accent hover:underline" href={m.download_csv_url}>CSV</a>
            </p>
          ) : null}
        </div>
      </div>
    </section>
  );
}

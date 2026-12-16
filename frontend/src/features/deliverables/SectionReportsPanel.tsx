import { useMutation } from '@tanstack/react-query';
import { API_BASE, api } from '@/api/client';
import { ErrorState } from '@/components/states/DataStates';

/** One report per area of the audit, as a PDF or a PowerPoint deck, for the team that owns that area. */
const EXPORTS: { path: string; label: string }[] = [
  { path: 'deck.pptx', label: 'Full presentation (PowerPoint)' },
  { path: 'export/remediation-tracker.csv', label: 'Fix tracker (CSV)' },
  { path: 'export/geo-remediation-tracker.csv', label: 'AI visibility fix tracker (CSV)' },
  { path: 'export/aeo-remediation-tracker.csv', label: 'Answer readiness fix tracker (CSV)' },
  { path: 'export/urls.csv', label: 'Every crawled page (CSV)' },
];

const SECTIONS: { key: string; label: string; reader: string }[] = [
  { key: 'crawl', label: 'Crawl and technical health', reader: 'Developers' },
  { key: 'seo', label: 'Search (SEO)', reader: 'SEO lead' },
  { key: 'geo', label: 'AI answer visibility (GEO)', reader: 'Content and brand' },
  { key: 'aeo', label: 'Answer readiness (AEO)', reader: 'Content' },
  { key: 'cro', label: 'Conversion (CRO)', reader: 'Growth and product' },
  { key: 'competitors', label: 'Competitors', reader: 'Leadership' },
];

export function SectionReportsPanel({ auditId }: { auditId: string }) {
  const base = `${API_BASE}/reports/${encodeURIComponent(auditId)}/sections`;
  return (
    <section className="rounded-card border border-line-subtle bg-surface p-5" aria-label="Reports by area">
      <h2 className="text-[14px] font-semibold text-ink-primary">Reports by area</h2>
      <p className="text-[12px] text-ink-secondary">A shorter report for each team. PDFs are rendered on request and can take up to a minute.</p>
      <ul className="mt-3 divide-y divide-line-subtle text-[13px]">
        {SECTIONS.map((s) => (
          <li key={s.key} className="flex flex-wrap items-center gap-x-3 py-1.5">
            <span className="text-ink-primary">{s.label}</span>
            <span className="text-[12px] text-ink-muted">for {s.reader}</span>
            <span className="ml-auto flex gap-3 text-[12px]">
              <a className="text-accent hover:underline" href={`${base}/${s.key}/pdf?format=html`} target="_blank" rel="noreferrer">Preview</a>
              <a className="text-accent hover:underline" href={`${base}/${s.key}/pdf?download=true`}>PDF</a>
              <a className="text-accent hover:underline" href={`${base}/${s.key}/pptx`}>PowerPoint</a>
            </span>
          </li>
        ))}
      </ul>
      <h3 className="mt-4 text-[13px] font-semibold text-ink-primary">Data and full deck</h3>
      <ul className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-[12px]">
        {EXPORTS.map((e) => (
          <li key={e.path}>
            <a className="text-accent hover:underline" href={`${API_BASE}/reports/${encodeURIComponent(auditId)}/${e.path}`}>{e.label}</a>
          </li>
        ))}
      </ul>
      <WhatsAppSummary auditId={auditId} />
    </section>
  );
}

/** A short plain-text summary of the audit, ready to send on WhatsApp. */
function WhatsAppSummary({ auditId }: { auditId: string }) {
  const q = useMutation({ mutationFn: () => api.get<{ summary_text: string; whatsapp_url: string }>(`/analyses/${encodeURIComponent(auditId)}/whatsapp-summary`) });
  return (
    <div className="mt-4 text-[12px]">
      {!q.data ? (
        <button type="button" className="rounded-control border border-line-subtle px-3 py-1.5 hover:bg-elevated disabled:opacity-50" disabled={q.isPending} onClick={() => q.mutate()}>
          {q.isPending ? 'Writing…' : 'Short summary for WhatsApp'}
        </button>
      ) : (
        <div className="space-y-2">
          <pre className="max-h-56 overflow-auto whitespace-pre-wrap rounded-control bg-elevated p-2 text-[12px] text-ink-primary">{q.data.summary_text}</pre>
          <div className="flex gap-3">
            <button type="button" className="text-accent hover:underline" onClick={() => void navigator.clipboard?.writeText(q.data.summary_text)}>Copy</button>
            <a className="text-accent hover:underline" href={q.data.whatsapp_url} target="_blank" rel="noreferrer">Open in WhatsApp</a>
          </div>
        </div>
      )}
      {q.error ? <ErrorState error={q.error} /> : null}
    </div>
  );
}

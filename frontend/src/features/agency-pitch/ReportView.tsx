import { cn } from '@/lib/cn';
import type { Branding, EvidenceClass, Section } from './api';

const CLS: Record<EvidenceClass, { text: string; tone: string }> = {
  MEASURED: { text: 'Measured', tone: 'bg-status-ok-bg text-status-ok' },
  DERIVED: { text: 'Derived', tone: 'bg-status-info-bg text-status-info' },
  ESTIMATED: { text: 'Estimated', tone: 'bg-status-degraded-bg text-status-degraded' },
  NOT_MEASURED: { text: 'Not available', tone: 'bg-elevated text-ink-muted' },
};

export function EvidenceBadge({ value }: { value: EvidenceClass }) {
  const c = CLS[value] ?? CLS.NOT_MEASURED;
  return <span className={cn('inline-block whitespace-nowrap rounded px-1.5 py-0.5 text-[10px] font-semibold', c.tone)}>{c.text}</span>;
}

export function Legend({ legend }: { legend: Partial<Record<EvidenceClass, string>> }) {
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-ink-secondary" aria-label="Evidence legend">
      {(Object.keys(legend) as EvidenceClass[]).map((k) => (
        <li key={k} className="flex items-center gap-1"><EvidenceBadge value={k} /> {legend[k]?.split('—')[1]?.trim() ?? legend[k]}</li>
      ))}
    </ul>
  );
}

export function Sections({ sections, color }: { sections: Section[]; color?: string }) {
  if (!sections.length) return <p className="text-[12px] text-ink-muted">No analyses are included in this report.</p>;
  return (
    <div className="space-y-4">
      {sections.map((s) => (
        <section key={s.key} className="rounded-card border border-line-subtle bg-surface p-4" aria-label={s.title}>
          <div className="mb-2 flex flex-wrap items-center gap-2 border-b pb-1" style={{ borderColor: color }}>
            <h3 className="text-[14px] font-semibold" style={{ color }}>{s.title}</h3>
            <EvidenceBadge value={s.evidence_class} />
            {s.as_of && <span className="text-[11px] text-ink-muted">as of {new Date(s.as_of).toLocaleDateString()}</span>}
          </div>
          {s.reason && <p className="text-[12px] text-ink-muted">{s.reason}</p>}
          {s.kpis.length > 0 && (
            <div className="my-2 flex flex-wrap gap-3">
              {s.kpis.map((k) => (
                <div key={k.label} className="rounded border border-line-subtle px-3 py-2">
                  <div className="text-[18px] font-semibold text-ink-primary">{k.value === null ? 'n/a' : `${k.value}${k.unit}`}</div>
                  <div className="text-[11px] text-ink-secondary">{k.label}</div>
                  <div className="mt-0.5"><EvidenceBadge value={k.evidence_class} /></div>
                </div>
              ))}
            </div>
          )}
          {s.tables.map((t) => (
            <div key={t.title} className="my-2 overflow-x-auto">
              <p className="mb-1 text-[12px] font-medium text-ink-primary">{t.title}</p>
              <table className="w-full text-[12px]">
                <thead><tr>{t.columns.map((c) => <th key={c} className="border-b border-line-subtle px-2 py-1 text-left font-medium text-ink-muted">{c}</th>)}</tr></thead>
                <tbody>
                  {t.rows.map((r, i) => (
                    <tr key={i}>{r.map((v, j) => <td key={j} className="border-b border-line-subtle px-2 py-1">{v === null ? '—' : String(v)}</td>)}</tr>
                  ))}
                </tbody>
              </table>
            </div>
          ))}
          {s.findings.length > 0 && <ul className="my-2 list-disc pl-5 text-[12px]">{s.findings.map((f) => <li key={f}>{f}</li>)}</ul>}
          {s.method && <p className="text-[11px] text-ink-muted">Method: {s.method}</p>}
        </section>
      ))}
    </div>
  );
}

export function BrandHeader({ branding, title, prospect, date }: { branding: Branding; title: string; prospect: string; date?: string }) {
  return (
    <header className="flex flex-wrap items-center gap-3 border-b-4 pb-3" style={{ borderColor: branding.accent_color }}>
      {branding.logo_url && <img src={branding.logo_url} alt={branding.agency_name || 'Agency logo'} className="max-h-12" />}
      <div>
        <h1 className="text-[20px] font-semibold" style={{ color: branding.primary_color }}>{title}</h1>
        <p className="text-[12px] text-ink-secondary">
          Prepared for <strong>{prospect}</strong>{branding.agency_name ? ` by ${branding.agency_name}` : ''}{date ? ` · ${new Date(date).toLocaleDateString()}` : ''}
        </p>
      </div>
    </header>
  );
}

export function BrandFooter({ branding }: { branding: Branding }) {
  const contact = [branding.contact_name, branding.contact_email, branding.contact_phone, branding.website].filter(Boolean);
  return (
    <footer className="border-t border-line-subtle pt-3 text-[11px] text-ink-muted">
      {contact.length > 0 && <p>{contact.join(' · ')}</p>}
      {branding.footer_text && <p>{branding.footer_text}</p>}
      {!branding.hide_platform_branding && <p>Analysis by Dristik AI.</p>}
    </footer>
  );
}

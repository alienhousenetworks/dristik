import { Link } from '@/lib/projectRouting';
import { cn } from '@/lib/cn';

/** One report section — same shape the backend renders into the email/PDF (app/reports/sections.py). */
export interface ReportKpi {
  label: string;
  value: string | number | null;
  unit: string;
  delta: number | null;
  delta_unit: '%' | 'pts';
  good_when: 'up' | 'down';
  note: string | null;
}
export interface ReportTable {
  title: string;
  columns: { key: string; label: string; align: 'left' | 'right' }[];
  rows: Record<string, unknown>[];
  total: number;
}
export interface ReportFinding {
  severity: 'good' | 'warn' | 'bad' | 'info';
  text: string;
}
export interface ReportSectionData {
  widget_id: string;
  title: string;
  pillar: string;
  status: string;
  reason: string | null;
  link: string | null;
  kpis: ReportKpi[];
  tables: ReportTable[];
  findings: ReportFinding[];
  evidence: { class: string | null; source: string | null; method: string | null; as_of: string | null };
}

export const STATUS_LABEL: Record<string, string> = {
  MEASURED: 'Measured', OBSERVED: 'Observed', ESTIMATED: 'Third-party estimate', DERIVED: 'Derived', STALE: 'Stale',
  NOT_CONNECTED: 'Not connected', NOT_CONFIGURED: 'Not set up', NOT_MEASURED: 'No data yet', FAILED: 'Failed',
  BUDGET_EXCEEDED: 'Budget reached', UNAVAILABLE: 'Unavailable',
};
const HAS_DATA = new Set(['MEASURED', 'OBSERVED', 'ESTIMATED', 'DERIVED', 'STALE']);
export const SEVERITY_TONE: Record<ReportFinding['severity'], string> = {
  good: 'border-status-ok text-status-ok', warn: 'border-status-degraded text-status-degraded',
  bad: 'border-status-failed text-status-failed', info: 'border-line-subtle text-ink-secondary',
};

export function formatValue(v: unknown): string {
  if (v === null || v === undefined || v === '') return '—';
  if (typeof v === 'boolean') return v ? 'yes' : 'no';
  if (typeof v === 'number') return Number.isInteger(v) ? v.toLocaleString() : v.toLocaleString(undefined, { maximumFractionDigits: 2 });
  return String(v);
}

export function StatusChip({ status }: { status: string }) {
  return (
    <span className={cn('rounded-full px-2 py-0.5 text-[10px] font-medium', HAS_DATA.has(status) ? 'bg-status-ok/15 text-status-ok' : status === 'FAILED' ? 'bg-status-failed/15 text-status-failed' : 'bg-elevated text-ink-muted')}>
      {STATUS_LABEL[status] ?? status}
    </span>
  );
}

function Delta({ k }: { k: ReportKpi }) {
  if (typeof k.delta !== 'number') return null;
  const up = k.delta > 0;
  const good = k.good_when === 'up' ? up : !up;
  return (
    <div className={cn('text-[11px]', k.delta === 0 ? 'text-ink-muted' : good ? 'text-status-ok' : 'text-status-failed')}>
      {up ? '▲' : k.delta < 0 ? '▼' : '•'} {Math.abs(k.delta)}{k.delta_unit === 'pts' ? ' pts' : '%'} vs previous
    </div>
  );
}

export function ReportSection({ section: s }: { section: ReportSectionData }) {
  return (
    <section className="space-y-3 rounded-card border border-line-subtle bg-surface p-4" aria-label={s.title}>
      <header className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="flex items-center gap-2 text-[14px] font-semibold text-ink-primary">
          {s.title} <StatusChip status={s.status} />
        </h3>
        {s.link ? <Link to={s.link} className="text-[12px] text-accent">Open full view →</Link> : null}
      </header>
      {s.reason ? <p className="text-[12px] text-ink-secondary">{s.reason}</p> : null}
      {s.kpis.length ? (
        <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
          {s.kpis.map((k) => (
            <div key={k.label} className="rounded-control border border-line-subtle p-2">
              <div className="text-[11px] text-ink-muted">{k.label}</div>
              <div className="text-[18px] font-semibold text-ink-primary">
                {formatValue(k.value)}{k.unit && k.value !== null ? <span className="text-[12px] font-normal text-ink-muted"> {k.unit}</span> : null}
              </div>
              <Delta k={k} />
              {k.note ? <div className="text-[10px] text-ink-muted">{k.note}</div> : null}
            </div>
          ))}
        </div>
      ) : null}
      {s.findings.length ? (
        <ul className="space-y-1">
          {s.findings.map((f, i) => <li key={i} className={cn('border-l-2 pl-2 text-[12px]', SEVERITY_TONE[f.severity])}><span className="text-ink-primary">{f.text}</span></li>)}
        </ul>
      ) : null}
      {s.tables.filter((t) => t.rows.length).map((t) => (
        <div key={t.title}>
          <h4 className="mb-1 text-[12px] font-medium text-ink-primary">{t.title}</h4>
          <div className="overflow-x-auto">
            <table className="w-full text-[12px]">
              <thead className="text-[11px] uppercase text-ink-muted">
                <tr>{t.columns.map((c) => <th key={c.key} className={cn('px-2 py-1 font-medium', c.align === 'right' ? 'text-right' : 'text-left')}>{c.label}</th>)}</tr>
              </thead>
              <tbody>
                {t.rows.map((r, i) => (
                  <tr key={i} className="border-t border-line-subtle">
                    {t.columns.map((c) => <td key={c.key} className={cn('px-2 py-1', c.align === 'right' ? 'text-right tabular-nums' : 'text-left')}>{formatValue(r[c.key])}</td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {t.total > t.rows.length ? <p className="text-[10px] text-ink-muted">Showing {t.rows.length} of {t.total}.</p> : null}
        </div>
      ))}
      {s.evidence.source || s.evidence.method ? (
        <p className="text-[10px] text-ink-muted">
          Evidence: {s.evidence.class}{s.evidence.source ? ` · ${s.evidence.source}` : ''}{s.evidence.as_of ? ` · as of ${s.evidence.as_of.slice(0, 16).replace('T', ' ')}` : ''}
          {s.evidence.method ? <><br />{s.evidence.method}</> : null}
        </p>
      ) : null}
    </section>
  );
}

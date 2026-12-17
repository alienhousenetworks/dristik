import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Download, Eye, FileBarChart2, Plus, Send, Trash2 } from 'lucide-react';
import { API_BASE, api } from '@/api/client';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { cn } from '@/lib/cn';
import { useProjectStore } from '@/stores/projectStore';
import { ReportSection, SeverityLine, type ReportFinding, type ReportSectionData } from './ReportSection';

interface CatalogEntry { widget_id: string; label: string; pillar: string }
interface ReportDefinition {
  report_id: string;
  name: string;
  widgets: string[];
  period_days: number;
  schedule_cadence: string;
  recipients: string[];
}
interface ReportRun {
  run_id: string;
  report_id: string;
  name: string;
  status: string;
  delivery_channel: string;
  error: string | null;
  created_at: string;
  period_days: number;
  sections: ReportSectionData[];
  highlights: (ReportFinding & { section: string })[];
  html: string;
}

const DEFAULT_WIDGETS = ['command.kpis', 'seo.search_performance', 'seo.position_tracking', 'geo.ai_search', 'geo.ai_traffic'];
const PILLAR_ORDER = ['Overview', 'SEO', 'GEO', 'Local'];

export function CustomReportsPage() {
  const activeProjectId = useProjectStore((s) => s.activeProjectId);
  const qc = useQueryClient();
  const [name, setName] = useState('Monthly Executive Report');
  const [selected, setSelected] = useState<string[]>(DEFAULT_WIDGETS);
  const [period, setPeriod] = useState(28);
  const [cadence, setCadence] = useState('weekly');
  const [recipients, setRecipients] = useState('');
  const [view, setView] = useState<'report' | 'email'>('report');

  const defsQ = useQuery({
    queryKey: ['custom-reports', activeProjectId],
    enabled: Boolean(activeProjectId),
    queryFn: () => api.get<{ widget_catalog: CatalogEntry[]; reports: ReportDefinition[] }>(`/projects/${activeProjectId}/reports/custom`),
  });

  const saveMut = useMutation({
    mutationFn: (body: Record<string, unknown>) => api.post<ReportDefinition>(`/projects/${activeProjectId}/reports/custom`, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['custom-reports', activeProjectId] }),
  });

  const runMut = useMutation({
    mutationFn: (payload: { reportId: string; sendEmail: boolean }) =>
      api.post<ReportRun>(`/projects/${activeProjectId}/reports/custom/${payload.reportId}/run`, { send_email: payload.sendEmail }),
  });

  const deleteMut = useMutation({
    mutationFn: (reportId: string) =>
      api.delete(`/projects/${activeProjectId}/reports/custom/${reportId}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['custom-reports', activeProjectId] }),
  });

  const toggleWidget = (id: string) => setSelected((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));

  if (!activeProjectId) {
    return <div className="p-6 text-sm text-ink-secondary">Select a project to build custom and scheduled reports.</div>;
  }
  if (defsQ.isLoading) return <LoadingSkeleton rows={4} />;
  if (defsQ.error) return <ErrorState error={defsQ.error} />;
  const catalog = defsQ.data?.widget_catalog ?? [];
  const reports = defsQ.data?.reports ?? [];
  const pillars = [...new Set(catalog.map((w) => w.pillar))].sort((a, b) => PILLAR_ORDER.indexOf(a) - PILLAR_ORDER.indexOf(b));
  const run = runMut.data;

  return (
    <div className="space-y-6 p-6">
      <div>
        <h1 className="flex items-center gap-2 text-xl font-semibold text-ink-primary">
          <FileBarChart2 className="h-5 w-5 text-accent" /> Custom reports &amp; scheduled delivery
        </h1>
        <p className="mt-1 text-xs text-ink-secondary">
          Build white-labelled reports from your workspace data: search performance, rankings, AI Overviews and AI Mode, keywords,
          backlinks, AI traffic, PR prospects, local and alerts. Reports use stored data only and never spend provider credits.
        </p>
      </div>

      <div className="space-y-4 rounded-card border border-line-subtle bg-surface p-4">
        <div className="grid grid-cols-1 gap-3 md:grid-cols-4">
          <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Report title" aria-label="Report title" className="rounded-control border border-line-subtle bg-elevated px-3 py-1.5 text-sm text-ink-primary" />
          <select value={period} onChange={(e) => setPeriod(Number(e.target.value))} aria-label="Period" className="rounded-control border border-line-subtle bg-elevated px-3 py-1.5 text-xs text-ink-primary">
            <option value={7}>Last 7 days</option><option value={28}>Last 28 days</option><option value={90}>Last 90 days</option>
          </select>
          <select value={cadence} onChange={(e) => setCadence(e.target.value)} aria-label="Schedule" className="rounded-control border border-line-subtle bg-elevated px-3 py-1.5 text-xs text-ink-primary">
            <option value="none">On demand only</option><option value="daily">Daily</option><option value="weekly">Weekly</option><option value="monthly">Monthly</option>
          </select>
          <input value={recipients} onChange={(e) => setRecipients(e.target.value)} placeholder="Recipients (comma-separated emails)" aria-label="Recipients" className="rounded-control border border-line-subtle bg-elevated px-3 py-1.5 text-xs text-ink-primary" />
        </div>
        {pillars.map((pillar) => (
          <div key={pillar}>
            <div className="mb-1 text-[12px] font-medium capitalize text-ink-muted">{pillar}</div>
            <div className="flex flex-wrap gap-2">
              {catalog.filter((w) => w.pillar === pillar).map((w) => {
                const on = selected.includes(w.widget_id);
                return (
                  <button key={w.widget_id} type="button" aria-pressed={on} onClick={() => toggleWidget(w.widget_id)}
                    className={cn('rounded-full border px-3 py-1 text-xs transition', on ? 'border-accent bg-accent/15 font-medium text-accent' : 'border-line-subtle bg-elevated text-ink-secondary')}>
                    {w.label}
                  </button>
                );
              })}
            </div>
          </div>
        ))}
        <button type="button" onClick={() => saveMut.mutate({
          name: name.trim(), widgets: selected, period_days: period, schedule_cadence: cadence,
          recipients: recipients.split(',').map((x) => x.trim()).filter(Boolean),
        })} disabled={!selected.length || name.trim().length < 2 || saveMut.isPending}
          className="inline-flex items-center gap-1.5 rounded-control bg-accent px-4 py-1.5 text-xs font-medium text-white disabled:opacity-50">
          <Plus className="h-3.5 w-3.5" /> Save report
        </button>
        {saveMut.error ? <ErrorState error={saveMut.error} /> : null}
      </div>

      <div className="space-y-2 rounded-card border border-line-subtle bg-surface p-4">
        <h2 className="text-sm font-medium text-ink-primary">Saved reports</h2>
        {!reports.length ? <div className="text-xs text-ink-secondary">No custom reports saved yet.</div> : (
          <div className="divide-y divide-line-subtle">
            {reports.map((r) => (
              <div key={r.report_id} className="flex flex-wrap items-center justify-between gap-3 py-2.5">
                <div>
                  <div className="text-xs font-medium text-ink-primary">{r.name}</div>
                  <div className="text-[11px] text-ink-secondary">
                    {r.widgets.length} section(s) · last {r.period_days} days · schedule: {r.schedule_cadence} · recipients: {r.recipients.join(', ') || 'none'}
                  </div>
                </div>
                <div className="flex gap-2">
                  <button type="button" onClick={() => runMut.mutate({ reportId: r.report_id, sendEmail: false })} className="inline-flex items-center gap-1 rounded-control border border-line-subtle px-2.5 py-1 text-xs text-ink-primary">
                    <Eye className="h-3 w-3" /> Preview
                  </button>
                  <a href={`${API_BASE}/projects/${activeProjectId}/reports/custom/${r.report_id}/pdf`} className="inline-flex items-center gap-1 rounded-control border border-line-subtle px-2.5 py-1 text-xs text-ink-primary">
                    <Download className="h-3 w-3" /> PDF
                  </a>
                  <button type="button" disabled={!r.recipients.length} title={r.recipients.length ? undefined : 'Add recipients to email this report'} onClick={() => runMut.mutate({ reportId: r.report_id, sendEmail: true })}
                    className="inline-flex items-center gap-1 rounded-control bg-accent px-2.5 py-1 text-xs text-white disabled:opacity-50">
                    <Send className="h-3 w-3" /> Generate &amp; email
                  </button>
                  <button type="button" disabled={deleteMut.isPending} onClick={() => deleteMut.mutate(r.report_id)}
                    className="inline-flex items-center gap-1 rounded-control border border-line-subtle px-2.5 py-1 text-xs text-ink-secondary hover:text-[var(--sev-critical)] disabled:opacity-50">
                    <Trash2 className="h-3 w-3" /> Delete
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {runMut.isPending ? <LoadingSkeleton rows={6} /> : null}
      {runMut.error ? <ErrorState error={runMut.error} /> : null}
      {run ? (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-[15px] font-semibold text-ink-primary">{run.name}</h2>
              <p className="text-[11px] text-ink-muted">
                Last {run.period_days} days · generated {run.created_at.slice(0, 16).replace('T', ' ')} UTC
                {run.status === 'DELIVERED' ? ' · emailed' : run.status === 'DELIVERY_FAILED' ? ` · email failed: ${run.error}` : ''}
              </p>
            </div>
            <div className="flex rounded-control border border-line-subtle text-[12px]" role="tablist">
              {(['report', 'email'] as const).map((v) => (
                <button key={v} type="button" role="tab" aria-selected={view === v} onClick={() => setView(v)} className={cn('px-3 py-1', view === v ? 'bg-elevated font-medium text-ink-primary' : 'text-ink-muted')}>
                  {v === 'report' ? 'Report' : 'Email / PDF layout'}
                </button>
              ))}
            </div>
          </div>
          {view === 'report' ? (
            <>
              {run.highlights.length ? (
                <section className="rounded-card border border-line-subtle bg-elevated p-4" aria-label="Highlights">
                  <h3 className="mb-2 text-[14px] font-semibold text-ink-primary">Highlights</h3>
                  <ul className="space-y-1">
                    {run.highlights.map((h, i) => (
                      <SeverityLine key={i} severity={h.severity}>
                        <span className="text-ink-primary">{h.text}</span> <span className="text-ink-muted">({h.section})</span>
                      </SeverityLine>
                    ))}
                  </ul>
                </section>
              ) : null}
              {run.sections.map((s) => <ReportSection key={s.widget_id} section={s} />)}
            </>
          ) : (
            <div className="overflow-hidden rounded-card border border-line-subtle bg-white">
              <iframe title="Report email layout" srcDoc={run.html} sandbox="" className="h-[640px] w-full border-0" />
            </div>
          )}
        </div>
      ) : null}
    </div>
  );
}

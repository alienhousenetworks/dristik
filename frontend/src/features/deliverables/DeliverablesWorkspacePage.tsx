import { useMemo, useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { BookOpen, Download, FileText } from 'lucide-react';
import { Link, useSearchParams } from 'react-router-dom';
import { api, API_BASE } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { useAnalysesList } from '@/features/dashboard/api';

interface CatalogPhase {
  phase_id?: string;
  id?: string;
  title?: string;
  available?: boolean;
  status?: string;
  reason?: string | null;
}

interface ReportCatalogResponse {
  phases?: CatalogPhase[];
  chapters?: CatalogPhase[];
}

export function DeliverablesWorkspacePage({
  mode = 'library',
}: {
  mode?: 'library' | 'catalog' | 'generate';
}) {
  const [params, setParams] = useSearchParams();
  const [deliverableType, setDeliverableType] = useState('audit_book');

  const analysesQuery = useAnalysesList(30);
  const analyses = useMemo(() => analysesQuery.data ?? [], [analysesQuery.data]);
  const selectedAuditId =
    params.get('audit') ||
    analyses.find((a) => String(a.status).toLowerCase() === 'completed')?.analysis_id ||
    analyses[0]?.analysis_id ||
    null;

  const catalogQuery = useQuery({
    queryKey: ['reports', 'catalog', selectedAuditId],
    queryFn: () => api.get<ReportCatalogResponse>(`/analyses/${selectedAuditId}/reports/catalog`),
    enabled: Boolean(selectedAuditId) && mode !== 'library',
    retry: false,
  });

  const generateMutation = useMutation({
    mutationFn: () =>
      api.post(`/audits/${selectedAuditId}/reports`, { deliverable_type: deliverableType }),
  });

  if (analysesQuery.isLoading) return <LoadingSkeleton rows={5} />;
  if (analysesQuery.error) {
    return <ErrorState error={analysesQuery.error} onRetry={() => void analysesQuery.refetch()} />;
  }

  const catalogItems = catalogQuery.data?.phases ?? catalogQuery.data?.chapters ?? [];

  return (
    <div className="space-y-5">
      <PageHeader
        title={
          mode === 'catalog'
            ? 'Report Catalog'
            : mode === 'generate'
              ? 'Generate Deliverable'
              : 'Reports & Deliverables Library'
        }
        description="Publication-grade audit books, chapter PDFs, and executive decks with explicit availability and integrity status."
        actions={
          <div className="flex items-center gap-2">
            {analyses.length > 0 && mode !== 'library' ? (
              <select
                aria-label="Select audit for deliverables"
                value={selectedAuditId ?? ''}
                onChange={(e) => {
                  const next = new URLSearchParams(params);
                  next.set('audit', e.target.value);
                  setParams(next, { replace: true });
                }}
                className="rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 font-mono text-[12px]"
              >
                {analyses.map((a) => (
                  <option key={a.analysis_id} value={a.analysis_id}>
                    {a.domain}
                  </option>
                ))}
              </select>
            ) : null}
            <Link
              to="/reports/generate"
              className="rounded-control bg-accent px-3.5 py-1.5 text-[12px] font-medium text-white hover:bg-accent-hover"
            >
              Generate Deliverable
            </Link>
          </div>
        }
      />

      {mode === 'library' ? (
        analyses.length === 0 ? (
          <EmptyState
            title="No reports yet"
            description="Complete an audit to browse executive reports, chapter PDFs, and export bundles."
          />
        ) : (
          <div className="overflow-x-auto rounded-card border border-line-subtle bg-surface">
            <table className="w-full border-collapse text-left text-[13px]">
              <thead>
                <tr className="border-b border-line-subtle bg-elevated text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
                  <th className="px-[var(--cell-px)] py-2.5">Domain</th>
                  <th className="px-[var(--cell-px)] py-2.5">Audit Status</th>
                  <th className="px-[var(--cell-px)] py-2.5">Score</th>
                  <th className="px-[var(--cell-px)] py-2.5 text-right">Deliverables</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line-subtle">
                {analyses.map((a) => (
                  <tr key={a.analysis_id} className="h-[var(--row-height)] hover:bg-elevated/60">
                    <td className="px-[var(--cell-px)] font-medium text-ink-primary">{a.domain}</td>
                    <td className="px-[var(--cell-px)] font-mono text-[12px] text-ink-secondary">
                      {a.status}
                    </td>
                    <td className="tabular-nums px-[var(--cell-px)] font-mono text-[12px]">
                      {typeof a.score_overall === 'number' ? Math.round(a.score_overall) : 'Not measured'}
                    </td>
                    <td className="px-[var(--cell-px)] text-right">
                      <div className="inline-flex items-center gap-2">
                        <Link
                          to={`/reports/${a.analysis_id}`}
                          className="inline-flex items-center gap-1 rounded-control border border-line-subtle px-2.5 py-1 text-[12px] font-medium text-accent hover:bg-elevated"
                        >
                          <BookOpen className="h-3.5 w-3.5" />
                          Open Report
                        </Link>
                        <Link
                          to={`/reports/catalog?audit=${a.analysis_id}`}
                          className="inline-flex items-center gap-1 rounded-control border border-line-subtle px-2.5 py-1 text-[12px] text-ink-secondary hover:bg-elevated"
                        >
                          <FileText className="h-3.5 w-3.5" />
                          Chapters
                        </Link>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )
      ) : mode === 'catalog' ? (
        catalogQuery.isLoading ? (
          <LoadingSkeleton rows={5} />
        ) : catalogQuery.error ? (
          <ErrorState error={catalogQuery.error} onRetry={() => void catalogQuery.refetch()} />
        ) : catalogItems.length === 0 ? (
          <EmptyState
            title="No report chapters returned"
            description="Progressive chapter deliverables will appear here when available for the selected audit."
          />
        ) : (
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            {catalogItems.map((ch, idx) => {
              const pid = ch.phase_id ?? ch.id ?? String(idx);
              const ready = ch.available !== false && ch.status !== 'withheld';
              return (
                <div
                  key={pid}
                  className="flex items-center justify-between gap-3 rounded-card border border-line-subtle bg-surface p-4"
                >
                  <div>
                    <div className="text-[14px] font-semibold text-ink-primary">
                      {ch.title || pid}
                    </div>
                    <div className="font-mono text-[11px] text-ink-muted">
                      {ready ? 'Ready' : `Withheld / Unavailable${ch.reason ? `: ${ch.reason}` : ''}`}
                    </div>
                  </div>
                  {ready && selectedAuditId ? (
                    <a
                      href={`${API_BASE}/analyses/${selectedAuditId}/phases/${pid}/pdf`}
                      className="inline-flex items-center gap-1 rounded-control border border-line-subtle bg-elevated px-3 py-1.5 text-[12px] font-medium text-accent hover:border-accent"
                    >
                      <Download className="h-3.5 w-3.5" />
                      PDF
                    </a>
                  ) : null}
                </div>
              );
            })}
          </div>
        )
      ) : (
        <div className="max-w-xl space-y-4 rounded-card border border-line-subtle bg-surface p-6">
          <div>
            <label htmlFor="deliv-type" className="block text-[12px] font-medium text-ink-secondary">
              Deliverable Type
            </label>
            <select
              id="deliv-type"
              value={deliverableType}
              onChange={(e) => setDeliverableType(e.target.value)}
              className="mt-1 w-full rounded-control border border-line-subtle bg-surface px-3 py-2 text-[14px]"
            >
              <option value="audit_book">Master Audit Book (PDF)</option>
              <option value="seo">SEO Technical Deliverable</option>
              <option value="geo">GEO Visibility Book</option>
              <option value="aeo">AEO Answerability Report</option>
              <option value="cro">CRO Conversion Report</option>
              <option value="executive_deck">Executive Deck (PPTX)</option>
            </select>
          </div>
          {generateMutation.error ? <ErrorState error={generateMutation.error} /> : null}
          {generateMutation.isSuccess ? (
            <div className="rounded-control border border-[var(--status-ok)]/30 bg-elevated p-3 text-[12px] text-[var(--status-ok)]">
              Deliverable generation requested successfully.
            </div>
          ) : null}
          <button
            type="button"
            disabled={!selectedAuditId || generateMutation.isPending}
            onClick={() => generateMutation.mutate()}
            className="rounded-control bg-accent px-4 py-2 text-[13px] font-medium text-white hover:bg-accent-hover disabled:opacity-50"
          >
            {generateMutation.isPending ? 'Generating…' : 'Generate Deliverable'}
          </button>
        </div>
      )}
    </div>
  );
}

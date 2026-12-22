import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { BookOpen, Download, ExternalLink, FileText } from 'lucide-react';
import { Link } from '@/lib/projectRouting';
import { api, API_BASE } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { useActiveAudit } from '@/lib/useActiveAudit';
import { FiveBooksPanel } from './FiveBooksPanel';
import { ReportSummaryCard } from './ReportSummaryCard';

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

interface GeneratedManifestResponse {
  audit_id?: string;
  deliverables?: Record<string, string | number>;
}

export function DeliverablesWorkspacePage({
  mode = 'library',
}: {
  mode?: 'library' | 'catalog' | 'generate';
}) {
  const [deliverableType, setDeliverableType] = useState('audit_book');
  const { auditId: selectedAuditId, audit, analyses, analysesQuery } = useActiveAudit(null, 50);

  const catalogQuery = useQuery({
    queryKey: ['reports', 'catalog', selectedAuditId],
    queryFn: () => api.get<ReportCatalogResponse>(`/analyses/${selectedAuditId}/reports/catalog`),
    enabled: Boolean(selectedAuditId) && mode !== 'generate',
    retry: false,
  });

  const generateMutation = useMutation({
    mutationFn: () =>
      api.post<GeneratedManifestResponse>(`/audits/${selectedAuditId}/reports`, {
        deliverable_type: deliverableType,
      }),
  });

  if (analysesQuery.isLoading) return <LoadingSkeleton rows={5} />;
  if (analysesQuery.error) {
    return <ErrorState error={analysesQuery.error} onRetry={() => void analysesQuery.refetch()} />;
  }

  const catalogItems = catalogQuery.data?.phases ?? catalogQuery.data?.chapters ?? [];
  const generatedLinks = Object.entries(generateMutation.data?.deliverables ?? {}).filter(
    ([, v]) => typeof v === 'string' && v.startsWith('/'),
  ) as Array<[string, string]>;

  const phasePdfs = (
    <div className="space-y-3">
      <h3 className="text-[14px] font-semibold text-ink-primary">Progressive Phase PDFs</h3>
      {catalogQuery.isLoading ? (
        <LoadingSkeleton rows={5} />
      ) : catalogQuery.error ? (
        <ErrorState error={catalogQuery.error} onRetry={() => void catalogQuery.refetch()} />
      ) : catalogItems.length === 0 ? (
        <EmptyState
          title="No progressive phase PDFs returned"
          description="Phase-level PDFs appear here once the pipeline completes progressive reporting phases."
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
                    {ready ? 'Ready' : `Unavailable${ch.reason ? `: ${ch.reason}` : ''}`}
                  </div>
                </div>
                {ready && selectedAuditId ? (
                  <div className="flex items-center gap-1.5">
                    <a
                      href={`${API_BASE}/analyses/${selectedAuditId}/phases/${pid}/pdf?disposition=inline`}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 rounded-control border border-line-subtle bg-elevated px-2.5 py-1.5 text-[12px] text-ink-secondary hover:border-accent"
                    >
                      <ExternalLink className="h-3.5 w-3.5" />
                      View
                    </a>
                    <a
                      href={`${API_BASE}/analyses/${selectedAuditId}/phases/${pid}/pdf?disposition=attachment`}
                      download
                      className="inline-flex items-center gap-1 rounded-control border border-line-subtle bg-elevated px-2.5 py-1.5 text-[12px] font-medium text-accent hover:border-accent"
                    >
                      <Download className="h-3.5 w-3.5" />
                      PDF
                    </a>
                  </div>
                ) : null}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );

  return (
    <div className="space-y-6">
      <PageHeader
        title={
          mode === 'catalog'
            ? 'Report & Phase Catalog'
            : mode === 'generate'
              ? 'Generate & Export Deliverables'
              : 'All PDFs & Summaries'
        }
        description="The summary, the 5 main PDFs (Master, SEO, GEO, AEO, CRO), phase PDFs, decks and CSV exports of the selected audit."
        actions={
          <div className="flex items-center gap-2">
            {mode !== 'library' ? (
              <Link
                to="/reports"
                className="rounded-control border border-line-subtle bg-surface px-3 py-1.5 text-[12px] font-medium text-ink-secondary hover:bg-elevated"
              >
                All Reports
              </Link>
            ) : null}
            {mode !== 'catalog' ? (
              <Link
                to="/reports/catalog"
                className="rounded-control border border-line-subtle bg-surface px-3 py-1.5 text-[12px] font-medium text-ink-secondary hover:bg-elevated"
              >
                Phase PDFs
              </Link>
            ) : null}
            {mode !== 'generate' ? (
              <Link
                to="/reports/generate"
                className="rounded-control bg-accent px-3.5 py-1.5 text-[12px] font-medium text-white hover:bg-accent-hover"
              >
                Deliverable Manifest
              </Link>
            ) : null}
          </div>
        }
      />

      {mode === 'library' && audit ? <ReportSummaryCard audit={audit} /> : null}

      {/* Always show the 5 main PDFs for the active audit */}
      <FiveBooksPanel auditId={selectedAuditId} showExtras={mode !== 'catalog'} />

      {selectedAuditId ? (
        <section
          className="space-y-2.5 rounded-card border border-line-subtle bg-surface p-4"
          aria-label="Executive Deck & Structured Exports"
        >
          <div>
            <h3 className="text-[14px] font-semibold text-ink-primary">
              Executive Deck &amp; Structured Exports
            </h3>
            <p className="text-[12px] text-ink-secondary">
              Direct access to the presentation deck, slide manifest, enterprise SEO assessment, and 7 core deliverables (A–G).
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            {[
              { label: 'Executive Deck (HTML)', href: `${API_BASE}/reports/${selectedAuditId}/executive-deck` },
              { label: 'Deck Manifest (JSON)', href: `${API_BASE}/reports/${selectedAuditId}/deck-manifest` },
              { label: 'Enterprise SEO (JSON)', href: `${API_BASE}/reports/${selectedAuditId}/seo/enterprise` },
              { label: '7 Core Deliverables (JSON)', href: `${API_BASE}/reports/${selectedAuditId}/deliverables` },
            ].map((item) => (
              <a
                key={item.href}
                href={item.href}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1.5 rounded-control border border-line-subtle bg-elevated px-3 py-1.5 text-[12px] font-medium text-ink-primary hover:border-accent hover:text-accent"
              >
                <ExternalLink className="h-3.5 w-3.5" />
                {item.label}
              </a>
            ))}
          </div>
        </section>
      ) : null}

      {mode === 'library' ? (
        analyses.length === 0 ? (
          <EmptyState
            title="No reports yet"
            description="Complete an audit to browse executive reports, 5 main PDFs, and export bundles."
          />
        ) : (
          <div className="space-y-6">
            {selectedAuditId ? phasePdfs : null}
            <div className="space-y-2">
            <h3 className="text-[14px] font-semibold text-ink-primary">Reports of every audit</h3>
            <div className="overflow-x-auto rounded-card border border-line-subtle bg-surface">
              <table className="w-full border-collapse text-left text-[13px]">
                <thead>
                  <tr className="border-b border-line-subtle bg-elevated text-[12px] font-medium text-ink-muted">
                    <th className="px-[var(--cell-px)] py-2.5">Domain</th>
                    <th className="px-[var(--cell-px)] py-2.5">Audit ID</th>
                    <th className="px-[var(--cell-px)] py-2.5">Status</th>
                    <th className="px-[var(--cell-px)] py-2.5">Score</th>
                    <th className="px-[var(--cell-px)] py-2.5 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line-subtle">
                  {analyses.map((a) => (
                    <tr
                      key={a.analysis_id}
                      className={`h-[var(--row-height)] hover:bg-elevated/60 ${
                        a.analysis_id === selectedAuditId ? 'bg-accent-soft/20' : ''
                      }`}
                    >
                      <td className="px-[var(--cell-px)] font-medium text-ink-primary">{a.domain}</td>
                      <td className="px-[var(--cell-px)] font-mono text-[11px] text-ink-muted">
                        {a.analysis_id}
                      </td>
                      <td className="px-[var(--cell-px)] font-mono text-[12px] text-ink-secondary">
                        {a.status}
                      </td>
                      <td className="tabular-nums px-[var(--cell-px)] font-mono text-[12px]">
                        {typeof a.score_overall === 'number' ? Math.round(a.score_overall) : '—'}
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
                          <a
                            href={`${API_BASE}/reports/${a.analysis_id}/audit-book?format=pdf&download=true`}
                            download
                            className="inline-flex items-center gap-1 rounded-control border border-line-subtle px-2.5 py-1 text-[12px] text-ink-secondary hover:bg-elevated"
                          >
                            <Download className="h-3.5 w-3.5" />
                            Master PDF
                          </a>
                          <Link
                            to={`/reports/catalog?audit=${a.analysis_id}`}
                            className="inline-flex items-center gap-1 rounded-control border border-line-subtle px-2.5 py-1 text-[12px] text-ink-secondary hover:bg-elevated"
                          >
                            <FileText className="h-3.5 w-3.5" />
                            Phases
                          </Link>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            </div>
          </div>
        )
      ) : mode === 'catalog' ? (
        phasePdfs
      ) : (
        <div className="max-w-2xl space-y-4 rounded-card border border-line-subtle bg-surface p-6">
          <div>
            <label htmlFor="deliv-type" className="block text-[12px] font-medium text-ink-secondary">
              Enterprise Deliverable Manifest &amp; Developer Ticket Pack
            </label>
            <select
              id="deliv-type"
              value={deliverableType}
              onChange={(e) => setDeliverableType(e.target.value)}
              className="mt-1 w-full rounded-control border border-line-subtle bg-surface px-3 py-2 text-[14px]"
            >
              <option value="audit_book">Master Audit Book (PDF)</option>
              <option value="seo">SEO Technical Book (PDF)</option>
              <option value="geo">GEO Visibility Book (PDF)</option>
              <option value="aeo">AEO Answerability Book (PDF)</option>
              <option value="cro">CRO Conversion Book (PDF)</option>
              <option value="executive_deck">Executive Deck (PPTX)</option>
            </select>
          </div>
          {generateMutation.error ? <ErrorState error={generateMutation.error} /> : null}
          {generateMutation.isSuccess ? (
            <div className="space-y-2 rounded-control border border-[var(--status-ok)]/30 bg-elevated p-4">
              <div className="text-[12px] font-semibold text-[var(--status-ok)]">
                Deliverable manifest ready ({generatedLinks.length} download endpoints):
              </div>
              <div className="flex flex-wrap gap-2">
                {generatedLinks.map(([label, url]) => (
                  <a
                    key={label}
                    href={url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 rounded-control border border-line-subtle bg-surface px-2.5 py-1 font-mono text-[11px] text-accent hover:border-accent"
                  >
                    <Download className="h-3 w-3" />
                    {label}
                  </a>
                ))}
              </div>
            </div>
          ) : null}
          <button
            type="button"
            disabled={!selectedAuditId || generateMutation.isPending}
            onClick={() => generateMutation.mutate()}
            className="rounded-control bg-accent px-4 py-2 text-[13px] font-medium text-white hover:bg-accent-hover disabled:opacity-50"
          >
            {generateMutation.isPending ? 'Generating Manifest…' : 'Generate Deliverable Manifest'}
          </button>
        </div>
      )}
    </div>
  );
}

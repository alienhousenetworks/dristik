import { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  AlertCircle,
  BookOpen,
  CheckCircle2,
  Download,
  ExternalLink,
  Eye,
  FileSpreadsheet,
  Presentation,
  RefreshCw,
  X,
} from 'lucide-react';
import { api } from '@/api/client';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';

export interface MainBookItem {
  key: 'master' | 'seo' | 'geo' | 'aeo' | 'cro' | string;
  title: string;
  pillar: string;
  status: 'ready' | 'blocked' | string;
  reason?: string | null;
  cached_on_disk?: boolean;
  file_size_bytes?: number | null;
  preview_url: string;
  download_url: string;
  regenerate_url: string;
  html_url: string;
  json_url: string;
}

export interface BooksCatalogResponse {
  analysis_id: string;
  domain: string;
  audit_status: string;
  certification_status: string;
  books: MainBookItem[];
  extras?: {
    executive_deck_pptx?: string;
    executive_deck_html?: string;
    deliverables_json?: string;
    csv_exports?: Record<string, string>;
  };
}

function formatBytes(bytes?: number | null): string | null {
  if (typeof bytes !== 'number' || !Number.isFinite(bytes) || bytes <= 0) return null;
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function FiveBooksPanel({
  auditId,
  showExtras = true,
}: {
  auditId: string | null;
  showExtras?: boolean;
}) {
  const [previewBook, setPreviewBook] = useState<{ title: string; url: string; downloadUrl: string } | null>(null);
  useEffect(() => {
    if (!previewBook) return;
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setPreviewBook(null);
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [previewBook]);

  const booksQuery = useQuery({
    queryKey: ['reports', 'five-books', auditId],
    queryFn: () => api.get<BooksCatalogResponse>(`/reports/${auditId}/books`),
    enabled: Boolean(auditId),
    retry: false,
  });

  if (!auditId) {
    return (
      <div className="rounded-card border border-line-subtle bg-surface p-5 text-[13px] text-ink-muted">
        Select an audit in the top bar to preview or download its 5 main PDFs (Master, SEO, GEO, AEO, CRO).
      </div>
    );
  }

  if (booksQuery.isLoading) return <LoadingSkeleton rows={3} />;
  if (booksQuery.error) {
    return <ErrorState error={booksQuery.error} onRetry={() => void booksQuery.refetch()} />;
  }

  const data = booksQuery.data;
  const books = data?.books ?? [];
  const csvExports = data?.extras?.csv_exports ?? {};

  return (
    <section aria-label="Five main audit PDF books" className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-[15px] font-semibold text-ink-primary">
            Main Pipeline PDFs — Master, SEO, GEO, AEO &amp; CRO
          </h2>
          <p className="text-[12px] text-ink-muted">
            Audit <span className="font-mono text-ink-secondary">{data?.analysis_id}</span> ·{' '}
            <span className="font-medium text-ink-secondary">{data?.domain}</span> · Status:{' '}
            <span className="font-mono">{data?.audit_status}</span> · Certification:{' '}
            <span className="font-mono">{data?.certification_status}</span>
          </p>
        </div>
        <button
          type="button"
          onClick={() => void booksQuery.refetch()}
          className="inline-flex items-center gap-1.5 rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 text-[12px] text-ink-secondary hover:bg-elevated"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          Refresh Status
        </button>
      </div>

      <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-5">
        {books.map((book) => {
          const isReady = book.status === 'ready';
          const sizeLabel = formatBytes(book.file_size_bytes);
          return (
            <div
              key={book.key}
              className="flex flex-col justify-between gap-3 rounded-card border border-line-subtle bg-surface p-4"
            >
              <div className="space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <span className="rounded bg-accent-soft px-2 py-0.5 font-mono text-[10px] font-semibold uppercase text-accent">
                    {book.pillar}
                  </span>
                  {isReady ? (
                    <span className="inline-flex items-center gap-1 font-mono text-[10px] text-[var(--status-ok)]">
                      <CheckCircle2 className="h-3 w-3" />
                      {book.cached_on_disk ? `Cached${sizeLabel ? ` (${sizeLabel})` : ''}` : 'Ready'}
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1 font-mono text-[10px] text-[var(--sev-high)]">
                      <AlertCircle className="h-3 w-3" />
                      {book.status}
                    </span>
                  )}
                </div>

                <div className="flex items-start gap-2">
                  <BookOpen className="mt-0.5 h-4 w-4 shrink-0 text-ink-muted" />
                  <div className="text-[13px] font-semibold leading-snug text-ink-primary">
                    {book.title}
                  </div>
                </div>

                {!isReady && book.reason ? (
                  <p className="rounded border border-[var(--sev-high)]/25 bg-[var(--sev-high-bg)] p-2 text-[11px] leading-relaxed text-[var(--sev-high)]">
                    {book.reason}
                  </p>
                ) : null}
              </div>

              {isReady ? (
                <div className="flex flex-wrap items-center gap-1.5 border-t border-line-subtle pt-3">
                  <button
                    type="button"
                    onClick={() =>
                      setPreviewBook({
                        title: book.title,
                        url: book.preview_url,
                        downloadUrl: book.download_url,
                      })
                    }
                    className="inline-flex flex-1 items-center justify-center gap-1 rounded-control border border-line-subtle bg-elevated px-2.5 py-1.5 text-[11px] font-medium text-ink-primary hover:border-accent hover:text-accent"
                  >
                    <Eye className="h-3.5 w-3.5" />
                    Preview
                  </button>
                  <a
                    href={book.download_url}
                    download
                    className="inline-flex flex-1 items-center justify-center gap-1 rounded-control bg-accent px-2.5 py-1.5 text-[11px] font-medium text-white hover:bg-accent-hover"
                  >
                    <Download className="h-3.5 w-3.5" />
                    Download
                  </a>
                  <a
                    href={book.html_url}
                    target="_blank"
                    rel="noreferrer"
                    title="Open HTML report in new tab"
                    className="inline-flex items-center justify-center rounded-control border border-line-subtle p-1.5 text-ink-secondary hover:bg-elevated hover:text-ink-primary"
                  >
                    <ExternalLink className="h-3.5 w-3.5" />
                  </a>
                </div>
              ) : null}
            </div>
          );
        })}
      </div>

      {showExtras && data?.extras ? (
        <div className="flex flex-wrap items-center gap-2 rounded-card border border-line-subtle bg-elevated/50 px-4 py-3 text-[12px]">
          <span className="font-medium text-ink-secondary">Additional Exports:</span>
          {data.extras.executive_deck_pptx ? (
            <a
              href={data.extras.executive_deck_pptx}
              download
              className="inline-flex items-center gap-1 rounded-control border border-line-subtle bg-surface px-2.5 py-1 text-[11px] font-medium text-ink-primary hover:border-accent hover:text-accent"
            >
              <Presentation className="h-3.5 w-3.5" />
              Executive Deck (.pptx)
            </a>
          ) : null}
          {Object.entries(csvExports).map(([name, url]) => (
            <a
              key={name}
              href={url}
              download
              className="inline-flex items-center gap-1 rounded-control border border-line-subtle bg-surface px-2.5 py-1 font-mono text-[11px] text-ink-secondary hover:border-accent hover:text-accent"
            >
              <FileSpreadsheet className="h-3 w-3" />
              {name}.csv
            </a>
          ))}
        </div>
      ) : null}

      {previewBook ? (
        <div
          role="dialog"
          aria-modal="true"
          aria-label={`Preview ${previewBook.title}`}
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4"
        >
          <div className="flex h-[90vh] w-full max-w-6xl flex-col overflow-hidden rounded-card border border-line-subtle bg-surface shadow-popover">
            <div className="flex items-center justify-between gap-3 border-b border-line-subtle px-4 py-3">
              <div className="font-semibold text-[14px] text-ink-primary">{previewBook.title}</div>
              <div className="flex items-center gap-2">
                <a
                  href={previewBook.url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 rounded-control border border-line-subtle px-2.5 py-1 text-[12px] text-ink-secondary hover:bg-elevated"
                >
                  <ExternalLink className="h-3.5 w-3.5" />
                  Open in Tab
                </a>
                <a
                  href={previewBook.downloadUrl}
                  download
                  className="inline-flex items-center gap-1 rounded-control bg-accent px-3 py-1 text-[12px] font-medium text-white hover:bg-accent-hover"
                >
                  <Download className="h-3.5 w-3.5" />
                  Download PDF
                </a>
                <button
                  type="button"
                  onClick={() => setPreviewBook(null)}
                  aria-label="Close PDF preview"
                  className="rounded-control border border-line-subtle p-1 text-ink-secondary hover:bg-elevated"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
            </div>
            <iframe
              title={previewBook.title}
              src={previewBook.url}
              className="h-full w-full flex-1 bg-white"
            />
          </div>
        </div>
      ) : null}
    </section>
  );
}

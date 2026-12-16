import * as Dialog from '@radix-ui/react-dialog';
import { ChevronLeft, ChevronRight, ExternalLink, X } from 'lucide-react';
import { Link } from '@/lib/projectRouting';
import { useQuery } from '@tanstack/react-query';
import { api } from '@/api/client';
import { FindingDetailContent, type ForensicFinding } from './FindingDetailContent';
import { EvidenceDrilldown, type EvidenceView } from './EvidenceDrilldown';
import { FindingWorkPanel } from './FindingWorkPanel';

export function FindingDrawer({
  finding,
  onClose,
  onPrev,
  onNext,
  hasPrev,
  hasNext,
}: {
  finding: ForensicFinding | null;
  onClose: () => void;
  onPrev?: () => void;
  onNext?: () => void;
  hasPrev?: boolean;
  hasNext?: boolean;
}) {
  const fid = finding?.finding_id ?? finding?.id;
  // Same normalized drill-down the PDF books render (evidence, capture, fix, verification).
  const detail = useQuery({
    queryKey: ['findings', 'detail', fid],
    queryFn: () => api.get<{ evidence_view?: EvidenceView | null }>(`/findings/${fid}`),
    enabled: Boolean(fid),
    retry: false,
    staleTime: 60_000,
  });
  const view = detail.data?.evidence_view ?? null;

  return (
    <Dialog.Root open={Boolean(finding)} onOpenChange={(open) => (!open ? onClose() : undefined)}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-black/25" />
        <Dialog.Content
          aria-describedby={undefined}
          className="fixed inset-y-0 right-0 z-50 flex w-full max-w-[760px] flex-col border-l border-line-subtle bg-canvas shadow-[var(--shadow-drawer)] sm:rounded-l-drawer"
        >
          <Dialog.Title className="sr-only">
            {finding?.title ?? 'Finding Forensic Inspector'}
          </Dialog.Title>
          <div className="flex items-center justify-between gap-2 border-b border-line-subtle bg-surface px-4 py-3">
            <div className="flex items-center gap-1.5">
              {onPrev ? (
                <button
                  type="button"
                  disabled={!hasPrev}
                  onClick={onPrev}
                  aria-label="Previous finding"
                  className="rounded-control border border-line-subtle p-1 text-ink-secondary hover:bg-elevated disabled:opacity-30"
                >
                  <ChevronLeft className="h-4 w-4" />
                </button>
              ) : null}
              {onNext ? (
                <button
                  type="button"
                  disabled={!hasNext}
                  onClick={onNext}
                  aria-label="Next finding"
                  className="rounded-control border border-line-subtle p-1 text-ink-secondary hover:bg-elevated disabled:opacity-30"
                >
                  <ChevronRight className="h-4 w-4" />
                </button>
              ) : null}
              <span className="ml-1 font-mono text-[12px] text-ink-muted">
                Forensic Inspector (15 Sections)
              </span>
            </div>

            <div className="flex items-center gap-2">
              {fid ? (
                <Link
                  to={`/findings/${fid}`}
                  className="inline-flex items-center gap-1 rounded-control border border-line-subtle px-2.5 py-1 text-[12px] font-medium text-accent hover:bg-elevated"
                >
                  Full Page
                  <ExternalLink className="h-3.5 w-3.5" />
                </Link>
              ) : null}
              <button
                type="button"
                onClick={onClose}
                aria-label="Close drawer"
                className="rounded-control p-1 text-ink-muted hover:bg-elevated hover:text-ink-primary"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          </div>

          <div className="flex-1 overflow-y-auto p-4">
            {view ? (
              <div className="mb-3">
                <EvidenceDrilldown view={view} />
              </div>
            ) : null}
            {finding ? (
              <div className="mb-3">
                <FindingWorkPanel key={fid} finding={finding} />
              </div>
            ) : null}
            {finding ? <FindingDetailContent finding={finding} /> : null}
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

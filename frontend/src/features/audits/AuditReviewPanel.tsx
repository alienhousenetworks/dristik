import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, ApiError } from '@/api/client';
import { cn } from '@/lib/cn';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';

/**
 * Human review before a report reaches a client: findings the evidence could not settle wait for a
 * reviewer to confirm or reject them, and each report book shows what blocks publication. A reviewer
 * can accept the current blockers with a written reason; new blockers cancel that acceptance.
 */

interface QueueItem {
  finding_id: string;
  title: string;
  severity: string;
  evidence_state: string;
  reason: string;
}
interface Decision {
  finding_id: string;
  decision: string;
  reviewer: string;
  note: string;
  decided_at: string;
}
interface Book {
  state: 'READY' | 'BLOCKED' | 'OVERRIDDEN';
  blockers: string[];
  warnings: string[];
  /** null until a PDF of this book has been made and checked. */
  pdf_warnings?: string[] | null;
  override: { approved_by: string; reason: string; approved_at: string } | null;
}

const BOOK_LABEL: Record<string, string> = { COMPLETE: 'Complete report', SEO: 'SEO book', GEO: 'GEO book', AEO: 'AEO book', CRO: 'CRO book' };
const noReport = (e: unknown) => e instanceof ApiError && e.status === 409;

export function AuditReviewPanel({ analysisId }: { analysisId: string }) {
  const queue = useQuery({
    queryKey: ['audit', analysisId, 'adjudication'],
    queryFn: () => api.get<{ queue: QueueItem[]; decided: Decision[] }>(`/analyses/${analysisId}/adjudication`),
    retry: false,
  });
  const gate = useQuery({
    queryKey: ['audit', analysisId, 'publication-gate'],
    queryFn: () => api.get<{ books: Record<string, Book> }>(`/analyses/${analysisId}/publication-gate`),
    retry: false,
  });
  if (noReport(queue.error) || noReport(gate.error)) return null;
  const pending = queue.data?.queue.length ?? 0;
  return (
    <section className="rounded-card border border-line-subtle bg-surface p-5" aria-label="Review before publishing">
      <h2 className="text-[14px] font-semibold text-ink-primary">Review before publishing</h2>
      <p className="text-[12px] text-ink-secondary">
        {queue.data ? (pending ? `${pending} findings need a reviewer's decision before they appear in client reports.` : 'No findings are waiting for review.') : 'Checking which findings need a reviewer…'}
      </p>
      <div className="mt-3 grid grid-cols-1 gap-5 xl:grid-cols-2">
        <div>
          {queue.isLoading ? <LoadingSkeleton rows={3} /> : null}
          {queue.error ? <ErrorState error={queue.error} /> : null}
          <ul className="space-y-2">
            {(queue.data?.queue ?? []).map((q) => <ReviewItem key={q.finding_id} analysisId={analysisId} item={q} />)}
          </ul>
          {queue.data?.decided.length ? (
            <details className="mt-3 text-[12px]">
              <summary className="cursor-pointer text-ink-secondary">{queue.data.decided.length} decisions recorded</summary>
              <ul className="mt-1 space-y-1">
                {queue.data.decided.map((d, i) => (
                  <li key={i} className="text-ink-muted">
                    <span className={d.decision === 'CONFIRM' ? 'text-status-ok' : 'text-status-failed'}>{d.decision === 'CONFIRM' ? 'Confirmed' : 'Rejected'}</span> {d.finding_id} on {new Date(d.decided_at).toLocaleDateString()}: {d.note}
                  </li>
                ))}
              </ul>
            </details>
          ) : null}
        </div>
        <div>
          {gate.isLoading ? <LoadingSkeleton rows={3} /> : null}
          {gate.error ? <ErrorState error={gate.error} /> : null}
          <ul className="space-y-2">
            {Object.entries(gate.data?.books ?? {}).map(([k, b]) => <BookGate key={k} analysisId={analysisId} book={k} data={b} />)}
          </ul>
        </div>
      </div>
    </section>
  );
}

function ReviewItem({ analysisId, item }: { analysisId: string; item: QueueItem }) {
  const qc = useQueryClient();
  const [note, setNote] = useState('');
  const decide = useMutation({
    mutationFn: (decision: 'CONFIRM' | 'REJECT') => api.post(`/analyses/${analysisId}/adjudication`, { finding_id: item.finding_id, decision, note }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['audit', analysisId, 'adjudication'] });
      void qc.invalidateQueries({ queryKey: ['audit', analysisId, 'publication-gate'] });
    },
  });
  const ok = note.trim().length >= 10;
  return (
    <li className="rounded-control border border-line-subtle p-3 text-[13px]">
      <div className="flex flex-wrap items-baseline gap-x-2">
        <span className="font-medium text-ink-primary">{item.title}</span>
        <span className="text-[12px] text-ink-muted">{item.severity.toLowerCase()} · {item.evidence_state.toLowerCase().replace(/_/g, ' ')}</span>
      </div>
      <p className="text-[12px] text-ink-secondary">{item.reason}</p>
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <input
          className="min-w-[200px] flex-1 rounded-control border border-line-subtle bg-surface px-2 py-1 text-[13px]"
          aria-label={`Reason for decision on ${item.title}`}
          placeholder="What you checked (at least 10 characters)"
          value={note}
          onChange={(e) => setNote(e.target.value)}
        />
        <button type="button" disabled={!ok || decide.isPending} onClick={() => decide.mutate('CONFIRM')} className="rounded-control border border-line-subtle px-2.5 py-1 text-[12px] text-status-ok hover:bg-elevated disabled:opacity-50">
          Confirm
        </button>
        <button type="button" disabled={!ok || decide.isPending} onClick={() => decide.mutate('REJECT')} className="rounded-control border border-line-subtle px-2.5 py-1 text-[12px] text-status-failed hover:bg-elevated disabled:opacity-50">
          Reject
        </button>
      </div>
      {decide.error ? <ErrorState error={decide.error} /> : null}
    </li>
  );
}

/** Problems that do not stop publishing. */
function Notes({ title, items }: { title: string; items?: string[] | null }) {
  if (!items?.length) return null;
  return (
    <details className="mt-1 text-[12px] text-ink-secondary">
      <summary className="cursor-pointer">{title} ({items.length})</summary>
      <ul className="mt-1 list-disc pl-5">
        {items.map((w) => <li key={w}>{w}</li>)}
      </ul>
    </details>
  );
}

function BookGate({ analysisId, book, data }: { analysisId: string; book: string; data: Book }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState('');
  const accept = useMutation({
    mutationFn: () => api.post(`/analyses/${analysisId}/publication-override`, { book, reason }),
    onSuccess: () => {
      setOpen(false);
      void qc.invalidateQueries({ queryKey: ['audit', analysisId, 'publication-gate'] });
    },
  });
  return (
    <li className="rounded-control border border-line-subtle p-3 text-[13px]">
      <div className="flex items-center gap-2">
        <span className="font-medium text-ink-primary">{BOOK_LABEL[book] ?? book}</span>
        <span className={cn('ml-auto text-[12px]', data.state === 'READY' ? 'text-status-ok' : data.state === 'OVERRIDDEN' ? 'text-status-degraded' : 'text-status-failed')}>
          {data.state === 'READY' ? 'Ready to publish' : data.state === 'OVERRIDDEN' ? 'Published with accepted issues' : `Blocked by ${data.blockers.length}`}
        </span>
      </div>
      {data.blockers.length ? (
        <ul className="mt-1 list-disc pl-5 text-[12px] text-ink-secondary">
          {data.blockers.map((b) => <li key={b}>{b}</li>)}
        </ul>
      ) : null}
      <Notes title="Worth checking" items={data.warnings} />
      <Notes title="In the finished PDF" items={data.pdf_warnings} />
      {data.override ? (
        <p className="mt-1 text-[12px] text-ink-muted">
          Accepted by {data.override.approved_by} on {new Date(data.override.approved_at).toLocaleDateString()}: {data.override.reason}
        </p>
      ) : null}
      {data.state === 'BLOCKED' ? (
        open ? (
          <div className="mt-2 space-y-2">
            <textarea
              className="h-16 w-full rounded-control border border-line-subtle bg-surface px-2 py-1 text-[13px]"
              aria-label={`Why ${BOOK_LABEL[book] ?? book} can be published anyway`}
              placeholder="Why it is acceptable to publish with these issues (at least 20 characters). This is recorded with your name."
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
            <div className="flex gap-2">
              <button type="button" disabled={reason.trim().length < 20 || accept.isPending} onClick={() => accept.mutate()} className="rounded-control border border-line-subtle px-2.5 py-1 text-[12px] hover:bg-elevated disabled:opacity-50">
                Accept and allow publishing
              </button>
              <button type="button" onClick={() => setOpen(false)} className="text-[12px] text-ink-secondary hover:underline">Cancel</button>
            </div>
            {accept.error ? <ErrorState error={accept.error} /> : null}
          </div>
        ) : (
          <button type="button" className="mt-1 text-[12px] text-ink-secondary hover:underline" onClick={() => setOpen(true)}>
            Publish anyway…
          </button>
        )
      ) : null}
    </li>
  );
}

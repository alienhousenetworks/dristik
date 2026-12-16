import { useState, type FormEvent } from 'react';
import { useMutation } from '@tanstack/react-query';
import { ApiError, api } from '@/api/client';
import { ErrorState } from '@/components/states/DataStates';

/**
 * Answer a site visitor's request to see or erase their data (GDPR/DPDP).
 * Covers the visits, events and conversions Dristik tracked under that visitor ID.
 */
export function VisitorPrivacyPanel() {
  const [id, setId] = useState('');
  const [confirmErase, setConfirmErase] = useState(false);
  const path = `/enterprise/privacy/dsar/${encodeURIComponent(id.trim())}`;
  const exp = useMutation({
    mutationFn: () => api.get<{ request_id: string; records_exported: number }>(`${path}/export`),
    onSuccess: (data) => {
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = `visitor-data-${id.trim()}.json`;
      a.click();
      URL.revokeObjectURL(a.href);
    },
  });
  const erase = useMutation({ mutationFn: () => api.delete<{ request_id: string; records_deleted: number }>(path), onSuccess: () => setConfirmErase(false) });
  const err = exp.error ?? erase.error;
  const forbidden = err instanceof ApiError && err.status === 403;

  return (
    <section className="rounded-card border border-line-subtle bg-surface p-5 text-[13px]" aria-label="Visitor privacy requests">
      <h2 className="text-[15px] font-semibold text-ink-primary">Visitor privacy requests</h2>
      <p className="text-[12px] text-ink-secondary">When a visitor to your site asks for their data, or asks you to delete it, enter their visitor ID. Both actions are logged.</p>
      <form
        className="mt-3 flex flex-wrap gap-2"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          exp.mutate();
        }}
      >
        <input
          className="min-w-[220px] flex-1 rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 font-mono text-[12px]"
          aria-label="Visitor ID"
          placeholder="Visitor ID"
          required
          value={id}
          onChange={(e) => {
            setId(e.target.value);
            setConfirmErase(false);
          }}
        />
        <button type="submit" className="rounded-control border border-line-subtle px-3 py-1.5 hover:bg-elevated disabled:opacity-50" disabled={!id.trim() || exp.isPending}>Download their data</button>
        {confirmErase ? (
          <>
            <button type="button" className="rounded-control bg-status-failed px-3 py-1.5 font-medium text-white disabled:opacity-50" disabled={erase.isPending} onClick={() => erase.mutate()}>Erase for good</button>
            <button type="button" className="px-2 text-ink-secondary hover:underline" onClick={() => setConfirmErase(false)}>Cancel</button>
          </>
        ) : (
          <button type="button" className="rounded-control border border-line-subtle px-3 py-1.5 text-status-failed hover:bg-elevated disabled:opacity-50" disabled={!id.trim()} onClick={() => setConfirmErase(true)}>Erase their data</button>
        )}
      </form>
      {exp.data ? <p className="mt-2 text-[12px] text-status-ok">Downloaded {exp.data.records_exported} records. Request {exp.data.request_id}.</p> : null}
      {erase.data ? <p className="mt-2 text-[12px] text-status-ok">Erased {erase.data.records_deleted} records. Request {erase.data.request_id}.</p> : null}
      {forbidden ? <p className="mt-2 text-[12px] text-status-degraded">Only privacy administrators can do this.</p> : err ? <ErrorState error={err} /> : null}
    </section>
  );
}

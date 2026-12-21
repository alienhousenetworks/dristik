import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from '@/api/client';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';

export interface PatchVersion {
  version: number;
  action: string;
  actor: string;
  timestamp: string;
  approval_status?: string;
  after_snippet?: string | null;
  assignee_id?: string | null;
  notes?: string | null;
}

/** Every change to a patch (edit, approval, deploy, rollback): who did it, when, and the code at that point. */
export function PatchHistory({ patchId }: { patchId: string }) {
  const [open, setOpen] = useState(false);
  const [shown, setShown] = useState<number | null>(null);
  const q = useQuery({
    queryKey: ['remediation', 'patch-versions', patchId],
    queryFn: () => api.get<{ patch_id: string; current_version: number; version_history: PatchVersion[] }>(`/remediation/patches/${encodeURIComponent(patchId)}/versions`),
    enabled: open && Boolean(patchId),
  });
  const rows = [...(q.data?.version_history ?? [])].reverse();
  return (
    <section aria-label="Patch history" className="rounded-control border border-line-subtle p-3 text-[12px]">
      <button type="button" className="font-semibold text-ink-primary" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? '▾' : '▸'} History{q.data ? ` (version ${q.data.current_version})` : ''}
      </button>
      {!open ? null : q.isLoading ? <LoadingSkeleton rows={2} /> : q.error ? <ErrorState error={q.error} /> : rows.length === 0 ? (
        <p className="mt-1 text-ink-muted">No changes recorded yet. Edits, approvals, deploys and rollbacks appear here.</p>
      ) : (
        <ol className="mt-2 space-y-1.5">
          {rows.map((v, i) => (
            <li key={`${v.version}-${i}`} className="border-l-2 border-line-subtle pl-2">
              <div className="text-ink-primary">
                v{v.version} · <span className="font-medium">{v.action}</span> by {v.actor} · {new Date(v.timestamp).toLocaleString()}
                {v.approval_status ? <span className="text-ink-muted"> · {v.approval_status}</span> : null}
              </div>
              {v.notes ? <div className="text-ink-secondary">{v.notes}</div> : null}
              {v.after_snippet ? (
                <button type="button" className="text-accent" onClick={() => setShown(shown === i ? null : i)}>
                  {shown === i ? 'Hide code' : 'Show code at this version'}
                </button>
              ) : null}
              {shown === i && v.after_snippet ? (
                <pre className="mt-1 max-h-48 overflow-auto rounded-control bg-elevated p-2 font-mono text-[11px]">{v.after_snippet}</pre>
              ) : null}
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

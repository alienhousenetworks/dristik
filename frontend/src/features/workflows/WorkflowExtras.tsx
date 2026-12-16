import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';
import { ErrorState } from '@/components/states/DataStates';
import { base, type Workflow } from './api';

/** Earlier published versions of a workflow (restore one), and the secret its webhooks are signed with. */
export function WorkflowVersions({ pid, wf }: { pid: string; wf: Workflow }) {
  const qc = useQueryClient();
  const [confirm, setConfirm] = useState<number | null>(null);
  const [secret, setSecret] = useState<{ secret: string; headers: string[] } | null>(null);
  const restore = useMutation({
    mutationFn: (v: number) => api.post(`${base(pid)}/${encodeURIComponent(wf.workflow_id)}/versions/${v}/restore`),
    onSuccess: () => {
      setConfirm(null);
      void qc.invalidateQueries({ queryKey: ['workflows'] });
    },
  });
  const reveal = useMutation({
    mutationFn: () => api.get<{ secret: string; headers: string[] }>(`${base(pid)}/${encodeURIComponent(wf.workflow_id)}/signing-secret`),
    onSuccess: setSecret,
  });
  const versions = [...(wf.versions ?? [])].sort((a, b) => b.version - a.version);
  return (
    <section className="grid grid-cols-1 gap-4 rounded-card border border-line-subtle bg-surface p-5 text-[13px] lg:grid-cols-2" aria-label="Versions and webhook signing">
      <div>
        <h2 className="text-[14px] font-semibold text-ink-primary">Published versions</h2>
        {versions.length === 0 ? <p className="mt-1 text-ink-secondary">Not published yet.</p> : null}
        <ul className="mt-2 divide-y divide-line-subtle">
          {versions.map((v, i) => (
            <li key={v.version} className="flex flex-wrap items-center gap-x-3 py-1.5">
              <span className="font-medium text-ink-primary">v{v.version}</span>
              <span className="text-[12px] text-ink-muted">{new Date(v.published_at).toLocaleString()} · {v.published_by}</span>
              {v.note ? <span className="text-[12px] text-ink-secondary">{v.note}</span> : null}
              {i > 0 ? (
                confirm === v.version ? (
                  <span className="ml-auto flex gap-2 text-[12px]">
                    <button type="button" className="text-status-failed hover:underline" disabled={restore.isPending} onClick={() => restore.mutate(v.version)}>Restore v{v.version}</button>
                    <button type="button" className="text-ink-secondary hover:underline" onClick={() => setConfirm(null)}>Cancel</button>
                  </span>
                ) : (
                  <button type="button" className="ml-auto text-[12px] text-accent hover:underline" onClick={() => setConfirm(v.version)}>Restore</button>
                )
              ) : (
                <span className="ml-auto text-[12px] text-ink-muted">current</span>
              )}
            </li>
          ))}
        </ul>
        {restore.error ? <ErrorState error={restore.error} /> : null}
      </div>
      <div>
        <h2 className="text-[14px] font-semibold text-ink-primary">Webhook signing</h2>
        <p className="mt-1 text-[12px] text-ink-secondary">Integration steps sign each webhook with HMAC-SHA256 of the timestamp and body. Use this secret to check that a request came from this workflow. Viewing it is recorded.</p>
        {secret ? (
          <div className="mt-2 space-y-1">
            <code className="block break-all rounded-control bg-elevated px-2 py-1.5 font-mono text-[12px]">{secret.secret}</code>
            <p className="text-[12px] text-ink-muted">Headers sent: {secret.headers.join(', ')}</p>
          </div>
        ) : (
          <button type="button" className="mt-2 rounded-control border border-line-subtle px-3 py-1.5 hover:bg-elevated disabled:opacity-50" disabled={reveal.isPending} onClick={() => reveal.mutate()}>Show secret</button>
        )}
        {reveal.error ? <ErrorState error={reveal.error} /> : null}
      </div>
    </section>
  );
}

interface Notification {
  notification_id: string;
  run_id: string | null;
  subject: string;
  message: string;
  created_at: string;
}

/** Messages workflows sent to the team (Notify steps). */
export function WorkflowInbox({ pid, onOpenRun }: { pid: string; onOpenRun: (runId: string) => void }) {
  const q = useQuery({ queryKey: ['workflows', pid, 'inbox'], queryFn: () => api.get<{ notifications: Notification[] }>(`${base(pid)}-inbox`) });
  if (q.error) return <ErrorState error={q.error} />;
  const items = q.data?.notifications ?? [];
  return (
    <section className="rounded-card border border-line-subtle bg-surface p-5 text-[13px]" aria-label="Notifications">
      <h2 className="text-[14px] font-semibold text-ink-primary">Notifications</h2>
      {q.data && items.length === 0 ? <p className="mt-1 text-ink-secondary">No messages from workflows.</p> : null}
      <ul className="mt-2 divide-y divide-line-subtle">
        {items.map((n) => (
          <li key={n.notification_id} className="py-1.5">
            <div className="flex flex-wrap gap-x-3">
              <span className="font-medium text-ink-primary">{n.subject}</span>
              <span className="text-[12px] text-ink-muted">{new Date(n.created_at).toLocaleString()}</span>
              {n.run_id ? <button type="button" className="ml-auto text-[12px] text-accent hover:underline" onClick={() => onOpenRun(n.run_id!)}>Open run</button> : null}
            </div>
            <p className="text-[12px] text-ink-secondary">{n.message}</p>
          </li>
        ))}
      </ul>
    </section>
  );
}

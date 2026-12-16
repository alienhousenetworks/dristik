import { useQuery } from '@tanstack/react-query';
import { api } from '@/api/client';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';

/** Where every piece of content stands, what has been published, and who did what. */

interface Dashboard {
  by_status: Record<string, number>;
  published: { content_id: string; title: string; format: string; published_url: string | null; published_at: string }[];
}
interface AuditEntry {
  audit_id: string;
  subject_id: string | null;
  actor: string;
  action: string;
  at: string;
  detail: Record<string, unknown>;
}

const STATUS_LABEL: Record<string, string> = {
  DRAFT: 'Draft', IN_REVIEW: 'In review', CHANGES_REQUESTED: 'Changes requested', APPROVED: 'Approved', REJECTED: 'Rejected',
  PUBLISHED: 'Published', PUBLISH_FAILED: 'Publish failed', ARCHIVED: 'Archived',
};

export function StudioActivityView({ pid, open }: { pid: string; open: (id: string | null, view?: string) => void }) {
  const dash = useQuery({ queryKey: ['geo-studio', pid, 'dashboard'], queryFn: () => api.get<Dashboard>(`/projects/${pid}/studio/dashboard`) });
  const log = useQuery({ queryKey: ['geo-studio', pid, 'audit'], queryFn: () => api.get<AuditEntry[]>(`/projects/${pid}/studio/audit`) });
  return (
    <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
      <section className="rounded-card border border-line-subtle bg-surface p-5" aria-label="Content by status">
        <h2 className="text-[14px] font-semibold text-ink-primary">Content by status</h2>
        {dash.isLoading ? <LoadingSkeleton rows={3} /> : null}
        {dash.error ? <ErrorState error={dash.error} /> : null}
        {dash.data ? (
          <>
            <dl className="mt-2 grid grid-cols-2 gap-x-6 gap-y-1 text-[13px] sm:grid-cols-4">
              {Object.entries(dash.data.by_status).map(([k, n]) => (
                <div key={k}>
                  <dt className="text-[12px] text-ink-muted">{STATUS_LABEL[k] ?? k}</dt>
                  <dd className="text-[18px] font-semibold tabular-nums text-ink-primary">{n}</dd>
                </div>
              ))}
            </dl>
            {Object.keys(dash.data.by_status).length === 0 ? <p className="text-[13px] text-ink-secondary">No content yet.</p> : null}
            <h3 className="mt-4 text-[13px] font-medium text-ink-primary">Recently published</h3>
            <ul className="divide-y divide-line-subtle text-[13px]">
              {dash.data.published.map((p) => (
                <li key={p.content_id} className="flex flex-wrap gap-x-3 py-1.5">
                  <button type="button" className="text-left text-ink-primary hover:underline" onClick={() => open(p.content_id, 'performance')}>{p.title}</button>
                  <span className="text-[12px] text-ink-muted">{new Date(p.published_at).toLocaleDateString()}</span>
                  {p.published_url ? <a className="ml-auto text-[12px] text-accent hover:underline" href={p.published_url} target="_blank" rel="noreferrer">Live page</a> : null}
                </li>
              ))}
            </ul>
          </>
        ) : null}
      </section>
      <section className="rounded-card border border-line-subtle bg-surface p-5" aria-label="Activity">
        <h2 className="text-[14px] font-semibold text-ink-primary">Activity</h2>
        <p className="text-[12px] text-ink-secondary">Every edit, review decision and publish, newest first.</p>
        {log.isLoading ? <LoadingSkeleton rows={4} /> : null}
        {log.error ? <ErrorState error={log.error} /> : null}
        <ul className="mt-2 max-h-[28rem] divide-y divide-line-subtle overflow-y-auto text-[12px]">
          {(log.data ?? []).map((e) => (
            <li key={e.audit_id} className="flex flex-wrap gap-x-3 py-1.5">
              <span className="w-32 text-ink-muted">{new Date(e.at).toLocaleString()}</span>
              <span className="text-ink-primary">{e.action.replace(/_/g, ' ').toLowerCase()}</span>
              <span className="text-ink-secondary">by {e.actor}</span>
              {e.subject_id ? (
                <button type="button" className="ml-auto text-accent hover:underline" onClick={() => open(e.subject_id, 'editor')}>Open</button>
              ) : null}
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}

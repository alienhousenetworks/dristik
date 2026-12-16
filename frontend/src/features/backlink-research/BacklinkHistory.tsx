import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { api } from '@/api/client';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';

/** What changed in this site's links, checking known links ourselves, and the anchor text others use. */

interface LinkRow { source_url: string; target_url: string; state: string; observed_at: string; anchor: string | null; http_status: number | null }
interface History {
  domain: string;
  observed: { links: number; linking_domains: number; independently_verified: number };
  summary_history: { observed_date: string; backlinks: number | null; referring_domains: number | null }[];
  changes: { since: string; new: LinkRow[]; lost: LinkRow[]; broken: LinkRow[]; changed: (LinkRow & { previous: { state: string; anchor: string | null } })[]; counts: Record<string, number> };
  note?: string;
}

export function BacklinkHistory({ projectId, domain }: { projectId: string; domain: string | null }) {
  const [days, setDays] = useState(30);
  const q = useQuery({
    queryKey: ['backlinks', projectId, 'history', domain, days],
    queryFn: () => api.get<History>(`/projects/${projectId}/backlinks/history`, { domain: domain || undefined, days }),
  });
  const verify = useMutation({ mutationFn: () => api.post<{ queued: number }>(`/projects/${projectId}/backlinks/verify`, { limit: 100 }) });
  const c = q.data?.changes;
  return (
    <div className="space-y-4 text-[13px]">
      <div className="flex flex-wrap items-center gap-2">
        <select className="rounded-control border border-line-subtle bg-surface px-2 py-1.5" aria-label="Period" value={days} onChange={(e) => setDays(Number(e.target.value))}>
          <option value={7}>Last 7 days</option>
          <option value={30}>Last 30 days</option>
          <option value={90}>Last 90 days</option>
          <option value={365}>Last year</option>
        </select>
        <button type="button" className="ml-auto rounded-control border border-line-subtle px-3 py-1.5 hover:bg-elevated disabled:opacity-50" disabled={verify.isPending} onClick={() => verify.mutate()}>
          {verify.isPending ? 'Starting…' : 'Check known links now'}
        </button>
      </div>
      {verify.data ? <p className="text-[12px] text-status-ok">Checking {verify.data.queued} links in the background. Results appear here as they finish.</p> : null}
      {verify.error ? <ErrorState error={verify.error} /> : null}
      {q.isLoading ? <LoadingSkeleton rows={4} /> : null}
      {q.error ? <ErrorState error={q.error} /> : null}
      {q.data && c ? (
        <>
          <p className="text-[12px] text-ink-secondary">
            {q.data.observed.links.toLocaleString()} links from {q.data.observed.linking_domains.toLocaleString()} sites collected so far, {q.data.observed.independently_verified.toLocaleString()} checked by Dristik.
          </p>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            {(['new', 'lost', 'broken', 'changed'] as const).map((k) => (
              <div key={k} className="rounded-card border border-line-subtle bg-surface p-3">
                <div className="text-[12px] capitalize text-ink-muted">{k}</div>
                <div className="text-[20px] font-semibold tabular-nums">{c.counts[k] ?? 0}</div>
              </div>
            ))}
          </div>
          <ChangeList title="Lost" rows={c.lost} />
          <ChangeList title="Broken" rows={c.broken} />
          <ChangeList title="New" rows={c.new} />
          <ChangeList title="Changed" rows={c.changed} />
          {q.data.note ? <p className="text-[11px] text-ink-muted">{q.data.note}</p> : null}
        </>
      ) : null}
    </div>
  );
}

function ChangeList({ title, rows }: { title: string; rows: LinkRow[] }) {
  if (!rows.length) return null;
  return (
    <section className="rounded-card border border-line-subtle bg-surface p-4" aria-label={`${title} links`}>
      <h3 className="font-medium text-ink-primary">{title}</h3>
      <ul className="mt-1 max-h-64 divide-y divide-line-subtle overflow-y-auto text-[12px]">
        {rows.slice(0, 100).map((r) => (
          <li key={`${r.source_url}>${r.target_url}`} className="flex flex-wrap gap-x-3 py-1">
            <a className="min-w-0 flex-1 truncate text-accent hover:underline" href={r.source_url} target="_blank" rel="noreferrer">{r.source_url}</a>
            <span className="text-ink-muted">{r.anchor ? `“${r.anchor}”` : ''}{r.http_status ? ` · ${r.http_status}` : ''} · {new Date(r.observed_at).toLocaleDateString()}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

interface Anchors { rows: { anchor: string; backlinks: number; referring_domains: number }[]; status?: string; reason?: string | null }

export function BacklinkAnchors({ projectId, domain }: { projectId: string; domain: string | null }) {
  const q = useQuery({ queryKey: ['backlinks', projectId, 'anchors', domain], queryFn: () => api.get<Anchors>(`/projects/${projectId}/backlinks/anchors`, { domain: domain || undefined }) });
  if (q.isLoading) return <LoadingSkeleton rows={4} />;
  if (q.error) return <ErrorState error={q.error} />;
  const rows = q.data?.rows ?? [];
  const total = rows.reduce((s, r) => s + r.referring_domains, 0) || 1;
  if (!rows.length) return <p className="text-[13px] text-ink-secondary">{q.data?.reason ?? 'No anchor text data for this domain.'}</p>;
  return (
    <table className="w-full text-[13px]">
      <thead><tr className="text-left text-[12px] text-ink-muted"><th className="py-1 font-normal">Anchor text</th><th className="py-1 text-right font-normal">Linking sites</th><th className="py-1 text-right font-normal">Share</th><th className="py-1 text-right font-normal">Links</th></tr></thead>
      <tbody className="divide-y divide-line-subtle">
        {rows.map((r) => (
          <tr key={r.anchor}>
            <td className="py-1">{r.anchor || <span className="text-ink-muted">(empty or image)</span>}</td>
            <td className="py-1 text-right tabular-nums">{r.referring_domains.toLocaleString()}</td>
            <td className="py-1 text-right tabular-nums text-ink-secondary">{((r.referring_domains / total) * 100).toFixed(1)}%</td>
            <td className="py-1 text-right tabular-nums text-ink-secondary">{r.backlinks.toLocaleString()}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

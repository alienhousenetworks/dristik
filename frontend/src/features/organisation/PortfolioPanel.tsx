import { useState, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';
import { cn } from '@/lib/cn';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';

/**
 * The sites this organisation looks after, grouped into workspaces (one per client or brand), with
 * each site's audit history and what changed between its last two audits.
 */

interface Workspace {
  id: string;
  name: string;
  slug: string;
}
interface Domain {
  id: string;
  hostname: string;
  created_at: string;
}
interface Run {
  audit_id: string;
  status?: string;
  overall_score?: number | null;
  created_at?: string;
}
interface Diff {
  status: string;
  message?: string;
  diff: null | {
    /** Null when either audit has no measured score. */
    overall_score_delta: number | null;
    category_deltas: Record<string, number>;
    pages_added: string[];
    pages_removed: string[];
    schema_types_dropped: string[];
    alerts: { alert_type: string; severity: string; url?: string; message: string }[];
  };
}

const input = 'rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 text-[13px]';

export function PortfolioPanel() {
  const qc = useQueryClient();
  const ws = useQuery({ queryKey: ['workspaces', 'list'], queryFn: () => api.get<{ workspaces: Workspace[] }>('/workspaces') });
  const [active, setActive] = useState<string | null>(null);
  const [name, setName] = useState('');
  const create = useMutation({
    mutationFn: () => api.post<Workspace>('/workspaces', { name: name.trim() }),
    onSuccess: (w) => {
      setName('');
      setActive(w.id);
      void qc.invalidateQueries({ queryKey: ['workspaces'] });
    },
  });
  const list = ws.data?.workspaces ?? [];
  const current = active ?? list[0]?.id ?? null;
  return (
    <section className="rounded-card border border-line-subtle bg-surface p-5" aria-label="Sites and workspaces">
      <h2 className="text-[14px] font-semibold text-ink-primary">Sites and workspaces</h2>
      <p className="text-[12px] text-ink-secondary">Group sites by client or brand. Each site keeps its own audit history.</p>
      {ws.isLoading ? <LoadingSkeleton rows={2} /> : null}
      {ws.error ? <ErrorState error={ws.error} /> : null}
      <div className="mt-3 flex flex-wrap items-center gap-1" role="tablist" aria-label="Workspaces">
        {list.map((w) => (
          <button key={w.id} type="button" role="tab" aria-selected={current === w.id} onClick={() => setActive(w.id)} className={cn('rounded-control px-2.5 py-1 text-[12px]', current === w.id ? 'bg-accent-soft text-accent' : 'text-ink-secondary hover:bg-elevated')}>
            {w.name}
          </button>
        ))}
        <form
          className="ml-auto flex gap-1"
          onSubmit={(e: FormEvent) => {
            e.preventDefault();
            create.mutate();
          }}
        >
          <input className={`${input} w-44 py-1`} aria-label="New workspace name" placeholder="New workspace" required value={name} onChange={(e) => setName(e.target.value)} />
          <button type="submit" className="rounded-control border border-line-subtle px-2.5 py-1 text-[12px] hover:bg-elevated disabled:opacity-50" disabled={create.isPending}>Add</button>
        </form>
      </div>
      {create.error ? <ErrorState error={create.error} /> : null}
      {current ? <Domains workspaceId={current} /> : null}
    </section>
  );
}

function Domains({ workspaceId }: { workspaceId: string }) {
  const qc = useQueryClient();
  const key = ['workspaces', workspaceId, 'domains'];
  const q = useQuery({ queryKey: key, queryFn: () => api.get<{ domains: Domain[] }>(`/workspaces/${encodeURIComponent(workspaceId)}/domains`) });
  const [host, setHost] = useState('');
  const [open, setOpen] = useState<string | null>(null);
  const add = useMutation({
    mutationFn: () => api.post(`/workspaces/${encodeURIComponent(workspaceId)}/domains`, { hostname: host.trim() }),
    onSuccess: () => {
      setHost('');
      void qc.invalidateQueries({ queryKey: key });
    },
  });
  return (
    <div className="mt-3">
      <form
        className="flex flex-wrap gap-2"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          add.mutate();
        }}
      >
        <input className={`${input} min-w-[220px] flex-1`} aria-label="Site to add" placeholder="example.com" required value={host} onChange={(e) => setHost(e.target.value)} />
        <button type="submit" className="rounded-control border border-line-subtle px-3 py-1.5 text-[13px] hover:bg-elevated disabled:opacity-50" disabled={add.isPending}>Add site</button>
      </form>
      {add.error ? <ErrorState error={add.error} /> : null}
      {q.error ? <ErrorState error={q.error} /> : null}
      {q.data && q.data.domains.length === 0 ? <p className="mt-2 text-[13px] text-ink-secondary">No sites in this workspace.</p> : null}
      <ul className="mt-2 divide-y divide-line-subtle text-[13px]">
        {(q.data?.domains ?? []).map((d) => (
          <li key={d.id} className="py-1.5">
            <button type="button" className="text-ink-primary hover:underline" aria-expanded={open === d.id} onClick={() => setOpen(open === d.id ? null : d.id)}>{d.hostname}</button>
            {open === d.id ? <DomainDetail workspaceId={workspaceId} domainId={d.id} /> : null}
          </li>
        ))}
      </ul>
    </div>
  );
}

function DomainDetail({ workspaceId, domainId }: { workspaceId: string; domainId: string }) {
  const base = `/workspaces/${encodeURIComponent(workspaceId)}/domains/${encodeURIComponent(domainId)}`;
  const hist = useQuery({ queryKey: ['workspaces', domainId, 'history'], queryFn: () => api.get<{ runs: Run[] }>(`${base}/history`) });
  const diff = useQuery({ queryKey: ['workspaces', domainId, 'diff'], queryFn: () => api.get<Diff>(`${base}/diff`) });
  const d = diff.data?.diff;
  return (
    <div className="mt-2 grid grid-cols-1 gap-4 rounded-control bg-elevated/40 p-3 text-[12px] md:grid-cols-2">
      <div>
        <h3 className="mb-1 font-medium text-ink-primary">Audits</h3>
        {hist.error ? <ErrorState error={hist.error} /> : null}
        {hist.data && hist.data.runs.length === 0 ? <p className="text-ink-muted">Not audited yet.</p> : null}
        <ul>
          {(hist.data?.runs ?? []).slice(-10).reverse().map((r) => (
            <li key={r.audit_id} className="flex gap-3">
              <span className="w-24 text-ink-muted">{r.created_at ? new Date(r.created_at).toLocaleDateString() : '—'}</span>
              <span className="flex-1 text-ink-secondary">{(r.status ?? '').toLowerCase()}</span>
              <span className="tabular-nums text-ink-primary">{r.overall_score != null ? Math.round(r.overall_score) : '—'}</span>
            </li>
          ))}
        </ul>
      </div>
      <div>
        <h3 className="mb-1 font-medium text-ink-primary">Since the previous audit</h3>
        {diff.error ? <ErrorState error={diff.error} /> : null}
        {diff.data && !d ? <p className="text-ink-muted">{diff.data.message ?? 'Needs two audits to compare.'}</p> : null}
        {d ? (
          <div className="space-y-1">
            <p className={cn('tabular-nums', (d.overall_score_delta ?? 0) > 0 ? 'text-status-ok' : (d.overall_score_delta ?? 0) < 0 ? 'text-status-failed' : 'text-ink-secondary')}>
              Score {d.overall_score_delta === null ? 'change not measured' : `${d.overall_score_delta > 0 ? '+' : ''}${d.overall_score_delta}`}
            </p>
            <p className="text-ink-secondary">{d.pages_added.length} pages added, {d.pages_removed.length} removed{d.schema_types_dropped.length ? `, structured data lost: ${d.schema_types_dropped.join(', ')}` : ''}.</p>
            {d.alerts.slice(0, 6).map((a, i) => (
              <p key={i} className={a.severity.toLowerCase() === 'critical' || a.severity.toLowerCase() === 'high' ? 'text-status-failed' : 'text-status-degraded'}>{a.message}</p>
            ))}
          </div>
        ) : null}
      </div>
    </div>
  );
}

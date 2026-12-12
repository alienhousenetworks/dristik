import { useState, type FormEvent } from 'react';
import { useNavigate } from '@/lib/projectRouting';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Archive, ArchiveRestore, Plus } from 'lucide-react';
import { api } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { relativeTime } from '@/components/measurement/types';
import { cn } from '@/lib/cn';
import { useProjectStore } from '@/stores/projectStore';

interface ClientRow {
  project_id: string;
  name: string;
  domain: string;
  status: 'OK' | 'ATTENTION' | 'NO_AUDIT' | 'AUDITING';
  status_reason: string | null;
  site_health: number | null;
  score_band: string | null;
  ai_visibility: number | null;
  rank_visibility: number | null;
  tracked_keywords: number | null;
  open_alerts: number;
  critical_alerts: number;
  last_audit_at: string | null;
}
interface Average { value: number | null; clients_measured: number; clients: number }
interface Portfolio {
  clients: ClientRow[];
  archived: { project_id: string; name: string | null; domain: string; archived_at: string | null }[];
  totals: { clients: number; needs_attention: number; without_audit: number; open_alerts: number; average_site_health: Average; average_ai_visibility: Average };
  branding: { brand_name: string; enabled: boolean; custom_domain: string | null; domain_verified: boolean };
  note: string;
}

const KEY = ['agency', 'portfolio'];
const STATUS: Record<ClientRow['status'], { label: string; tone: string }> = {
  ATTENTION: { label: 'Needs attention', tone: 'text-status-failed' },
  NO_AUDIT: { label: 'No audit yet', tone: 'text-ink-muted' },
  AUDITING: { label: 'Auditing', tone: 'text-accent' },
  OK: { label: 'OK', tone: 'text-status-ok' },
};
const num = (v: number | null, unit = '') => (v === null || v === undefined ? '—' : `${v}${unit}`);

function AverageTile({ label, avg }: { label: string; avg: Average }) {
  return (
    <div className="rounded-card border border-line-subtle bg-surface p-3">
      <div className="text-[11px] text-ink-muted">{label}</div>
      <div className="text-[20px] font-semibold text-ink-primary">{num(avg.value)}</div>
      <div className="text-[10px] text-ink-muted">{avg.clients_measured} of {avg.clients} clients measured</div>
    </div>
  );
}

export function ClientPortfolioPage() {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const setActiveProject = useProjectStore((s) => s.setActiveProject);
  const [name, setName] = useState('');
  const [domain, setDomain] = useState('');
  const q = useQuery({ queryKey: KEY, queryFn: () => api.get<Portfolio>('/intelligence/agency') });
  const refresh = () => { void qc.invalidateQueries({ queryKey: KEY }); void qc.invalidateQueries({ queryKey: ['projects'] }); };
  const add = useMutation({
    mutationFn: (body: { client_name: string; domain: string }) => api.post<ClientRow>('/intelligence/agency/clients', body),
    onSuccess: () => { setName(''); setDomain(''); refresh(); },
  });
  const archive = useMutation({ mutationFn: (id: string) => api.delete(`/intelligence/agency/clients/${id}`), onSuccess: refresh });
  const restore = useMutation({ mutationFn: (id: string) => api.post(`/intelligence/agency/clients/${id}/restore`, {}), onSuccess: refresh });

  const open = (id: string, path = '/dashboard') => { setActiveProject(id); navigate(path); };
  const submit = (e: FormEvent) => { e.preventDefault(); add.mutate({ client_name: name.trim(), domain: domain.trim() }); };

  if (q.isLoading) return <LoadingSkeleton rows={6} />;
  if (q.error) return <ErrorState error={q.error} onRetry={() => void q.refetch()} />;
  const d = q.data!;

  return (
    <div className="space-y-4">
      <PageHeader title="Client portfolio" description="Every client is a project. Scores come from each client's latest completed audit; nothing is filled in where a client has no data." />
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <div className="rounded-card border border-line-subtle bg-surface p-3"><div className="text-[11px] text-ink-muted">Clients</div><div className="text-[20px] font-semibold text-ink-primary">{d.totals.clients}</div><div className="text-[10px] text-ink-muted">{d.totals.without_audit} without an audit</div></div>
        <div className="rounded-card border border-line-subtle bg-surface p-3"><div className="text-[11px] text-ink-muted">Need attention</div><div className={cn('text-[20px] font-semibold', d.totals.needs_attention ? 'text-status-failed' : 'text-ink-primary')}>{d.totals.needs_attention}</div><div className="text-[10px] text-ink-muted">{d.totals.open_alerts} open alerts</div></div>
        <AverageTile label="Average site health" avg={d.totals.average_site_health} />
        <AverageTile label="Average AI visibility" avg={d.totals.average_ai_visibility} />
      </div>

      <form onSubmit={submit} className="flex flex-wrap items-end gap-2 rounded-card border border-line-subtle bg-surface p-3 text-[12px]">
        <label className="flex flex-col text-ink-secondary">Client name<input required value={name} onChange={(e) => setName(e.target.value)} className="mt-1 rounded-control border border-line-subtle bg-surface px-2 py-1" /></label>
        <label className="flex flex-col text-ink-secondary">Domain<input required value={domain} onChange={(e) => setDomain(e.target.value)} placeholder="client.com" className="mt-1 rounded-control border border-line-subtle bg-surface px-2 py-1" /></label>
        <button type="submit" disabled={add.isPending} className="inline-flex items-center gap-1 rounded-control bg-accent px-3 py-1.5 font-medium text-white disabled:opacity-50"><Plus className="h-3 w-3" /> Add client</button>
        {add.error ? <div className="w-full"><ErrorState error={add.error} /></div> : null}
      </form>

      <div className="overflow-x-auto rounded-card border border-line-subtle bg-surface">
        <table className="w-full text-[12px]">
          <thead className="text-left text-[11px] uppercase text-ink-muted">
            <tr>
              <th className="px-3 py-2 font-medium">Client</th><th className="px-3 py-2 font-medium">Status</th>
              <th className="px-3 py-2 text-right font-medium">Site health</th><th className="px-3 py-2 text-right font-medium">AI visibility</th>
              <th className="px-3 py-2 text-right font-medium">Rank visibility</th><th className="px-3 py-2 text-right font-medium">Alerts</th>
              <th className="px-3 py-2 font-medium">Last audit</th><th className="px-3 py-2" />
            </tr>
          </thead>
          <tbody>
            {d.clients.map((c) => (
              <tr key={c.project_id} className="border-t border-line-subtle">
                <td className="px-3 py-2"><button type="button" onClick={() => open(c.project_id)} className="text-left"><div className="font-medium text-ink-primary hover:text-accent">{c.name}</div><div className="text-ink-muted">{c.domain}</div></button></td>
                <td className={cn('px-3 py-2 font-medium', STATUS[c.status].tone)} title={c.status_reason ?? undefined}>{STATUS[c.status].label}</td>
                <td className="px-3 py-2 text-right tabular-nums">{num(c.site_health)}{c.score_band ? <span className="ml-1 text-ink-muted">{c.score_band}</span> : null}</td>
                <td className="px-3 py-2 text-right tabular-nums">{num(c.ai_visibility, '%')}</td>
                <td className="px-3 py-2 text-right tabular-nums">{num(c.rank_visibility, '%')}{c.tracked_keywords ? <span className="ml-1 text-ink-muted">({c.tracked_keywords} kw)</span> : null}</td>
                <td className={cn('px-3 py-2 text-right tabular-nums', c.critical_alerts ? 'text-status-failed' : '')}>{c.open_alerts}</td>
                <td className="px-3 py-2 text-ink-secondary">{c.last_audit_at ? relativeTime(c.last_audit_at) : '—'}</td>
                <td className="px-3 py-2 text-right whitespace-nowrap">
                  <button type="button" onClick={() => open(c.project_id, '/reports/builder')} className="mr-2 text-accent">Reports</button>
                  <button type="button" aria-label={`Archive ${c.name}`} onClick={() => { if (window.confirm(`Archive ${c.name}? You can restore it later.`)) archive.mutate(c.project_id); }} className="text-ink-muted hover:text-ink-primary"><Archive className="inline h-3.5 w-3.5" /></button>
                </td>
              </tr>
            ))}
            {!d.clients.length ? <tr><td colSpan={8} className="px-3 py-6 text-center text-ink-muted">No clients yet. Add one above.</td></tr> : null}
          </tbody>
        </table>
      </div>
      {archive.error ? <ErrorState error={archive.error} /> : null}
      {d.archived.length ? (
        <details className="text-[12px]">
          <summary className="cursor-pointer text-ink-secondary">Archived clients ({d.archived.length})</summary>
          <ul className="mt-2 space-y-1">
            {d.archived.map((a) => (
              <li key={a.project_id} className="flex items-center gap-2">
                <span className="text-ink-primary">{a.name ?? a.domain}</span><span className="text-ink-muted">{a.domain}</span>
                <button type="button" onClick={() => restore.mutate(a.project_id)} className="inline-flex items-center gap-1 text-accent"><ArchiveRestore className="h-3 w-3" /> Restore</button>
              </li>
            ))}
          </ul>
        </details>
      ) : null}
      <p className="text-[11px] text-ink-muted">
        {d.note} Reports go out as {d.branding.brand_name}{d.branding.custom_domain ? ` (${d.branding.custom_domain}${d.branding.domain_verified ? ', verified' : ', not verified'})` : ''}.
      </p>
    </div>
  );
}

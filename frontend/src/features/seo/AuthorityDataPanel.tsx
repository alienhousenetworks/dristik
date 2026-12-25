import { useEffect, useState, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';
import { Link } from '@/lib/projectRouting';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';

/**
 * Settings behind the backlink and authority report: which providers feed it, which property
 * each uses, the brand and competitors it looks for, and a manual sync with its job log.
 * Providers are connected on the Integrations page.
 */

interface HealthRow {
  provider: string;
  provider_id: string;
  connection_status: string;
  status: string;
  account?: string | null;
  property?: string | null;
  last_successful_sync?: string | null;
  error_message?: string | null;
  enabled: boolean;
}
interface Job {
  job_id: string;
  job_type: string;
  provider?: string | null;
  status: string;
  attempt?: number;
  last_error?: string | null;
  created_at: string;
  updated_at?: string;
}
interface Snapshot {
  snapshot_id: string;
  provider: string;
  collected_at: string;
  data_state: string;
  period_days?: number;
}

const KEY = ['external-authority'];
const input = 'w-full rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 text-[13px] text-ink-primary';
const btnQuiet = 'rounded-control border border-line-subtle px-3 py-1.5 text-[13px] text-ink-primary hover:bg-elevated disabled:opacity-50';
const when = (v?: string | null) => (v ? new Date(v).toLocaleString() : '—');
const words = (s: string) => s.replace(/_/g, ' ').toLowerCase();

export function AuthorityDataPanel({ domain }: { domain: string | null }) {
  const health = useQuery({
    queryKey: [...KEY, 'health'],
    queryFn: () => api.get<{ connectors: HealthRow[] }>('/external-authority/health'),
    retry: false,
  });
  const rows: HealthRow[] = health.data?.connectors ?? [];
  const connected = rows.filter((r) => r.connection_status === 'CONNECTED');

  return (
    <div className="space-y-4" aria-label="Backlink data settings">
      <section className="rounded-card border border-line-subtle bg-surface p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-[14px] font-semibold text-ink-primary">Data sources for this report</h2>
          <Link to="/integrations?category=authority" className="text-[13px] font-medium text-accent hover:underline">
            Connect a provider
          </Link>
        </div>
        {health.isLoading ? <LoadingSkeleton rows={2} /> : null}
        {health.error ? <ErrorState error={health.error} /> : null}
        {health.data && connected.length === 0 ? (
          <p className="mt-2 text-[13px] text-ink-secondary">No backlink provider is connected, so referring domains and link history are not measured.</p>
        ) : null}
        <ul className="mt-2 divide-y divide-line-subtle text-[13px]">
          {connected.map((r) => (
            <ProviderRow key={r.provider_id} row={r} />
          ))}
        </ul>
      </section>
      {domain ? <SyncPanel domain={domain} /> : null}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        <BrandForm />
        <CompetitorsForm />
        <LocalBusinessForm />
      </div>
      {domain ? <SnapshotHistory domain={domain} /> : null}
    </div>
  );
}

function ProviderRow({ row }: { row: HealthRow }) {
  const qc = useQueryClient();
  const props = useQuery({
    queryKey: [...KEY, 'properties', row.provider_id],
    queryFn: () => api.get<{ properties: { property_id: string; label?: string | null; domain?: string | null }[] }>('/external-authority/properties', { provider: row.provider_id }),
    retry: false,
  });
  const select = useMutation({
    mutationFn: (p: { property_id: string; label?: string | null }) =>
      api.post('/external-authority/properties/select', { provider: row.provider_id, property_id: p.property_id, label: p.label ?? undefined }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: KEY }),
  });
  const disconnect = useMutation({
    mutationFn: () => api.post('/external-authority/disconnect', { provider: row.provider_id }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: KEY }),
  });
  const list = props.data?.properties ?? [];
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-1 py-2">
      <span className="w-40 font-medium text-ink-primary">{row.provider}</span>
      <span className={row.status === 'Healthy' ? 'text-status-ok' : 'text-status-degraded'}>{row.status}</span>
      <span className="text-[12px] text-ink-muted">Last sync {when(row.last_successful_sync)}</span>
      {list.length > 1 ? (
        <label className="flex items-center gap-2 text-[12px] text-ink-secondary">
          Property
          <select
            className="rounded-control border border-line-subtle bg-surface px-2 py-1 text-[13px]"
            value={list.find((p) => p.label === row.property || p.property_id === row.property)?.property_id ?? ''}
            onChange={(e) => {
              const p = list.find((x) => x.property_id === e.target.value);
              if (p) select.mutate(p);
            }}
          >
            <option value="">Choose…</option>
            {list.map((p) => (
              <option key={p.property_id} value={p.property_id}>
                {p.label ?? p.domain ?? p.property_id}
              </option>
            ))}
          </select>
        </label>
      ) : row.property ? (
        <span className="text-[12px] text-ink-muted">{row.property}</span>
      ) : null}
      <button type="button" className="ml-auto text-[12px] text-ink-secondary hover:text-status-failed hover:underline" disabled={disconnect.isPending} onClick={() => disconnect.mutate()}>
        Stop using
      </button>
      {row.error_message ? <p className="w-full text-[12px] text-status-failed">{row.error_message}</p> : null}
      {select.error || disconnect.error ? <div className="w-full"><ErrorState error={select.error ?? disconnect.error} /></div> : null}
    </li>
  );
}

function SyncPanel({ domain }: { domain: string }) {
  const qc = useQueryClient();
  const jobs = useQuery({
    queryKey: [...KEY, 'jobs'],
    queryFn: () => api.get<{ jobs: Job[] }>('/external-authority/jobs'),
    refetchInterval: (q) => ((q.state.data?.jobs ?? []).some((j) => ['queued', 'running'].includes(j.status)) ? 5000 : false),
    retry: false,
  });
  const sync = useMutation({
    mutationFn: () => api.post('/external-authority/sync', { domain, force: true, run: true }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: KEY });
      void qc.invalidateQueries({ queryKey: ['seo', 'external-authority'] });
    },
  });
  const recent = (jobs.data?.jobs ?? []).slice(0, 12);
  return (
    <section className="rounded-card border border-line-subtle bg-surface p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-[14px] font-semibold text-ink-primary">Sync</h2>
        <button type="button" className={btnQuiet} disabled={sync.isPending} onClick={() => sync.mutate()}>
          {sync.isPending ? 'Syncing…' : `Sync ${domain} now`}
        </button>
      </div>
      <p className="text-[12px] text-ink-secondary">Data also refreshes on its own schedule. A manual sync spends provider credits.</p>
      {sync.error ? <ErrorState error={sync.error} /> : null}
      {jobs.error ? <ErrorState error={jobs.error} /> : null}
      {recent.length ? (
        <table className="mt-3 w-full text-[13px]">
          <thead className="text-left text-[12px] text-ink-muted">
            <tr>
              <th className="py-1 pr-3 font-medium">Job</th>
              <th className="py-1 pr-3 font-medium">Provider</th>
              <th className="py-1 pr-3 font-medium">Status</th>
              <th className="py-1 font-medium">Updated</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line-subtle">
            {recent.map((j) => (
              <tr key={j.job_id}>
                <td className="py-1 pr-3 text-ink-primary">{words(j.job_type.replace(/^sync_/, ''))}</td>
                <td className="py-1 pr-3 text-ink-secondary">{j.provider ?? '—'}</td>
                <td className={`py-1 pr-3 ${j.status === 'succeeded' ? 'text-status-ok' : j.status === 'failed' ? 'text-status-failed' : 'text-ink-secondary'}`}>
                  {words(j.status)}
                  {j.last_error ? <div className="text-[12px] text-ink-muted">{j.last_error}</div> : null}
                </td>
                <td className="py-1 text-ink-muted">{when(j.updated_at ?? j.created_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : jobs.data ? (
        <p className="mt-2 text-[13px] text-ink-secondary">No sync jobs yet.</p>
      ) : null}
    </section>
  );
}

function useProfile<T>(kind: string) {
  return useQuery({ queryKey: [...KEY, 'profile', kind], queryFn: () => api.get<T | null>(`/external-authority/${kind}`), retry: false });
}

function BrandForm() {
  const qc = useQueryClient();
  const q = useProfile<{ name?: string; aliases?: string[] }>('brand');
  const [name, setName] = useState('');
  const [aliases, setAliases] = useState('');
  useEffect(() => {
    if (q.data) {
      setName(q.data.name ?? '');
      setAliases((q.data.aliases ?? []).join(', '));
    }
  }, [q.data]);
  const save = useMutation({
    mutationFn: () => api.put('/external-authority/brand', { name: name.trim(), aliases: aliases.split(',').map((a) => a.trim()).filter(Boolean) }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: KEY }),
  });
  return (
    <ProfileCard title="Brand" help="Used to find unlinked mentions and to tell branded from non-branded links." onSubmit={() => save.mutate()} pending={save.isPending} saved={save.isSuccess} error={save.error ?? q.error}>
      <label className="flex flex-col gap-1 text-[12px] text-ink-secondary">
        Brand name
        <input className={input} value={name} onChange={(e) => setName(e.target.value)} />
      </label>
      <label className="flex flex-col gap-1 text-[12px] text-ink-secondary">
        Other names (comma separated)
        <input className={input} value={aliases} onChange={(e) => setAliases(e.target.value)} />
      </label>
    </ProfileCard>
  );
}

function CompetitorsForm() {
  const qc = useQueryClient();
  const q = useProfile<{ competitors?: { name?: string | null; domain: string }[] }>('competitors');
  const [text, setText] = useState('');
  useEffect(() => {
    if (q.data?.competitors) setText(q.data.competitors.map((c) => c.domain).join('\n'));
  }, [q.data]);
  const save = useMutation({
    mutationFn: () =>
      api.put('/external-authority/competitors', {
        competitors: text.split(/\s+/).map((d) => d.trim().replace(/^https?:\/\//, '').replace(/\/.*$/, '')).filter(Boolean).map((domain) => ({ domain })),
      }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: KEY }),
  });
  return (
    <ProfileCard title="Competitors" help="Domains to compare referring domains and link gaps against." onSubmit={() => save.mutate()} pending={save.isPending} saved={save.isSuccess} error={save.error ?? q.error}>
      <label className="flex flex-col gap-1 text-[12px] text-ink-secondary">
        One domain per line
        <textarea className={`${input} h-24 font-mono`} value={text} onChange={(e) => setText(e.target.value)} placeholder="rival.com" />
      </label>
    </ProfileCard>
  );
}

function LocalBusinessForm() {
  const qc = useQueryClient();
  const q = useProfile<{ applicability?: string; name?: string; address?: string; phone?: string; category?: string }>('local-business');
  const [f, setF] = useState({ applicability: 'UNKNOWN', name: '', address: '', phone: '', category: '' });
  useEffect(() => {
    if (q.data) setF((v) => ({ ...v, ...Object.fromEntries(Object.entries(q.data ?? {}).filter(([, x]) => typeof x === 'string')) }));
  }, [q.data]);
  const save = useMutation({
    mutationFn: () => api.put('/external-authority/local-business', f),
    onSuccess: () => void qc.invalidateQueries({ queryKey: KEY }),
  });
  const local = f.applicability === 'LOCAL_BUSINESS';
  return (
    <ProfileCard title="Local business" help="Checks directory listings and the Google Business Profile only for businesses that serve a location." onSubmit={() => save.mutate()} pending={save.isPending} saved={save.isSuccess} error={save.error ?? q.error}>
      <label className="flex flex-col gap-1 text-[12px] text-ink-secondary">
        Does this business serve customers at a location?
        <select className={input} value={f.applicability} onChange={(e) => setF({ ...f, applicability: e.target.value })}>
          <option value="UNKNOWN">Not set</option>
          <option value="LOCAL_BUSINESS">Yes</option>
          <option value="NON_LOCAL_BUSINESS">No</option>
        </select>
      </label>
      {local ? (
        <>
          <input className={input} aria-label="Business name" placeholder="Business name" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />
          <input className={input} aria-label="Address" placeholder="Address" value={f.address} onChange={(e) => setF({ ...f, address: e.target.value })} />
          <input className={input} aria-label="Phone" placeholder="Phone" value={f.phone} onChange={(e) => setF({ ...f, phone: e.target.value })} />
          <input className={input} aria-label="Category" placeholder="Category, e.g. Dentist" value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })} />
        </>
      ) : null}
    </ProfileCard>
  );
}

function ProfileCard({ title, help, children, onSubmit, pending, saved, error }: { title: string; help: string; children: React.ReactNode; onSubmit: () => void; pending: boolean; saved: boolean; error: unknown }) {
  return (
    <section className="rounded-card border border-line-subtle bg-surface p-5">
      <h2 className="text-[14px] font-semibold text-ink-primary">{title}</h2>
      <p className="text-[12px] text-ink-secondary">{help}</p>
      <form
        className="mt-3 space-y-2"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          onSubmit();
        }}
      >
        {children}
        <div className="flex items-center gap-2">
          <button type="submit" className={btnQuiet} disabled={pending}>
            {pending ? 'Saving…' : 'Save'}
          </button>
          {saved ? <span className="text-[12px] text-status-ok">Saved</span> : null}
        </div>
      </form>
      {error ? <ErrorState error={error} /> : null}
    </section>
  );
}

function SnapshotHistory({ domain }: { domain: string }) {
  const q = useQuery({
    queryKey: [...KEY, 'snapshots', domain],
    queryFn: () => api.get<{ snapshots: Snapshot[] }>('/external-authority/snapshots', { domain, period_days: 365 }),
    retry: false,
  });
  const snaps = q.data?.snapshots ?? [];
  if (q.isLoading || (!q.error && snaps.length === 0)) return null;
  return (
    <section className="rounded-card border border-line-subtle bg-surface p-5">
      <h2 className="text-[14px] font-semibold text-ink-primary">Past syncs ({snaps.length})</h2>
      {q.error ? <ErrorState error={q.error} /> : null}
      <ul className="mt-2 max-h-64 space-y-1 overflow-y-auto text-[12px] text-ink-secondary">
        {snaps.slice(0, 50).map((s) => (
          <li key={s.snapshot_id} className="flex gap-3">
            <span className="w-40 text-ink-muted">{when(s.collected_at)}</span>
            <span className="w-32">{s.provider}</span>
            <span>{words(s.data_state)}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

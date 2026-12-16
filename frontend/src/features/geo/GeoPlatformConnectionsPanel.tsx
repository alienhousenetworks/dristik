import { useState, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { Card, Pill } from './GeoSectionLayout';

/**
 * The organisation's own AI platform keys for GEO observation. A stored key is not trusted until a
 * test call succeeds; the test result is recorded on the connection.
 */

interface PlatformConnection {
  platform_id: string;
  display_name: string;
  connected: boolean;
  auth_status: string;
  default_model: string;
  testing_mode: string;
  has_stored_secret: boolean;
  last_successful_sync?: string | null;
  last_error?: string | null;
  cost_implication_note?: string;
}
interface TestResult {
  platform_id: string;
  connected: boolean;
  status: string;
  latency_ms?: number;
  model_version?: string;
  error?: string | null;
  message?: string;
}

const KEY = ['geo', 'platform-connections'];

function statusOf(c: PlatformConnection): { label: string; tone: 'good' | 'warn' | 'bad' | 'neutral' } {
  if (c.has_stored_secret) {
    if (c.connected) return { label: 'Your key, working', tone: 'good' };
    if (c.last_error) return { label: 'Your key, failing', tone: 'bad' };
    return { label: 'Your key, not tested', tone: 'warn' };
  }
  if (c.auth_status === 'BUILTIN_AVAILABLE') return { label: 'Platform key', tone: 'neutral' };
  return { label: 'Not set up', tone: 'neutral' };
}

export function GeoPlatformConnectionsPanel() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: KEY, queryFn: () => api.get<{ connections: PlatformConnection[] }>('/geo/platforms/connections') });
  const [editing, setEditing] = useState<string | null>(null);
  const [results, setResults] = useState<Record<string, TestResult>>({});
  const refresh = () => void qc.invalidateQueries({ queryKey: KEY });
  const test = useMutation({
    mutationFn: (platform_id: string) => api.post<TestResult>('/geo/platforms/test', { platform_id }),
    onSuccess: (r) => {
      setResults((prev) => ({ ...prev, [r.platform_id]: r }));
      refresh();
    },
  });
  const remove = useMutation({
    mutationFn: (platform_id: string) => api.delete(`/geo/platforms/connections/${encodeURIComponent(platform_id)}`),
    onSuccess: refresh,
  });

  return (
    <Card title="AI platform keys">
      <p className="text-[12px] text-ink-secondary">
        GEO audits ask these platforms your buyer questions. Add your own key to use your account's models and quota; it is encrypted and never shown again.
      </p>
      {q.isLoading ? <LoadingSkeleton rows={4} /> : null}
      {q.error ? <ErrorState error={q.error} onRetry={() => void q.refetch()} /> : null}
      {test.error || remove.error ? <ErrorState error={test.error ?? remove.error} /> : null}
      <ul className="mt-2 divide-y divide-line-subtle text-[13px]">
        {(q.data?.connections ?? []).map((c) => {
          const s = statusOf(c);
          const r = results[c.platform_id];
          return (
            <li key={c.platform_id} className="py-2">
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                <span className="font-medium text-ink-primary">{c.display_name}</span>
                <span className="text-[12px] text-ink-muted">{c.default_model}</span>
                <Pill tone={s.tone}>{s.label}</Pill>
                <span className="ml-auto flex gap-3 text-[12px]">
                  {c.has_stored_secret || c.auth_status === 'BUILTIN_AVAILABLE' ? (
                    <button type="button" className="text-accent hover:underline disabled:opacity-50" disabled={test.isPending} onClick={() => test.mutate(c.platform_id)}>
                      {test.isPending && test.variables === c.platform_id ? 'Testing…' : 'Test'}
                    </button>
                  ) : null}
                  <button type="button" className="text-accent hover:underline" onClick={() => setEditing(editing === c.platform_id ? null : c.platform_id)}>
                    {c.has_stored_secret ? 'Replace key' : 'Add key'}
                  </button>
                  {c.has_stored_secret ? (
                    <button type="button" className="text-ink-secondary hover:text-status-failed hover:underline" onClick={() => remove.mutate(c.platform_id)}>
                      Remove
                    </button>
                  ) : null}
                </span>
              </div>
              {c.last_error && c.has_stored_secret ? <p className="text-[12px] text-status-failed">{c.last_error}</p> : null}
              {c.last_successful_sync ? <p className="text-[12px] text-ink-muted">Last worked {new Date(c.last_successful_sync).toLocaleString()}</p> : null}
              {r ? (
                <p className={r.connected ? 'text-[12px] text-status-ok' : 'text-[12px] text-status-failed'}>
                  {r.connected ? `Answered in ${Math.round(r.latency_ms ?? 0)} ms${r.model_version ? ` (${r.model_version})` : ''}.` : r.error ?? r.message ?? 'The test call failed.'}
                </p>
              ) : null}
              {editing === c.platform_id ? <KeyForm platformId={c.platform_id} onDone={() => { setEditing(null); refresh(); }} /> : null}
            </li>
          );
        })}
      </ul>
    </Card>
  );
}

function KeyForm({ platformId, onDone }: { platformId: string; onDone: () => void }) {
  const [apiKey, setApiKey] = useState('');
  const [model, setModel] = useState('');
  const save = useMutation({
    mutationFn: () => api.post('/geo/platforms/connections', { platform_id: platformId, api_key: apiKey, model: model || undefined }),
    onSuccess: onDone,
  });
  return (
    <form
      className="mt-2 flex flex-wrap items-end gap-2"
      onSubmit={(e: FormEvent) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      <label className="flex min-w-[220px] flex-1 flex-col gap-1 text-[12px] text-ink-secondary">
        API key
        <input className="rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 font-mono text-[13px]" type="password" autoComplete="off" required minLength={4} value={apiKey} onChange={(e) => setApiKey(e.target.value)} />
      </label>
      <label className="flex flex-col gap-1 text-[12px] text-ink-secondary">
        Model (optional)
        <input className="rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 text-[13px]" value={model} onChange={(e) => setModel(e.target.value)} />
      </label>
      <button type="submit" className="rounded-control bg-accent px-3 py-1.5 text-[13px] font-medium text-white hover:bg-accent-hover disabled:opacity-50" disabled={save.isPending}>
        {save.isPending ? 'Saving…' : 'Save key'}
      </button>
      {save.error ? <ErrorState error={save.error} /> : null}
    </form>
  );
}

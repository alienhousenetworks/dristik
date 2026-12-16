import { useState, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';
import { cn } from '@/lib/cn';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';

/**
 * AI assistants (ChatGPT, Claude, Gemini…) that the customer connects to Dristik over MCP.
 * Each gets its own scoped key, shown once. Dristik never runs code an assistant sends back.
 */

interface AiConnection {
  id: string;
  name: string;
  connection_email: string;
  grant_profile: string;
  scopes: string[];
  status: string;
  expires_at: number;
  created_at: number;
  last_used_at: number | null;
  handshake_status?: string;
}
interface IssuedKey {
  connection_email: string;
  api_key: string;
  mcp_config: unknown;
}
interface Kit {
  connection: IssuedKey & { id: string; name: string };
  prompt: string;
}
interface ActivityEvent {
  id: string;
  created_at: number;
  direction: string;
  summary: string;
  status: string;
  error: string | null;
}

const PROVIDERS: [string, string][] = [
  ['chatgpt', 'ChatGPT'],
  ['claude', 'Claude'],
  ['gemini', 'Gemini'],
  ['grok', 'Grok'],
  ['deepseek', 'DeepSeek'],
  ['kimi', 'Kimi'],
  ['openrouter', 'OpenRouter'],
  ['custom', 'Other'],
];
const PROFILES: [string, string][] = [
  ['read_only', 'Read only: audits, reports, findings'],
  ['audit_operator', 'Run audits and create tasks'],
  ['workflow_admin', 'Also manage workflows'],
  ['full_access', 'Full access'],
];
const BASE = '/connect/ai-connections';
const HANDSHAKE: Record<string, string> = {
  verified_active: 'Paired and working',
  credentials_saved: 'Saved. The reply had no address to test',
  ping_non_2xx: 'Saved, but its address refused the test call',
  unverified_endpoint: 'Saved, but its address is not a public web address or could not be reached',
  pending_verification: 'Saved. Not tested yet',
};
const when = (s: number | null) => (s ? new Date(s * 1000).toLocaleString() : 'never');

export function AiConnectionsPanel() {
  const qc = useQueryClient();
  const list = useQuery({ queryKey: ['ai-connections'], queryFn: () => api.get<{ connections: AiConnection[] }>(BASE) });
  const refresh = () => void qc.invalidateQueries({ queryKey: ['ai-connections'] });
  const cleanup = useMutation({ mutationFn: () => api.delete(`${BASE}/cleanup-revoked`), onSuccess: refresh });
  const rows = list.data?.connections ?? [];
  const revoked = rows.filter((r) => r.status === 'revoked').length;

  return (
    <section className="space-y-3 rounded-card border border-line-subtle bg-surface p-5 text-[13px]" aria-label="AI assistants connected to Dristik">
      <div>
        <h2 className="text-[15px] font-semibold text-ink-primary">AI assistants connected to Dristik</h2>
        <p className="text-[12px] text-ink-secondary">Give an assistant its own key so it can read audits or run work here. Keys are shown once and can be turned off at any time.</p>
      </div>
      <NewConnection onCreated={refresh} />
      {list.isLoading ? <LoadingSkeleton rows={3} /> : null}
      {list.error ? <ErrorState error={list.error} /> : null}
      {list.data && !rows.length ? <EmptyState title="No assistants connected" description="Create a connection above and paste the setup prompt into the assistant." /> : null}
      <ul className="divide-y divide-line-subtle">
        {rows.map((c) => <ConnectionRow key={c.id} c={c} onChange={refresh} />)}
      </ul>
      {revoked ? (
        <button type="button" className="text-[12px] text-ink-secondary hover:underline" disabled={cleanup.isPending} onClick={() => cleanup.mutate()}>
          Remove {revoked} turned-off connection{revoked === 1 ? '' : 's'}
        </button>
      ) : null}
    </section>
  );
}

function NewConnection({ onCreated }: { onCreated: () => void }) {
  const [name, setName] = useState('');
  const [provider, setProvider] = useState('claude');
  const [profile, setProfile] = useState('read_only');
  const [days, setDays] = useState(30);
  const create = useMutation({
    mutationFn: () => api.post<Kit>('/connect/ai-onboarding/kit', { name: name.trim(), provider, grant_profile: profile, expires_in_days: days }),
    onSuccess: () => {
      setName('');
      onCreated();
    },
  });
  return (
    <div className="rounded-card border border-line-subtle p-3">
      <form
        className="flex flex-wrap gap-2"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          create.mutate();
        }}
      >
        <input className="min-w-[160px] flex-1 rounded-control border border-line-subtle bg-surface px-2.5 py-1.5" aria-label="Connection name" placeholder="Name, e.g. Marketing team Claude" required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />
        <select className="rounded-control border border-line-subtle bg-surface px-2 py-1.5" aria-label="Assistant" value={provider} onChange={(e) => setProvider(e.target.value)}>
          {PROVIDERS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
        <select className="rounded-control border border-line-subtle bg-surface px-2 py-1.5" aria-label="What it may do" value={profile} onChange={(e) => setProfile(e.target.value)}>
          {PROFILES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
        <select className="rounded-control border border-line-subtle bg-surface px-2 py-1.5" aria-label="Expires after" value={days} onChange={(e) => setDays(Number(e.target.value))}>
          {[7, 30, 90, 365].map((d) => <option key={d} value={d}>Expires in {d} days</option>)}
        </select>
        <button type="submit" className="rounded-control bg-accent px-3 py-1.5 font-medium text-white hover:bg-accent-hover disabled:opacity-50" disabled={create.isPending}>
          {create.isPending ? 'Creating…' : 'Create connection'}
        </button>
      </form>
      {create.error ? <ErrorState error={create.error} /> : null}
      {create.data ? (
        <>
          <ShownOnce issued={create.data.connection} />
          <CopyBlock label="Paste this into the assistant to finish setup" text={create.data.prompt} />
        </>
      ) : null}
    </div>
  );
}

function ShownOnce({ issued }: { issued: IssuedKey }) {
  return (
    <div className="mt-3 space-y-2 rounded-control border border-status-degraded/40 bg-status-degraded-bg p-3">
      <p className="text-[12px] font-medium text-ink-primary">Copy this key now. It is not shown again.</p>
      <CopyBlock label="Connection email" text={issued.connection_email} />
      <CopyBlock label="Key" text={issued.api_key} />
      <CopyBlock label="MCP client config" text={JSON.stringify(issued.mcp_config, null, 2)} />
    </div>
  );
}

function CopyBlock({ label, text }: { label: string; text: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="mt-2">
      <div className="flex items-center justify-between text-[11px] text-ink-muted">
        <span>{label}</span>
        <button
          type="button"
          className="text-accent hover:underline"
          onClick={() => {
            void navigator.clipboard?.writeText(text);
            setCopied(true);
          }}
        >
          {copied ? 'Copied' : 'Copy'}
        </button>
      </div>
      <pre className="max-h-48 overflow-auto whitespace-pre-wrap break-all rounded-control bg-elevated p-2 font-mono text-[11px] text-ink-primary">{text}</pre>
    </div>
  );
}

function ConnectionRow({ c, onChange }: { c: AiConnection; onChange: () => void }) {
  const [open, setOpen] = useState<null | 'activity' | 'prompt' | 'reply'>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const id = encodeURIComponent(c.id);
  const active = c.status === 'active';
  const test = useMutation({ mutationFn: () => api.post<{ status?: string }>(`${BASE}/${id}/test-message`, { probe_type: 'ping' }) });
  const rotate = useMutation({ mutationFn: () => api.post<IssuedKey>(`${BASE}/${id}/rotate`), onSuccess: onChange });
  const revoke = useMutation({ mutationFn: () => api.post(`${BASE}/${id}/revoke`), onSuccess: onChange });
  const remove = useMutation({ mutationFn: () => api.delete(`${BASE}/${id}`), onSuccess: onChange });
  const err = test.error ?? rotate.error ?? revoke.error ?? remove.error;

  return (
    <li className="py-2">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className="font-medium text-ink-primary">{c.name}</span>
        <span className={cn('text-[12px]', active ? 'text-status-ok' : 'text-ink-muted')}>{active ? 'On' : c.status === 'revoked' ? 'Turned off' : c.status}</span>
        <span className="text-[12px] text-ink-muted">{PROFILES.find(([k]) => k === c.grant_profile)?.[1] ?? c.grant_profile} · last used {when(c.last_used_at)} · expires {when(c.expires_at)}</span>
        <span className="ml-auto flex flex-wrap gap-2 text-[12px]">
          {active ? (
            <>
              <button type="button" className="text-accent hover:underline" disabled={test.isPending} onClick={() => test.mutate()}>{test.isPending ? 'Testing…' : 'Test'}</button>
              <button type="button" className="text-accent hover:underline" onClick={() => setOpen(open === 'prompt' ? null : 'prompt')}>Setup prompt</button>
              <button type="button" className="text-accent hover:underline" onClick={() => setOpen(open === 'reply' ? null : 'reply')}>Paste reply</button>
              <button type="button" className="text-accent hover:underline" disabled={rotate.isPending} onClick={() => rotate.mutate()}>New key</button>
              <button type="button" className="text-status-failed hover:underline" disabled={revoke.isPending} onClick={() => revoke.mutate()}>Turn off</button>
            </>
          ) : confirmDelete ? (
            <>
              <button type="button" className="text-status-failed hover:underline" onClick={() => remove.mutate()}>Delete for good</button>
              <button type="button" className="text-ink-secondary hover:underline" onClick={() => setConfirmDelete(false)}>Keep</button>
            </>
          ) : (
            <button type="button" className="text-ink-secondary hover:underline" onClick={() => setConfirmDelete(true)}>Delete</button>
          )}
          <button type="button" className="text-accent hover:underline" onClick={() => setOpen(open === 'activity' ? null : 'activity')}>Activity</button>
        </span>
      </div>
      {test.data ? <p className="text-[12px] text-status-ok">Connection answered: {test.data.status ?? 'ok'}.</p> : null}
      {err ? <ErrorState error={err} /> : null}
      {rotate.data ? <ShownOnce issued={rotate.data} /> : null}
      {open === 'activity' ? <Activity id={id} /> : null}
      {open === 'prompt' ? <SetupPrompt id={c.id} /> : null}
      {open === 'reply' ? <PasteReply id={id} onDone={onChange} /> : null}
    </li>
  );
}

function Activity({ id }: { id: string }) {
  const q = useQuery({ queryKey: ['ai-connections', id, 'activity'], queryFn: () => api.get<{ events: ActivityEvent[] }>(`${BASE}/${id}/activity`) });
  if (q.isLoading) return <LoadingSkeleton rows={2} />;
  if (q.error) return <ErrorState error={q.error} />;
  const events = q.data?.events ?? [];
  if (!events.length) return <p className="mt-1 text-[12px] text-ink-muted">No activity yet.</p>;
  return (
    <ul className="mt-1 max-h-56 overflow-y-auto rounded-control bg-elevated p-2 text-[12px]">
      {events.map((e) => (
        <li key={e.id} className="flex gap-3 py-0.5">
          <span className="shrink-0 tabular-nums text-ink-muted">{when(e.created_at)}</span>
          <span className="shrink-0 text-ink-muted">{e.direction === 'inbound' ? 'from assistant' : e.direction === 'outbound' ? 'to assistant' : ''}</span>
          <span className={cn('min-w-0 flex-1', e.status === 'success' ? 'text-ink-primary' : 'text-status-failed')}>{e.summary}{e.error ? ` · ${e.error}` : ''}</span>
        </li>
      ))}
    </ul>
  );
}

function SetupPrompt({ id }: { id: string }) {
  const [provider, setProvider] = useState('claude');
  const q = useMutation({ mutationFn: () => api.post<{ prompt: string }>('/connect/ai-onboarding/prompt', { connection_id: id, provider }) });
  return (
    <div className="mt-2 rounded-control border border-line-subtle p-2">
      <div className="flex flex-wrap items-center gap-2 text-[12px]">
        <span className="text-ink-secondary">Setup prompt for</span>
        <select className="rounded-control border border-line-subtle bg-surface px-2 py-1" aria-label="Assistant" value={provider} onChange={(e) => setProvider(e.target.value)}>
          {PROVIDERS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
        <button type="button" className="rounded-control border border-line-subtle px-2 py-1 hover:bg-elevated" disabled={q.isPending} onClick={() => q.mutate()}>Show</button>
        <span className="text-ink-muted">The key is not included. Use the one you saved, or make a new key.</span>
      </div>
      {q.error ? <ErrorState error={q.error} /> : null}
      {q.data ? <CopyBlock label="Prompt" text={q.data.prompt} /> : null}
    </div>
  );
}

function PasteReply({ id, onDone }: { id: string; onDone: () => void }) {
  const [text, setText] = useState('');
  const pair = useMutation({
    mutationFn: () => api.post<{ handshake_status?: string; ping?: { success: boolean; error?: string } }>(`/connect/ai-onboarding/handshake/${id}`, { raw_response: text, auto_verify_ping: true }),
    onSuccess: onDone,
  });
  return (
    <form
      className="mt-2 space-y-2 rounded-control border border-line-subtle p-2"
      onSubmit={(e: FormEvent) => {
        e.preventDefault();
        pair.mutate();
      }}
    >
      <label className="block text-[12px] text-ink-secondary" htmlFor={`reply-${id}`}>Paste the assistant&apos;s full reply. Dristik stores it for review and never runs code from it.</label>
      <textarea id={`reply-${id}`} className="h-28 w-full rounded-control border border-line-subtle bg-surface p-2 font-mono text-[11px]" required value={text} onChange={(e) => setText(e.target.value)} />
      <button type="submit" className="rounded-control bg-accent px-3 py-1.5 text-[12px] font-medium text-white hover:bg-accent-hover disabled:opacity-50" disabled={pair.isPending || !text.trim()}>
        {pair.isPending ? 'Checking…' : 'Pair'}
      </button>
      {pair.error ? <ErrorState error={pair.error} /> : null}
      {pair.data ? (
        <p className={cn('text-[12px]', pair.data.ping?.success === false ? 'text-status-degraded' : 'text-status-ok')}>
          {HANDSHAKE[pair.data.handshake_status ?? ''] ?? pair.data.handshake_status ?? 'Received'}
          {pair.data.ping ? (pair.data.ping.success ? ' · the assistant answered a test call' : ` · test call failed${pair.data.ping.error ? `: ${pair.data.ping.error}` : ''}`) : ''}
        </p>
      ) : null}
    </form>
  );
}

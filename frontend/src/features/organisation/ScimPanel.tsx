import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Copy, KeyRound } from 'lucide-react';
import { api } from '@/api/client';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { relativeTime } from '@/components/measurement/types';

interface ScimStatus {
  base_url: string;
  tokens: { token_id: string; created_by: string; created_at: string; revoked_at: string | null }[];
  provisioned_users: number;
  provisioned_active: number;
  groups: { id: string; display_name: string }[];
  notes: string[];
}

const KEY = ['orgs', 'scim'];

export function ScimPanel() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: KEY, queryFn: () => api.get<ScimStatus>('/orgs/scim'), retry: false });
  const create = useMutation({
    mutationFn: () => api.post<{ token_id: string; bearer_token: string; note: string }>('/orgs/scim/tokens', {}),
    onSuccess: () => void qc.invalidateQueries({ queryKey: KEY }),
  });
  const revoke = useMutation({
    mutationFn: (id: string) => api.delete(`/orgs/scim/tokens/${id}`),
    onSuccess: () => void qc.invalidateQueries({ queryKey: KEY }),
  });

  if (q.isLoading) return <LoadingSkeleton rows={4} />;
  if (q.error) return <ErrorState error={q.error} onRetry={() => void q.refetch()} />;
  const d = q.data!;
  const active = d.tokens.filter((t) => !t.revoked_at);
  const copy = (t: string) => void navigator.clipboard?.writeText(t);

  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <div className="space-y-3 rounded-card border border-line-subtle bg-surface p-5 text-[12px]">
        <h3 className="text-[14px] font-semibold text-ink-primary">SCIM 2.0 user provisioning</h3>
        <p className="text-ink-secondary">Connect Okta, Microsoft Entra ID or OneLogin to add, update and deactivate members automatically.</p>
        <div>
          <div className="text-[11px] text-ink-muted">SCIM base URL</div>
          <div className="flex items-center gap-2 font-mono text-ink-primary">{d.base_url}
            <button type="button" aria-label="Copy SCIM base URL" onClick={() => copy(d.base_url)}><Copy className="h-3 w-3 text-ink-muted" /></button></div>
        </div>
        <div className="flex gap-4">
          <div><div className="text-[11px] text-ink-muted">Provisioned users</div><div className="text-[18px] font-semibold text-ink-primary">{d.provisioned_users}</div></div>
          <div><div className="text-[11px] text-ink-muted">Active</div><div className="text-[18px] font-semibold text-ink-primary">{d.provisioned_active}</div></div>
        </div>
        <button type="button" disabled={create.isPending} onClick={() => create.mutate()} className="inline-flex items-center gap-1 rounded-control bg-accent px-3 py-1.5 font-medium text-white disabled:opacity-50">
          <KeyRound className="h-3 w-3" /> Create SCIM token
        </button>
        {create.error ? <ErrorState error={create.error} /> : null}
        {create.data ? (
          <div className="rounded-control border border-status-degraded bg-elevated p-2" role="alert">
            <div className="font-medium text-ink-primary">{create.data.note}</div>
            <div className="mt-1 flex items-center gap-2 break-all font-mono text-[11px]">{create.data.bearer_token}
              <button type="button" aria-label="Copy SCIM token" onClick={() => copy(create.data.bearer_token)}><Copy className="h-3 w-3 text-ink-muted" /></button></div>
          </div>
        ) : null}
        <div>
          <div className="mb-1 text-[11px] font-medium uppercase text-ink-muted">Tokens</div>
          {!d.tokens.length ? <p className="text-ink-muted">No tokens yet.</p> : (
            <ul className="space-y-1">
              {d.tokens.map((t) => (
                <li key={t.token_id} className="flex items-center justify-between gap-2">
                  <span className="font-mono text-ink-secondary">{t.token_id}</span>
                  <span className="text-ink-muted">created {relativeTime(t.created_at)}</span>
                  {t.revoked_at ? <span className="text-ink-muted">revoked</span> : (
                    <button type="button" onClick={() => { if (window.confirm('Revoke this token? Provisioning with it stops immediately.')) revoke.mutate(t.token_id); }} className="text-status-failed">Revoke</button>
                  )}
                </li>
              ))}
            </ul>
          )}
          {active.length > 1 ? <p className="mt-1 text-status-degraded">{active.length} active tokens. Revoke the ones you no longer use.</p> : null}
        </div>
      </div>

      <div className="space-y-3">
        <div className="rounded-card border border-line-subtle bg-surface p-5 text-[12px]">
          <h3 className="mb-1 text-[13px] font-semibold text-ink-primary">Role groups</h3>
          <p className="mb-2 text-ink-secondary">Push users to these groups to set their Dristik role.</p>
          <ul className="space-y-0.5">{d.groups.map((g) => <li key={g.id}><span className="font-medium text-ink-primary">{g.display_name}</span> <span className="text-ink-muted">→ {g.id}</span></li>)}</ul>
          <ul className="mt-3 list-disc space-y-1 pl-4 text-ink-muted">{d.notes.map((n) => <li key={n}>{n}</li>)}</ul>
        </div>
        <div className="surface-hatched rounded-card border border-line-subtle p-4 text-[12px] text-ink-secondary">
          <span className="font-medium text-ink-primary">SAML single sign-on:</span> not available yet. Signing in through SAML needs verified XML signatures, which this deployment does not provide. Members sign in with email and password or Google.
        </div>
      </div>
    </div>
  );
}

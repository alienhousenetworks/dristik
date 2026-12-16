import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { useSearchParams } from 'react-router-dom';
import { api } from '@/api/client';
import { btn, primary } from '@/features/brand-vault/ui';
import { errText } from './api';

interface Consent {
  client: { client_id: string; name: string; kind: string; software: string | null; redirect_host: string; registered_by_org: boolean };
  scopes: { scope: string; description: string }[]; projects: { project_id: string; name: string; domain: string }[]; consent_token: string;
  account: { email: string; role: string }; params: Record<string, string>;
}

/** Consent screen for the Dristik OAuth 2.0 authorization server (MCP clients, Looker Studio, custom apps). */
export function OAuthConsentPage() {
  const [params] = useSearchParams();
  const query = Object.fromEntries(params.entries());
  const q = useQuery({ queryKey: ['oauth-consent', params.toString()], queryFn: () => api.get<Consent>('/oauth2/consent', query), retry: false });
  const [all, setAll] = useState(true);
  const [picked, setPicked] = useState<string[]>([]);
  const decide = useMutation({
    mutationFn: (approve: boolean) => api.post<{ redirect_to: string }>('/oauth2/consent', {
      params: q.data?.params, consent_token: q.data?.consent_token, approve, project_ids: all ? [] : picked }),
    onSuccess: (r) => window.location.assign(r.redirect_to),
  });
  return (
    <main className="mx-auto max-w-lg space-y-4 p-6 text-[13px]">
      <h1 className="text-lg font-semibold">Allow access to Dristik?</h1>
      {q.isLoading && <div>Checking the request…</div>}
      {q.error && <div role="alert" className="rounded-card border border-status-failed bg-status-failed-bg p-3 text-status-failed">This sign-in request cannot be completed: {errText(q.error)}</div>}
      {q.data && (
        <div className="space-y-3">
          <p><b>{q.data.client.name}</b> wants to read your organisation&apos;s Dristik data as <b>{q.data.account.email}</b> ({q.data.account.role}).
            After you approve, you will be returned to <b>{q.data.client.redirect_host}</b>.</p>
          {!q.data.client.registered_by_org && (
            <p className="rounded-card border border-status-degraded bg-status-degraded-bg p-2 text-[12px]">This client registered itself. Only continue if you started this sign-in from
              {' '}{q.data.client.name} just now.</p>
          )}
          <div>
            <div className="font-medium">It will be able to</div>
            <ul className="list-disc pl-5">{q.data.scopes.map((s) => <li key={s.scope}>{s.description}</li>)}</ul>
            <div className="text-[12px] text-ink-muted">Read-only. It cannot change anything, start audits or send messages, and never gets more access than your role.</div>
          </div>
          <fieldset className="space-y-1">
            <legend className="font-medium">Projects</legend>
            <label className="flex items-center gap-1"><input type="radio" checked={all} onChange={() => setAll(true)} /> All projects in the organisation</label>
            <label className="flex items-center gap-1"><input type="radio" checked={!all} onChange={() => setAll(false)} /> Only these projects:</label>
            {!all && q.data.projects.map((p) => (
              <label key={p.project_id} className="ml-5 flex items-center gap-1"><input type="checkbox" checked={picked.includes(p.project_id)}
                onChange={(e) => setPicked(e.target.checked ? [...picked, p.project_id] : picked.filter((x) => x !== p.project_id))} />{p.name} ({p.domain})</label>
            ))}
          </fieldset>
          <div className="flex gap-2">
            <button type="button" className={primary} disabled={decide.isPending || (!all && picked.length === 0)} onClick={() => decide.mutate(true)}>Allow</button>
            <button type="button" className={btn} disabled={decide.isPending} onClick={() => decide.mutate(false)}>Deny</button>
          </div>
          {decide.error && <div role="alert" className="text-status-failed">{errText(decide.error)}</div>}
          <p className="text-[11px] text-ink-muted">You can revoke this access at any time in Integrations Center → MCP & Connected Clients.</p>
        </div>
      )}
    </main>
  );
}

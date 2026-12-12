import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Copy } from 'lucide-react';
import { api } from '@/api/client';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';

interface SpInfo {
  entity_id: string;
  acs_url: string;
  metadata_url: string;
  login_url: string;
  email_domains: string[];
  jit_enabled: boolean;
  default_role: 'viewer' | 'analyst';
  configured: boolean;
}

interface IdpConfig {
  idp_entity_id: string;
  sso_url: string;
  updated_at: string;
}

const KEY = ['auth', 'saml'];
const field = 'w-full rounded-control border border-line-subtle bg-surface px-2 py-1.5 text-[12px] text-ink-primary';

/** SAML 2.0 single sign-on: what to give the IdP, the IdP's details, and who may sign in. */
export function SamlPanel() {
  const qc = useQueryClient();
  const info = useQuery({ queryKey: [...KEY, 'sp'], queryFn: () => api.get<SpInfo>('/auth/saml/sp-info'), retry: false });
  const idp = useQuery({
    queryKey: [...KEY, 'idp'],
    queryFn: () => api.get<IdpConfig>('/auth/saml/idp'),
    retry: false,
    enabled: Boolean(info.data?.configured),
  });

  const [entityId, setEntityId] = useState('');
  const [ssoUrl, setSsoUrl] = useState('');
  const [cert, setCert] = useState('');
  const [domains, setDomains] = useState('');
  const [jit, setJit] = useState(false);
  const [role, setRole] = useState<'viewer' | 'analyst'>('viewer');

  useEffect(() => {
    if (idp.data) {
      setEntityId(idp.data.idp_entity_id);
      setSsoUrl(idp.data.sso_url);
    }
  }, [idp.data]);
  useEffect(() => {
    if (info.data) {
      setDomains(info.data.email_domains.join(', '));
      setJit(info.data.jit_enabled);
      setRole(info.data.default_role);
    }
  }, [info.data]);

  const saveIdp = useMutation({
    mutationFn: (vars: { idp_entity_id: string; sso_url: string; certificate: string }) => api.put('/auth/saml/idp', vars),
    onSuccess: () => { setCert(''); void qc.invalidateQueries({ queryKey: KEY }); },
  });
  const saveSettings = useMutation({
    mutationFn: (vars: { email_domains: string[]; jit_enabled: boolean; default_role: string }) => api.put('/auth/saml/settings', vars),
    onSuccess: () => void qc.invalidateQueries({ queryKey: KEY }),
  });

  if (info.isLoading) return <LoadingSkeleton rows={4} />;
  if (info.error) return <ErrorState error={info.error} onRetry={() => void info.refetch()} />;
  const d = info.data!;
  const copy = (t: string) => void navigator.clipboard?.writeText(t);
  const Row = ({ label, value }: { label: string; value: string }) => (
    <div>
      <div className="text-[11px] text-ink-muted">{label}</div>
      <div className="flex items-center gap-2 break-all font-mono text-[11px] text-ink-primary">{value}
        <button type="button" aria-label={`Copy ${label}`} onClick={() => copy(value)}><Copy className="h-3 w-3 text-ink-muted" /></button></div>
    </div>
  );

  return (
    <div className="space-y-3 rounded-card border border-line-subtle bg-surface p-5 text-[12px]">
      <h3 className="text-[14px] font-semibold text-ink-primary">SAML single sign-on</h3>
      <p className="text-ink-secondary">
        Create a SAML app in Okta, Microsoft Entra ID, Google Workspace or OneLogin with these values. Responses must be
        signed; encrypted assertions are not supported.
      </p>
      <Row label="Entity ID (Audience)" value={d.entity_id} />
      <Row label="ACS URL (Reply URL)" value={d.acs_url} />
      <Row label="Metadata URL" value={d.metadata_url} />

      <form
        className="space-y-2 border-t border-line-subtle pt-3"
        onSubmit={(e) => { e.preventDefault(); saveIdp.mutate({ idp_entity_id: entityId, sso_url: ssoUrl, certificate: cert }); }}
      >
        <div className="font-medium text-ink-primary">Identity provider {d.configured ? '(connected)' : ''}</div>
        <label className="block">IdP entity ID / issuer<input className={field} value={entityId} onChange={(e) => setEntityId(e.target.value)} required /></label>
        <label className="block">IdP sign-in URL (HTTPS)<input className={field} value={ssoUrl} onChange={(e) => setSsoUrl(e.target.value)} required type="url" /></label>
        <label className="block">IdP signing certificate (PEM)
          <textarea className={`${field} h-24 font-mono`} value={cert} onChange={(e) => setCert(e.target.value)} required
            placeholder={d.configured ? 'Paste a certificate to replace the current one' : '-----BEGIN CERTIFICATE-----'} />
        </label>
        <button type="submit" disabled={saveIdp.isPending} className="rounded-control bg-accent px-3 py-1.5 font-medium text-white disabled:opacity-50">Save identity provider</button>
        {saveIdp.error ? <ErrorState error={saveIdp.error} /> : null}
      </form>

      <form
        className="space-y-2 border-t border-line-subtle pt-3"
        onSubmit={(e) => {
          e.preventDefault();
          saveSettings.mutate({ email_domains: domains.split(',').map((x) => x.trim()).filter(Boolean), jit_enabled: jit, default_role: role });
        }}
      >
        <div className="font-medium text-ink-primary">Who can sign in</div>
        <label className="block">Email domains (comma separated)<input className={field} value={domains} onChange={(e) => setDomains(e.target.value)} placeholder="acme.com" /></label>
        <label className="flex items-center gap-2"><input type="checkbox" checked={jit} onChange={(e) => setJit(e.target.checked)} />
          Create an account on first sign-in for people in these domains</label>
        <label className="block">Role for new accounts
          <select className={field} value={role} onChange={(e) => setRole(e.target.value as 'viewer' | 'analyst')}>
            <option value="viewer">Viewer</option>
            <option value="analyst">Analyst</option>
          </select>
        </label>
        <button type="submit" disabled={saveSettings.isPending} className="rounded-control bg-accent px-3 py-1.5 font-medium text-white disabled:opacity-50">Save sign-in rules</button>
        {saveSettings.error ? <ErrorState error={saveSettings.error} /> : null}
        {saveSettings.isSuccess ? <p className="text-status-healthy">Saved.</p> : null}
      </form>
    </div>
  );
}

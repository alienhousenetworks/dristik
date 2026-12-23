import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { AUTH_QUERY_KEY, useAuth } from '@/features/auth-public/useAuth';

interface MfaStatus { enabled: boolean; enabled_at: number | null; recovery_codes_left: number; org_requires: boolean }
interface OrgSecurity { require_mfa: boolean; password_members: number; password_members_without_mfa: number }

const btn = 'rounded-control bg-accent px-3 py-1.5 text-[12px] font-medium text-white hover:bg-accent-hover disabled:opacity-50';
const ghost = 'rounded-control border border-line-subtle px-3 py-1.5 text-[12px] hover:bg-elevated disabled:opacity-50';
const input = 'w-40 rounded-control border border-line-subtle bg-surface px-2 py-1.5 font-mono text-[13px] tracking-widest';

function RecoveryCodes({ codes }: { codes: string[] }) {
  return (
    <div className="mt-3 rounded-control border border-status-degraded/40 bg-elevated p-3" role="status">
      <p className="text-[12px] font-medium text-ink-primary">Save these recovery codes now. Each works once if you lose your phone. They will not be shown again.</p>
      <ul className="mt-2 grid grid-cols-2 gap-1 font-mono text-[13px] sm:grid-cols-5" aria-label="Recovery codes">
        {codes.map((c) => <li key={c}>{c}</li>)}
      </ul>
      <button type="button" className={`${ghost} mt-2`} onClick={() => void navigator.clipboard?.writeText(codes.join('\n'))}>Copy codes</button>
    </div>
  );
}

/** The signed-in user's own two-factor sign-in (authenticator app). */
export function TwoFactorCard() {
  const qc = useQueryClient();
  const { user } = useAuth();
  const local = (user?.auth_provider ?? 'local') === 'local';
  const q = useQuery({ queryKey: ['auth', '2fa'], queryFn: () => api.get<MfaStatus>('/auth/2fa') });
  const [setup, setSetup] = useState<{ secret: string; otpauth_uri: string } | null>(null);
  const [code, setCode] = useState('');
  const [codes, setCodes] = useState<string[] | null>(null);
  const refresh = () => { void qc.invalidateQueries({ queryKey: ['auth', '2fa'] }); void qc.invalidateQueries({ queryKey: AUTH_QUERY_KEY }); };
  const start = useMutation({ mutationFn: () => api.post<{ secret: string; otpauth_uri: string }>('/auth/2fa/setup'), onSuccess: (d) => { setSetup(d); setCode(''); } });
  const enable = useMutation({
    mutationFn: () => api.post<{ recovery_codes: string[] }>('/auth/2fa/enable', { code }),
    onSuccess: (d) => { setCodes(d.recovery_codes); setSetup(null); setCode(''); refresh(); },
  });
  const regen = useMutation({ mutationFn: () => api.post<{ recovery_codes: string[] }>('/auth/2fa/recovery-codes', { code }), onSuccess: (d) => { setCodes(d.recovery_codes); setCode(''); refresh(); } });
  const disable = useMutation({ mutationFn: () => api.post('/auth/2fa/disable', /^\d{6}$/.test(code.trim()) ? { code } : { recovery_code: code }), onSuccess: () => { setCode(''); setCodes(null); refresh(); } });
  const s = q.data;

  return (
    <section aria-label="Two-factor sign-in" className="rounded-card border border-line-subtle bg-surface p-5 text-[13px]">
      <h2 className="text-[14px] font-semibold text-ink-primary">Two-factor sign-in</h2>
      <p className="mt-0.5 text-[12px] text-ink-secondary">After your password, enter a 6-digit code from an authenticator app (Google Authenticator, 1Password, Authy, Microsoft Authenticator).</p>
      {!local ? (
        <p className="mt-3 text-[12px] text-ink-secondary">You sign in with Google or SSO. Turn on two-factor with that provider.</p>
      ) : q.isLoading ? <LoadingSkeleton rows={2} /> : q.error ? <ErrorState error={q.error} /> : s?.enabled ? (
        <div className="mt-3 space-y-2">
          <p><span className="font-medium text-status-ok">On</span> · {s.recovery_codes_left} recovery code(s) left{s.org_requires ? ' · required by your organisation' : ''}</p>
          <div className="flex flex-wrap items-center gap-2">
            <input aria-label="Current code" className={input} inputMode="numeric" placeholder="123456" value={code} onChange={(e) => setCode(e.target.value)} />
            <button type="button" className={ghost} disabled={!code || regen.isPending} onClick={() => regen.mutate()}>New recovery codes</button>
            {s.org_requires ? null : <button type="button" className={ghost} disabled={!code || disable.isPending} onClick={() => disable.mutate()}>Turn off</button>}
          </div>
          {regen.error ? <ErrorState error={regen.error} /> : null}
          {disable.error ? <ErrorState error={disable.error} /> : null}
        </div>
      ) : setup ? (
        <div className="mt-3 space-y-2">
          <ol className="list-decimal space-y-1 pl-5 text-[12px] text-ink-secondary">
            <li>On your phone, <a className="text-accent" href={setup.otpauth_uri}>open this link in your authenticator app</a>, or add an account and type this key:</li>
          </ol>
          <p className="select-all font-mono text-[14px] tracking-wider text-ink-primary" aria-label="Setup key">{setup.secret.match(/.{1,4}/g)?.join(' ')}</p>
          <ol start={2} className="list-decimal pl-5 text-[12px] text-ink-secondary"><li>Enter the 6-digit code the app shows.</li></ol>
          <div className="flex items-center gap-2">
            <input aria-label="Code from your app" className={input} inputMode="numeric" autoComplete="one-time-code" placeholder="123456" value={code} onChange={(e) => setCode(e.target.value)} />
            <button type="button" className={btn} disabled={code.trim().length < 6 || enable.isPending} onClick={() => enable.mutate()}>Turn on</button>
            <button type="button" className={ghost} onClick={() => setSetup(null)}>Cancel</button>
          </div>
          {enable.error ? <ErrorState error={enable.error} /> : null}
        </div>
      ) : (
        <div className="mt-3">
          {s?.org_requires ? <p className="mb-2 text-[12px] font-medium text-status-degraded">Your organisation requires two-factor sign-in. Set it up to keep using Dristik.</p> : null}
          <button type="button" className={btn} disabled={start.isPending} onClick={() => start.mutate()}>Set up two-factor</button>
          {start.error ? <ErrorState error={start.error} /> : null}
        </div>
      )}
      {codes ? <RecoveryCodes codes={codes} /> : null}
    </section>
  );
}

/** Organisation rule: every member who signs in with a password must use two-factor. */
export function OrgSecurityCard({ canManage }: { canManage: boolean }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ['orgs', 'me', 'security'], queryFn: () => api.get<OrgSecurity>('/orgs/me/security') });
  const save = useMutation({
    mutationFn: (require_mfa: boolean) => api.put<OrgSecurity>('/orgs/me/security', { require_mfa }),
    onSuccess: (d) => qc.setQueryData(['orgs', 'me', 'security'], d),
  });
  const d = q.data;
  return (
    <section aria-label="Organisation sign-in rules" className="rounded-card border border-line-subtle bg-surface p-5 text-[13px]">
      <h2 className="text-[14px] font-semibold text-ink-primary">Organisation sign-in rules</h2>
      {q.isLoading ? <LoadingSkeleton rows={2} /> : q.error ? <ErrorState error={q.error} /> : d ? (
        <div className="mt-2 space-y-2">
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={d.require_mfa} disabled={!canManage || save.isPending} onChange={(e) => save.mutate(e.target.checked)} />
            Require two-factor sign-in for every member who signs in with a password
          </label>
          <p className="text-[12px] text-ink-secondary">
            {d.password_members_without_mfa} of {d.password_members} password member(s) have not turned it on.
            {d.require_mfa ? ' They can only reach the setup screen until they do.' : ''} Google and SSO members use their provider's MFA.
          </p>
          {!canManage ? <p className="text-[12px] text-ink-muted">Only owners and admins can change this.</p> : null}
          {save.error ? <ErrorState error={save.error} /> : null}
        </div>
      ) : null}
    </section>
  );
}

export function SecurityPanel({ canManage }: { canManage: boolean }) {
  return (
    <div className="space-y-4">
      <TwoFactorCard />
      <OrgSecurityCard canManage={canManage} />
    </div>
  );
}

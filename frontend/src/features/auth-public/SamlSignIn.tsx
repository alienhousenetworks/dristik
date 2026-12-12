import { useState } from 'react';
import { Building2 } from 'lucide-react';
import { api, ApiError } from '@/api/client';

/** "Sign in with SSO": finds the organization that owns the email's domain and starts SAML sign-in. */
export function SamlSignIn({ returnTo = '/dashboard' }: { returnTo?: string }) {
  const [open, setOpen] = useState(false);
  const [email, setEmail] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const safeReturn = returnTo.startsWith('/') && !returnTo.startsWith('//') ? returnTo : '/dashboard';

  async function start(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const r = await api.post<{ login_url: string }>('/auth/saml/discover', { email: email.trim() });
      window.location.assign(`${r.login_url}?next=${encodeURIComponent(safeReturn)}`);
    } catch (err) {
      setError(err instanceof ApiError && err.status === 404
        ? 'Single sign-on is not set up for this email domain. Sign in with your password instead.'
        : 'Could not start single sign-on. Try again.');
      setBusy(false);
    }
  }

  if (!open) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="mt-2 flex w-full items-center justify-center gap-2 rounded-control border border-line-subtle bg-surface px-4 py-2.5 text-[14px] font-medium text-ink-primary hover:bg-elevated"
      >
        <Building2 className="h-4 w-4" aria-hidden="true" /> Sign in with SSO
      </button>
    );
  }
  return (
    <form onSubmit={(e) => void start(e)} className="mt-2 space-y-2 rounded-control border border-line-subtle p-3">
      <label htmlFor="sso-email" className="block text-[12px] font-medium text-ink-secondary">Work email</label>
      <input
        id="sso-email"
        type="email"
        required
        autoComplete="email"
        value={email}
        onChange={(e) => setEmail(e.target.value)}
        className="w-full rounded-control border border-line-subtle bg-surface px-3 py-2 text-[14px] text-ink-primary"
      />
      {error ? <p role="alert" className="text-[12px] text-status-failed">{error}</p> : null}
      <button type="submit" disabled={busy} className="w-full rounded-control bg-accent px-4 py-2 text-[14px] font-medium text-white disabled:opacity-50">
        {busy ? 'Redirecting…' : 'Continue with SSO'}
      </button>
    </form>
  );
}

import { useState, type FormEvent } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';
import { ErrorState } from '@/components/states/DataStates';
import { AUTH_QUERY_KEY } from '@/features/auth-public/useAuth';

/** Delete my account. If I am the organisation's only owner, the server deletes the whole organisation's data too. */
export function DeleteAccountPanel({ hasPassword }: { hasPassword: boolean }) {
  const qc = useQueryClient();
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const del = useMutation({
    mutationFn: () => api.post('/auth/delete-account', { password }),
    onSuccess: () => {
      qc.setQueryData(AUTH_QUERY_KEY, null);
      window.location.assign('/');
    },
  });
  const ready = password.length > 0 && confirm.trim().toLowerCase() === 'delete';

  return (
    <section className="rounded-card border border-status-failed/30 bg-surface p-5" aria-label="Delete account">
      <h2 className="text-[14px] font-semibold text-ink-primary">Delete my account</h2>
      <p className="mt-1 text-[13px] text-ink-secondary">
        Your account is deactivated and you are signed out. If you are the only owner of your organisation, the organisation is closed and all of its
        audits, evidence, reports and connected integrations are permanently deleted. This cannot be undone.
      </p>
      {!hasPassword ? (
        <p className="mt-2 text-[13px] text-status-degraded">You sign in with a single sign-on provider. Set a password first (use “Forgot password” on the sign-in page), then come back here.</p>
      ) : (
        <form
          className="mt-3 grid max-w-md gap-3"
          onSubmit={(e: FormEvent) => {
            e.preventDefault();
            del.mutate();
          }}
        >
          <label className="flex flex-col gap-1 text-[12px] text-ink-secondary">
            Your password
            <input type="password" autoComplete="current-password" className="rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 text-[13px]" value={password} onChange={(e) => setPassword(e.target.value)} />
          </label>
          <label className="flex flex-col gap-1 text-[12px] text-ink-secondary">
            Type “delete” to confirm
            <input className="rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 text-[13px]" value={confirm} onChange={(e) => setConfirm(e.target.value)} />
          </label>
          <div>
            <button type="submit" disabled={!ready || del.isPending} className="rounded-control bg-status-failed px-3 py-1.5 text-[13px] font-medium text-white hover:opacity-90 disabled:opacity-50">
              {del.isPending ? 'Deleting…' : 'Delete my account'}
            </button>
          </div>
        </form>
      )}
      {del.error ? <div className="mt-3"><ErrorState error={del.error} /></div> : null}
    </section>
  );
}

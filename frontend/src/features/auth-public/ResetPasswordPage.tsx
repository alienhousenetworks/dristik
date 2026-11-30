import { useState, type FormEvent } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Link, useSearchParams } from 'react-router-dom';
import { api, ApiError } from '@/api/client';

export function ResetPasswordPage() {
  const [params] = useSearchParams();
  const token = params.get('token') ?? '';
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [localError, setLocalError] = useState<string | null>(null);
  const mutation = useMutation({
    mutationFn: (body: { token: string; password: string }) =>
      api.post<{ ok: boolean; message: string }>('/auth/reset-password', body),
  });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (password !== confirm) {
      setLocalError('The two passwords do not match.');
      return;
    }
    setLocalError(null);
    mutation.mutate({ token, password });
  };

  const err = localError ?? (mutation.error instanceof ApiError ? mutation.error.detail : mutation.error?.message ?? null);

  return (
    <div className="flex min-h-screen items-center justify-center bg-canvas px-4 py-12">
      <div className="w-full max-w-sm rounded-card border border-line-subtle bg-surface p-7">
        <h1 className="text-[18px] font-semibold text-ink-primary">Choose a new password</h1>
        {!token ? (
          <p className="mt-4 text-[13px] text-ink-secondary">
            This reset link is incomplete. <Link className="text-accent hover:underline" to="/forgot-password">Request a new one</Link>.
          </p>
        ) : mutation.data ? (
          <div role="status" className="mt-4 space-y-3 text-[13px] text-ink-secondary">
            <p>{mutation.data.message}</p>
            <Link to="/login" className="inline-block font-medium text-accent hover:underline">Sign in</Link>
          </div>
        ) : (
          <form onSubmit={submit} className="mt-5 space-y-4">
            <p className="text-[12px] text-ink-secondary">At least 8 characters, with upper and lower case letters and a number.</p>
            <div>
              <label htmlFor="rp-password" className="block text-[12px] font-medium text-ink-secondary">New password</label>
              <input id="rp-password" type="password" required minLength={8} autoComplete="new-password" value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="mt-1 w-full rounded-control border border-line-subtle bg-surface px-3 py-2 text-[14px] text-ink-primary focus:border-accent" />
            </div>
            <div>
              <label htmlFor="rp-confirm" className="block text-[12px] font-medium text-ink-secondary">Confirm password</label>
              <input id="rp-confirm" type="password" required minLength={8} autoComplete="new-password" value={confirm}
                onChange={(e) => setConfirm(e.target.value)}
                className="mt-1 w-full rounded-control border border-line-subtle bg-surface px-3 py-2 text-[14px] text-ink-primary focus:border-accent" />
            </div>
            {err ? (
              <div role="alert" className="rounded-control border border-[var(--sev-critical)]/30 bg-[var(--sev-critical-bg)] px-3 py-2 text-[12px] text-[var(--sev-critical)]">
                {err}
              </div>
            ) : null}
            <button type="submit" disabled={mutation.isPending}
              className="w-full rounded-control bg-accent px-4 py-2.5 text-[14px] font-medium text-white hover:bg-accent-hover disabled:opacity-60">
              {mutation.isPending ? 'Saving…' : 'Update password'}
            </button>
          </form>
        )}
      </div>
    </div>
  );
}

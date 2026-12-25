import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { api, ApiError } from '@/api/client';
import { AUTH_QUERY_KEY } from './useAuth';

export function VerifyEmailPage() {
  const [params] = useSearchParams();
  const token = (params.get('token') ?? '').trim();
  const qc = useQueryClient();
  const [status, setStatus] = useState<'loading' | 'ok' | 'error'>(token ? 'loading' : 'error');
  const [message, setMessage] = useState<string>(token ? '' : 'Missing verification token.');

  useEffect(() => {
    if (!token) return;
    let active = true;
    api
      .post<{ ok: boolean }>('/auth/verify-email', { token })
      .then(() => {
        if (!active) return;
        setStatus('ok');
        setMessage('Your email address is verified.');
        void qc.invalidateQueries({ queryKey: AUTH_QUERY_KEY });
      })
      .catch((err: unknown) => {
        if (!active) return;
        setStatus('error');
        setMessage(err instanceof ApiError ? err.detail : err instanceof Error ? err.message : 'Verification failed.');
      });
    return () => {
      active = false;
    };
  }, [token, qc]);

  return (
    <div className="flex min-h-screen items-center justify-center bg-canvas px-4 py-12">
      <div className="w-full max-w-sm rounded-card border border-line-subtle bg-surface p-7">
        <h1 className="text-[18px] font-semibold text-ink-primary">Email verification</h1>
        {status === 'loading' ? (
          <p className="mt-3 text-[13px] text-ink-secondary">Verifying your email address…</p>
        ) : status === 'ok' ? (
          <div className="mt-3 space-y-4">
            <p className="text-[13px] text-status-ok">{message}</p>
            <Link
              to="/"
              className="block w-full rounded-control bg-accent px-4 py-2.5 text-center text-[14px] font-medium text-white hover:bg-accent-hover"
            >
              Continue to workspace
            </Link>
          </div>
        ) : (
          <div className="mt-3 space-y-4">
            <div
              role="alert"
              className="rounded-control border border-[var(--sev-critical)]/30 bg-[var(--sev-critical-bg)] px-3 py-2 text-[12px] text-[var(--sev-critical)]"
            >
              {message}
            </div>
            <Link to="/login" className="block text-center text-[12px] font-medium text-accent hover:underline">
              Back to sign in
            </Link>
          </div>
        )}
      </div>
    </div>
  );
}

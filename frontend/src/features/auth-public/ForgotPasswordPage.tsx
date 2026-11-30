import { useState, type FormEvent } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { api, ApiError } from '@/api/client';

interface ForgotResponse {
  ok: boolean;
  delivery_status: 'sent' | 'not_configured';
  message: string;
  reset_path?: string;
}

export function ForgotPasswordPage() {
  const [email, setEmail] = useState('');
  const mutation = useMutation({
    mutationFn: (body: { email: string }) => api.post<ForgotResponse>('/auth/forgot-password', body),
  });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    mutation.mutate({ email: email.trim() });
  };

  const err = mutation.error instanceof ApiError ? mutation.error.detail : mutation.error?.message;

  return (
    <div className="flex min-h-screen items-center justify-center bg-canvas px-4 py-12">
      <div className="w-full max-w-sm rounded-card border border-line-subtle bg-surface p-7">
        <h1 className="text-[18px] font-semibold text-ink-primary">Reset your password</h1>
        <p className="mt-1 text-[12px] text-ink-secondary">We will email you a link that works once and expires in an hour.</p>

        {mutation.data ? (
          <div role="status" className="mt-5 space-y-3 text-[13px] text-ink-secondary">
            <p>{mutation.data.message}</p>
            {mutation.data.reset_path ? (
              <p className="rounded-control bg-elevated p-3 text-[12px]">
                Development mode: <Link className="text-accent hover:underline" to={mutation.data.reset_path}>open the reset link</Link>
              </p>
            ) : null}
          </div>
        ) : (
          <form onSubmit={submit} className="mt-5 space-y-4">
            <div>
              <label htmlFor="fp-email" className="block text-[12px] font-medium text-ink-secondary">Work email</label>
              <input
                id="fp-email"
                type="email"
                required
                autoComplete="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                className="mt-1 w-full rounded-control border border-line-subtle bg-surface px-3 py-2 text-[14px] text-ink-primary focus:border-accent"
              />
            </div>
            {err ? (
              <div role="alert" className="rounded-control border border-[var(--sev-critical)]/30 bg-[var(--sev-critical-bg)] px-3 py-2 text-[12px] text-[var(--sev-critical)]">
                {err}
              </div>
            ) : null}
            <button
              type="submit"
              disabled={mutation.isPending}
              className="w-full rounded-control bg-accent px-4 py-2.5 text-[14px] font-medium text-white hover:bg-accent-hover disabled:opacity-60"
            >
              {mutation.isPending ? 'Sending…' : 'Send reset link'}
            </button>
          </form>
        )}

        <div className="mt-5 text-[12px] text-ink-secondary">
          <Link to="/login" className="hover:text-accent hover:underline">Back to sign in</Link>
        </div>
      </div>
    </div>
  );
}

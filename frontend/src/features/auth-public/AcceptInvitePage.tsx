import { useEffect, useState, type FormEvent } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { api, ApiError } from '@/api/client';
import type { UserIdentity } from '@/api/types';
import { AUTH_QUERY_KEY } from './useAuth';

interface InvitePreview {
  invite_id: string;
  org_name: string;
  email: string;
  full_name: string;
  role: string;
  expires_at: number;
}

export function AcceptInvitePage() {
  const [params] = useSearchParams();
  const token = (params.get('token') ?? '').trim();
  const navigate = useNavigate();
  const qc = useQueryClient();

  const [preview, setPreview] = useState<InvitePreview | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(token ? null : 'Missing invitation token.');
  const [fullName, setFullName] = useState('');
  const [password, setPassword] = useState('');

  useEffect(() => {
    if (!token) return;
    let active = true;
    api
      .get<InvitePreview>(`/auth/invitations/${encodeURIComponent(token)}`)
      .then((data) => {
        if (!active) return;
        setPreview(data);
        if (data.full_name) setFullName(data.full_name);
      })
      .catch((err: unknown) => {
        if (!active) return;
        setPreviewError(err instanceof ApiError ? err.detail : 'This invitation link is invalid or has expired.');
      });
    return () => {
      active = false;
    };
  }, [token]);

  const accept = useMutation({
    mutationFn: () =>
      api.post<{ user: UserIdentity }>('/auth/accept-invite', {
        token,
        full_name: fullName.trim(),
        password,
      }),
    onSuccess: (res) => {
      qc.setQueryData(AUTH_QUERY_KEY, res.user);
      navigate('/', { replace: true });
    },
  });

  const errMsg =
    accept.error instanceof ApiError
      ? accept.error.detail
      : accept.error instanceof Error
        ? accept.error.message
        : null;

  return (
    <div className="flex min-h-screen items-center justify-center bg-canvas px-4 py-12">
      <div className="w-full max-w-sm rounded-card border border-line-subtle bg-surface p-7">
        <h1 className="text-[18px] font-semibold text-ink-primary">Join organisation</h1>
        {previewError ? (
          <div className="mt-4 space-y-4">
            <div
              role="alert"
              className="rounded-control border border-[var(--sev-critical)]/30 bg-[var(--sev-critical-bg)] px-3 py-2 text-[12px] text-[var(--sev-critical)]"
            >
              {previewError}
            </div>
            <Link to="/login" className="block text-center text-[12px] font-medium text-accent hover:underline">
              Go to sign in
            </Link>
          </div>
        ) : !preview ? (
          <p className="mt-3 text-[13px] text-ink-secondary">Loading invitation…</p>
        ) : (
          <>
            <p className="mt-1 text-[12px] text-ink-secondary">
              You were invited to join <strong className="text-ink-primary">{preview.org_name}</strong> as{' '}
              <strong className="text-ink-primary">{preview.role}</strong> ({preview.email}).
            </p>
            <form
              className="mt-5 space-y-3.5"
              onSubmit={(e: FormEvent) => {
                e.preventDefault();
                accept.mutate();
              }}
            >
              <div>
                <label htmlFor="inv-name" className="block text-[12px] font-medium text-ink-secondary">
                  Full name
                </label>
                <input
                  id="inv-name"
                  required
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  className="mt-1 w-full rounded-control border border-line-subtle bg-surface px-3 py-2 text-[14px]"
                />
              </div>
              <div>
                <label htmlFor="inv-pass" className="block text-[12px] font-medium text-ink-secondary">
                  Choose a password
                </label>
                <input
                  id="inv-pass"
                  type="password"
                  required
                  minLength={8}
                  autoComplete="new-password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className="mt-1 w-full rounded-control border border-line-subtle bg-surface px-3 py-2 text-[14px]"
                />
              </div>
              {errMsg ? (
                <div
                  role="alert"
                  className="rounded-control border border-[var(--sev-critical)]/30 bg-[var(--sev-critical-bg)] px-3 py-2 text-[12px] text-[var(--sev-critical)]"
                >
                  {errMsg}
                </div>
              ) : null}
              <button
                type="submit"
                disabled={accept.isPending}
                className="w-full rounded-control bg-accent px-4 py-2.5 text-[14px] font-medium text-white hover:bg-accent-hover disabled:opacity-50"
              >
                {accept.isPending ? 'Joining…' : 'Accept invitation'}
              </button>
            </form>
          </>
        )}
      </div>
    </div>
  );
}

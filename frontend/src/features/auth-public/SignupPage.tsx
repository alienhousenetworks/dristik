import { useState, type FormEvent } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { ApiError } from '@/api/client';
import { useAuth } from './useAuth';
import { SsoButtons } from './SsoButtons';

export function SignupPage() {
  const [fullName, setFullName] = useState('');
  const [orgName, setOrgName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const { signup } = useAuth();
  const navigate = useNavigate();

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    try {
      await signup.mutateAsync({
        full_name: fullName.trim(),
        organization_name: orgName.trim(),
        email: email.trim(),
        password,
      });
      navigate('/', { replace: true });
    } catch {
      // Displayed inline below
    }
  };

  const errMsg =
    signup.error instanceof ApiError
      ? signup.error.detail
      : signup.error instanceof Error
        ? signup.error.message
        : null;

  return (
    <div className="flex min-h-screen items-center justify-center bg-canvas px-4 py-12">
      <div className="w-full max-w-sm rounded-card border border-line-subtle bg-surface p-7">
        <h1 className="text-[18px] font-semibold text-ink-primary">Create Dristik Account</h1>
        <p className="mt-1 text-[12px] text-ink-secondary">Start your enterprise intelligence workspace</p>

        <SsoButtons verb="Sign up" />

        <form onSubmit={(e) => void handleSubmit(e)} className="mt-5 space-y-3.5">
          <div>
            <label htmlFor="su-name" className="block text-[12px] font-medium text-ink-secondary">
              Full name
            </label>
            <input
              id="su-name"
              required
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
              className="mt-1 w-full rounded-control border border-line-subtle bg-surface px-3 py-2 text-[14px]"
            />
          </div>
          <div>
            <label htmlFor="su-org" className="block text-[12px] font-medium text-ink-secondary">
              Organisation name
            </label>
            <input
              id="su-org"
              required
              value={orgName}
              onChange={(e) => setOrgName(e.target.value)}
              className="mt-1 w-full rounded-control border border-line-subtle bg-surface px-3 py-2 text-[14px]"
            />
          </div>
          <div>
            <label htmlFor="su-email" className="block text-[12px] font-medium text-ink-secondary">
              Work email
            </label>
            <input
              id="su-email"
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className="mt-1 w-full rounded-control border border-line-subtle bg-surface px-3 py-2 text-[14px]"
            />
          </div>
          <div>
            <label htmlFor="su-pass" className="block text-[12px] font-medium text-ink-secondary">
              Password
            </label>
            <input
              id="su-pass"
              type="password"
              required
              minLength={8}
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
            disabled={signup.isPending}
            className="w-full rounded-control bg-accent px-4 py-2.5 text-[14px] font-medium text-white hover:bg-accent-hover disabled:opacity-50"
          >
            {signup.isPending ? 'Creating account…' : 'Create account'}
          </button>
        </form>

        <p className="mt-4 text-center text-[11px] text-ink-muted">
          By creating an account you agree to our{' '}
          <Link to="/terms" className="text-accent hover:underline">
            Terms of Service
          </Link>{' '}
          and{' '}
          <Link to="/privacy" className="text-accent hover:underline">
            Privacy Policy
          </Link>
          .
        </p>

        <p className="mt-3 text-center text-[12px] text-ink-secondary">
          Already have an account?{' '}
          <Link to="/login" className="font-medium text-accent hover:underline">
            Sign in
          </Link>
        </p>
      </div>
    </div>
  );
}

import { useState, type FormEvent } from 'react';
import { Eye, EyeOff } from 'lucide-react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { useAuth } from './useAuth';
import { ApiError } from '@/api/client';
import { SamlSignIn } from './SamlSignIn';
import { SsoButtons } from './SsoButtons';

export function LoginPage() {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const { login, loginMfa } = useAuth();
  const [challenge, setChallenge] = useState<string | null>(null);
  const [code, setCode] = useState('');
  const [useRecovery, setUseRecovery] = useState(false);
  const navigate = useNavigate();
  const location = useLocation();
  const returnTo = (location.state as { from?: string } | null)?.from || '/';

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    try {
      const res = await login.mutateAsync({ email, password });
      if (res.mfa_required && res.challenge) {
        setChallenge(res.challenge);
        setCode('');
        return;
      }
      navigate(returnTo, { replace: true });
    } catch {
      // Displayed inline below from login.error
    }
  };

  const errMsg =
    login.error instanceof ApiError
      ? login.error.detail
      : login.error instanceof Error
        ? login.error.message
        : null;

  const submitCode = async (e: FormEvent) => {
    e.preventDefault();
    if (!challenge) return;
    try {
      await loginMfa.mutateAsync(useRecovery ? { challenge, recovery_code: code.trim() } : { challenge, code: code.trim() });
      navigate(returnTo, { replace: true });
    } catch (err) {
      // An expired or exhausted challenge needs the password again.
      if (err instanceof ApiError && /again/i.test(String(err.detail))) setChallenge(null);
    }
  };
  const mfaErr = loginMfa.error instanceof ApiError ? loginMfa.error.detail : loginMfa.error instanceof Error ? loginMfa.error.message : null;

  if (challenge) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-canvas px-4 py-12">
        <div className="w-full max-w-sm rounded-card border border-line-subtle bg-surface p-7">
          <h1 className="text-[18px] font-semibold text-ink-primary">Two-factor sign-in</h1>
          <p className="mt-1 text-[12px] text-ink-secondary">
            {useRecovery ? 'Enter one of your recovery codes.' : 'Enter the 6-digit code from your authenticator app.'}
          </p>
          <form onSubmit={(e) => void submitCode(e)} className="mt-5 space-y-4">
            <input
              aria-label={useRecovery ? 'Recovery code' : 'Authentication code'}
              autoFocus
              autoComplete="one-time-code"
              inputMode={useRecovery ? 'text' : 'numeric'}
              value={code}
              onChange={(e) => setCode(e.target.value)}
              placeholder={useRecovery ? 'abc123-def456' : '123456'}
              className="w-full rounded-control border border-line-subtle bg-surface px-3 py-2.5 text-center font-mono text-[18px] tracking-widest"
            />
            {mfaErr ? (
              <div role="alert" className="rounded-control border border-[var(--sev-critical)]/30 bg-[var(--sev-critical-bg)] px-3 py-2 text-[12px] text-[var(--sev-critical)]">{mfaErr}</div>
            ) : null}
            <button type="submit" disabled={loginMfa.isPending || !code.trim()} className="w-full rounded-control bg-accent px-4 py-2.5 text-[14px] font-medium text-white hover:bg-accent-hover disabled:opacity-60">
              {loginMfa.isPending ? 'Checking…' : 'Verify'}
            </button>
          </form>
          <div className="mt-4 flex justify-between text-[12px] text-ink-secondary">
            <button type="button" className="hover:text-accent hover:underline" onClick={() => { setUseRecovery(!useRecovery); setCode(''); }}>
              {useRecovery ? 'Use authenticator code' : 'Use a recovery code'}
            </button>
            <button type="button" className="hover:text-accent hover:underline" onClick={() => setChallenge(null)}>Back</button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-canvas px-4 py-12">
      <div className="w-full max-w-sm rounded-card border border-line-subtle bg-surface p-7">
        <div className="flex items-center gap-2.5">
          <span className="flex h-8 w-8 items-center justify-center rounded-[8px] bg-accent text-[14px] font-semibold text-white">
            D
          </span>
          <div>
            <h1 className="text-[18px] font-semibold text-ink-primary">Sign in to Dristik</h1>
            <p className="text-[12px] text-ink-secondary">Enterprise Website Intelligence</p>
          </div>
        </div>

        <SsoButtons returnTo={returnTo} />
        <SamlSignIn returnTo={returnTo} />

        <form onSubmit={(e) => void handleSubmit(e)} className="mt-6 space-y-4">
          <div>
            <label htmlFor="login-email" className="block text-[12px] font-medium text-ink-secondary">
              Work email
            </label>
            <input
              id="login-email"
              type="email"
              required
              autoComplete="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className="mt-1 w-full rounded-control border border-line-subtle bg-surface px-3 py-2 text-[14px] text-ink-primary focus:border-accent"
            />
          </div>

          <div>
            <label htmlFor="login-password" className="block text-[12px] font-medium text-ink-secondary">
              Password
            </label>
            <div className="relative mt-1">
              <input
                id="login-password"
                type={showPassword ? 'text' : 'password'}
                required
                autoComplete="current-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="w-full rounded-control border border-line-subtle bg-surface px-3 py-2 pr-10 text-[14px] text-ink-primary focus:border-accent"
              />
              <button
                type="button"
                aria-label={showPassword ? 'Hide password' : 'Show password'}
                onClick={() => setShowPassword((v) => !v)}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 text-ink-muted hover:text-ink-primary"
              >
                {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
              </button>
            </div>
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
            disabled={login.isPending}
            className="w-full rounded-control bg-accent px-4 py-2.5 text-[14px] font-medium text-white transition-colors duration-micro hover:bg-accent-hover disabled:opacity-60"
          >
            {login.isPending ? 'Signing in…' : 'Sign in'}
          </button>
        </form>

        <div className="mt-5 flex items-center justify-between text-[12px] text-ink-secondary">
          <Link to="/forgot-password" className="hover:text-accent hover:underline">
            Forgot password?
          </Link>
          <Link to="/signup" className="font-medium text-accent hover:underline">
            Create account
          </Link>
        </div>

        <div className="mt-4 flex items-center justify-center gap-3 text-[11px] text-ink-muted">
          <Link to="/terms" className="hover:text-ink-primary hover:underline">Terms</Link>
          <span>·</span>
          <Link to="/privacy" className="hover:text-ink-primary hover:underline">Privacy</Link>
        </div>
      </div>
    </div>
  );
}

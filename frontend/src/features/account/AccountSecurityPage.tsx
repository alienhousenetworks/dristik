import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ScopedToolsPanel } from '@/features/explore/ScopedToolsPanel';
import { useLocation } from 'react-router-dom';
import { Link } from '@/lib/projectRouting';
import { api, ApiError } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { AUTH_QUERY_KEY } from '@/features/auth-public/useAuth';
import { TwoFactorCard } from '@/features/organisation/SecurityPanel';
import { DeleteAccountPanel } from './DeleteAccountPanel';

interface SignInMethods {
  password: boolean;
  providers: Record<string, { name: string; configured: boolean; linked: boolean }>;
}

export function AccountSecurityPage() {
  return (
    <div className="max-w-2xl space-y-5">
      <PageHeader title="Sign-in methods" description="Choose how you sign in to Dristik. Linking Google or GitHub here is the only way to attach them to a password account." />
      <TwoFactorCard />
      <SignInMethodsPanel />
    </div>
  );
}

function SignInMethodsPanel() {
  const queryClient = useQueryClient();
  const location = useLocation();
  const methodsQuery = useQuery({
    queryKey: ['auth', 'sign-in-methods'],
    queryFn: () => api.get<SignInMethods>('/auth/sign-in-methods'),
    retry: false,
  });
  const unlink = useMutation({
    mutationFn: (provider: string) => api.post<{ ok: boolean }>(`/auth/oauth/${encodeURIComponent(provider)}/unlink`),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['auth', 'sign-in-methods'] });
      void queryClient.invalidateQueries({ queryKey: AUTH_QUERY_KEY });
    },
  });

  if (methodsQuery.isLoading) return <LoadingSkeleton rows={3} />;
  if (methodsQuery.error) return <ErrorState error={methodsQuery.error} onRetry={() => void methodsQuery.refetch()} />;
  const data = methodsQuery.data!;
  const unlinkError = unlink.error instanceof ApiError ? unlink.error.detail : unlink.error?.message;
  const linkedAny = Object.values(data.providers).some((p) => p.linked);
  const returnPath = location.pathname;

  return (
    <div className="space-y-5">
      <section className="rounded-card border border-line-subtle bg-surface">
        <div className="flex items-center justify-between gap-3 border-b border-line-subtle px-5 py-4">
          <div>
            <div className="text-[14px] font-medium text-ink-primary">Email and password</div>
            <div className="text-[12px] text-ink-secondary">{data.password ? 'Password is set.' : 'No password set. You sign in with a linked provider.'}</div>
          </div>
          <Link to="/forgot-password" className="text-[12px] font-medium text-accent hover:underline">
            {data.password ? 'Reset password' : 'Set a password'}
          </Link>
        </div>
        {Object.entries(data.providers).map(([key, p]) => (
          <div key={key} className="flex items-center justify-between gap-3 border-b border-line-subtle px-5 py-4 last:border-b-0">
            <div>
              <div className="text-[14px] font-medium text-ink-primary">{p.name}</div>
              <div className="text-[12px] text-ink-secondary">
                {p.linked ? 'Linked. You can sign in with this account.' : p.configured ? 'Not linked.' : 'Not available on this deployment.'}
              </div>
            </div>
            {p.linked ? (
              <button
                type="button"
                disabled={unlink.isPending || !data.password}
                title={data.password ? undefined : 'Set a password first so you can still sign in.'}
                onClick={() => unlink.mutate(key)}
                className="rounded-control border border-line-subtle px-3 py-1.5 text-[12px] font-medium text-ink-primary hover:bg-elevated disabled:opacity-50"
              >
                Unlink
              </button>
            ) : p.configured ? (
              <a
                href={`/api/v1/auth/oauth/${encodeURIComponent(key)}/link?redirect=${encodeURIComponent(returnPath)}`}
                className="rounded-control bg-accent px-3 py-1.5 text-[12px] font-medium text-white hover:bg-accent-hover"
              >
                {linkedAny ? `Switch to ${p.name}` : `Link ${p.name}`}
              </a>
            ) : null}
          </div>
        ))}
      </section>
      <p className="text-[12px] text-ink-muted">One provider can be linked at a time. Linking a different provider replaces the current one.</p>
      {unlinkError ? (
        <div role="alert" className="rounded-control border border-[var(--sev-critical)]/30 bg-[var(--sev-critical-bg)] px-3 py-2 text-[12px] text-[var(--sev-critical)]">
          {unlinkError}
        </div>
      ) : null}
      {methodsQuery.data ? <DeleteAccountPanel hasPassword={methodsQuery.data.password} /> : null}
      <ScopedToolsPanel
        title="API Keys & Session Refresh"
        description="Create, list, and revoke personal API keys or refresh your session token."
        prefixes={['/auth/api-keys', '/auth/refresh']}
        scope="workspace"
      />
    </div>
  );
}

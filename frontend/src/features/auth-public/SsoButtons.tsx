import { useQuery } from '@tanstack/react-query';
import { api } from '@/api/client';

interface SsoProvider {
  name: string;
  configured: boolean;
}

function GoogleMark() {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24" className="h-4 w-4">
      <path fill="#EA4335" d="M12 10.2v3.9h5.5c-.2 1.3-1.6 3.9-5.5 3.9-3.3 0-6-2.7-6-6.1s2.7-6.1 6-6.1c1.9 0 3.2.8 3.9 1.5l2.7-2.6C16.9 3.2 14.7 2.2 12 2.2 6.6 2.2 2.2 6.6 2.2 12s4.4 9.8 9.8 9.8c5.7 0 9.4-4 9.4-9.6 0-.6-.1-1.1-.2-1.6H12z" />
    </svg>
  );
}

function GitHubMark() {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24" className="h-4 w-4 fill-current">
      <path d="M12 .5a12 12 0 0 0-3.8 23.4c.6.1.8-.3.8-.6v-2c-3.3.7-4-1.6-4-1.6-.6-1.4-1.4-1.8-1.4-1.8-1.1-.7.1-.7.1-.7 1.2.1 1.9 1.3 1.9 1.3 1.1 1.9 2.9 1.3 3.6 1 .1-.8.4-1.3.8-1.6-2.7-.3-5.5-1.3-5.5-5.9 0-1.3.5-2.4 1.2-3.2-.1-.3-.5-1.5.1-3.2 0 0 1-.3 3.3 1.2a11.5 11.5 0 0 1 6 0C17.3 4.8 18.3 5.1 18.3 5.1c.7 1.7.3 2.9.1 3.2.8.8 1.2 1.9 1.2 3.2 0 4.6-2.8 5.6-5.5 5.9.4.4.8 1.1.8 2.2v3.3c0 .3.2.7.8.6A12 12 0 0 0 12 .5z" />
    </svg>
  );
}

const MARKS: Record<string, () => JSX.Element> = { google: GoogleMark, github: GitHubMark };

/**
 * "Continue with Google / GitHub" buttons. Only providers configured on the backend are shown.
 * Sign-in is a full-page redirect: the backend sets the session cookie and returns here.
 */
export function SsoButtons({ returnTo = '/dashboard', verb = 'Continue' }: { returnTo?: string; verb?: string }) {
  const providersQuery = useQuery({
    queryKey: ['auth', 'providers'],
    queryFn: () => api.get<{ providers: Record<string, SsoProvider> }>('/auth/providers'),
    staleTime: 5 * 60_000,
    retry: false,
  });

  const configured = Object.entries(providersQuery.data?.providers ?? {}).filter(([, p]) => p.configured);
  if (configured.length === 0) return null;

  const safeReturn = returnTo.startsWith('/') && !returnTo.startsWith('//') ? returnTo : '/dashboard';

  return (
    <div className="mt-6">
      <div className="space-y-2">
        {configured.map(([key, p]) => {
          const Mark = MARKS[key];
          return (
            <a
              key={key}
              href={`/api/v1/auth/oauth/${encodeURIComponent(key)}/authorize?redirect=${encodeURIComponent(safeReturn)}`}
              className="flex w-full items-center justify-center gap-2 rounded-control border border-line-subtle bg-surface px-4 py-2.5 text-[14px] font-medium text-ink-primary transition-colors duration-micro hover:bg-elevated"
            >
              {Mark ? <Mark /> : null}
              {verb} with {p.name}
            </a>
          );
        })}
      </div>
      <div className="mt-5 flex items-center gap-3 text-[11px] uppercase tracking-wide text-ink-muted">
        <span className="h-px flex-1 bg-line-subtle" />
        or use email
        <span className="h-px flex-1 bg-line-subtle" />
      </div>
    </div>
  );
}

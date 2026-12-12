import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useNavigate } from '@/lib/projectRouting';
import { api, ApiError } from '@/api/client';
import { isSystemAdmin } from '@/api/types';
import { PageHeader } from '@/components/shell/PageHeader';
import { ErrorState, LoadingSkeleton, PermissionState } from '@/components/states/DataStates';
import { useAuth } from '@/features/auth-public/useAuth';

interface PlatformHealth {
  providers: {
    key: string;
    label: string;
    category: string;
    builtin_supported: boolean;
    builtin_configured: boolean;
    oauth_supported: boolean;
    oauth_configured: boolean;
    builtin_cost_credits: number;
    last_platform_probe: { ok: boolean; code: string; message: string; checked_at: string } | null;
  }[];
  platform_services: { key: string; label: string; configured: boolean }[];
  credential_encryption: { configured: boolean; active_kid: string | null; keys_loaded: number; error: string | null };
  unreadable_connector_rows: number;
}

function Flag({ on, label }: { on: boolean; label: string }) {
  return (
    <span className={`rounded px-1.5 py-0.5 text-[10px] ${on ? 'bg-accent-soft text-accent' : 'bg-elevated text-ink-muted'}`}>
      {label}: {on ? 'yes' : 'no'}
    </span>
  );
}

export function AdminIntegrationsPage() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const allowed = isSystemAdmin(user);
  const healthQuery = useQuery({
    queryKey: ['admin', 'integrations-platform'],
    queryFn: () => api.get<PlatformHealth>('/integrations/admin/platform'),
    enabled: allowed,
    retry: false,
  });
  const probe = useMutation({
    mutationFn: (key: string) => api.post(`/integrations/admin/platform/${encodeURIComponent(key)}/probe`),
    onSettled: () => void queryClient.invalidateQueries({ queryKey: ['admin', 'integrations-platform'] }),
  });

  if (!allowed) {
    return <PermissionState status={403} reason="System administrators only." onAction={() => navigate('/dashboard')} />;
  }
  if (healthQuery.isLoading) return <LoadingSkeleton rows={6} />;
  if (healthQuery.error) {
    if (healthQuery.error instanceof ApiError && healthQuery.error.status === 403) {
      return <PermissionState status={403} reason={healthQuery.error.detail} onAction={() => navigate('/dashboard')} />;
    }
    return <ErrorState error={healthQuery.error} onRetry={() => void healthQuery.refetch()} />;
  }
  const data = healthQuery.data!;
  const enc = data.credential_encryption;
  const probeError = probe.error instanceof ApiError ? probe.error.detail : probe.error?.message;

  return (
    <div className="space-y-5">
      <PageHeader title="Platform integrations" description="Which platform keys and OAuth apps are configured, and whether they pass a live check. Key values are never shown." />

      <section className={`rounded-card border p-4 text-[13px] ${enc.configured ? 'border-line-subtle bg-surface' : 'border-[var(--sev-critical)]/40 bg-[var(--sev-critical-bg)]'}`}>
        <div className="font-medium text-ink-primary">Credential encryption</div>
        <p className="mt-1 text-ink-secondary">
          {enc.configured
            ? `CREDENTIAL_ENCRYPTION_KEY is set (key id ${enc.active_kid}, ${enc.keys_loaded} key(s) loaded).`
            : enc.error ?? 'CREDENTIAL_ENCRYPTION_KEY is not set. Production refuses to store customer credentials until it is.'}
        </p>
        {data.unreadable_connector_rows > 0 ? (
          <p className="mt-1 text-[var(--sev-critical)]">
            {data.unreadable_connector_rows} stored connection(s) cannot be decrypted with the configured keys.
          </p>
        ) : null}
      </section>

      <div className="overflow-x-auto rounded-card border border-line-subtle bg-surface">
        <table className="w-full text-[12px]">
          <thead className="bg-elevated text-left text-ink-muted">
            <tr>
              <th className="px-3 py-2 font-medium">Provider</th>
              <th className="px-3 py-2 font-medium">Configuration</th>
              <th className="px-3 py-2 font-medium">Last platform check</th>
              <th className="px-3 py-2" />
            </tr>
          </thead>
          <tbody>
            {data.providers.map((p) => (
              <tr key={p.key} className="border-t border-line-subtle align-top">
                <td className="px-3 py-2">
                  <div className="font-medium text-ink-primary">{p.label}</div>
                  <div className="text-ink-muted">{p.category}</div>
                </td>
                <td className="space-x-1 px-3 py-2">
                  {p.builtin_supported ? <Flag on={p.builtin_configured} label="Built-in key" /> : null}
                  {p.oauth_supported ? <Flag on={p.oauth_configured} label="OAuth app" /> : null}
                  {p.builtin_supported && p.builtin_cost_credits > 0 ? (
                    <span className="text-[10px] text-ink-muted">{p.builtin_cost_credits} cr/call</span>
                  ) : null}
                </td>
                <td className="px-3 py-2 text-ink-secondary">
                  {p.last_platform_probe ? (
                    <span className={p.last_platform_probe.ok ? 'text-accent' : 'text-[var(--sev-critical)]'}>
                      {p.last_platform_probe.message} · {new Date(p.last_platform_probe.checked_at).toLocaleString()}
                    </span>
                  ) : (
                    '—'
                  )}
                </td>
                <td className="px-3 py-2 text-right">
                  {p.builtin_supported && p.builtin_configured ? (
                    <button
                      type="button"
                      disabled={probe.isPending}
                      onClick={() => probe.mutate(p.key)}
                      className="rounded-control border border-line-subtle px-2.5 py-1 text-[11px] font-medium text-ink-primary hover:bg-elevated disabled:opacity-60"
                    >
                      {probe.isPending && probe.variables === p.key ? 'Checking…' : 'Check key'}
                    </button>
                  ) : null}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {probeError ? <p role="alert" className="text-[12px] text-[var(--sev-critical)]">{probeError}</p> : null}

      <section className="rounded-card border border-line-subtle bg-surface p-4">
        <h2 className="text-[13px] font-semibold text-ink-primary">Platform services</h2>
        <div className="mt-2 flex flex-wrap gap-2">
          {data.platform_services.map((s) => (
            <Flag key={s.key} on={s.configured} label={s.label} />
          ))}
        </div>
      </section>
    </div>
  );
}

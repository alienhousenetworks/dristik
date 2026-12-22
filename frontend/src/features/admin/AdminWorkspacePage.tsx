import { useState } from 'react';
import { ScopedToolsPanel } from '@/features/explore/ScopedToolsPanel';
import { useMutation, useQuery } from '@tanstack/react-query';
import { useNavigate } from '@/lib/projectRouting';
import { api, ApiError } from '@/api/client';
import { isSystemAdmin } from '@/api/types';
import { PageHeader } from '@/components/shell/PageHeader';
import { ErrorState, LoadingSkeleton, PermissionState } from '@/components/states/DataStates';
import { useAuth } from '@/features/auth-public/useAuth';
import { FormattedData } from '@/components/data/DataView';

type AdminTab = 'overview' | 'organizations' | 'scheduler';

interface AdminOrg {
  org_id?: string;
  id?: string;
  name?: string;
  plan?: string;
  is_active?: boolean;
  credit_balance?: number;
  user_count?: number;
}

export function AdminWorkspacePage() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const isStaff = isSystemAdmin(user);
  const [tab, setTab] = useState<AdminTab>('overview');
  const [triggerNotice, setTriggerNotice] = useState<string | null>(null);

  const overviewQuery = useQuery({
    queryKey: ['admin', 'system-overview'],
    queryFn: () => api.get<Record<string, unknown>>('/system/overview'),
    enabled: isStaff && tab === 'overview',
    retry: false,
  });

  const orgsQuery = useQuery({
    queryKey: ['admin', 'organizations'],
    queryFn: () => api.get<{ organizations: AdminOrg[] }>('/system/organizations'),
    enabled: isStaff && tab === 'organizations',
    retry: false,
  });

  const schedulerQuery = useQuery({
    queryKey: ['admin', 'scheduler-status'],
    queryFn: () => api.get<Record<string, unknown>>('/system/scheduler/status'),
    enabled: isStaff && tab === 'scheduler',
    retry: false,
  });

  const triggerMutation = useMutation({
    mutationFn: () => api.post<{ ok: boolean; result?: unknown }>('/system/scheduler/trigger', {}),
    onSuccess: () => {
      setTriggerNotice('Scheduler tick executed successfully.');
      void schedulerQuery.refetch();
    },
  });

  if (!isStaff) {
    return (
      <PermissionState
        status={403}
        reason="Staff administration requires system_admin or staff role from the backend."
        actionLabel="Return to Command Center"
        onAction={() => navigate('/dashboard')}
      />
    );
  }

  const entries = Object.entries(overviewQuery.data ?? {});

  return (
    <div className="space-y-5">
      <PageHeader
        title="Staff Administration"
        description="Platform-wide operational overview, organization directory, and scheduler maintenance."
      />

      <div className="flex flex-wrap gap-1 border-b border-line-subtle pb-2" role="tablist">
        {(
          [
            ['overview', 'Overview'],
            ['organizations', 'Organizations'],
            ['scheduler', 'Scheduler & Maintenance'],
          ] as const
        ).map(([id, label]) => (
          <button
            key={id}
            role="tab"
            type="button"
            aria-selected={tab === id}
            onClick={() => setTab(id)}
            className={`rounded-control px-3 py-1.5 text-[12px] font-medium ${
              tab === id
                ? 'bg-accent-soft text-accent'
                : 'text-ink-secondary hover:bg-elevated hover:text-ink-primary'
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {tab === 'overview' ? (
        overviewQuery.isLoading ? (
          <LoadingSkeleton rows={5} />
        ) : overviewQuery.error ? (
          overviewQuery.error instanceof ApiError && overviewQuery.error.status === 403 ? (
            <PermissionState
              status={403}
              reason={overviewQuery.error.detail}
              onAction={() => navigate('/dashboard')}
            />
          ) : (
            <ErrorState error={overviewQuery.error} onRetry={() => void overviewQuery.refetch()} />
          )
        ) : (
          <div className="space-y-5">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
              {entries
                .filter(([, v]) => v === null || typeof v !== 'object')
                .map(([key, val]) => (
                  <div key={key} className="rounded-card border border-line-subtle bg-surface p-4">
                    <div className="font-mono text-[11px] uppercase text-ink-muted">{key}</div>
                    <div className="mt-1 font-mono text-[18px] font-semibold text-ink-primary">
                      {val === null || val === undefined ? '—' : String(val)}
                    </div>
                  </div>
                ))}
            </div>
            <details className="rounded-card border border-line-subtle bg-surface p-4">
              <summary className="cursor-pointer font-mono text-[12px] font-medium text-ink-secondary">
                All system details
              </summary>
              <FormattedData data={overviewQuery.data} className="mt-3" />
            </details>
          </div>
        )
      ) : tab === 'organizations' ? (
        orgsQuery.isLoading ? (
          <LoadingSkeleton rows={5} />
        ) : orgsQuery.error ? (
          <ErrorState error={orgsQuery.error} onRetry={() => void orgsQuery.refetch()} />
        ) : (
          <div className="rounded-card border border-line-subtle bg-surface p-5">
            <h2 className="text-[14px] font-semibold text-ink-primary">
              Organizations ({(orgsQuery.data?.organizations ?? []).length})
            </h2>
            {(orgsQuery.data?.organizations ?? []).length === 0 ? (
              <p className="mt-2 text-[12px] text-ink-muted">No organizations found.</p>
            ) : (
              <div className="mt-3 overflow-x-auto">
                <table className="w-full text-left text-[12px]">
                  <thead className="border-b border-line-subtle text-ink-muted">
                    <tr>
                      <th className="py-2 pr-3 font-medium">Organization</th>
                      <th className="py-2 pr-3 font-medium">Plan</th>
                      <th className="py-2 pr-3 font-medium">Status</th>
                      <th className="py-2 pr-3 font-medium">Credits</th>
                      <th className="py-2 font-medium">Users</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-line-subtle text-ink-primary">
                    {(orgsQuery.data?.organizations ?? []).map((org, idx) => (
                      <tr key={org.org_id ?? org.id ?? idx}>
                        <td className="py-2 pr-3">
                          <div className="font-medium">{org.name ?? 'Unnamed'}</div>
                          <div className="font-mono text-[11px] text-ink-muted">{org.org_id ?? org.id ?? '—'}</div>
                        </td>
                        <td className="py-2 pr-3 font-mono text-[11px] uppercase">{org.plan ?? '—'}</td>
                        <td className="py-2 pr-3 font-mono text-[11px]">
                          {org.is_active === false ? 'INACTIVE' : 'ACTIVE'}
                        </td>
                        <td className="py-2 pr-3 font-mono">{org.credit_balance ?? '—'}</td>
                        <td className="py-2 font-mono">{org.user_count ?? '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )
      ) : (
        <div className="space-y-4">
          <div className="flex items-center justify-between rounded-card border border-line-subtle bg-surface p-5">
            <div>
              <h2 className="text-[14px] font-semibold text-ink-primary">Scheduler &amp; Maintenance</h2>
              <p className="mt-1 text-[12px] text-ink-muted">
                Inspect background scheduler state and manually trigger a scheduler tick.
              </p>
            </div>
            <button
              type="button"
              disabled={triggerMutation.isPending}
              onClick={() => {
                setTriggerNotice(null);
                triggerMutation.mutate();
              }}
              className="rounded-control bg-accent px-3 py-2 text-[12px] font-medium text-white hover:bg-accent-hover disabled:opacity-50"
            >
              {triggerMutation.isPending ? 'Triggering…' : 'Trigger Scheduler Tick'}
            </button>
          </div>
          {triggerNotice ? (
            <div className="rounded-card border border-[var(--status-ok)]/40 bg-[var(--status-ok)]/10 px-4 py-2.5 text-[12px] text-ink-primary">
              {triggerNotice}
            </div>
          ) : null}
          {triggerMutation.error ? <ErrorState error={triggerMutation.error} /> : null}
          {schedulerQuery.isLoading ? (
            <LoadingSkeleton rows={4} />
          ) : schedulerQuery.error ? (
            <ErrorState error={schedulerQuery.error} onRetry={() => void schedulerQuery.refetch()} />
          ) : (
            <div className="rounded-card border border-line-subtle bg-surface p-5">
              <FormattedData data={schedulerQuery.data} />
            </div>
          )}
        </div>
      )}
      <ScopedToolsPanel
        title="System, Commercial & Contact Operations"
        description="Manage org/user lifecycle, maintenance cleanup, plans, commercial economics, integrity seals, and contact submissions."
        prefixes={['/system/', '/commercial/', '/contact']}
        scope="workspace"
      />
    </div>
  );
}

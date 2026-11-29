import { useQuery } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { api, ApiError } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { ErrorState, LoadingSkeleton, PermissionState } from '@/components/states/DataStates';
import { useAuth } from '@/features/auth-public/useAuth';

export function AdminWorkspacePage() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const isStaff = Boolean(user?.is_staff || user?.is_system_admin || user?.role === 'system_admin');

  const overviewQuery = useQuery({
    queryKey: ['admin', 'system-overview'],
    queryFn: () => api.get<Record<string, unknown>>('/system/overview'),
    enabled: isStaff,
    retry: false,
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

  if (overviewQuery.isLoading) return <LoadingSkeleton rows={5} />;
  if (overviewQuery.error) {
    if (overviewQuery.error instanceof ApiError && overviewQuery.error.status === 403) {
      return (
        <PermissionState
          status={403}
          reason={overviewQuery.error.detail}
          onAction={() => navigate('/dashboard')}
        />
      );
    }
    return <ErrorState error={overviewQuery.error} onRetry={() => void overviewQuery.refetch()} />;
  }

  const entries = Object.entries(overviewQuery.data ?? {});

  return (
    <div className="space-y-5">
      <PageHeader
        title="Staff Administration"
        description="Platform-wide operational overview (GET /api/v1/system/overview)."
      />
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {entries
          .filter(([, v]) => v === null || typeof v !== 'object')
          .map(([key, val]) => (
            <div key={key} className="rounded-card border border-line-subtle bg-surface p-4">
              <div className="font-mono text-[11px] uppercase tracking-wider text-ink-muted">{key}</div>
              <div className="mt-1 font-mono text-[18px] font-semibold text-ink-primary">
                {val === null || val === undefined ? '—' : String(val)}
              </div>
            </div>
          ))}
      </div>
      <details className="rounded-card border border-line-subtle bg-surface p-4">
        <summary className="cursor-pointer font-mono text-[12px] font-medium text-ink-secondary">
          Inspect full system payload
        </summary>
        <pre className="mt-3 overflow-auto font-mono text-[11px] text-ink-secondary">
          {JSON.stringify(overviewQuery.data, null, 2)}
        </pre>
      </details>
    </div>
  );
}

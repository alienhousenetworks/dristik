import { useState, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Trash2 } from 'lucide-react';
import { api } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { ConfirmDialog } from '@/components/states/ConfirmDialog';
import { NotMeasured } from '@/components/trust/NotMeasured';

type IntelTab = 'overview' | 'schedules' | 'radar' | 'authority' | 'deep-crawls';

interface RecurringAudit {
  id?: string;
  schedule_id?: string;
  domain?: string;
  website_url?: string;
  cadence?: string;
  cron?: string;
  status?: string;
  next_run?: string | null;
}

export function IntelligenceWorkspacePage({ initialTab = 'overview' }: { initialTab?: IntelTab }) {
  const [tab, setTab] = useState<IntelTab>(initialTab);
  const [domainInput, setDomainInput] = useState('');
  const [cadence, setCadence] = useState('weekly');
  const [deleteTarget, setDeleteTarget] = useState<string | null>(null);
  const queryClient = useQueryClient();

  const schedulesQuery = useQuery({
    queryKey: ['intelligence', 'recurring-audits'],
    queryFn: () => api.get<RecurringAudit[] | { schedules?: RecurringAudit[] }>('/recurring-audits'),
    retry: false,
  });

  const createSchedule = useMutation({
    mutationFn: () => {
      const cadenceDaysMap: Record<string, number> = { daily: 1, weekly: 7, monthly: 30 };
      return api.post('/recurring-audits', {
        website_url: domainInput.trim(),
        cadence_days: cadenceDaysMap[cadence] ?? 7,
      });
    },
    onSuccess: () => {
      setDomainInput('');
      void queryClient.invalidateQueries({ queryKey: ['intelligence', 'recurring-audits'] });
    },
  });

  const deleteSchedule = useMutation({
    mutationFn: (id: string) => api.delete(`/recurring-audits/${id}`),
    onSuccess: () => {
      setDeleteTarget(null);
      void queryClient.invalidateQueries({ queryKey: ['intelligence', 'recurring-audits'] });
    },
  });

  const schedules = Array.isArray(schedulesQuery.data)
    ? schedulesQuery.data
    : schedulesQuery.data?.schedules ?? [];

  const handleCreate = (e: FormEvent) => {
    e.preventDefault();
    if (domainInput.trim()) createSchedule.mutate();
  };

  return (
    <div className="space-y-5">
      <PageHeader
        title="Continuous Intelligence & Monitoring"
        description="Recurring audits, radar diffs, external authority, and deep crawls with explicit provider coverage disclosure."
      />

      <div className="flex flex-wrap gap-1 border-b border-line-subtle pb-2" role="tablist">
        {(
          [
            ['overview', 'Overview'],
            ['schedules', 'Recurring Audits'],
            ['radar', 'Signal Radar'],
            ['authority', 'External Authority'],
            ['deep-crawls', 'Deep Crawls'],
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

      {tab === 'schedules' ? (
        <div className="space-y-4">
          <form
            onSubmit={handleCreate}
            className="flex flex-wrap items-end gap-3 rounded-card border border-line-subtle bg-surface p-4"
          >
            <div className="min-w-[240px] flex-1">
              <label htmlFor="sched-url" className="block text-[12px] font-medium text-ink-secondary">
                Website URL
              </label>
              <input
                id="sched-url"
                type="url"
                required
                placeholder="https://example.com"
                value={domainInput}
                onChange={(e) => setDomainInput(e.target.value)}
                className="mt-1 w-full rounded-control border border-line-subtle bg-surface px-3 py-1.5 text-[13px]"
              />
            </div>
            <div>
              <label htmlFor="sched-cadence" className="block text-[12px] font-medium text-ink-secondary">
                Cadence
              </label>
              <select
                id="sched-cadence"
                value={cadence}
                onChange={(e) => setCadence(e.target.value)}
                className="mt-1 rounded-control border border-line-subtle bg-surface px-3 py-1.5 text-[13px]"
              >
                <option value="daily">Daily</option>
                <option value="weekly">Weekly</option>
                <option value="monthly">Monthly</option>
              </select>
            </div>
            <button
              type="submit"
              disabled={createSchedule.isPending}
              className="rounded-control bg-accent px-4 py-1.5 text-[13px] font-medium text-white hover:bg-accent-hover disabled:opacity-50"
            >
              {createSchedule.isPending ? 'Saving…' : 'Create Schedule'}
            </button>
          </form>

          {createSchedule.error ? <ErrorState error={createSchedule.error} /> : null}
          {schedulesQuery.isLoading ? (
            <LoadingSkeleton rows={4} />
          ) : schedulesQuery.error ? (
            <ErrorState error={schedulesQuery.error} onRetry={() => void schedulesQuery.refetch()} />
          ) : schedules.length === 0 ? (
            <EmptyState
              title="No recurring audit schedules"
              description="Create a schedule above to monitor domain changes over time."
            />
          ) : (
            <div className="overflow-x-auto rounded-card border border-line-subtle bg-surface">
              <table className="w-full border-collapse text-left text-[13px]">
                <thead>
                  <tr className="border-b border-line-subtle bg-elevated text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
                    <th className="px-[var(--cell-px)] py-2.5">Domain</th>
                    <th className="px-[var(--cell-px)] py-2.5">Cadence</th>
                    <th className="px-[var(--cell-px)] py-2.5">Status</th>
                    <th className="px-[var(--cell-px)] py-2.5">Next Run</th>
                    <th className="px-[var(--cell-px)] py-2.5 text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line-subtle">
                  {schedules.map((s, i) => {
                    const sid = s.id ?? s.schedule_id ?? String(i);
                    return (
                      <tr key={sid} className="h-[var(--row-height)]">
                        <td className="px-[var(--cell-px)] font-medium text-ink-primary">
                          {s.domain ?? s.website_url ?? sid}
                        </td>
                        <td className="px-[var(--cell-px)] font-mono text-[12px]">
                          {s.cadence ?? s.cron ?? '—'}
                        </td>
                        <td className="px-[var(--cell-px)] font-mono text-[12px] text-ink-secondary">
                          {s.status ?? '—'}
                        </td>
                        <td className="px-[var(--cell-px)] font-mono text-[11px] text-ink-muted">
                          {s.next_run ?? 'Not provided'}
                        </td>
                        <td className="px-[var(--cell-px)] text-right">
                          <button
                            type="button"
                            onClick={() => setDeleteTarget(sid)}
                            aria-label="Delete schedule"
                            className="rounded p-1 text-ink-muted hover:text-[var(--sev-critical)]"
                          >
                            <Trash2 className="h-4 w-4" />
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      ) : (
        <NotMeasured
          status="NOT_CONFIGURED"
          reason="Provider-dependent continuous intelligence (Radar, External Authority, Deep Crawls) activates once a workspace profile or external authority connector is configured."
        />
      )}

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title="Delete recurring schedule?"
        description="This removes the recurring audit schedule from the backend. Existing completed audits are preserved."
        confirmLabel="Delete Schedule"
        destructive
        pending={deleteSchedule.isPending}
        onCancel={() => setDeleteTarget(null)}
        onConfirm={() => {
          if (deleteTarget) deleteSchedule.mutate(deleteTarget);
        }}
      />
    </div>
  );
}

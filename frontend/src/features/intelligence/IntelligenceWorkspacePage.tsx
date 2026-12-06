import { useState, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Play, Radio, Trash2 } from 'lucide-react';
import { api } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { ConfirmDialog } from '@/components/states/ConfirmDialog';
import { useActiveAudit } from '@/lib/useActiveAudit';
import { AuthorityCampaignsPanel } from '@/features/remediation/AuthorityCampaignsPanel';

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
  const { auditId: activeAuditId } = useActiveAudit(null, 20);

  const schedulesQuery = useQuery({
    queryKey: ['intelligence', 'recurring-audits'],
    queryFn: () => api.get<RecurringAudit[] | { schedules?: RecurringAudit[] }>('/recurring-audits'),
    retry: false,
  });

  const radarQuery = useQuery({
    queryKey: ['intelligence', 'radar-subscriptions'],
    enabled: tab === 'overview' || tab === 'radar',
    queryFn: () => api.get<any>('/radar/subscriptions'),
    retry: false,
  });

  const profilesQuery = useQuery({
    queryKey: ['intelligence', 'continuous-profiles'],
    enabled: tab === 'overview' || tab === 'deep-crawls',
    queryFn: () => api.get<any>('/continuous-intelligence/profiles'),
    retry: false,
  });

  const runsQuery = useQuery({
    queryKey: ['intelligence', 'continuous-runs'],
    enabled: tab === 'overview' || tab === 'deep-crawls',
    queryFn: () => api.get<any>('/continuous-intelligence/runs'),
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

  const pulseRadar = useMutation({
    mutationFn: (subscriptionId: string) => api.post<any>(`/radar/subscriptions/${subscriptionId}/pulse`),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ['intelligence', 'radar-subscriptions'] }),
  });

  const runProfile = useMutation({
    mutationFn: (profileId: string) => api.post<any>(`/continuous-intelligence/profiles/${profileId}/run`),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ['intelligence', 'continuous-runs'] }),
  });

  const schedulesRaw = schedulesQuery.data as any;
  const schedules: RecurringAudit[] = Array.isArray(schedulesRaw?.data)
    ? schedulesRaw.data
    : Array.isArray(schedulesRaw)
    ? schedulesRaw
    : schedulesRaw?.data?.schedules ?? schedulesRaw?.schedules ?? [];

  const radarSubs: any[] = Array.isArray(radarQuery.data) ? radarQuery.data : radarQuery.data?.subscriptions ?? [];
  const profiles: any[] = Array.isArray(profilesQuery.data) ? profilesQuery.data : profilesQuery.data?.profiles ?? [];
  const runs: any[] = Array.isArray(runsQuery.data) ? runsQuery.data : runsQuery.data?.runs ?? [];

  const handleCreate = (e: FormEvent) => {
    e.preventDefault();
    if (domainInput.trim()) createSchedule.mutate();
  };

  return (
    <div className="space-y-5">
      <PageHeader
        title="Continuous Intelligence & Monitoring"
        description="Recurring audits, radar diffs, external authority campaigns, and deep crawl profiles backed by live endpoints."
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

      {tab === 'overview' && (
        <div className="space-y-4">
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <div className="rounded-card border border-line-subtle bg-surface p-4">
              <div className="text-xs text-ink-secondary">Recurring Audit Schedules</div>
              <div className="text-2xl font-semibold text-ink-primary mt-1">{schedules.length}</div>
            </div>
            <div className="rounded-card border border-line-subtle bg-surface p-4">
              <div className="text-xs text-ink-secondary">Active Radar Subscriptions</div>
              <div className="text-2xl font-semibold text-ink-primary mt-1">{radarSubs.length}</div>
            </div>
            <div className="rounded-card border border-line-subtle bg-surface p-4">
              <div className="text-xs text-ink-secondary">Continuous Crawl Profiles</div>
              <div className="text-2xl font-semibold text-ink-primary mt-1">{profiles.length}</div>
            </div>
            <div className="rounded-card border border-line-subtle bg-surface p-4">
              <div className="text-xs text-ink-secondary">Continuous Runs Recorded</div>
              <div className="text-2xl font-semibold text-ink-primary mt-1">{runs.length}</div>
            </div>
          </div>

          {runs.length === 0 && schedules.length === 0 && radarSubs.length === 0 ? (
            <EmptyState
              title="No continuous intelligence runs recorded yet"
              description="Create a recurring audit schedule, radar subscription, or continuous crawl profile in the tabs above to start longitudinal monitoring."
            />
          ) : (
            <div className="rounded-card border border-line-subtle bg-surface p-4">
              <h3 className="text-sm font-medium text-ink-primary mb-2">Recent Continuous Runs</h3>
              {runs.length === 0 ? (
                <div className="text-xs text-ink-secondary">No continuous runs executed yet.</div>
              ) : (
                <div className="divide-y divide-line-subtle text-xs">
                  {runs.slice(0, 10).map((r: any, idx: number) => (
                    <div key={r.run_id || r.id || idx} className="py-2 flex items-center justify-between">
                      <span className="font-medium text-ink-primary">{r.domain || r.website_url || r.profile_id || r.run_id}</span>
                      <span className="font-mono text-ink-secondary">{r.status || 'RECORDED'} · {r.created_at || r.started_at || '—'}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {tab === 'schedules' && (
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
      )}

      {tab === 'radar' && (
        <div className="space-y-4">
          {radarQuery.isLoading ? (
            <LoadingSkeleton rows={4} />
          ) : radarQuery.error ? (
            <ErrorState error={radarQuery.error} onRetry={() => void radarQuery.refetch()} />
          ) : radarSubs.length === 0 ? (
            <EmptyState
              title="No Signal Radar subscriptions"
              description="Radar monitors score, citation, and competitor diffs between audit snapshots."
            />
          ) : (
            <div className="rounded-card border border-line-subtle bg-surface divide-y divide-line-subtle">
              {radarSubs.map((sub: any) => {
                const sid = sub.subscription_id || sub.id;
                return (
                  <div key={sid} className="p-4 flex items-center justify-between gap-4">
                    <div>
                      <div className="text-sm font-medium text-ink-primary flex items-center gap-2">
                        <Radio className="h-4 w-4 text-accent" /> {sub.domain || sub.website_url || sid}
                      </div>
                      <div className="text-xs text-ink-secondary mt-0.5">
                        Cadence: {sub.cadence || sub.frequency || 'monthly'} · Status: {sub.status || 'ACTIVE'}
                      </div>
                    </div>
                    <button
                      type="button"
                      disabled={pulseRadar.isPending}
                      onClick={() => pulseRadar.mutate(sid)}
                      className="rounded-control border border-line-subtle bg-elevated px-3 py-1.5 text-xs font-medium text-ink-primary hover:bg-accent-soft hover:text-accent flex items-center gap-1.5"
                    >
                      <Play className="h-3.5 w-3.5" /> Run Pulse
                    </button>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {tab === 'authority' && (
        <div className="space-y-4">
          {activeAuditId ? (
            <div className="rounded-card border border-line-subtle bg-surface p-4">
              <AuthorityCampaignsPanel auditId={activeAuditId} />
            </div>
          ) : (
            <EmptyState
              title="No completed audit selected"
              description="Run or select a completed audit to manage AI-cited authority campaigns and outreach targets."
            />
          )}
        </div>
      )}

      {tab === 'deep-crawls' && (
        <div className="space-y-4">
          {profilesQuery.isLoading ? (
            <LoadingSkeleton rows={4} />
          ) : profilesQuery.error ? (
            <ErrorState error={profilesQuery.error} onRetry={() => void profilesQuery.refetch()} />
          ) : profiles.length === 0 ? (
            <EmptyState
              title="No Continuous Deep Crawl profiles"
              description="Configure a continuous intelligence profile via /continuous-intelligence/profiles to run scheduled deep crawls."
            />
          ) : (
            <div className="rounded-card border border-line-subtle bg-surface divide-y divide-line-subtle">
              {profiles.map((p: any) => {
                const pid = p.profile_id || p.id;
                return (
                  <div key={pid} className="p-4 flex items-center justify-between gap-4">
                    <div>
                      <div className="text-sm font-medium text-ink-primary">{p.website_url || p.domain || pid}</div>
                      <div className="text-xs text-ink-secondary mt-0.5">
                        Cadence: {p.cadence || p.schedule || 'weekly'} · Status: {p.status || 'ACTIVE'}
                      </div>
                    </div>
                    <button
                      type="button"
                      disabled={runProfile.isPending}
                      onClick={() => runProfile.mutate(pid)}
                      className="rounded-control border border-line-subtle bg-elevated px-3 py-1.5 text-xs font-medium text-ink-primary hover:bg-accent-soft hover:text-accent flex items-center gap-1.5"
                    >
                      <Play className="h-3.5 w-3.5" /> Trigger Crawl
                    </button>
                  </div>
                );
              })}
            </div>
          )}
        </div>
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

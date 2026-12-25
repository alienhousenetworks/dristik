import { useQuery } from '@tanstack/react-query';
import { api } from '@/api/client';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';

export interface UsageMeter {
  key: string;
  label: string;
  used: number;
  limit: number;
  remaining: number;
  used_pct: number;
  state: 'ok' | 'warning' | 'exceeded';
}

export interface PlanUsageResponse {
  plan: {
    plan_id: string;
    name: string;
    source: 'subscription' | 'monitoring_order' | 'account_plan' | 'system';
    subscription_id?: string;
    subscription_status?: string;
    cancel_at_cycle_end?: boolean;
    renews_by?: number;
  };
  limits: Record<string, number | string | null> | null;
  meters: UsageMeter[];
  enforced: boolean;
  month_start: string;
  cost_per_check: { usd: number; basis: string; samples: number };
}

const BAR: Record<UsageMeter['state'], string> = { ok: 'bg-accent', warning: 'bg-status-degraded', exceeded: 'bg-status-failed' };

function fmt(key: string, v: number) {
  return key === 'llm_budget' ? `$${v.toFixed(2)}` : Math.round(v).toLocaleString();
}

/** This month's plan usage: projects, tracked prompts, AI checks and the AI budget, with what is left. */
export function PlanUsage() {
  const q = useQuery({ queryKey: ['payments', 'usage'], queryFn: () => api.get<PlanUsageResponse>('/payments/usage') });
  if (q.isLoading) return <LoadingSkeleton rows={2} />;
  if (q.error) return <ErrorState error={q.error} onRetry={() => void q.refetch()} />;
  const d = q.data;
  if (!d) return null;
  return (
    <section aria-label="Plan usage" className="rounded-card border border-line-subtle bg-surface p-5 text-[13px]">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-[14px] font-semibold text-ink-primary">Usage this month · {d.plan.name}</h2>
        <span className="text-[12px] text-ink-muted">
          Since {new Date(d.month_start).toLocaleDateString()}
          {d.plan.renews_by ? ` · renew by ${new Date(d.plan.renews_by * 1000).toLocaleDateString()}` : ''}
        </span>
      </div>
      {d.plan.source === 'system' ? (
        <p className="mt-2 text-[12px] text-ink-secondary">Platform organisation: not limited.</p>
      ) : (
        <ul className="mt-3 space-y-3">
          {d.meters.map((m) => (
            <li key={m.key}>
              <div className="flex justify-between text-[12px]">
                <span className="text-ink-secondary">{m.label}</span>
                <span className={m.state === 'exceeded' ? 'font-medium text-status-failed' : 'text-ink-primary'}>
                  {fmt(m.key, m.used)} of {fmt(m.key, m.limit)} · {fmt(m.key, m.remaining)} left
                </span>
              </div>
              <div
                className="mt-1 h-2 rounded-full bg-elevated"
                role="progressbar"
                aria-label={m.label}
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={Math.min(100, m.used_pct)}
              >
                <div className={`h-2 rounded-full ${BAR[m.state]}`} style={{ width: `${Math.min(100, m.used_pct)}%` }} />
              </div>
            </li>
          ))}
        </ul>
      )}
      {d.plan.source === 'account_plan' ? (
        <p className="mt-3 text-[12px] text-ink-muted">
          No monitoring plan is active, so your account&apos;s included limits apply. A monitoring plan raises them.
        </p>
      ) : null}
      {!d.enforced ? <p className="mt-2 text-[12px] text-ink-muted">Limits are shown but not enforced on this server.</p> : null}
      <p className="mt-2 text-[11px] text-ink-muted">
        One AI check is one tracked prompt asked on one engine. When the checks or the budget run out, scheduled checks pause until next month.
      </p>
    </section>
  );
}

import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';

type BillingTab = 'overview' | 'plans' | 'invoices';

export function BillingWorkspacePage({ initialTab = 'overview' }: { initialTab?: BillingTab }) {
  const [tab, setTab] = useState<BillingTab>(initialTab);

  const balanceQuery = useQuery({
    queryKey: ['billing', 'balance'],
    queryFn: () => api.get<{ credits?: number; balance?: number }>('/payments/credits/balance'),
    retry: false,
  });

  const plansQuery = useQuery({
    queryKey: ['billing', 'plans'],
    queryFn: () => api.get<Record<string, unknown>>('/payments/plans'),
    enabled: tab === 'plans',
    retry: false,
  });

  return (
    <div className="space-y-5">
      <PageHeader
        title="Billing, Plans & Credits"
        description="Credit balance, transparent tier pricing, and on-demand GST invoice generation."
      />

      <div className="flex flex-wrap gap-1 border-b border-line-subtle pb-2" role="tablist">
        {(
          [
            ['overview', 'Balance & Overview'],
            ['plans', 'Plans & Tiers'],
            ['invoices', 'On-Demand GST Invoice'],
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
        balanceQuery.isLoading ? (
          <LoadingSkeleton rows={3} />
        ) : balanceQuery.error ? (
          <ErrorState error={balanceQuery.error} onRetry={() => void balanceQuery.refetch()} />
        ) : (
          <div className="rounded-card border border-line-subtle bg-surface p-6">
            <div className="text-[12px] font-medium uppercase tracking-wider text-ink-muted">
              Available Audit Credits
            </div>
            <div className="mt-2 tabular-nums font-mono text-[32px] font-semibold text-ink-primary">
              {balanceQuery.data?.credits ?? balanceQuery.data?.balance ?? 'Not provided'}
            </div>
            <p className="mt-2 text-[12px] text-ink-muted">
              Note: Payment-method and subscription management endpoints are not exposed by this deployment.
            </p>
          </div>
        )
      ) : tab === 'plans' ? (
        plansQuery.isLoading ? (
          <LoadingSkeleton rows={4} />
        ) : plansQuery.error ? (
          <ErrorState error={plansQuery.error} onRetry={() => void plansQuery.refetch()} />
        ) : (
          <pre className="overflow-auto rounded-card border border-line-subtle bg-surface p-5 font-mono text-[12px]">
            {JSON.stringify(plansQuery.data, null, 2)}
          </pre>
        )
      ) : (
        <div className="rounded-card border border-line-subtle bg-surface p-6 text-[13px] text-ink-secondary">
          <h2 className="text-[15px] font-semibold text-ink-primary">On-Demand GST Invoice</h2>
          <p className="mt-1">
            GST invoices are generated on demand via <code className="font-mono">POST /api/v1/payments/invoice</code> after a verified payment order. There is no historical server invoice list.
          </p>
        </div>
      )}
    </div>
  );
}

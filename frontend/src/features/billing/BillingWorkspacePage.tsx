import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { api } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { PlansCatalog, type PlansResponse } from './PlansCatalog';

type BillingTab = 'overview' | 'plans' | 'addons' | 'invoices';

interface ExecutionAddon {
  id: string;
  name: string;
  category: string;
  billing_cycle: string;
  price_inr: number;
  price_usd: number;
  included_credits: number;
  highlights: string[];
}

export function BillingWorkspacePage({ initialTab = 'overview' }: { initialTab?: BillingTab }) {
  const [tab, setTab] = useState<BillingTab>(initialTab);

  const balanceQuery = useQuery({
    queryKey: ['billing', 'balance'],
    queryFn: () => api.get<{ credits?: number; balance?: number }>('/payments/credits/balance'),
    retry: false,
  });

  const plansQuery = useQuery({
    queryKey: ['billing', 'plans'],
    queryFn: () => api.get<PlansResponse>('/payments/plans'),
    enabled: tab === 'plans',
    retry: false,
  });

  const addonsQuery = useQuery({
    queryKey: ['billing', 'execution-addons'],
    queryFn: () => api.get<{ addons: ExecutionAddon[]; credit_balance: number }>('/remediation/addons'),
    enabled: tab === 'addons',
    retry: false,
  });

  const [orderNotice, setOrderNotice] = useState<string | null>(null);
  const checkoutMutation = useMutation({
    mutationFn: (sku: ExecutionAddon) =>
      api.post<{ order_id: string; total_amount_inr: number; plan_name: string }>('/payments/create-order', {
        plan_id: sku.id,
        target_url: window.location.origin,
      }),
    onSuccess: (res) => {
      setOrderNotice(
        `Razorpay order created (${res.order_id}) for ${res.plan_name} — ₹${res.total_amount_inr.toLocaleString()} (incl. applicable GST).`,
      );
    },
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
            ['addons', 'Fix Execution & Agency Add-Ons'],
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
          <PlansCatalog data={plansQuery.data ?? {}} />
        )
      ) : tab === 'addons' ? (
        addonsQuery.isLoading ? (
          <LoadingSkeleton rows={4} />
        ) : addonsQuery.error ? (
          <ErrorState error={addonsQuery.error} onRetry={() => void addonsQuery.refetch()} />
        ) : (
          <div className="space-y-4">
            {orderNotice ? (
              <div className="rounded-card border border-[var(--status-ok)]/40 bg-[var(--status-ok)]/10 px-4 py-2.5 text-[12px] text-ink-primary">
                {orderNotice}
              </div>
            ) : null}
            {checkoutMutation.error ? <ErrorState error={checkoutMutation.error} /> : null}
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              {(addonsQuery.data?.addons ?? []).map((sku) => (
                <div
                  key={sku.id}
                  className="flex flex-col justify-between rounded-card border border-line-subtle bg-surface p-5"
                >
                  <div>
                    <div className="flex items-center justify-between gap-2">
                      <span className="rounded bg-accent-soft px-2 py-0.5 font-mono text-[10.5px] uppercase text-accent">
                        {sku.category.replace(/_/g, ' ')}
                      </span>
                      <span className="font-mono text-[11px] text-ink-muted">
                        {sku.included_credits} execution credits
                      </span>
                    </div>
                    <h3 className="mt-2.5 text-[15px] font-semibold text-ink-primary">{sku.name}</h3>
                    <div className="mt-2 font-mono text-[22px] font-semibold text-ink-primary">
                      ₹{sku.price_inr.toLocaleString()}
                      <span className="ml-1.5 text-[12px] font-normal text-ink-muted">
                        (${sku.price_usd} · {sku.billing_cycle === 'monthly' ? '/mo' : 'one-time'})
                      </span>
                    </div>
                    <ul className="mt-3 space-y-1.5 text-[12px] text-ink-secondary">
                      {sku.highlights.map((h, i) => (
                        <li key={i}>• {h}</li>
                      ))}
                    </ul>
                  </div>
                  <button
                    type="button"
                    disabled={checkoutMutation.isPending}
                    onClick={() => checkoutMutation.mutate(sku)}
                    className="mt-4 w-full rounded-control bg-accent px-3 py-2 text-[12px] font-medium text-white hover:bg-accent-hover disabled:opacity-50"
                  >
                    {checkoutMutation.isPending
                      ? 'Creating Order…'
                      : sku.billing_cycle === 'monthly'
                        ? 'Activate Monthly Add-On'
                        : 'Purchase Execution Pack'}
                  </button>
                </div>
              ))}
            </div>
          </div>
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

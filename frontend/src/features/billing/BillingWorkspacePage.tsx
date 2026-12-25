import { useEffect, useState } from 'react';
import { ScopedToolsPanel } from '@/features/explore/ScopedToolsPanel';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { PlansCatalog, type PlansResponse } from './PlansCatalog';
import { InvoiceForm } from './InvoiceForm';
import { PlanUsage } from './PlanUsage';
import { loadCheckout, useCheckout } from './checkout';

interface SubscriptionItem {
  subscription_id: string;
  plan_id: string;
  plan_name: string;
  status: string;
  amount_inr: number;
  short_url?: string | null;
  current_end?: number | null;
  cancel_at_cycle_end?: boolean;
}

interface SubscriptionsResponse {
  org_id: string;
  provider: string;
  configured: boolean;
  active: SubscriptionItem | null;
  subscriptions: SubscriptionItem[];
}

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

interface BillingOrder {
  order_id: string;
  plan_name: string;
  amount_inr: number;
  status: string;
  created_at: number;
  payment_id?: string | null;
}

interface CreditTransaction {
  entry_id?: string;
  entry_type?: string;
  delta_credits?: number;
  balance_after?: number;
  note?: string;
  /** Epoch seconds. */
  created_at?: number;
  reference_id?: string;
}

interface BillingHistoryResponse {
  org_id: string;
  credit_balance: number;
  orders: BillingOrder[];
  credit_transactions: CreditTransaction[];
}

export function BillingWorkspacePage({ initialTab = 'overview' }: { initialTab?: BillingTab }) {
  const [tab, setTab] = useState<BillingTab>(initialTab);
  // /billing, /billing/plans and /billing/invoices share this component instance.
  useEffect(() => setTab(initialTab), [initialTab]);
  const qc = useQueryClient();
  const [selectedSubPlan, setSelectedSubPlan] = useState('monitoring-starter');
  const [subNotice, setSubNotice] = useState<string | null>(null);

  const balanceQuery = useQuery({
    queryKey: ['billing', 'balance'],
    queryFn: () => api.get<{ credit_balance?: number; credits?: number; balance?: number }>('/payments/credits/balance'),
    retry: false,
  });

  const subscriptionsQuery = useQuery({
    queryKey: ['billing', 'subscriptions'],
    queryFn: () => api.get<SubscriptionsResponse>('/payments/subscriptions'),
    enabled: tab === 'overview',
    retry: false,
  });

  const verifySubMutation = useMutation({
    mutationFn: (v: { subscription_id: string; razorpay_payment_id: string; razorpay_signature: string }) =>
      api.post(`/payments/subscriptions/${encodeURIComponent(v.subscription_id)}/verify`, {
        razorpay_payment_id: v.razorpay_payment_id,
        razorpay_signature: v.razorpay_signature,
      }),
    onSuccess: () => {
      setSubNotice('Subscription verified and active.');
      void qc.invalidateQueries({ queryKey: ['billing', 'subscriptions'] });
      void qc.invalidateQueries({ queryKey: ['payments', 'usage'] });
    },
  });

  const startSubMutation = useMutation({
    mutationFn: async (planId: string) => {
      // Load the payment window first, so a blocked script does not leave an unpaid subscription behind.
      await loadCheckout();
      return api.post<SubscriptionItem & { key_id: string; total_amount_inr: number }>('/payments/subscriptions', {
        plan_id: planId,
      });
    },
    onSuccess: (res) => {
      void qc.invalidateQueries({ queryKey: ['billing', 'subscriptions'] });
      if (typeof window !== 'undefined' && window.Razorpay) {
        const rzp = new window.Razorpay({
          key: res.key_id,
          subscription_id: res.subscription_id,
          name: 'Dristik AI',
          description: `${res.plan_name} (monthly)`,
          handler: (resp: { razorpay_payment_id: string; razorpay_signature: string }) => {
            verifySubMutation.mutate({
              subscription_id: res.subscription_id,
              razorpay_payment_id: resp.razorpay_payment_id,
              razorpay_signature: resp.razorpay_signature,
            });
          },
        });
        rzp.open();
      } else if (res.short_url) {
        setSubNotice(`Razorpay subscription created (${res.subscription_id}). Complete authorisation at ${res.short_url}`);
      } else {
        setSubNotice(`Razorpay subscription created (${res.subscription_id}) for ${res.plan_name} — ₹${res.total_amount_inr.toLocaleString()}/mo.`);
      }
    },
  });

  const cancelSubMutation = useMutation({
    mutationFn: (subscriptionId: string) =>
      api.post(`/payments/subscriptions/${encodeURIComponent(subscriptionId)}/cancel`, { cancel_at_cycle_end: true }),
    onSuccess: () => {
      setSubNotice('Subscription will cancel at the end of the current billing cycle.');
      void qc.invalidateQueries({ queryKey: ['billing', 'subscriptions'] });
      void qc.invalidateQueries({ queryKey: ['payments', 'usage'] });
    },
  });

  const historyQuery = useQuery({
    queryKey: ['billing', 'history'],
    queryFn: () => api.get<BillingHistoryResponse>('/payments/history'),
    enabled: tab === 'overview',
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

  const checkout = useCheckout();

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

      {checkout.data ? (
        <div role="status" className="rounded-card border border-line-subtle bg-surface px-4 py-2.5 text-[12px] text-ink-primary">
          {checkout.data.message}
        </div>
      ) : null}
      {checkout.error ? <ErrorState error={checkout.error} /> : null}

      {tab === 'overview' ? (
        balanceQuery.isLoading ? (
          <LoadingSkeleton rows={3} />
        ) : balanceQuery.error ? (
          <ErrorState error={balanceQuery.error} onRetry={() => void balanceQuery.refetch()} />
        ) : (
          <div className="space-y-5">
            <PlanUsage />
            <div className="rounded-card border border-line-subtle bg-surface p-6">
              <div className="text-[12px] font-medium text-ink-muted">
                Available Audit Credits
              </div>
              <div className="mt-2 tabular-nums font-mono text-[32px] font-semibold text-ink-primary">
                {balanceQuery.data?.credit_balance ?? balanceQuery.data?.credits ?? balanceQuery.data?.balance ?? 'Not provided'}
              </div>
              <p className="mt-2 text-[12px] text-ink-muted">Buy more credits under Plans &amp; Tiers. One-off purchases never renew automatically.</p>
            </div>

            <div className="rounded-card border border-line-subtle bg-surface p-5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="text-[14px] font-semibold text-ink-primary">Recurring Subscription (Razorpay)</h2>
                  <p className="text-[12px] text-ink-muted">Auto-renewing monthly monitoring plans billed via Razorpay.</p>
                </div>
              </div>
              {subscriptionsQuery.data?.active ? (
                <div className="mt-3 flex flex-wrap items-center justify-between gap-3 rounded-control border border-line-subtle bg-elevated p-3 text-[13px]">
                  <div>
                    <div className="font-medium text-ink-primary">
                      {subscriptionsQuery.data.active.plan_name} ·{' '}
                      <span className="capitalize text-status-ok">{subscriptionsQuery.data.active.status}</span>
                    </div>
                    <div className="text-[12px] text-ink-muted">
                      ₹{subscriptionsQuery.data.active.amount_inr.toLocaleString()}/mo
                      {subscriptionsQuery.data.active.current_end
                        ? ` · renews ${new Date(subscriptionsQuery.data.active.current_end * 1000).toLocaleDateString()}`
                        : ''}
                      {subscriptionsQuery.data.active.cancel_at_cycle_end ? ' · cancelling at cycle end' : ''}
                    </div>
                  </div>
                  {!subscriptionsQuery.data.active.cancel_at_cycle_end ? (
                    <button
                      type="button"
                      disabled={cancelSubMutation.isPending}
                      onClick={() => cancelSubMutation.mutate(subscriptionsQuery.data!.active!.subscription_id)}
                      className="rounded-control border border-line-subtle px-3 py-1.5 text-[12px] text-ink-secondary hover:text-status-failed disabled:opacity-50"
                    >
                      {cancelSubMutation.isPending ? 'Cancelling…' : 'Cancel at cycle end'}
                    </button>
                  ) : null}
                </div>
              ) : (
                <div className="mt-3 flex flex-wrap items-center gap-2">
                  <select
                    aria-label="Monitoring subscription plan"
                    value={selectedSubPlan}
                    onChange={(e) => setSelectedSubPlan(e.target.value)}
                    className="rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 text-[13px] text-ink-primary"
                  >
                    <option value="monitoring-starter">Sentinel Radar (₹1,499/mo)</option>
                    <option value="monthly_pulse">AI Citation Monitoring (₹3,999/mo)</option>
                    <option value="monitoring-growth">Intelligence Radar (₹7,999/mo)</option>
                    <option value="monitoring-agency">Agency Multi-Domain Guard (₹14,999/mo)</option>
                    <option value="monitoring-enterprise">Enterprise Monitoring (₹24,999/mo)</option>
                  </select>
                  <button
                    type="button"
                    disabled={startSubMutation.isPending}
                    onClick={() => startSubMutation.mutate(selectedSubPlan)}
                    className="rounded-control bg-accent px-3 py-1.5 text-[13px] font-medium text-white hover:bg-accent-hover disabled:opacity-50"
                  >
                    {startSubMutation.isPending ? 'Starting…' : 'Subscribe with Razorpay'}
                  </button>
                </div>
              )}
              {subNotice ? <p className="mt-2 text-[12px] text-status-ok">{subNotice}</p> : null}
              {startSubMutation.error ? <div className="mt-2"><ErrorState error={startSubMutation.error} /></div> : null}
              {verifySubMutation.error ? (
                <p role="alert" className="mt-2 text-[12px] text-status-failed">
                  Your payment went through but could not be confirmed yet. Do not pay again: refresh in a few minutes.
                </p>
              ) : null}
              {cancelSubMutation.error ? <div className="mt-2"><ErrorState error={cancelSubMutation.error} /></div> : null}
            </div>

            <div className="rounded-card border border-line-subtle bg-surface p-5">
              <h2 className="text-[14px] font-semibold text-ink-primary">Billing &amp; Credit History</h2>
              {historyQuery.isLoading ? (
                <div className="mt-3"><LoadingSkeleton rows={3} /></div>
              ) : historyQuery.error ? (
                <div className="mt-3">
                  <ErrorState error={historyQuery.error} onRetry={() => void historyQuery.refetch()} />
                </div>
              ) : (
                <div className="mt-4 space-y-5">
                  <div>
                    <h3 className="text-[12px] font-medium text-ink-muted">Orders &amp; Invoices</h3>
                    {(historyQuery.data?.orders ?? []).length === 0 ? (
                      <p className="mt-2 text-[12px] text-ink-muted">No orders recorded yet.</p>
                    ) : (
                      <div className="mt-2 overflow-x-auto">
                        <table className="w-full text-left text-[12px]">
                          <thead className="border-b border-line-subtle text-ink-muted">
                            <tr>
                              <th className="py-2 pr-3 font-medium">Order ID</th>
                              <th className="py-2 pr-3 font-medium">Plan</th>
                              <th className="py-2 pr-3 font-medium">Amount</th>
                              <th className="py-2 pr-3 font-medium">Status</th>
                              <th className="py-2 font-medium">Date</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-line-subtle text-ink-primary">
                            {(historyQuery.data?.orders ?? []).map((order) => (
                              <tr key={order.order_id}>
                                <td className="py-2 pr-3 font-mono text-[11px]">{order.order_id}</td>
                                <td className="py-2 pr-3">{order.plan_name}</td>
                                <td className="py-2 pr-3 font-mono">₹{order.amount_inr.toLocaleString()}</td>
                                <td className="py-2 pr-3 uppercase font-mono text-[11px]">{order.status}</td>
                                <td className="py-2 text-ink-muted">
                                  {order.created_at ? new Date(order.created_at * 1000).toLocaleDateString() : '—'}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>

                  <div>
                    <h3 className="text-[12px] font-medium text-ink-muted">Credit Transactions</h3>
                    {(historyQuery.data?.credit_transactions ?? []).length === 0 ? (
                      <p className="mt-2 text-[12px] text-ink-muted">No credit transactions recorded yet.</p>
                    ) : (
                      <div className="mt-2 overflow-x-auto">
                        <table className="w-full text-left text-[12px]">
                          <thead className="border-b border-line-subtle text-ink-muted">
                            <tr>
                              <th className="py-2 pr-3 font-medium">Type</th>
                              <th className="py-2 pr-3 font-medium">Delta</th>
                              <th className="py-2 pr-3 font-medium">Balance After</th>
                              <th className="py-2 pr-3 font-medium">Note</th>
                              <th className="py-2 font-medium">Date</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-line-subtle text-ink-primary">
                            {(historyQuery.data?.credit_transactions ?? []).map((tx, idx) => (
                              <tr key={tx.entry_id ?? idx}>
                                <td className="py-2 pr-3 font-mono text-[11px]">{tx.entry_type ?? '—'}</td>
                                <td className="py-2 pr-3 font-mono">
                                  {typeof tx.delta_credits === 'number' ? (tx.delta_credits > 0 ? `+${tx.delta_credits}` : String(tx.delta_credits)) : '—'}
                                </td>
                                <td className="py-2 pr-3 font-mono">{tx.balance_after ?? '—'}</td>
                                <td className="py-2 pr-3 text-ink-secondary">{tx.note ?? '—'}</td>
                                <td className="py-2 text-ink-muted">
                                  {tx.created_at ? new Date(tx.created_at * 1000).toLocaleDateString() : '—'}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>
                </div>
              )}
            </div>
          </div>
        )
      ) : tab === 'plans' ? (
        plansQuery.isLoading ? (
          <LoadingSkeleton rows={4} />
        ) : plansQuery.error ? (
          <ErrorState error={plansQuery.error} onRetry={() => void plansQuery.refetch()} />
        ) : (
          <PlansCatalog
            data={plansQuery.data ?? {}}
            onBuy={(planId) => checkout.mutate(planId)}
            buying={checkout.isPending ? checkout.variables : undefined}
          />
        )
      ) : tab === 'addons' ? (
        addonsQuery.isLoading ? (
          <LoadingSkeleton rows={4} />
        ) : addonsQuery.error ? (
          <ErrorState error={addonsQuery.error} onRetry={() => void addonsQuery.refetch()} />
        ) : (
          <div className="space-y-4">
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
                    disabled={checkout.isPending}
                    onClick={() => checkout.mutate(sku.id)}
                    className="mt-4 w-full rounded-control bg-accent px-3 py-2 text-[12px] font-medium text-white hover:bg-accent-hover disabled:opacity-50"
                  >
                    {checkout.isPending && checkout.variables === sku.id
                      ? 'Processing…'
                      : sku.billing_cycle === 'monthly'
                        ? 'Buy one month (no auto-renewal)'
                        : 'Purchase Execution Pack'}
                  </button>
                </div>
              ))}
            </div>
          </div>
        )
      ) : (
        <InvoiceForm />
      )}
      <ScopedToolsPanel
        title="Payment Tiers & Verification Operations"
        description="Inspect pricing tiers, verify payments, and grant admin credits (staff only)."
        prefixes={['/payments/']}
        scope="workspace"
      />
    </div>
  );
}

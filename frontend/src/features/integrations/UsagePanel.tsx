import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Download, Trash2 } from 'lucide-react';
import { integrationsApi, type BudgetInput, type UsageBudget } from '@/api/integrations';
import { API_BASE } from '@/api/client';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { cn } from '@/lib/cn';

const METRIC_LABEL = { calls: 'calls', credits: 'credits', usd: 'USD' } as const;
const STATE_TONE = { OK: 'bg-accent', WARNING: 'bg-status-degraded', EXCEEDED: 'bg-status-failed' } as const;

function fmt(metric: 'calls' | 'credits' | 'usd', v: number) {
  return metric === 'usd' ? `$${v.toFixed(2)}` : Math.round(v).toLocaleString();
}

function BudgetRow({ budget, onDelete }: { budget: UsageBudget; onDelete: () => void }) {
  return (
    <li className="py-2.5">
      <div className="flex items-center justify-between text-[13px]">
        <span className="font-medium text-ink-primary">
          {budget.provider === '*' ? 'All providers' : budget.provider} · per {budget.period}
          <span className="ml-2 text-[11px] font-normal text-ink-muted">
            {budget.enforcement === 'block' ? 'blocks calls over the limit' : `warns at ${budget.warn_at_pct}%`}
            {budget.in_flight_calls ? ` · ${budget.in_flight_calls} in flight` : ''}
          </span>
        </span>
        <button type="button" aria-label="Delete budget" onClick={onDelete} className="rounded-control border border-line-subtle px-2 py-1 text-ink-muted hover:bg-elevated">
          <Trash2 className="h-3 w-3" />
        </button>
      </div>
      {budget.metrics.map((m) => (
        <div key={m.metric} className="mt-1.5 flex items-center gap-2 text-[12px]">
          <span className="w-16 text-ink-muted">{METRIC_LABEL[m.metric]}</span>
          <div className="h-2 flex-1 overflow-hidden rounded-full bg-elevated">
            <div className={cn('h-full rounded-full', STATE_TONE[m.state])} style={{ width: `${Math.min(100, m.used_pct ?? 0)}%` }} />
          </div>
          <span className="w-36 text-right">
            {fmt(m.metric, m.spent)} / {fmt(m.metric, m.limit)}
          </span>
        </div>
      ))}
    </li>
  );
}

function BudgetForm({ providers, onSave, pending }: { providers: string[]; onSave: (b: BudgetInput) => void; pending: boolean }) {
  const [provider, setProvider] = useState('*');
  const [period, setPeriod] = useState<'day' | 'month'>('month');
  const [metric, setMetric] = useState<'calls' | 'credits' | 'usd'>('credits');
  const [limit, setLimit] = useState('');
  const [enforcement, setEnforcement] = useState<'block' | 'warn'>('block');
  const value = Number(limit);
  return (
    <form
      className="flex flex-wrap items-end gap-2 text-[12px]"
      onSubmit={(e) => {
        e.preventDefault();
        if (!(value >= 0) || limit === '') return;
        onSave({ provider, period, enforcement, [`limit_${metric}`]: value });
        setLimit('');
      }}
    >
      <label className="flex flex-col gap-0.5">
        Provider
        <select value={provider} onChange={(e) => setProvider(e.target.value)} className="rounded-control border border-line-subtle bg-surface px-2 py-1">
          <option value="*">All providers</option>
          {providers.map((p) => (
            <option key={p} value={p}>{p}</option>
          ))}
        </select>
      </label>
      <label className="flex flex-col gap-0.5">
        Period
        <select value={period} onChange={(e) => setPeriod(e.target.value as 'day' | 'month')} className="rounded-control border border-line-subtle bg-surface px-2 py-1">
          <option value="day">Day</option>
          <option value="month">Month</option>
        </select>
      </label>
      <label className="flex flex-col gap-0.5">
        Limit
        <span className="flex gap-1">
          <input type="number" min={0} step="any" value={limit} onChange={(e) => setLimit(e.target.value)} aria-label="Limit" className="w-24 rounded-control border border-line-subtle bg-surface px-2 py-1" />
          <select value={metric} onChange={(e) => setMetric(e.target.value as 'calls' | 'credits' | 'usd')} aria-label="Limit unit" className="rounded-control border border-line-subtle bg-surface px-2 py-1">
            <option value="credits">credits</option>
            <option value="calls">calls</option>
            <option value="usd">USD (provider-reported)</option>
          </select>
        </span>
      </label>
      <label className="flex flex-col gap-0.5">
        When reached
        <select value={enforcement} onChange={(e) => setEnforcement(e.target.value as 'block' | 'warn')} className="rounded-control border border-line-subtle bg-surface px-2 py-1">
          <option value="block">Block calls</option>
          <option value="warn">Warn only</option>
        </select>
      </label>
      <button type="submit" disabled={pending || limit === ''} className="rounded-control bg-accent px-3 py-1.5 font-medium text-white hover:bg-accent-hover disabled:opacity-50">
        Save budget
      </button>
    </form>
  );
}

export function UsagePanel() {
  const qc = useQueryClient();
  const usageQuery = useQuery({ queryKey: ['integrations', 'usage'], queryFn: () => integrationsApi.usage(30), retry: false });
  const invalidate = () => void qc.invalidateQueries({ queryKey: ['integrations', 'usage'] });
  const save = useMutation({ mutationFn: integrationsApi.saveBudget, onSuccess: invalidate });
  const remove = useMutation({ mutationFn: integrationsApi.deleteBudget, onSuccess: invalidate });
  if (usageQuery.isLoading) return <LoadingSkeleton rows={3} />;
  if (usageQuery.error) return <ErrorState error={usageQuery.error} onRetry={() => void usageQuery.refetch()} />;
  const data = usageQuery.data!;
  const providers = Array.from(new Set(data.items.map((i) => i.provider).filter((p) => p !== 'refund'))).sort();

  return (
    <div className="space-y-4">
      <section aria-label="Budgets" className="rounded-card border border-line-subtle bg-surface p-4">
        <h2 className="text-[14px] font-semibold text-ink-primary">Budgets</h2>
        <p className="mb-2 text-[12px] text-ink-muted">
          Limits apply to calls on Dristik keys and on your own keys. Calls in flight count against the budget until they finish, so parallel jobs cannot overrun it.
        </p>
        {data.budgets?.length ? (
          <ul className="mb-3 divide-y divide-line-subtle">
            {data.budgets.map((b) => (
              <BudgetRow key={b.budget_id} budget={b} onDelete={() => remove.mutate(b.budget_id)} />
            ))}
          </ul>
        ) : (
          <p className="mb-3 text-[12px] text-ink-secondary">No budgets set. Provider calls are limited only by your credit balance.</p>
        )}
        <BudgetForm providers={providers} onSave={(b) => save.mutate(b)} pending={save.isPending} />
        {save.error ? <ErrorState error={save.error} /> : null}
        {remove.error ? <ErrorState error={remove.error} /> : null}
      </section>

      {data.items.length === 0 ? (
        <EmptyState title="No provider usage yet" description="Calls made through connected providers in the last 30 days appear here." />
      ) : (
        <section aria-label="Usage" className="space-y-2">
          <div className="flex items-center justify-between">
            <p className="text-[13px] text-ink-secondary">
              Last {data.days} days · <span className="font-medium text-ink-primary">{data.total_credits}</span> credits spent on Dristik keys
              {data.total_cost_usd !== null && data.total_cost_usd !== undefined ? (
                <>
                  {' '}· <span className="font-medium text-ink-primary">${data.total_cost_usd.toFixed(4)}</span> provider-reported cost
                </>
              ) : null}
              . Your own keys are never charged credits.
            </p>
            <a
              href={`${API_BASE}/integrations/usage/ledger?format=csv&days=${data.days}&limit=1000`}
              className="inline-flex items-center gap-1 rounded-control border border-line-subtle px-2 py-1 text-[12px] hover:bg-elevated"
            >
              <Download className="h-3 w-3" /> Ledger CSV
            </a>
          </div>
          <div className="overflow-x-auto rounded-card border border-line-subtle bg-surface">
            <table className="w-full text-[12px]">
              <thead className="bg-elevated text-left text-ink-muted">
                <tr>
                  <th className="px-3 py-2 font-medium">Provider</th>
                  <th className="px-3 py-2 font-medium">Key</th>
                  <th className="px-3 py-2 font-medium">Result</th>
                  <th className="px-3 py-2 text-right font-medium">Calls</th>
                  <th className="px-3 py-2 text-right font-medium">Credits</th>
                  <th className="px-3 py-2 text-right font-medium">Cost (USD)</th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((row) => (
                  <tr key={`${row.provider}-${row.mode}-${row.status}`} className="border-t border-line-subtle">
                    <td className="px-3 py-2 text-ink-primary">{row.provider}</td>
                    <td className="px-3 py-2 text-ink-secondary">{row.mode === 'builtin' ? 'Dristik key' : row.mode === 'byok' ? 'Own key' : row.mode}</td>
                    <td className="px-3 py-2 text-ink-secondary">{row.status.replace(/_/g, ' ').toLowerCase()}</td>
                    <td className="px-3 py-2 text-right font-mono">{row.calls}</td>
                    <td className="px-3 py-2 text-right font-mono">{row.credits}</td>
                    <td className="px-3 py-2 text-right font-mono" title={row.priced_calls ? `${row.priced_calls} of ${row.calls} calls priced` : 'Provider did not report cost'}>
                      {row.cost_usd === null || row.cost_usd === undefined ? '—' : `$${row.cost_usd.toFixed(4)}`}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {data.cost_note ? <p className="text-[11px] text-ink-muted">{data.cost_note}</p> : null}
        </section>
      )}
    </div>
  );
}

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { vi } from 'vitest';

const { put } = vi.hoisted(() => ({ put: vi.fn(async () => ({ budgets: [] })) }));

vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  const get = vi.fn(async () => ({
    org_id: 'o', days: 30, total_credits: 4, total_cost_usd: 0.0021, cost_note: 'USD is summed only over priced calls.',
    items: [{ provider: 'dataforseo', mode: 'builtin', status: 'OK', calls: 2, units: 2, credits: 4, cost_usd: 0.0021, priced_calls: 1 }],
    budgets: [{ budget_id: 'bud_1', provider: 'dataforseo', period: 'month', limit_calls: null, limit_credits: 5, limit_usd: null, enforcement: 'block', warn_at_pct: 80, period_start: '', in_flight_calls: 1,
      metrics: [{ metric: 'credits', spent: 4, limit: 5, used_pct: 80, state: 'WARNING' }] }],
  }));
  return { ...actual, api: { ...actual.api, get, put, delete: vi.fn() } };
});

import { UsagePanel } from './UsagePanel';

test('shows budget progress, provider-reported cost and saves a new budget', async () => {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <UsagePanel />
    </QueryClientProvider>,
  );
  expect(await screen.findByText('4 / 5')).toBeInTheDocument();
  expect(screen.getByText(/1 in flight/)).toBeInTheDocument();
  expect(screen.getAllByText('$0.0021').length).toBeGreaterThan(0);
  fireEvent.change(screen.getByLabelText('Limit'), { target: { value: '10' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save budget' }));
  await waitFor(() => expect(put).toHaveBeenCalledWith('/integrations/usage/budgets', { provider: '*', period: 'month', enforcement: 'block', limit_credits: 10 }));
});

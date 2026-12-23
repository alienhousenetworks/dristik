import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { vi } from 'vitest';

vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return {
    ...actual,
    api: {
      ...actual.api,
      get: vi.fn(async () => ({
        plan: { plan_id: 'monthly_pulse', name: 'AI Citation Monitoring', source: 'monitoring_order' },
        limits: {},
        enforced: true,
        month_start: '2026-12-01T00:00:00+00:00',
        cost_per_check: { usd: 0.02, basis: 'default', samples: 0 },
        meters: [
          { key: 'checks', label: 'AI checks this month', used: 600, limit: 640, remaining: 40, used_pct: 93.8, state: 'warning' },
          { key: 'llm_budget', label: 'AI budget this month (USD)', used: 15.2, limit: 15, remaining: 0, used_pct: 101.3, state: 'exceeded' },
        ],
      })),
    },
  };
});

import { PlanUsage } from './PlanUsage';

test('shows used, limit and what is left for each meter', async () => {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <PlanUsage />
    </QueryClientProvider>,
  );
  expect(await screen.findByText('600 of 640 · 40 left')).toBeInTheDocument();
  expect(screen.getByText('$15.20 of $15.00 · $0.00 left')).toBeInTheDocument();
  expect(screen.getByRole('progressbar', { name: 'AI budget this month (USD)' })).toHaveAttribute('aria-valuenow', '100');
});

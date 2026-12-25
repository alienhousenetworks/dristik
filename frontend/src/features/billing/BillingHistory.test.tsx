import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { BillingWorkspacePage } from './BillingWorkspacePage';

const createdAt = Date.UTC(2026, 5, 15, 12) / 1000;
vi.mock('@/api/client', async (original) => ({
  ...(await original<typeof import('@/api/client')>()),
  api: {
    get: vi.fn(async (path: string) => {
      if (path === '/payments/credits/balance') return { credit_balance: 40 };
      if (path === '/payments/history') {
        return { org_id: 'o', credit_balance: 40, orders: [], credit_transactions: [
          { entry_id: 'l1', entry_type: 'AUDIT_DEBIT', delta_credits: -60, balance_after: 40, reference_id: 'an_1', note: 'Audit', created_at: createdAt },
        ] };
      }
      return {};
    }),
  },
}));
vi.mock('./PlanUsage', () => ({ PlanUsage: () => null }));
vi.mock('@/features/explore/ScopedToolsPanel', () => ({ ScopedToolsPanel: () => null }));

const page = (tab: 'overview' | 'plans' | 'invoices') => (
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <MemoryRouter><BillingWorkspacePage initialTab={tab} /></MemoryRouter>
  </QueryClientProvider>
);

it('shows the ledger amount and date as the API stores them', async () => {
  render(page('overview'));
  expect(await screen.findByText('-60')).toBeInTheDocument();
  expect(screen.getByText(new Date(createdAt * 1000).toLocaleDateString())).toBeInTheDocument();
});

it('follows the route when moving between billing pages', () => {
  const view = render(page('plans'));
  view.rerender(page('invoices'));
  expect(screen.getByRole('tab', { name: 'On-Demand GST Invoice' })).toHaveAttribute('aria-selected', 'true');
});

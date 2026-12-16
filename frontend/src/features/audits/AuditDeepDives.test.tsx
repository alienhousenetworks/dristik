import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { vi } from 'vitest';

const { get, post } = vi.hoisted(() => ({
  get: vi.fn(async () => [
    { path_id: 'p1', user_problem: '', search_query: 'acme pricing', intent_type: 'Transactional', matched_page_url: null, status: 'HEALTHY', revenue_risk: 'LOW' },
    { path_id: 'p2', user_problem: '', search_query: 'acme vs rival', intent_type: 'Comparison', matched_page_url: null, status: 'BROKEN_NO_PAGE', revenue_risk: 'HIGH' },
  ]),
  post: vi.fn(),
}));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return { ...actual, api: { ...actual.api, get, post } };
});

import { ApiError } from '@/api/client';
import { BuyerJourneys, CompetitorBakeoff } from './AuditDeepDives';

const wrap = (ui: React.ReactNode) => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>);

test('lists broken buyer journeys first with a plain reason', async () => {
  wrap(<BuyerJourneys analysisId="a1" />);
  expect(await screen.findByText('1 of 2 likely searches end without an answer or a next step.')).toBeInTheDocument();
  const items = screen.getAllByRole('listitem');
  expect(items[0]).toHaveTextContent('acme vs rival');
  expect(items[0]).toHaveTextContent('No page answers this');
});

test('head-to-head explains the plan requirement on 403', async () => {
  post.mockRejectedValueOnce(new ApiError({ status: 403, endpoint: '/x', detail: 'ENTITLEMENT_REQUIRED', requestId: null }));
  wrap(<CompetitorBakeoff analysisId="a1" />);
  fireEvent.change(screen.getByLabelText('Competitor'), { target: { value: 'rival.com' } });
  fireEvent.click(screen.getByRole('button', { name: 'Compare' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/analyses/a1/competitor-bakeoff', { competitor_url: 'rival.com' }));
  expect(await screen.findByText('Head-to-head comparisons are part of paid plans.')).toBeInTheDocument();
});

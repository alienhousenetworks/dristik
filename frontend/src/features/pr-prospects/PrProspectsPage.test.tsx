import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';

const project = { project_id: 'prj_1', name: 'Acme', primary_domain: 'acme.io', markets: [], competitors: [], domains: [] };
const payload = {
  status: 'DERIVED', reason: null, campaign_analysis_id: 'an_1', score_method: 'score = 3 × AI answers.',
  sources: { ai_overview: { status: 'OBSERVED' }, backlink_gap: { status: 'NOT_REQUESTED', reason: 'uses credits' } },
  prospects: [
    { domain: 'g2.com', ai_citations: 2, competitor_links: 0, score: 6, sources: ['ai_overview'], channel: false, on_campaign_board: false, evidence: [{ source: 'ai_overview', detail: 'Cited for “best crm” where you are not', url: 'https://g2.com/crm' }] },
    { domain: 'reddit.com', ai_citations: 1, competitor_links: 0, score: 3, sources: ['ai_overview'], channel: true, on_campaign_board: false, evidence: [] },
  ],
};
const { post } = vi.hoisted(() => ({ post: vi.fn(async () => ({ analysis_id: 'an_1', created: [{}], skipped: [] })) }));
vi.mock('@/stores/projectStore', () => ({ useActiveProject: () => ({ project, isLoading: false }) }));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return { ...actual, api: { ...actual.api, get: vi.fn(async () => payload), post } };
});

import { PrProspectsPage } from './PrProspectsPage';

test('lists prospects with evidence, hides platforms by default, adds selection to campaign', async () => {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter><PrProspectsPage /></MemoryRouter>
    </QueryClientProvider>,
  );
  expect(await screen.findByText('g2.com')).toBeInTheDocument();
  expect(screen.queryByText('reddit.com')).not.toBeInTheDocument();
  fireEvent.click(screen.getByLabelText('Select g2.com'));
  fireEvent.click(screen.getByRole('button', { name: /Add 1 to campaign/ }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/projects/prj_1/pr/prospects/add', { prospects: [{ domain: 'g2.com', url: 'https://g2.com/crm', detail: 'Cited for “best crm” where you are not', score: 6, sources: ['ai_overview'] }] }));
  expect(await screen.findByText(/Added 1 to the campaign board/)).toBeInTheDocument();
});

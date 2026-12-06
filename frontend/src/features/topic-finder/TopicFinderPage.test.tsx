import { fireEvent, render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';

const project = { project_id: 'prj_1', name: 'Acme', primary_domain: 'acme.io', markets: [], competitors: [], domains: [] };
const payload = {
  seed: 'compost', status: 'ESTIMATED', reason: null,
  subtopics: [
    { name: 'compost bin', pillar: 'compost', keyword_count: 2, total_volume: 5900, avg_difficulty: 30, intent: 'commercial', efficiency: 190.3, keywords: ['compost bin'], questions: [], covered_by: { url: 'https://acme.io/bins', title: 'Bins', match: 0.8 } },
    { name: 'how to compost at home', pillar: 'compost', keyword_count: 2, total_volume: 3100, avg_difficulty: 18, intent: null, efficiency: 163.2, keywords: ['how to compost at home'], questions: ['how to compost at home'], covered_by: null },
  ],
  questions: { how: [{ question: 'how to compost at home', search_volume: 2400, keyword_difficulty: 20 }] },
  serp: { status: 'OBSERVED', reason: null, headlines: [{ position: 1, title: 'Composting 101', url: 'https://x.com/c', domain: 'x.com' }], people_also_ask: ['Is composting worth it?'], related_searches: [], fetched_at: null },
  counts: { keywords: 6, subtopics: 2, questions: 1, covered: 1, pages_considered: 10 }, method: 'Lexical clustering.', crawl_audit: 'a1',
};
vi.mock('@/stores/projectStore', () => ({ useActiveProject: () => ({ project, isLoading: false, marketCountry: null }) }));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return { ...actual, api: { ...actual.api, post: vi.fn(async () => payload) } };
});

import { TopicFinderPage } from './TopicFinderPage';

test('shows subtopics with coverage, PAA and headlines; filters to gaps', async () => {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={['/content/topics?q=compost']}><TopicFinderPage /></MemoryRouter>
    </QueryClientProvider>,
  );
  expect(await screen.findByRole('heading', { name: 'compost bin' })).toBeInTheDocument();
  expect(screen.getByText('Is composting worth it?')).toBeInTheDocument();
  expect(screen.getByText(/Composting 101/)).toBeInTheDocument();
  fireEvent.click(screen.getByLabelText('Only uncovered'));
  expect(screen.queryByRole('heading', { name: 'compost bin' })).not.toBeInTheDocument();
  expect(screen.getByRole('link', { name: 'Write about this →' })).toHaveAttribute('href', '/content/studio?keyword=how%20to%20compost%20at%20home');
});

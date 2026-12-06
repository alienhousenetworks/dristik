import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';

const project = {
  project_id: 'prj_1', org_id: 'org_1', name: 'Acme', primary_domain: 'acme.io', status: 'ACTIVE', is_default: true,
  site_type: '', created_at: '', updated_at: '', archived_at: null, domains: [], markets: [], brand: null,
  competitors: [{ competitor_id: 'c1', hostname: 'rival.com', name: 'Rival', source: 'manual', status: 'ACTIVE', created_at: '' }],
};

const responses: Record<string, unknown> = {
  'choice-share': {
    status: 'DERIVED', reason: null, answers: 3, engines: ['ChatGPT', 'Perplexity'], audit: { analysis_id: 'run_1', completed_at: '2026-12-05T10:00:00Z' },
    rows: [
      { hostname: 'rival.com', name: 'Rival', is_self: false, answers_present: 2, answers_cited: 1, answers_named: 2, named_first: 1, presence_rate_pct: 66.7, citation_rate_pct: 33.3, choice_share_pct: 66.7 },
      { hostname: 'acme.io', name: 'Acme', is_self: true, answers_present: 1, answers_cited: 1, answers_named: 1, named_first: 1, presence_rate_pct: 33.3, citation_rate_pct: 33.3, choice_share_pct: 33.3 },
    ],
    by_engine: [{ key: 'ChatGPT', answers: 2, presence_pct: { 'rival.com': 100, 'acme.io': 0 } }],
    by_category: [], cited_elsewhere: [], method: 'Re-computed from stored answers.',
  },
  battlecards: { status: 'NOT_MEASURED', reason: 'No completed audit yet.', battlecards: [], responses_analyzed: 0 },
  suggestions: { status: 'DERIVED', reason: null, note: 'Suggestions are unconfirmed.', suggestions: [{ hostname: 'newcomer.com', evidence: 'Cited in 2 of 3 live AI answers', answers: 2 }] },
};

vi.mock('@/stores/projectStore', () => ({
  useActiveProject: () => ({ project, projects: [project], isLoading: false, error: null, marketCountry: null }),
}));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  const get = vi.fn(async (path: string) => responses[path.split('/').pop() as string]);
  return { ...actual, api: { ...actual.api, get, post: vi.fn(), put: vi.fn() } };
});

import { CompetitorsWorkspacePage } from './CompetitorsWorkspacePage';

test('renders choice share, evidence-backed suggestions and honest battlecard state', async () => {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <CompetitorsWorkspacePage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  expect(await screen.findByText('2/3')).toBeInTheDocument();
  expect(screen.getAllByText('66.7%').length).toBeGreaterThan(0);
  expect(screen.getByText('You')).toBeInTheDocument();
  expect(await screen.findByText('Cited in 2 of 3 live AI answers')).toBeInTheDocument();
  expect(await screen.findByText('No completed audit yet.')).toBeInTheDocument();
});

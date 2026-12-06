import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';

const project = { project_id: 'prj_1', name: 'Acme', primary_domain: 'acme.io', markets: [], competitors: [], domains: [] };
const now = new Date().toISOString();
const payload = {
  status: 'OBSERVED', reason: null, days: 30, competitors: ['rival.com'],
  ai_overviews: {
    summary: { tracked: 3, checked: 3, with_ai_overview: 2, cited: 1, mentioned: 1, presence_rate: 66.7, citation_rate: 50 },
    top_cited_domains: [{ domain: 'rival.com', answers: 2, is_you: false, competitor: 'rival.com' }],
    competitor_citations: { 'rival.com': 2 },
    rows: [
      { keyword: 'best crm', country: 'US', checked: true, checked_at: now, present: true, cited: true, mentioned: true, your_urls: ['https://acme.io/crm'], competitors_cited: ['rival.com'], organic_position: 3, sources: [{ domain: 'acme.io', url: 'https://acme.io/crm', title: 'Acme CRM' }], excerpt: 'Acme is a popular CRM' },
      { keyword: 'crm demo', country: 'US', checked: false },
    ],
    opportunities: [{ keyword: 'crm pricing', country: 'US', organic_position: 6, competitors_cited: ['rival.com'], why: 'You rank on page one but are not cited in the AI Overview.' }],
    source: 'AI Overview block',
  },
  ai_mode: { summary: { checked: 0, answered: 0, cited: 0, mentioned: 0, citation_rate: null }, top_cited_domains: [], competitor_citations: {}, rows: [], source: 'AI Mode', max_per_check: 25 },
  evidence: { class: 'OBSERVED', note: 'AI answers vary.' },
};
const { post } = vi.hoisted(() => ({ post: vi.fn(async () => ({ checked: [], blocked: null })) }));
vi.mock('@/stores/projectStore', () => ({ useActiveProject: () => ({ project, isLoading: false }) }));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return { ...actual, api: { ...actual.api, get: vi.fn(async () => payload), post } };
});

import { AiSearchPage } from './AiSearchPage';

test('shows AI Overview citations, opportunities and evidence, and runs AI Mode checks', async () => {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter><AiSearchPage /></MemoryRouter>
    </QueryClientProvider>,
  );
  expect(await screen.findByText('2 / 3')).toBeInTheDocument();
  expect(screen.getByText('not checked')).toBeInTheDocument();
  expect(screen.getByText(/Citation opportunities \(1\)/)).toBeInTheDocument();
  fireEvent.click(screen.getByText('best crm'));
  expect(screen.getByText(/Acme is a popular CRM/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole('tab', { name: 'AI Mode' }));
  fireEvent.click(screen.getByRole('button', { name: /Check tracked keywords/ }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/projects/prj_1/ai-search/ai-mode', { keywords: [] }));
});

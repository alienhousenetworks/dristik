import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';

const project = { project_id: 'prj_1', name: 'Acme', primary_domain: 'acme.io', markets: [], competitors: [], domains: [] };
const report = {
  status: 'ESTIMATED', reason: null, terms: ['Acme'],
  checks: [{ check_id: 'c1', status: 'COMPLETED', reason: null, found: 2, new: 2, checked_at: '2026-12-05T00:00:00Z', terms: '["Acme"]' }],
  summary: {
    period_days: 30, mentions_in_period: 2, new_in_period: 2, total_stored: 2, by_page_type: { news: 1, 'message-boards': 1 },
    sentiment: { positive: 1, neutral: 0, negative: 1, with_estimate: 2, without_estimate: 0 },
    top_sources: [{ domain: 'news.example.com', mentions: 1, domain_rank: 600 }], weekly: [{ week: '2026-11-30', mentions: 2 }],
  },
  mentions: [{ url: 'https://news.example.com/a', term: 'Acme', domain: 'news.example.com', title: 'Acme raises Series B', snippet: null, author: null, page_types: ['news'], published_at: '2026-12-01 10:00', domain_rank: 600, sentiment: 'positive', sentiment_scores: null, first_seen_at: '2026-12-05T00:00:00Z' }],
  evidence: { class: 'ESTIMATED_THIRD_PARTY', source: 'x', note: 'Sentiment is the provider estimate.' },
};
const { post, get } = vi.hoisted(() => ({ post: vi.fn(async () => ({ status: 'COMPLETED', found: 2, new: 0 })), get: vi.fn() }));
vi.mock('@/stores/projectStore', () => ({ useActiveProject: () => ({ project, isLoading: false }) }));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return { ...actual, api: { ...actual.api, get, post } };
});

import { MediaMonitoringPage } from './MediaMonitoringPage';

test('shows mentions with provider sentiment, filters by sentiment, runs a check', async () => {
  get.mockResolvedValue(report);
  render(<QueryClientProvider client={new QueryClient()}><MemoryRouter><MediaMonitoringPage /></MemoryRouter></QueryClientProvider>);
  expect(await screen.findByText('Acme raises Series B')).toBeInTheDocument();
  expect(screen.getByText('Sentiment (provider estimate)')).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText('Sentiment'), { target: { value: 'negative' } });
  await waitFor(() => expect(get).toHaveBeenLastCalledWith('/projects/prj_1/media', { days: 30, sentiment: 'negative' }));
  fireEvent.change(screen.getByLabelText(/Brand terms/), { target: { value: 'Acme, Acme CRM' } });
  fireEvent.click(screen.getByRole('button', { name: /Check mentions now/ }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/projects/prj_1/media/check', { terms: ['Acme', 'Acme CRM'] }));
  expect(await screen.findByText('Found 2 mentions, 0 new.')).toBeInTheDocument();
});

test('explains not-connected state with a connect link', async () => {
  get.mockResolvedValue({ status: 'NOT_CONNECTED', reason: 'Connect DataForSEO to use research.', action: { type: 'connect', provider: 'dataforseo' }, terms: ['acme'], checks: [], summary: null, mentions: [] });
  render(<QueryClientProvider client={new QueryClient()}><MemoryRouter><MediaMonitoringPage /></MemoryRouter></QueryClientProvider>);
  expect(await screen.findByText(/Connect DataForSEO to use research/)).toBeInTheDocument();
  expect(screen.getByRole('link', { name: /Connect DataForSEO →/ })).toHaveAttribute('href', '/integrations');
});

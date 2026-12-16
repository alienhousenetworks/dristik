import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { vi } from 'vitest';

const snap = { snapshot_id: 's1', timestamp: '2026-12-01T00:00:00Z', overall_score: 40, delta_score: 5, total_queries: 6, engines_measured_count: 1, engine_scores: { ChatGPT: 40 }, critical_blindspots: [] };
const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return { ...actual, api: { ...actual.api, get, post } };
});

import { GeoTrackingPanel } from './GeoTrackingPanel';

test('runs for the bare domain and builds battlecards from the stored answers', async () => {
  get.mockImplementation(async (path: string) =>
    path === '/geo-pipeline/trends'
      ? { current_score: 40, latest_delta: 5, total_snapshots: 1, history: [snap] }
      : { query_results: [{ query_id: 'q1', buyer_query: 'best crm', engine_name: 'ChatGPT', raw_response_text: 'Rival is great', was_mentioned: false, was_cited: false, cited_urls: ['https://g2.com/x'], competitor_cited_instead: 'Rival' }] },
  );
  post.mockImplementation(async (path: string) => (path === '/geo-pipeline/run' ? snap : { status: 'OBSERVED', responses_analyzed: 1, battlecards: [] }));
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <GeoTrackingPanel domain="https://www.Acme.io/pricing" brand="Acme" />
    </QueryClientProvider>,
  );
  await waitFor(() => expect(get).toHaveBeenCalledWith('/geo-pipeline/trends', { domain: 'acme.io', limit: 30 }));
  fireEvent.click(screen.getByRole('button', { name: 'Run now' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/geo-pipeline/run', { domain: 'acme.io', brand_name: 'Acme' }));
  expect(await screen.findByText('best crm')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Make battlecards' }));
  await waitFor(() =>
    expect(post).toHaveBeenCalledWith('/geo-pipeline/battlecards', {
      brand_name: 'Acme',
      competitors: ['Rival'],
      responses: [{ prompt: 'best crm', answer: 'Rival is great', sources: ['https://g2.com/x'] }],
    }),
  );
});

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';

const project = { project_id: 'prj_1', name: 'Acme', primary_domain: 'acme.io', markets: [], competitors: [{ hostname: 'rival.com' }], domains: [] };
const { post, put } = vi.hoisted(() => ({ post: vi.fn(async () => ({ queued: 2 })), put: vi.fn(async () => ({})) }));
const payload = {
  status: 'OBSERVED', reason: null, days: 30,
  settings: { frequency: 'weekly', device: 'desktop', last_run_at: null, last_run_status: null, last_run_detail: null },
  summary: {
    tracked: 2, checked: 2, visibility: { value: 14.3, status: 'DERIVED', method: 'Visibility = mean expected CTR' },
    average_position: 4, improved: 1, declined: 0, distribution: { top3: 0, top10: 1, top20: 0, top100: 0, not_ranking: 1 },
    ai_overviews: { present: 1, cited: 1, of_checked: 2 }, competitor_visibility: { 'rival.com': 76.8 },
  },
  rows: [
    { keyword: 'best crm', country: 'US', tags: [], checked: true, checked_at: new Date().toISOString(), position: 4, url: 'https://acme.io/crm', change: 3, best: 4, history: [{ at: 'a', position: 7 }, { at: 'b', position: 4 }], features: ['ai_overview', 'people_also_ask'], owned_features: ['ai_overview'], ai_overview_present: true, ai_overview_cited: true, competitors: { 'rival.com': 1 } },
    { keyword: 'crm pricing', country: 'US', tags: [], checked: true, checked_at: new Date().toISOString(), position: null, url: null, change: null, best: null, history: [], features: [], owned_features: [], ai_overview_present: false, ai_overview_cited: false, competitors: { 'rival.com': 2 } },
  ],
  competitors: ['rival.com'],
  evidence: { positions: 'OBSERVED', source: 'DataForSEO live Google SERP (top 100)', scope: 'desktop, per keyword market' },
};

const digest = {
  settings: { enabled: false, recipients: ['seo@acme.io'], last_sent_at: null, last_status: null },
  preview: { status: 'OBSERVED', reason: null, latest_check_at: null, gains: [], losses: [], ideas: [{ keyword: 'crm demo', country: 'US', search_volume: 900 }],
    counts: { compared: 2, up: 1, down: 1, unchanged: 0, entered_top10: 1, left_top10: 1, new_ranking: 0, lost_ranking: 0 } },
};

vi.mock('@/stores/projectStore', () => ({ useActiveProject: () => ({ project, isLoading: false }) }));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return { ...actual, api: { ...actual.api, get: vi.fn(async (url: string) => (url.endsWith('/digest') ? digest : payload)), post, put } };
});

import { PositionTrackingPage } from './PositionTrackingPage';

test('shows observed positions, AI overview ownership and filters', async () => {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter><PositionTrackingPage /></MemoryRouter>
    </QueryClientProvider>,
  );
  expect((await screen.findAllByText('14.3%')).length).toBeGreaterThan(0);
  expect(screen.getByText('>100')).toBeInTheDocument();
  expect(screen.getByText('ai overview')).toHaveAttribute('title', 'You appear in this feature');
  fireEvent.click(screen.getByRole('tab', { name: 'Top 10' }));
  expect(screen.queryByText(/crm pricing/)).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: /Check now/ }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/projects/prj_1/rankings/check', {}));
  fireEvent.change(screen.getByLabelText('Frequency'), { target: { value: 'daily' } });
  await waitFor(() => expect(put).toHaveBeenCalledWith('/projects/prj_1/rankings/settings', { frequency: 'daily', device: 'desktop' }));
});

test('ranking update email: preview, enable and send now', async () => {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter><PositionTrackingPage /></MemoryRouter>
    </QueryClientProvider>,
  );
  expect(await screen.findByText(/1 entered \/ 1 left the top 10/)).toBeInTheDocument();
  expect(screen.getByLabelText('Recipients')).toHaveValue('seo@acme.io');
  fireEvent.click(screen.getByRole('checkbox'));
  await waitFor(() => expect(put).toHaveBeenCalledWith('/projects/prj_1/rankings/digest', { enabled: true, recipients: ['seo@acme.io'] }));
  fireEvent.click(screen.getByRole('button', { name: 'Send now' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/projects/prj_1/rankings/digest/send', { recipients: ['seo@acme.io'] }));
});

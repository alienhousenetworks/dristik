import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';

const project = {
  project_id: 'prj_1', org_id: 'org_1', name: 'Acme', primary_domain: 'acme.io', status: 'ACTIVE', is_default: true,
  site_type: '', created_at: '', updated_at: '', archived_at: null, domains: [], competitors: [], brand: null,
  markets: [{ market_id: 'm', country: 'US', language: 'en', device: 'desktop', search_engine: 'google', location_name: '', created_at: '', is_default: true, location_code: 2840 }],
};
const row = (keyword: string, v: number) => ({ keyword, search_volume: v, cpc_usd: 2.5, competition: 0.4, competition_level: 'MEDIUM', keyword_difficulty: 42, intent: 'commercial', trend: [{ year: 2026, month: 11, search_volume: v }], serp_features: ['organic', 'people_also_ask'], results_count: 1000, word_count: 2, is_question: false });
const meta = { status: 'ESTIMATED', reason: null, evidence_class: 'ESTIMATED_THIRD_PARTY', provider: 'dataforseo', method: 'DataForSEO Labs', fetched_at: new Date().toISOString(), cached: false, cost_usd: 0.01, market: { country: 'US', language_code: 'en', location_code: 2840 } };
const { post } = vi.hoisted(() => ({ post: vi.fn() }));

vi.mock('@/stores/projectStore', () => ({
  useActiveProject: () => ({ project, projects: [project], isLoading: false, error: null, marketCountry: null }),
}));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  const get = vi.fn(async (path: string) => {
    if (path.endsWith('/keywords/overview')) return { ...meta, keyword: 'crm software', metrics: row('crm software', 1900), variations: [row('crm software free', 300)], questions: [], note: 'Third-party estimates.' };
    return { keywords: [] };
  });
  post.mockImplementation(async (path: string) => path.endsWith('/gap') ? { status: 'ESTIMATED', reason: null, domains: ['acme.io', 'rival.com'], counts: { missing: 1 }, buckets: { missing: [{ keyword: 'crm for startups', search_volume: 700, keyword_difficulty: 30, cpc_usd: 1, intent: null, positions: { 'acme.io': null, 'rival.com': 4 }, urls: { 'acme.io': null, 'rival.com': 'https://rival.com/x' } }], shared: [], weak: [], strong: [], untapped: [], unique: [] }, skipped_competitors: {}, notes: [], method: 'DataForSEO Labs ranked_keywords' } : (path.endsWith('/magic') ? { ...meta, seed: 'crm software', rows: [row('best crm', 9000)], total_count: 1, offset: 0, limit: 100, groups: [] } : { keywords: [] }));
  return { ...actual, api: { ...actual.api, get, post, patch: vi.fn() } };
});

import { KeywordResearchPage } from './KeywordResearchPage';

function renderAt(url: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[url]}>
        <KeywordResearchPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

test('overview shows estimates labelled as third party and saves the keyword', async () => {
  renderAt('/seo/keyword-research?q=crm%20software');
  expect(await screen.findByText('1,900')).toBeInTheDocument();
  expect(screen.getAllByText(/Third-party estimate/).length).toBeGreaterThan(0);
  fireEvent.click(screen.getByRole('button', { name: /Save/ }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/projects/prj_1/keywords', { keywords: ['crm software'], country: 'US', source: 'overview' }));
});

test('magic lists ideas and saves the selection', async () => {
  renderAt('/seo/keyword-research?q=crm%20software&tab=magic');
  expect(await screen.findByText('best crm')).toBeInTheDocument();
  fireEvent.click(screen.getByLabelText('Select best crm'));
  fireEvent.click(screen.getByRole('button', { name: /Save 1/ }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/projects/prj_1/keywords', { keywords: ['best crm'], country: 'US', source: 'magic' }));
});

test('gap compares competitors and shows the missing bucket', async () => {
  renderAt('/seo/keyword-research?tab=gap');
  fireEvent.change(screen.getByPlaceholderText('rival.com, other.com'), { target: { value: 'rival.com' } });
  fireEvent.click(screen.getByRole('button', { name: 'Compare' }));
  expect(await screen.findByText('crm for startups')).toBeInTheDocument();
  expect(post).toHaveBeenCalledWith('/projects/prj_1/keywords/gap', { competitors: ['rival.com'], country: undefined });
  expect(screen.getByRole('tab', { name: /Missing 1/ })).toHaveAttribute('aria-selected', 'true');
});

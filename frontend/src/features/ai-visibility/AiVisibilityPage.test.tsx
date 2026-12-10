import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';

const project = { project_id: 'prj_1', name: 'Acme', primary_domain: 'acme.io', markets: [], competitors: [{ hostname: 'rival.com', name: 'Rival' }], domains: [], brand: { brand_name: 'Acme' } };
const rate = (n: number, d: number) => ({ value: d ? Math.round((n / d) * 1000) / 10 : null, numerator: n, denominator: d, status: d ? 'MEASURED' : 'NOT_MEASURED' });
const mean = (v: number | null) => ({ value: v, n: v === null ? 0 : 1, status: v === null ? 'NOT_MEASURED' : 'MEASURED' });
const summary = {
  observations: { scheduled: 4, valid: 2, failed: 1, unavailable: 1, empty: 0 },
  response_coverage: rate(2, 4), brand_mention_rate: rate(2, 2), recommendation_rate: rate(1, 2), share_of_voice: rate(2, 4),
  citation_frequency: rate(1, 2), citation_share: rate(1, 2), avg_citation_position: mean(1), avg_brand_position: mean(1.5),
  avg_list_rank: mean(2), answer_present_rate: rate(2, 2),
  sentiment: { distribution: { positive: 1, neutral: 0, mixed: 0, negative: 1 }, avg_score: mean(0), basis: 'Responses that mention the brand.' },
  competitors: [],
};
const engine = (key: string, name: string, available: boolean, br = rate(0, 0)) => ({
  engine_key: key, key, name, vendor: 'V', supported: key !== 'meta_ai', available, note: '', methods: [],
  active_method: available ? { adapter_id: key, label: `${name} API`, collection: 'API_WITH_SEARCH', geo: 'none' } : null,
  unavailable_reasons: available ? [] : ['not configured'], models_seen: [], collections_seen: [], last_observed_at: null,
  last_status: available ? 'SUCCESS' : null, last_error: null, ...summary, brand_mention_rate: br,
});
const comparison = {
  period: 'week', basis: 'like_for_like', matched_slots: 1, unmatched: { current_only: 0, previous_only: 1 },
  windows: { current: { start: '', end: '', label: 'This week' }, previous: { start: '', end: '', label: 'Last week' } },
  metrics: { brand_mention_rate: { current: rate(0, 1), previous: rate(1, 1), change_pts: -100 } },
  current: summary, previous: summary,
  gained_visibility: [], lost_visibility: [{ prompt_id: 'p1', prompt_text: 'best crm?', engine_key: 'perplexity', location_key: 'US||en', previous_observation_id: 'o1', current_observation_id: 'o2' }],
  citations_gained: [], citations_lost: [], competitor_growth: [], engines: [], notes: [],
};
const responses: Record<string, unknown> = {
  '/engines': { engines: [engine('claude', 'Claude', true), engine('meta_ai', 'Meta AI', false)], settings: { enabled: false, engines: [], localize_api_prompts: false, max_observations_per_run: 150 }, collections: {} },
  '/prompts': { prompts: [{ prompt_id: 'p1', prompt_text: 'best crm?', category: 'product_discovery', priority: 'high', tags: [], campaign: '', engines: [], locations: [{ country: 'US', city: '', language: 'en' }], tracking_frequency: 'weekly', enabled: true, source: 'manual', version: 1, created_at: '', updated_at: '', last_run_at: null }], categories: { product_discovery: 'Product discovery' }, priorities: ['high'], frequencies: ['weekly'], engines: [], campaigns: [], tags: [] },
  '/runs': { runs: [] },
  '/overview': { summary, engines: [engine('claude', 'Claude', true, rate(2, 2)), engine('grok', 'Grok', true, rate(0, 0))], week: comparison, trend: { granularity: 'day', by: null, series: [], note: '' }, last_run: null, settings: { enabled: false }, prompts: { tracked: 1, enabled: 1 }, brand: { name: 'Acme' } },
  '/observations/o1': { observation_id: 'o1', prompt_text: 'best crm?', prompt_version: 1, engine_key: 'perplexity', status: 'SUCCESS', attempts: 1, location_key: 'US||en', geo_status: 'PROVIDER_CONFIRMED', verified_geo: { country: 'US', source: 'provider_metadata' }, brand_mentioned: true, brand_recommended: true, brand_cited: false, brand_position: 2, brand_list_rank: 2, brand_citation_position: null, sentiment: 'positive', sentiment_score: 1, citations: [], competitors: [], observed_at: new Date().toISOString(), raw_content: 'Acme is a reliable CRM.', extraction: { method: 'lexical_v1', brand: { passages: ['Acme is a reliable CRM.'], mention_count: 1 }, competitors: [], products: [] } },
};
const { get, post } = vi.hoisted(() => ({
  get: vi.fn(async (_path: string): Promise<unknown> => ({})),
  post: vi.fn(async () => ({ status: 'QUEUED', planned: 3 })),
}));
get.mockImplementation(async (path: string) => responses[path.replace('/projects/prj_1/ai-visibility', '')] ?? {});

vi.mock('@/stores/projectStore', () => ({ useActiveProject: () => ({ project, isLoading: false }) }));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return { ...actual, api: { ...actual.api, get, post } };
});

import { AiVisibilityPage } from './AiVisibilityPage';

test('overview separates unavailable data from zero visibility and links metrics to evidence', async () => {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={['/geo/ai-visibility']}><AiVisibilityPage /></MemoryRouter>
    </QueryClientProvider>,
  );
  expect(await screen.findByText(/1 failed, 1 unavailable and 0 empty observations are excluded/)).toBeInTheDocument();
  expect(screen.getByText('Scheduled monitoring is off', { exact: false })).toBeInTheDocument();
  // Grok has no valid observations: "not measured", never 0%.
  const grokRow = screen.getByText('Grok').closest('tr')!;
  const mentionCell = grokRow.querySelectorAll('td')[2]!;
  expect(mentionCell).toHaveTextContent('—');
  expect(mentionCell).not.toHaveTextContent('%');

  fireEvent.click(screen.getAllByRole('button', { name: 'before' })[0]!);
  expect(await screen.findByRole('dialog', { name: 'Response evidence' })).toBeInTheDocument();
  expect((await screen.findAllByText('Acme is a reliable CRM.')).length).toBeGreaterThan(0);
  expect(screen.getByText(/US \(provider_metadata\)/)).toBeInTheDocument();

  fireEvent.click(screen.getByRole('button', { name: /Run all prompts now/ }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/projects/prj_1/ai-visibility/run', {}));
  expect(await screen.findByText(/Queued 3 observations/)).toBeInTheDocument();
});

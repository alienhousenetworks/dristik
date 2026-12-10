import { render, screen, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';

const project = { project_id: 'prj_1', name: 'Acme', primary_domain: 'acme.in', markets: [], competitors: [{ hostname: 'rival.in', name: 'Rival' }], domains: [], brand: { brand_name: 'Acme' } };
const rate = (n: number, d: number) => ({ value: d ? Math.round((n / d) * 1000) / 10 : null, numerator: n, denominator: d, status: d ? 'MEASURED' : 'NOT_MEASURED' });
const mean = (v: number | null, n: number) => ({ value: v, n, status: n ? 'MEASURED' : 'NOT_MEASURED' });
const obs = { attempted: 2, valid: 2, failed: 0, unavailable: 0, empty: 0 };
const verification = { observations: 2, requested_level: 'city', applied_levels: { city: 2 }, targeted_at_requested_level: rate(2, 2), evidence_strength: { strong: 2 }, verdicts: { consistent: 2 }, geo_status: { CITY_TARGETED: 2 } };
const ranking = [
  { entity: 'rival.in', name: 'Rival', mention_rate: rate(2, 2), recommendation_rate: rate(2, 2), avg_position: mean(1, 2), citation_rate: rate(0, 2), rank: 1 },
  { entity: 'brand', name: 'Acme', mention_rate: rate(0, 2), recommendation_rate: rate(0, 2), avg_position: mean(null, 0), citation_rate: rate(0, 2), rank: null },
];
const loc = (city: string, lat: number, lon: number, mentioned: number) => ({
  location_key: `IN|${city.toLowerCase()}|en`, label: `${city}, IN (en)`, level: 'city', country: 'IN', country_name: 'India', region: null, city, language: 'en',
  lat, lon, registered: true, engines: ['google_ai_overviews'], observations: obs, response_coverage: rate(2, 2), brand_mention_rate: rate(mentioned, 2),
  share_of_voice: rate(mentioned, 4), recommendation_rate: rate(0, 2), citation_frequency: rate(0, 2), citation_share: rate(0, 2), avg_brand_position: mean(null, 0),
  sentiment: { distribution: { positive: 0, neutral: 0, mixed: 0, negative: 0 } }, ranking,
  sources: { citations: 0, category_distribution: {}, top_urls: [], owned_urls: [] }, verification, last_observed_at: new Date().toISOString(),
});
const locations = [loc('Kolkata', 22.57, 88.36, 0), loc('Mumbai', 19.07, 72.88, 2)];

const responses: Record<string, unknown> = {
  '/engines': { engines: [], settings: { enabled: false, engines: [], localize_api_prompts: false, max_observations_per_run: 150 }, collections: {} },
  '/prompts': { prompts: [], categories: {}, priorities: [], frequencies: [], engines: [], campaigns: [], tags: [] },
  '/runs': { runs: [] },
  '/geo/locations': { brand: 'Acme', locations },
  '/geo/execution': { rows: [] },
  '/geo/capabilities': { engines: [{ engine_key: 'google_ai_overviews', name: 'Google AI Overviews', available: true, active_method: 'dataforseo', geo: { levels: ['country', 'region', 'city'], mechanism: 'provider_location_parameter', detail: 'Sends a city as location_name.' } }], proxy_policy: 'No other proxy is used.', statuses: {} },
  '/geo/opportunities': {
    competitor_dominated: [{ location_key: 'IN|kolkata|en', label: 'Kolkata, IN (en)', level: 'city', valid_answers: 2, observation_ids: ['o1'], location_evidence: {}, name: 'Rival', gap_pts: 100, competitor_mention_rate: rate(2, 2), brand_mention_rate: rate(0, 2) }],
    brand_absent: [{ location_key: 'IN|kolkata|en', label: 'Kolkata, IN (en)', level: 'city', valid_answers: 2, observation_ids: ['o1'], location_evidence: {}, competitors_present: ['Rival'] }],
    citations_declining: [], local_publications: [], pages_lack_local_info: [],
    content_opportunities: [{ location_key: 'IN|kolkata|en', label: 'Kolkata, IN (en)', level: 'city', priority: 'high', reasons: ['brand absent'], recommendations: ['Publish a page for Kolkata'], competitor_urls: [], observation_ids: ['o1'] }],
    counts: { competitor_dominated: 1, brand_absent: 1, citations_declining: 0, local_publications: 0, pages_lack_local_info: 0 },
    thresholds: { min_valid_answers: 2, competitor_dominance_pts: 20, citation_decline_pts: 10 }, customer_pages_checked: null, audit_analysis_id: null,
  },
};

const { get } = vi.hoisted(() => ({ get: vi.fn(async (_path: string, _q?: unknown): Promise<unknown> => ({})) }));
get.mockImplementation(async (path: string) => responses[path.replace('/projects/prj_1/ai-visibility', '')] ?? {});

vi.mock('@/stores/projectStore', () => ({ useActiveProject: () => ({ project, isLoading: false }) }));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return { ...actual, api: { ...actual.api, get } };
});

import { AiVisibilityPage } from './AiVisibilityPage';

function renderAt(view: string) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[`/geo/ai-visibility?view=${view}`]}><AiVisibilityPage /></MemoryRouter>
    </QueryClientProvider>,
  );
}

test('visibility map plots each location and explains the location evidence', async () => {
  renderAt('geo');
  expect(await screen.findByRole('img', { name: /Map of monitored locations/ })).toBeInTheDocument();
  const nav = screen.getByRole('navigation', { name: 'Regional observation screens' });
  expect(within(nav).getAllByRole('button')).toHaveLength(7);
  expect(screen.getByText('Kolkata')).toBeInTheDocument();
  expect(screen.getByText('No other proxy is used.')).toBeInTheDocument();
});

test('geographic opportunities list absent cities and offer a studio brief', async () => {
  renderAt('geo-opportunities');
  expect(await screen.findByText('Geographic content opportunities')).toBeInTheDocument();
  expect(screen.getByText('Publish a page for Kolkata')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Send to GEO Content Studio' })).toBeInTheDocument();
  expect(screen.getByText(/Run an audit of your site to check local coverage/)).toBeInTheDocument();
});

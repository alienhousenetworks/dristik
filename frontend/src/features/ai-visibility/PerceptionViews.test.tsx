import { fireEvent, render, screen, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';

const project = { project_id: 'prj_1', name: 'Acme', primary_domain: 'acme.in', markets: [], competitors: [{ hostname: 'rival.in', name: 'Rival' }], domains: [], brand: { brand_name: 'Acme' } };
const dist = (o: Partial<Record<string, number>> = {}) => ({ positive: 0, negative: 0, neutral: 0, mixed: 0, uncertain: 0, ...o });
const stats = (value: number | null, n: number, ids: string[], o: Partial<Record<string, number>> = {}) => ({
  value, band: value === null ? null : { key: value >= 60 ? 'positive' : value < 40 ? 'negative' : 'neutral_or_mixed', label: value >= 60 ? 'Positive' : value < 40 ? 'Negative' : 'Neutral or mixed' },
  n, uncertain: o.uncertain ?? 0, passages: n + (o.uncertain ?? 0), answers: 2, distribution: dist(o), status: n ? 'MEASURED' : 'NOT_MEASURED', low_sample: n < 3, claim_ids: ids,
});
const neg = { claim_id: 'o1:4', observation_id: 'o1', engine_key: 'google_ai_overviews', location_key: 'IN||en', observed_at: new Date().toISOString(), entity: 'brand', entity_name: 'Acme', attribute: 'pricing', sentiment: 'negative', score: 22, confidence: 0.6, passage: 'its pricing is expensive', uncertain_reason: null, tags: ['pricing_criticism'] };
const unsure = { ...neg, claim_id: 'o2:1', attribute: 'overall', sentiment: 'uncertain', score: null, passage: 'Acme may have hidden fees.', uncertain_reason: 'hedged: the answer qualifies the statement', tags: [] };

const responses: Record<string, unknown> = {
  '/engines': { engines: [], settings: { enabled: false, engines: [], localize_api_prompts: false, max_observations_per_run: 150 }, collections: {} },
  '/prompts': { prompts: [], categories: {}, priorities: [], frequencies: [], engines: [], campaigns: [], tags: [] },
  '/runs': { runs: [] },
  '/perception/meta': {
    method: 'perception_lexical_v2', labels: ['positive', 'negative', 'neutral', 'mixed', 'uncertain'],
    attributes: [{ key: 'overall', label: 'Overall' }, { key: 'pricing', label: 'Pricing' }, { key: 'customer_support', label: 'Customer support' }],
    entities: [{ entity: 'brand', name: 'Acme' }, { entity: 'rival.in', name: 'Rival' }],
    bands: [{ min: 80, key: 'strongly_positive', label: 'Strongly positive' }, { min: 60, key: 'positive', label: 'Positive' }, { min: 40, key: 'neutral_or_mixed', label: 'Neutral or mixed' }, { min: 20, key: 'negative', label: 'Negative' }, { min: 0, key: 'strongly_negative', label: 'Strongly negative' }],
    bands_note: "Dristik's scoring bands, not a universal sentiment standard.", uncertain_note: 'Hedged passages stay uncertain.', method_note: 'Word lists.',
  },
  '/perception/dashboard': {
    overall: stats(61.3, 4, ['o1:0', 'o2:1'], { positive: 2, negative: 1, neutral: 1, uncertain: 1 }), previous: { value: null, n: 0 }, delta: null,
    coverage: { valid_answers: 2, answers_mentioning_brand: 2, answers_with_brand_passages: 2 },
    attributes: [{ attribute: 'pricing', label: 'Pricing', previous: null, ...stats(22, 1, ['o1:4'], { negative: 1 }) }],
    strongest_positive: [], strongest_negative: [neg], uncertain_examples: [unsure], open_alerts: 3,
  },
  '/perception/heatmap': {
    rows_by: 'entity', attributes: [{ key: 'overall', label: 'Overall' }, { key: 'customer_support', label: 'Customer support' }],
    rows: [
      { key: 'brand', label: 'Acme', cells: { overall: { ...stats(61.3, 4, ['o1:0']) }, customer_support: { ...stats(55, 2, ['o1:2', 'o2:3']) } } },
      { key: 'rival.in', label: 'Rival', cells: { overall: { ...stats(30, 1, ['o1:6']) }, customer_support: { ...stats(null, 0, [], { uncertain: 0 }), passages: 0 } } },
    ],
  },
  '/perception/evidence': {
    total: 1, offset: 0, limit: 50,
    claims: [{ ...neg, span: [80, 104], cues: { negative: ['expensive'] }, reported_by_users: false, inherited: true, lexical_lean: null, method: 'perception_lexical_v2',
      original: { sentiment: 'negative', score: 22 }, review: null, attribute_label: 'Pricing', band: { key: 'negative', label: 'Negative' },
      context: { before: 'Acme is known for excellent support. However, ', passage: 'its pricing is expensive', after: ' for small firms.' }, passage_verified: true,
      prompt_text: 'Best agency in Kolkata', model_version: 'm' }],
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

test('perception dashboard shows the band, uncertain passages and opens the passages behind a score', async () => {
  renderAt('perc-dashboard');
  expect(await screen.findByText('How AI describes your brand, by attribute')).toBeInTheDocument();
  const nav = screen.getByRole('navigation', { name: 'Perception screens' });
  expect(within(nav).getAllByRole('button')).toHaveLength(7);
  expect(screen.getByText(/not a universal sentiment standard/)).toBeInTheDocument();
  expect(screen.getByText('Acme may have hidden fees.')).toBeInTheDocument();
  fireEvent.click(screen.getAllByTitle('Show the passages behind this score')[0]!);
  const panel = await screen.findByRole('dialog');
  expect(await within(panel).findByText('its pricing is expensive')).toBeInTheDocument();
  expect(within(panel).getByText(/Attributed from the surrounding sentence/)).toBeInTheDocument();
  expect(get).toHaveBeenCalledWith('/projects/prj_1/ai-visibility/perception/evidence', expect.objectContaining({ claim_ids: 'o1:0,o2:1' }));
});

test('attribute heatmap prints every value as text, not colour alone', async () => {
  renderAt('perc-heatmap');
  expect(await screen.findByText('Attribute heatmap')).toBeInTheDocument();
  expect(screen.getByTitle('55: Neutral or mixed, n=2')).toHaveTextContent('55');
  expect(screen.getByTitle('30: Negative, n=1')).toHaveTextContent('n=1');
});

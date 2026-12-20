import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';

const project = { project_id: 'prj_1', name: 'Acme', primary_domain: 'acme.io', markets: [], competitors: [{ hostname: 'rival.com', name: 'Rival' }], domains: [], brand: { brand_name: 'Acme' } };
const rate = (n: number, d: number) => ({ value: d ? Math.round((n / d) * 1000) / 10 : null, numerator: n, denominator: d, status: d ? 'MEASURED' : 'NOT_MEASURED' });
const CATS = ['OWNED', 'COMPETITOR', 'EDITORIAL', 'UGC', 'REFERENCE', 'OTHER', 'UNKNOWN'];

const responses: Record<string, unknown> = {
  '/engines': { engines: [], settings: { enabled: false, engines: [], localize_api_prompts: false, max_observations_per_run: 150 }, collections: {} },
  '/prompts': { prompts: [], categories: {}, priorities: [], frequencies: [], engines: [], campaigns: [], tags: [] },
  '/runs': { runs: [] },
  '/sources/overview': {
    totals: { valid_answers: 2, answers_with_citations: 1, citations: 2, retrieved_only: 2, domains: 2, urls: 2, legacy_rows: 0 },
    retrieval_telemetry_coverage: rate(1, 1),
    category_distribution: CATS.map((c) => ({ category: c, citations: c === 'COMPETITOR' || c === 'UGC' ? 1 : 0, share: rate(c === 'COMPETITOR' || c === 'UGC' ? 1 : 0, 2), retrieved_only: c === 'OWNED' ? 1 : 0 })),
    influential_domains: [{ domain: 'rival.com', category: 'COMPETITOR', cited: 1, retrieved_only: 0, answers: 1, prompts: 1, engines: ['perplexity'], urls: 1, avg_position: 1, first_position: 1, influence_score: 1, last_seen: new Date().toISOString(), last_observation_id: 'o1' }],
    influence_formula: 'Sum of 1/position.',
    top_urls: [], new_sources: { domains: ['g2.com'], urls: [] }, lost_sources: { domains: [], urls: [] },
    competitor_exclusive: [{ competitor: 'rival.com', name: 'Rival', sources: [{ domain: 'g2.com', category: 'UGC', answers: 1, prompts: 1, urls: [], observation_ids: ['o1'] }] }],
    editorial_opportunities: [{ domain: 'g2.com', category: 'UGC', answers_without_brand: 1, prompts: 1, engines: ['perplexity'], competitors: ['rival.com'], top_urls: ['https://g2.com/crm'], score: 1.5, observation_ids: ['o1'] }],
    review_pending: 1,
  },
  '/sources/review': {
    threshold: 0.75, categories: CATS,
    items: [{ domain: 'newtool.example', category: 'UNKNOWN', method: 'none', confidence: 0, reason: 'not in any list', evidence: {}, suggestion: null, needs_review: true, reviewed_by: null, reviewed_at: null, classified_at: '', citations: 3, profile: null }],
  },
  '/citations/retrieval': {
    states: { cited_inline: 2, retrieved_only: 2 }, retrieval_states: { observed: 3, not_observed: 1 },
    engines: [{ engine_key: 'perplexity', states: { cited_inline: 2, retrieved_only: 2 }, telemetry_coverage: rate(1, 1) }],
    owned_retrieved_not_cited: [{ canonical_url: 'https://acme.io/crm', title: 'Acme CRM', times_retrieved_not_cited: 1, prompts: 1, engines: ['perplexity'], cited_in_other_answers: false, observation_ids: ['o1'] }],
    cited_without_observed_retrieval: [], retrieval_to_citation: [],
    brand_vs_competitors: [{ entity: 'brand', name: 'You', answers_retrieved: 1, answers_cited: 0, citation_conversion: rate(0, 1), retrieved_not_cited: 1 }],
    note: 'Dristik does not infer hidden retrieval.',
  },
};

const { get, put } = vi.hoisted(() => ({
  get: vi.fn(async (_path: string, _q?: unknown): Promise<unknown> => ({})),
  put: vi.fn(async () => ({})),
}));
get.mockImplementation(async (path: string) => responses[path.replace('/projects/prj_1/ai-visibility', '')] ?? {});

vi.mock('@/stores/projectStore', () => ({ useActiveProject: () => ({ project, isLoading: false }) }));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return { ...actual, api: { ...actual.api, get, put } };
});

import { AiVisibilityPage } from './AiVisibilityPage';

function renderAt(view: string) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[`/geo/ai-visibility?view=${view}`]}><AiVisibilityPage /></MemoryRouter>
    </QueryClientProvider>,
  );
}

test('source dashboard shows category shares, opportunities and source filters', async () => {
  renderAt('src-dashboard');
  expect(await screen.findByText('Source category distribution')).toBeInTheDocument();
  const nav = screen.getByRole('navigation', { name: 'Citation and source intelligence screens' });
  expect(within(nav).getAllByRole('button')).toHaveLength(10);
  expect(screen.getByRole('combobox', { name: 'Source category' })).toBeInTheDocument();
  expect(screen.getByRole('combobox', { name: 'Competitor' })).toBeInTheDocument();
  // Owned share is a measured 0%, not "not measured".
  expect(screen.getByText('Owned share').parentElement).toHaveTextContent('0%');
  expect(screen.getByText(/1 source domain\(s\) need a classification check/)).toBeInTheDocument();
  expect(screen.getAllByText('g2.com').length).toBeGreaterThan(0);

  fireEvent.change(screen.getByRole('combobox', { name: 'Source category' }), { target: { value: 'EDITORIAL' } });
  await waitFor(() => expect(get).toHaveBeenCalledWith('/projects/prj_1/ai-visibility/sources/overview', expect.objectContaining({ source_category: 'EDITORIAL' })));
});

test('retrieved vs cited explains missing telemetry and lists owned pages retrieved but not cited', async () => {
  renderAt('src-retrieval');
  expect(await screen.findByText('Dristik does not infer hidden retrieval.')).toBeInTheDocument();
  expect(screen.getByText('Acme CRM')).toBeInTheDocument();
});

test('classification review saves a manual correction', async () => {
  renderAt('src-review');
  expect(await screen.findByText('newtool.example')).toBeInTheDocument();
  fireEvent.change(screen.getByRole('combobox', { name: 'Correct category for newtool.example' }), { target: { value: 'COMPETITOR' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save' }));
  await waitFor(() => expect(put).toHaveBeenCalledWith('/projects/prj_1/ai-visibility/sources/domains/newtool.example/classification', { category: 'COMPETITOR' }));
});

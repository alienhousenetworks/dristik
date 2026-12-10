import { render, screen, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';

const project = { project_id: 'prj_1', name: 'Acme', primary_domain: 'acmeshoes.in', markets: [], competitors: [], domains: [], brand: { brand_name: 'Acme' } };
const fields = { product_cards: 'Product cards', price: 'Price', purchase_action: 'Purchase action (buy / checkout button)' };
const unobs = { product_cards: 'UNOBSERVABLE', price: 'UNOBSERVABLE', purchase_action: 'UNOBSERVABLE' };
const surface = (name: string, observable: boolean, fs: Record<string, string>) => ({
  name, observable, method: observable ? 'DataForSEO' : null, note: '', observations: 1, answered: observable ? 1 : 0,
  statuses: {}, own_presence_rate: observable ? 100 : null, products_displayed: 2, field_status: fs,
});
const row = {
  row_id: 'r1', obs_id: 'o1', surface: 'google_ai_mode_shopping', prompt_id: 'p1', observed_at: new Date().toISOString(), display: 'product_card',
  position: 1, title: 'Acme Runner 2 Blue', brand: null, price: 5499, currency: 'INR', price_text: '₹5,499', merchant: 'Acme Shoes', merchant_domain: 'acmeshoes.in',
  url: 'https://acmeshoes.in/runner-2', image_url: null, rating: null, review_count: null, availability: null, purchase_action: 'link',
  evidence: { source: 'product_card', card: { displayed_price: '₹5,499' } }, matched_product_key: 'prd_1', match_method: 'url', match_score: 1,
  match_status: 'matched', competitor: null, is_own_brand: 1, merchant_class: 'own',
  checks: { recommended: true, price: { status: 'mismatch', observed: 5499, catalogue: 4999, currency: 'INR', diff_pct: 10 } },
};
const responses: Record<string, unknown> = {
  '/overview': {
    window_days: 30, fields, issues: { price_incorrect: 1 }, top_competitors: [], prompts: 1, last_run: null,
    surfaces: {
      google_ai_mode_shopping: surface('Google AI Mode Shopping', true, { product_cards: 'OBSERVED', price: 'OBSERVED', purchase_action: 'UNOBSERVABLE' }),
      amazon_rufus: surface('Amazon Rufus (Alexa for Shopping)', false, unobs),
    },
    catalogue: { active_products: 3, groups: 2, seen: 1, never_seen: 2 }, rows: { total: 3, matched: 1, possible: 0, unmatched: 1, competitor: 1 },
    observations: { total: 2, answered: 1, unobservable: 1, failed_or_blocked: 0 },
  },
  '/meta': { surfaces: [], fields, default_surfaces: [], field_statuses: {}, catalogue_kinds: {}, health_checks: {}, amazon_marketplaces: ['amazon.in'], rufus: { status: 'UNOBSERVABLE', reason: 'Amazon provides no API for Rufus.' } },
  '/observations': { observations: [], runs: [] },
  '/observations/o1': {
    obs_id: 'o1', prompt_id: 'p1', prompt_text: 'best running shoes', surface: 'google_ai_mode_shopping', method: 'DataForSEO', country: 'IN',
    status: 'OBSERVED', reason: null, observed_at: new Date().toISOString(), field_status: { price: 'OBSERVED', purchase_action: 'UNOBSERVABLE' },
    products: 1, product_rows: [row], answer_text: 'x', raw: [{ type: 'ai_overview' }], raw_truncated: 0,
  },
  '/amazon/listings': { listings: [], rufus_visibility: { status: 'UNOBSERVABLE', reason: 'Amazon provides no API for Rufus.' } },
  '/catalog/products': { products: [], total: 0 },
};

const { get } = vi.hoisted(() => ({ get: vi.fn(async (_path: string, _q?: unknown): Promise<unknown> => ({})) }));
get.mockImplementation(async (path: string) => responses[path.replace('/projects/prj_1/shopping', '')] ?? {});
vi.mock('@/stores/projectStore', () => ({ useActiveProject: () => ({ project, isLoading: false }) }));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return { ...actual, api: { ...actual.api, get } };
});

import { ShoppingPage } from './ShoppingPage';

function renderAt(q: string) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[`/geo/shopping?${q}`]}><ShoppingPage /></MemoryRouter>
    </QueryClientProvider>,
  );
}

test('overview shows UNOBSERVABLE fields instead of zeros and lists all screens', async () => {
  renderAt('view=overview');
  const rufus = (await screen.findByText('Amazon Rufus (Alexa for Shopping)')).closest('tr')!;
  expect(within(rufus).getAllByText('UNOBSERVABLE').length).toBeGreaterThanOrEqual(3);
  const mode = screen.getByText('Google AI Mode Shopping').closest('tr')!;
  expect(within(mode).getAllByText('Observed')).toHaveLength(2);
  expect(within(screen.getByRole('navigation', { name: 'AI shopping screens' })).getAllByRole('button')).toHaveLength(10);
});

test('observation evidence shows the displayed price, the catalogue price and the raw card', async () => {
  renderAt('view=history&focus=o1');
  const r = (await screen.findByText('Acme Runner 2 Blue')).closest('tr')!;
  expect(within(r).getByText('₹5,499')).toBeInTheDocument();
  expect(within(r).getByText(/catalogue 4,999 INR/)).toBeInTheDocument();
  expect(within(r).getByText('your SKU (url)')).toBeInTheDocument();
  expect(screen.getByText(/Raw response/)).toBeInTheDocument();
});

test('Amazon optimizer never claims Rufus visibility', async () => {
  renderAt('view=amazon');
  expect(await screen.findByText('Rufus visibility: UNOBSERVABLE.')).toBeInTheDocument();
});

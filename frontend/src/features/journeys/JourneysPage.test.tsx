import { render, screen, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';

const project = { project_id: 'prj_1', name: 'Acme', primary_domain: 'acmecrm.in', markets: [], competitors: [], domains: [], brand: { brand_name: 'Acme CRM' } };
const notMeasured = { status: 'NOT_MEASURED', answers: 0, brand_mentions: 0, brand_rate: null, competitors: [] };
const inferredDemand = { demand_class: 'NOT_MEASURED', demand_value: null, demand_metric: null, signals: [], note: 'AI-inferred question: no demand data unless Google data exists for the same words.' };
const estimated = { demand_class: 'ESTIMATED', demand_value: 1300, demand_metric: 'monthly_search_volume', signals: [{ source: 'dataforseo_search_volume', class: 'ESTIMATED', metric: 'monthly_search_volume', value: 1300 }], note: null };
const persist = (n: number, of: number, first: number | null) => ({ answered_turns: of, turns_mentioned: n, mention_rate: of ? (n / of) * 100 : null, first_mention_turn: first, retained_after_first: 50, dropped_at_turn: 3, mentioned_in_last_turn: true });
const step = (i: number, text: string, mentioned: boolean, effect: string | null) => ({
  result_id: `r${i}`, turn_id: `t${i}`, parent_turn_id: i ? `t${i - 1}` : null, ordinal: i, prompt_text: text, status: 'SUCCESS', error: null,
  conversation_mode: i ? 'CONTEXTUAL' : null, brand_mentioned: mentioned, brand_position: mentioned ? 1 : null, brand_recommended: false, brand_cited: false,
  provider_queries: i === 0 ? ['best crm for startups 2026'] : [], observed_at: new Date().toISOString(), excerpt: 'answer', citations: [],
  competitors_mentioned: [{ name: 'Zoho', hostname: 'zoho.com', position: 2 }], intent: 'commercial_investigation', facets: {}, follow_up: null, brand_effect: effect,
});
const turnDef = (i: number, text: string) => ({ turn_id: `t${i}`, ordinal: i, prompt_text: text, parent_turn_id: i ? `t${i - 1}` : null, intent: 'commercial_investigation', intent_label: 'Commercial investigation', intent_source: 'classified', facets: {}, named_entities: [], depth: i ? 1 : 0, topic_link: 'shared_topic', subject_terms: ['crm'], follow_up: null, children: [] });
const run = (engine: string, mode: string) => ({ run_id: `run_${engine}`, engine_key: engine, location_key: 'IN||en', status: 'COMPLETED', conversation_mode: mode, turns_ok: 2, turns_failed: 0, started_at: new Date().toISOString(), finished_at: null });

const responses: Record<string, unknown> = {
  '/conversations': { conversations: [{ conversation_id: 'cnv_1', name: 'CRM research', description: '', engines: ['claude'], status: 'active', source: 'manual', topic: { topic: 'crm' }, created_at: '', turns: 2, last_run: null, brand_mention_rate: 50, journeys: 1 }] },
  '/conversations/cnv_1': {
    conversation_id: 'cnv_1', name: 'CRM research', description: '', engines: ['claude', 'google_ai_overviews'], locations: [], status: 'active', source: 'manual', created_at: '',
    topic: { topic: 'crm', terms: ['crm'] }, turns: [turnDef(0, 'Best CRM for startups?'), turnDef(1, 'Which is affordable?')], runs: [],
    journeys: [
      { run: run('claude', 'CONTEXTUAL'), timeline: [step(0, 'Best CRM for startups?', true, null), step(1, 'Which is affordable?', false, 'lost')], brand: persist(1, 2, 1), competitors: [{ hostname: 'zoho.com', name: 'Zoho', ...persist(2, 2, 1) }] },
      { run: run('google_ai_overviews', 'INDEPENDENT'), timeline: [step(0, 'Best CRM for startups?', true, null)], brand: persist(1, 1, 1), competitors: [] },
    ],
    history: [], follow_ups: [], notes: { contextual: 'c', independent: 'INDEPENDENT: each turn was asked on its own.' },
  },
  '/fanout/parents': { parents: [{ parent_key: 'best crm software', parent_text: 'best crm software', prompt_id: 'p1', origin: 'tracked_prompt', children: 2, by_class: { PROVIDER_REPORTED: 1, MODEL_INFERRED: 1 }, engines_reporting: ['gemini'], collections: {} }] },
  '/fanout/graph': {
    parent: { query_key: 'best crm software', query_text: 'best crm software', demand: estimated, visibility: notMeasured },
    collections: {}, market: { country: 'IN' },
    children: [
      { query_key: 'crm software india pricing', query_text: 'crm software india pricing', source_classes: ['PROVIDER_REPORTED'], primary_class: 'PROVIDER_REPORTED',
        sources: [{ source_class: 'PROVIDER_REPORTED', source_type: 'provider_search_query', label: "Search query reported by the engine's API", engine_key: 'gemini', times_seen: 3, first_seen: '', last_seen: '' }],
        times_seen: 3, first_seen: new Date().toISOString(), last_seen: '', intent: 'local', facets: {}, demand: estimated, visibility: notMeasured, owned_page: null },
      { query_key: 'crm with whatsapp integration', query_text: 'crm with whatsapp integration', source_classes: ['MODEL_INFERRED'], primary_class: 'MODEL_INFERRED',
        sources: [{ source_class: 'MODEL_INFERRED', source_type: 'ai_expansion', label: 'Dristik controlled AI expansion', engine_key: null, times_seen: 1, first_seen: '', last_seen: '' }],
        times_seen: 0, first_seen: new Date().toISOString(), last_seen: '', intent: 'commercial_investigation', facets: {}, demand: inferredDemand, visibility: notMeasured, owned_page: null },
    ],
  },
  '/meta': { source_classes: { PROVIDER_REPORTED: 'Engine reported', OBSERVED: 'Observed', MODEL_INFERRED: 'Inferred' }, source_types: {}, demand_classes: {}, intents: { local: 'Local', commercial_investigation: 'Commercial investigation' }, opportunity_types: {}, limits: { turns: 10, engines: 5, locations: 3 } },
};

const { get } = vi.hoisted(() => ({ get: vi.fn(async (_path: string, _q?: unknown): Promise<unknown> => ({})) }));
get.mockImplementation(async (path: string) => responses[path.replace('/projects/prj_1/journeys', '')] ?? {});
vi.mock('@/stores/projectStore', () => ({ useActiveProject: () => ({ project, isLoading: false }) }));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return { ...actual, api: { ...actual.api, get } };
});

import { JourneysPage } from './JourneysPage';

function renderAt(view: string) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[`/geo/conversations?view=${view}`]}><JourneysPage /></MemoryRouter>
    </QueryClientProvider>,
  );
}

test('timeline says which engines saw the conversation and shows persistence and engine searches', async () => {
  renderAt('timeline');
  expect(await screen.findByText('Contextual (engine saw earlier turns)')).toBeInTheDocument();
  expect(screen.getByText('Independent turns (no conversation API)')).toBeInTheDocument();
  expect(within(screen.getByRole('navigation', { name: 'Conversation and fanout screens' })).getAllByRole('button')).toHaveLength(7);
  expect(screen.getByText('lost')).toBeInTheDocument();
  expect(screen.getAllByText('best crm for startups 2026').length).toBeGreaterThan(0);
  expect(screen.getByText(/each turn was asked on its own/)).toBeInTheDocument();
});

test('parent/child explorer labels every source and never gives an inferred query a volume', async () => {
  renderAt('explorer');
  const row = (await screen.findByText('crm with whatsapp integration')).closest('tr')!;
  expect(within(row).getByText('Inferred')).toBeInTheDocument();
  expect(within(row).getByText('Not measured')).toBeInTheDocument();
  expect(within(row).getByText('not measured')).toBeInTheDocument();
  expect(within(row).getByRole('button', { name: 'Track' })).toBeInTheDocument();
  const reported = screen.getByText('crm software india pricing').closest('tr')!;
  expect(within(reported).getByText('Engine-reported')).toBeInTheDocument();
  expect(within(reported).getByText('1,300')).toBeInTheDocument();
});

test('fanout graph has a legend and dashes inferred queries', async () => {
  renderAt('graph');
  const svg = await screen.findByRole('img', { name: /Query fanout of “best crm software”: 2 related queries/ });
  const dashed = svg.querySelectorAll('path[stroke-dasharray]');
  expect(dashed).toHaveLength(1);
  expect(within(screen.getByLabelText('Legend')).getByText('Inferred')).toBeInTheDocument();
});

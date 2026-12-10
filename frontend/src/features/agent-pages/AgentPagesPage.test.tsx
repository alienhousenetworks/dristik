import { render, screen, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';

const project = { project_id: 'prj_1', name: 'Acme', primary_domain: 'acmecrm.in', markets: [], competitors: [], domains: [], brand: { brand_name: 'Acme' } };
const now = new Date().toISOString();
const tokens = {
  original_html: 541, main_content_html: 267, extracted_content: 90, clean_html: 749, markdown: 223, jsonld: 307, removed_markup_overhead: 318,
  content_to_markup_ratio: 0.17, token_reduction_pct: 58.8, content_preservation_pct: 100, method: 'estimated',
};
const settings = {
  enabled: false, allowed_operators: ['OpenAI'], blocked_bots: [], custom_ranges: {}, allow_unverifiable: false, serve_markdown_on_accept: true,
  auto_update: true, auto_publish: false, require_separate_approver: false, check_interval_hours: 24, freshness_max_hours: 72,
  min_preservation: 90, max_added_words: 25, platform: null, origin_url: null, edge_timeout_ms: 1500,
};
const row = {
  page_id: 'axp_1', url: 'https://acmecrm.in/pricing', status: 'active', deployed_version_id: 'ver_1', latest_version_id: 'ver_2', source_status: 200,
  source_hash: 'h2', last_checked_at: now, last_changed_at: now, check_interval_hours: 24, serving_state: 'parity_drift', latest_status: 'pending_review',
  latest_version_no: 2, deployed_version_no: 1, validation: 'passed', tokens, issues: 2, title: 'Acme CRM Pricing',
};
const validation = { status: 'passed', fact_issues: [], checks: [{ code: 'prices_preserved', label: 'Every price preserved', status: 'pass', detail: '2 prices found and kept.' }] };
const light = (n: number, status: string, hash: string) => ({
  version_id: `ver_${n}`, page_id: 'axp_1', version_no: n, origin: 'manual', status, source_url: row.url, content_hash: hash, artifact_hash: 'a',
  tokens, validation, parity: null, created_by: 'u', created_at: now, approved_by: null, approved_at: null, review_note: null,
  published_at: status === 'published' || status === 'superseded' ? now : null, base_version_id: n > 1 ? `ver_${n - 1}` : null,
});
const version = {
  ...light(2, 'pending_review', 'h2'), url: row.url, clean_html: '<html></html>', markdown: '# Acme CRM pricing\n\n| Starter | ₹999 |', jsonld: { source: [], generated: [] },
  metadata: {}, proposal: null, is_deployed: false, recommendations: [],
  issues: [{ code: 'missing_description', severity: 'medium', message: 'No meta description.', fix: 'add_description' }],
  extraction: {
    title: 'Acme CRM Pricing', canonical: row.url, canonical_declared: row.url, description: '', lang: 'en', robots: '', main_content_source: 'main element',
    headings: [{ level: 1, text: 'Acme CRM pricing' }], heading_issues: [], entities: [], product: null, tables: [], lists: [], faqs: [],
    internal_links: [], external_references: [], author: 'Priya Shah', published: '2026-03-01', modified: null, structured_data_types: ['Organization'],
    prices: ['₹999', '₹2,499'], key_facts: [], word_count: 64, page_word_count: 80,
  },
  report: {
    removed: [{ category: 'tracking_scripts', label: 'Tracking scripts', count: 1, bytes: 80, tokens: 20, samples: ['googletagmanager.com'] }],
    preserved: { headings: 3, paragraphs: 3, prices: ['₹999', '₹2,499'], prices_missing: [], numbers_missing: [] },
    added: { words_not_in_source: 0, generated_structured_data: ['WebPage'] }, hashes: { content: 'h2' },
  },
};
const responses: Record<string, unknown> = {
  '/overview': { settings, pages: 1, published: 1, serving: 0, pending_review: 1, failed_validation: 0, drift: 1, stale: 0, avg_token_reduction_pct: 58.8,
    requests_30d: { served: 4, fell_back: 2, by_bot: { GPTBot: 4 }, fallback_reasons: { verification_failed: 2 } }, rows: [row] },
  '/review': { versions: [{ ...light(2, 'pending_review', 'h2'), url: row.url }] },
  '/meta': { options: { add_description: 'Use the first paragraph as the description.' }, platforms: { cloudflare: 'Cloudflare Workers', fastly: 'Fastly (VCL)' },
    bots: [], reasons: {}, statuses: {}, token_method: 'estimated', compiler: 'axp' },
  '/settings': settings,
  '/pages': { pages: [row] },
  '/pages/axp_1': { ...row, deployed_version_id: 'ver_3', versions: [light(3, 'published', 'h2'), light(2, 'rejected', 'h2'), light(1, 'superseded', 'h1')], events: [{ event_id: 'e1', page_id: 'axp_1', kind: 'source_changed', detail: { similarity: 0.9 }, created_at: now }],
    deployments: [{ deploy_id: 'd1', page_id: 'axp_1', version_id: 'ver_1', action: 'publish', target: 'cloudflare', status: 'completed', detail: { version_no: 1 }, actor: 'u', created_at: now }],
    audit: { analysis_id: 'run_1', weakness: 6, findings: [{ title: 'Missing FAQ markup', severity: 'high', category: 'aeo', pillar: 'AEO', rule_id: null, recommendation: 'Add FAQ markup.' }] } },
  '/pages/axp_1/performance': { page_id: 'axp_1', url: row.url, days: 90, first_published_at: now, serving_state: 'serving',
    delivery: { served: 7, fell_back: 3, by_day: [], by_bot: { GPTBot: { served: 7, fell_back: 1 } }, fallback_reasons: { verification_failed: 3 } },
    tokens_saved_per_request: 318,
    ai_citations: { status: 'MEASURED', citations: 2, engines: { chatgpt: 2 }, basis: 'Share of valid AI answers that cite this page.', recent: [],
      before: { value: 10, numerator: 1, denominator: 10, status: 'MEASURED' }, after: { value: 25, numerator: 2, denominator: 8, status: 'MEASURED' } } },
  '/candidates': { candidates: [
    { url: 'https://acmecrm.in/blog', title: 'Blog', word_count: 300, findings: 2, weakness: 9, top_issues: ['Thin content', 'No author'], audit_analysis_id: 'run_1' },
    { url: 'https://acmecrm.in/about', title: 'About', word_count: 300, findings: 0, weakness: 0, top_issues: [], audit_analysis_id: 'run_1' }] },
  '/versions/ver_2': version,
  '/versions/ver_1/diff/ver_2': { diff: '-| Growth | ₹2,499 |\n+| Growth | ₹2,999 |', lines_added: 1, lines_removed: 1, from: { version_no: 1 }, to: { version_no: 2 }, tokens: { from: 1, to: 1 } },
  '/tokens': { method: 'estimated', pages: [{ page_id: 'axp_1', url: row.url, version_no: 1, ...tokens }], total_original: 541, total_markdown: 223, total_reduction_pct: 58.8 },
  '/cache-health': { reasons: {}, policy: { resolve: 'never cached' }, pages: [{ page_id: 'axp_1', url: row.url, state: 'parity_drift', deployed_version_id: 'ver_1', deployed_version_no: 1,
    edge_cache_key: '/api/v1/axp/edge/page/ver_1', parity: { status: 'drift', detail: 'changed' }, checked_hours_ago: 1, freshness_max_hours: 72, fresh: true,
    next_check_in_hours: 23, source_status: 200, last_changed_at: now, requests_7d: { served: 4, fell_back: 2, reasons: { parity_drift: 2 }, last_served_at: now } }] },
  '/bot-access': { enabled: false, robots: { 'https://acmecrm.in': 'loaded' }, pages: 1, reasons: {}, bots: [
    { token: 'GPTBot', operator: 'OpenAI', purpose: 'training', verification_method: 'published IP ranges', verifiable: true, policy: 'eligible', robots_disallowed_pages: [], requests_30d: { served: 4 } },
    { token: 'ClaudeBot', operator: 'Anthropic', purpose: 'training', verification_method: 'none published', verifiable: false, policy: 'unverifiable', robots_disallowed_pages: [], requests_30d: {} },
  ] },
  '/edge/keys': { keys: [] },
  '/deployments': { deployments: [], keys: [] },
};

const { get } = vi.hoisted(() => ({ get: vi.fn(async (_path: string, _q?: unknown): Promise<unknown> => ({})) }));
get.mockImplementation(async (path: string) => responses[path.replace('/projects/prj_1/agent-pages', '')] ?? {});
vi.mock('@/stores/projectStore', () => ({ useActiveProject: () => ({ project, isLoading: false }) }));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return { ...actual, api: { ...actual.api, get } };
});

import { AgentPagesPage } from './AgentPagesPage';

function renderAt(q: string) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[`/geo/agent-pages?${q}`]}><AgentPagesPage /></MemoryRouter>
    </QueryClientProvider>,
  );
}

test('overview lists the nine screens, delivery state and pages that changed', async () => {
  renderAt('');
  expect(await screen.findByText(/Delivery is/)).toBeInTheDocument();
  const nav = screen.getByRole('navigation', { name: 'Agent Pages screens' });
  expect(within(nav).getAllByRole('button')).toHaveLength(9);
  expect(screen.getByText('Page changed: not served')).toBeInTheDocument();
  expect(screen.getByText(/4/, { selector: 'b' })).toBeInTheDocument();
});

test('compiler shows issues, safety checks and the approval step', async () => {
  renderAt('view=compiler&focus=axp_1');
  expect(await screen.findByText('No meta description.')).toBeInTheDocument();
  expect(await screen.findByText('Every price preserved.')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Approve' })).toBeInTheDocument();
  expect(screen.getByText('Missing FAQ markup')).toBeInTheDocument(); // the audit's findings for this page
});

test('compiler shows how a published page performs before and after publishing', async () => {
  renderAt('view=compiler&focus=axp_1');
  expect(await screen.findByText('Served to verified AI crawlers')).toBeInTheDocument();
  expect(screen.getByText('318')).toBeInTheDocument();
  expect(screen.getByText('25%')).toBeInTheDocument();
  expect(screen.getByText(/verification failed \(3\)/)).toBeInTheDocument();
});

test('page picker lists the weakest crawled pages first with their audit issues', async () => {
  const { fireEvent } = await import('@testing-library/react');
  renderAt('');
  fireEvent.click(await screen.findByRole('button', { name: 'Pick from the latest crawl' }));
  expect(await screen.findByText('2 audit issues: Thin content · No author')).toBeInTheDocument();
  expect(screen.getByText('No open audit issues')).toBeInTheDocument();
  const adds = screen.getAllByRole('button', { name: /^Add acmecrm\.in/ });
  expect(adds[0]).toHaveAccessibleName('Add acmecrm.in/blog');
});

test('original vs optimised shows what was removed, what was kept and the diff', async () => {
  renderAt('view=compare&focus=ver_2');
  expect(await screen.findByText('Tracking scripts')).toBeInTheDocument();
  expect(screen.getByText(/Prices kept: ₹999, ₹2,499/)).toBeInTheDocument();
  expect(await screen.findByText(/Changes from v1 to v2/)).toBeInTheDocument();
});

test('bot accessibility marks unverifiable crawlers and cache health shows parity', async () => {
  renderAt('view=bots');
  expect(await screen.findByText('Unverifiable: not served')).toBeInTheDocument();
  expect(screen.getByText('published IP ranges')).toBeInTheDocument();
});

test('rollback manager warns when an earlier version no longer matches the live page', async () => {
  renderAt('view=rollback&focus=axp_1');
  expect(await screen.findByText(/it will not be served until the page matches it again/)).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Roll back' })).toBeInTheDocument();
});

test('token, cache, edge and version screens render', async () => {
  const t = renderAt('view=tokens');
  expect(await screen.findByText('58.8%', { selector: 'span' })).toBeInTheDocument();
  t.unmount();
  const c = renderAt('view=cache');
  expect(await screen.findByText('No: changed')).toBeInTheDocument();
  c.unmount();
  const e = renderAt('view=edge');
  expect(await screen.findByText('Create edge key')).toBeInTheDocument();
  e.unmount();
  renderAt('view=versions&focus=axp_1');
  expect(await screen.findByText('Live page changed')).toBeInTheDocument();
});

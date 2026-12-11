import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';

const project = { project_id: 'prj_1', name: 'Acme', primary_domain: 'acmecrm.io', markets: [], competitors: [], domains: [] };
const now = new Date().toISOString();
const P = '/projects/prj_1';
const order = ['research', 'generation', 'seo', 'geo', 'citation', 'brand', 'duplicate', 'evidence', 'approval', 'publishing'];
const labels: Record<string, string> = { research: 'Research', generation: 'Content generation', seo: 'SEO validation', geo: 'GEO validation',
  citation: 'Citation readiness', brand: 'Brand FactCheck', duplicate: 'Duplicate content check', evidence: 'Evidence validation', approval: 'Human approval', publishing: 'Publishing' };
const gate = (status: string, summary: string, extra = {}) => ({ status, summary, findings: [], ...extra });

const studioMeta = {
  formats: [{ key: 'blog_post', label: 'Blog post', words: 1200, schema: ['Article', 'FAQPage'], structure: 'Answer first.' },
    { key: 'faq', label: 'FAQ', words: 800, schema: ['FAQPage'], structure: 'Questions.' }],
  statuses: ['DRAFT'], gates: order.map((k) => ({ key: k, label: labels[k], hard: ['research', 'generation', 'brand', 'duplicate', 'evidence', 'approval'].includes(k) })),
  integrations: [{ integration_id: 'int_wp', name: 'Blog', provider: 'wordpress', target_url: 'https://blog.acmecrm.io', status: 'active', native: true, settings: {} }],
  models: [{ id: 'platform', label: 'Dristik default', available: true }], publish_credits: 15,
};
const gates = {
  version: 2, sha256: 'abc123def4567890', run_at: now, run_by: 'owner@acme.io', order, labels, blocking: ['evidence'], advisory_failures: [], ready_for_review: false,
  gates: {
    research: gate('pass', '1 sources and 2 approved claims'), generation: gate('pass', 'Written by a person; 120 words. Completing generation is not a pass for any other gate.'),
    seo: gate('warn', '60/100 on 8 checks'), geo: gate('pass', 'AI readiness 74/100', { dimensions: { parseability: 80 } }),
    citation: gate('warn', 'Citation readiness 52/100', { score: 52, factors: [{ key: 'answer', label: 'Direct answer', score: 70 }] }),
    brand: gate('fail', '0 conflict(s); 1 brand-rule finding(s)', { findings: [{ severity: 'fail', message: 'Uses forbidden term “cheap” (1×).' }],
      manual_checks: ['Tone matches: Plain and direct'], used_terms: ['pipeline'] }),
    duplicate: gate('pass', 'Compared with 2 page(s); highest overlap 3%', { compared: 2 }),
    evidence: gate('fail', '2 supported, 1 unsupported', { counts: { checked: 3, supported: 2, unsupported: 1, needs_verification: 0, customer_facts: 1, external: 1 },
      method: 'Statements must cite evidence.' }),
    approval: gate('pending', 'Not yet submitted for review.'), publishing: gate('pending', 'Not published.'),
  },
};
const evidenceRows = [
  { text: 'Plans start at $12 per user per month.', raw: '', kinds: ['specification'], state: 'supported', severity: null, origin: ['customer_fact'], problems: [], verification_requests: [],
    support: [{ ref: 'C:clm1', type: 'customer_fact', statement: 'AcmeCRM plans start at $12 per user per month.' }] },
  { text: 'Customers see a 37% increase in win rates.', raw: '', kinds: ['statistic'], state: 'unsupported', severity: 'fail', origin: [], support: [],
    problems: ['No evidence is cited for this statistic.'], verification_requests: [] },
];
const content = {
  content_id: 'cnt_1', title: 'How to migrate your CRM', format: 'blog_post', target_prompt: 'how long does a crm migration take', target_keyword: 'crm migration', market: '',
  target_url: null, mode: 'create', status: 'DRAFT', current_version: 2, approved_version: null, published_version: null, research_id: 'res_1', published_url: null,
  published_at: null, created_by: 'owner@acme.io', created_at: now, updated_at: now, gate_summary: Object.fromEntries(order.map((k) => [k, gates.gates[k as keyof typeof gates.gates].status])),
};
const detail = {
  ...content,
  versions: [{ version: 2, sha256: 'abc', source: 'edited', note: 'Fix', created_by: 'owner@acme.io', created_at: now, gates_run_at: now, chars: 500 },
    { version: 1, sha256: 'def', source: 'generated', note: '', created_by: 'owner@acme.io', created_at: now, gates_run_at: now, chars: 520 }],
  current: { content_id: 'cnt_1', version: 2, markdown: '# How to migrate\n\nPlans start at $12 [C:clm1].', schema_jsonld: '{"@context":"https://schema.org"}', sha256: 'abc123def4567890',
    source: 'edited', note: 'Fix', created_by: 'owner@acme.io', created_at: now, gates_run_at: now, gates, evidence: evidenceRows, generation: {} },
  research: {
    prompt: 'how long does a crm migration take', keyword: 'crm migration', market: { country: 'US', language: 'en' }, format: 'blog_post', target_url: null,
    summary: { ai_cited: 'ok', serp: 'not_requested' },
    blocks: {
      intent: { status: 'ok', intent: 'informational', method: 'Inferred from wording.' }, related_questions: { status: 'not_requested', questions: [] },
      fanouts: { status: 'ok', queries: ['crm data migration checklist'], method: 'Related searches plus tracked prompts.' },
      ai_cited: { status: 'ok', runs: 4, engines: ['chatgpt'], pages: [{ url: 'https://rival.com/crm-migration', times: 3, engines: ['chatgpt'] }] },
      competitor_pages: { status: 'ok', pages: [{ url: 'https://rival.com/crm-migration', status: 'ok', title: 'CRM migration guide', words: 900, schema_types: ['Article'], source_id: 'S1' }] },
      existing_content: { status: 'none_found', pages: [] },
      brand: { status: 'ok', profile_version: 3, claims: [{ claim_id: 'clm1', category: 'pricing', statement: 'AcmeCRM plans start at $12 per user per month.' }] },
      structured_data: { status: 'ok', format_types: ['Article', 'FAQPage'], competitor_types: [{ type: 'Article', pages: 1 }] },
    },
    sources: [{ id: 'S1', kind: 'competitor_page', title: 'CRM migration guide', url: 'https://rival.com/crm-migration', text: 'Migration takes 2 to 6 weeks.', origin: 'external' }],
  },
  reviews: [], publishes: [], format_spec: studioMeta.formats[0],
};
const approved = { ...detail, status: 'APPROVED', approved_version: 2, current: { ...detail.current, gates: { ...gates, blocking: [] } },
  reviews: [{ review_id: 'r1', version: 2, sha256: 'abc123def4567890', action: 'approved', from_status: 'IN_REVIEW', to_status: 'APPROVED', actor: 'lead@acme.io', note: '', at: now }] };
const publishRow = { publish_id: 'pub_1', content_id: 'cnt_1', version: 2, integration_id: 'int_wp', provider: 'wordpress', operation: 'create', status: 'live', scheduled_for: null,
  published_url: 'https://blog.acmecrm.io/how-to-migrate', message: 'Created WordPress post 101 (status publish).', rollback_supported: 1, credits_charged: 15,
  verification: { status: 'verified', detail: '3 of 3 sample passages found on the page' }, created_by: 'lead@acme.io', created_at: now, executed_at: now, rolled_back_at: null, rolled_back_by: null };

const outreachMeta = {
  types: { product_inclusion: { label: 'Product inclusion', goal: 'Ask to be considered.' }, correction_request: { label: 'Correction request', goal: 'Fix it.' } },
  statuses: ['DISCOVERED', 'QUALIFIED'], models: [{ id: 'platform', label: 'Dristik default', available: true }],
  score_method: { factors: [{ key: 'topical_relevance', label: 'Topical relevance', weight: 0.2 }, { key: 'domain_quality', label: 'Domain quality', weight: 0.12 }], rule: 'Weighted average over measured factors only.' },
  authorisation: null,
};
const prospect = {
  prospect_id: 'prs_1', domain: 'crmreviews.net', url: 'https://crmreviews.net/best', title: 'Best CRM', kind: 'review', status: 'QUALIFIED', score: 71, campaign_id: null,
  factors: { factors: { topical_relevance: { score: 60, detail: '4 terms match' }, domain_quality: { score: null, detail: 'Not sourced: run discovery with the backlink gap.' } },
    eligibility: { eligible: true, blockers: [] } },
  reasons: ['Cited in 3 live AI answers (source: ai answers)'], evidence: [{ source: 'ai_answers', detail: 'Cited in 3 live AI answers', url: 'https://crmreviews.net/best' }],
  contacts: [{ email: 'editor@crmreviews.net', source: 'https://crmreviews.net/best', basis: "Published on the prospect's page" }],
  inspection: { status: 'ok', url: 'https://crmreviews.net/best', title: 'Best CRM', emails: ['editor@crmreviews.net'], contact_pages: [], links_to_you: [], mentions_brand: false, competitor_links: { 'rival.com': 1 } },
  our_url: null, published_url: null, do_not_contact: 0, verification: null, discovered_at: now, updated_at: now,
};
const message = { message_id: 'msg_1', prospect_id: 'prs_1', campaign_id: null, kind: 'initial', outreach_type: 'product_inclusion', subject: 'AcmeCRM for your list',
  body: 'Hi, AcmeCRM serves 4,000 sales teams [C:clm2].', status: 'APPROVED', to_email: 'editor@crmreviews.net', approved_by: 'lead@acme.io', approved_at: now, sent_at: null,
  delivery_status: null, delivery_detail: null, follow_up_at: null, created_by: 'owner@acme.io', created_at: now, validation: { status: 'pass', problems: [] }, domain: 'crmreviews.net', score: 71 };
const perf = { prospects: 2, by_status: {}, messages_sent: 1, follow_ups_sent: 0, delivery_not_configured: 0, delivery_failed: 0, contacted: 1, responded: 1, response_rate: 100,
  published: 1, verified_backlinks: 1, ai_citations_of_published: 2 };

let current: unknown = detail;
const responses = (path: string): unknown => ({
  [`${P}/studio/meta`]: studioMeta, [`${P}/studio/content`]: [content], [`${P}/studio/content/cnt_1`]: current, [`${P}/studio/review-queue`]: [],
  [`${P}/studio/publishes`]: [publishRow],
  [`${P}/studio/content/cnt_1/preview`]: { provider: 'wordpress', integration: 'Blog', action: 'Create a new post with status “publish”.', slug: 'how-to-migrate', title: 'How to migrate',
    html: '<p>Plans start at $12.</p>', markdown: '', words: 4 },
  [`${P}/studio/content/cnt_1/performance`]: { status: 'measured', published_at: now, url: 'https://blog.acmecrm.io/how-to-migrate', window_days: 14, days_since: 14, note: 'Associations, not proof.',
    metrics: { rankings: { status: 'not_measured', reason: 'The target keyword is not rank-tracked.' }, ai_citations: { status: 'measured', before: 0, after: 3 },
      prompt_visibility: { status: 'measured', cited_rate_before: 0, cited_rate_after: 25 }, ai_referrals: { status: 'not_measured', reason: 'Install the Dristik site tag.' },
      conversions: { status: 'not_measured', reason: 'Install the Dristik site tag.' }, revenue: { status: 'not_measured', reason: 'Install the Dristik site tag.' } },
    next_actions: ['Install the Dristik site tag to connect this page to AI referral traffic, conversions and revenue.'] },
  [`${P}/outreach/meta`]: outreachMeta, [`${P}/outreach/prospects`]: [prospect], [`${P}/outreach/prospects/prs_1`]: { ...prospect, messages: [message], history: [
    { event_id: 'e1', kind: 'discovered', summary: 'Discovered from ai_answers', actor: 'owner@acme.io', at: now, detail: {} }] },
  [`${P}/outreach/campaigns`]: [], [`${P}/outreach/approvals`]: [message], [`${P}/outreach/results`]: { overall: perf, prospects: [] },
}[path]);

const { get, post, put, del } = vi.hoisted(() => ({
  get: vi.fn(async (_p: string, _q?: unknown): Promise<unknown> => ({})),
  post: vi.fn(async (_p: string, _b?: unknown): Promise<unknown> => ({})),
  put: vi.fn(async (_p: string, _b?: unknown): Promise<unknown> => ({})),
  del: vi.fn(async (_p: string): Promise<unknown> => ({})),
}));
get.mockImplementation(async (path: string) => responses(path) ?? {});
vi.mock('@/stores/projectStore', () => ({ useActiveProject: () => ({ project, isLoading: false }) }));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return { ...actual, api: { ...actual.api, get, post, put, delete: del } };
});

import { ApiError } from '@/api/client';
import { ContentStudioPage } from './ContentStudioPage';
import { OutreachPage } from './OutreachPage';

const apiErr = (message: string) => new ApiError({ status: 422, endpoint: 'x', detail: JSON.stringify({ message }), requestId: null, rawBody: { detail: { message } } });

function renderAt(el: React.ReactElement, url: string) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[url]}>{el}</MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => { current = detail; post.mockReset(); post.mockImplementation(async () => ({})); });

test('studio has eight screens and shows the research the writer used', async () => {
  renderAt(<ContentStudioPage />, '/content/geo-studio?view=research&content=cnt_1');
  const nav = screen.getByRole('navigation', { name: 'Content Studio screens' });
  expect(within(nav).getAllByRole('button')).toHaveLength(8);
  expect(await screen.findByText('Citable sources the writer may use (1)')).toBeInTheDocument();
  expect(screen.getByRole('link', { name: 'Download GEO content & outreach report as PDF' })).toBeInTheDocument();
  expect(screen.getAllByText('CRM migration guide').length).toBeGreaterThan(0);
  expect(screen.getByText('C:clm1')).toBeInTheDocument();
  expect(screen.getByText('crm data migration checklist')).toBeInTheDocument();
  fireEvent.click(screen.getByText('Generate and run gates'));
  await waitFor(() => expect(post).toHaveBeenCalledWith(`${P}/studio/content/cnt_1/generate`, { model: 'platform', instructions: '', max_cost_usd: 1 }));
});

test('creating a piece posts the brief and opens its research', async () => {
  post.mockImplementationOnce(async () => ({ ...detail, content_id: 'cnt_new' }));
  renderAt(<ContentStudioPage />, '/content/geo-studio');
  expect(await screen.findByText('How to migrate your CRM')).toBeInTheDocument();
  const form = screen.getByText('New piece').closest('div')!.parentElement!;
  fireEvent.change(within(form).getByLabelText('Title'), { target: { value: 'CRM FAQ' } });
  fireEvent.change(within(form).getByLabelText('Target AI prompt'), { target: { value: 'what is a crm' } });
  fireEvent.click(within(form).getByText('Create'));
  await waitFor(() => expect(post).toHaveBeenCalledWith(`${P}/studio/content`, expect.objectContaining({ title: 'CRM FAQ', format: 'blog_post', target_prompt: 'what is a crm', target_url: null })));
});

test('editor shows the gate pipeline and blocking gates; submit errors are shown', async () => {
  post.mockImplementation(async (path: string) => {
    if (path.endsWith('/transition')) throw apiErr('These gates must pass before review: Evidence validation.');
    return {};
  });
  renderAt(<ContentStudioPage />, '/content/geo-studio?view=editor&content=cnt_1');
  expect(await screen.findByText('Blocking: Evidence validation.')).toBeInTheDocument();
  expect(screen.getByLabelText('Content markdown')).toHaveValue('# How to migrate\n\nPlans start at $12 [C:clm1].');
  expect(screen.getByText(/Completing generation is not a pass/)).toBeInTheDocument();
  fireEvent.click(screen.getByText('Submit for review'));
  expect(await screen.findByText('These gates must pass before review: Evidence validation.')).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText('Content markdown'), { target: { value: 'New text' } });
  fireEvent.click(screen.getByText('Save as new version'));
  await waitFor(() => expect(put).toHaveBeenCalledWith(`${P}/studio/content/cnt_1`, expect.objectContaining({ markdown: 'New text' })));
});

test('evidence panel separates customer facts from unsupported claims; brand view lists findings and checklist', async () => {
  const { unmount } = renderAt(<ContentStudioPage />, '/content/geo-studio?view=evidence&content=cnt_1');
  expect(await screen.findByText('Customers see a 37% increase in win rates.')).toBeInTheDocument();
  expect(screen.getByText('No evidence is cited for this statistic.')).toBeInTheDocument();
  expect(screen.queryByText('Plans start at $12 per user per month.')).not.toBeInTheDocument();  // problems only by default
  fireEvent.change(screen.getAllByRole('combobox')[0]!, { target: { value: 'all' } });
  expect(await screen.findByText('Plans start at $12 per user per month.')).toBeInTheDocument();
  expect(screen.getByText('Customer fact')).toBeInTheDocument();
  unmount();
  renderAt(<ContentStudioPage />, '/content/geo-studio?view=brand&content=cnt_1');
  expect(await screen.findByText('Uses forbidden term “cheap” (1×).')).toBeInTheDocument();
  expect(screen.getByLabelText('Tone matches: Plain and direct')).not.toBeChecked();
});

test('publishing manager previews, publishes the approved version and shows verified history', async () => {
  current = approved;
  renderAt(<ContentStudioPage />, '/content/geo-studio?view=publishing&content=cnt_1');
  expect(await screen.findByText(/Create a new post with status/)).toBeInTheDocument();
  expect(screen.getByTitle('Publish preview')).toHaveAttribute('sandbox', '');
  expect(await screen.findByText('3 of 3 sample passages found on the page')).toBeInTheDocument();
  fireEvent.click(screen.getByText('Publish now (15 credits)'));
  await waitFor(() => expect(post).toHaveBeenCalledWith(`${P}/studio/content/cnt_1/publish`, { integration_id: 'int_wp', scheduled_for: null }));
  fireEvent.click(screen.getByText('Roll back'));
  await waitFor(() => expect(post).toHaveBeenCalledWith(`${P}/studio/publishes/pub_1/rollback`, {}));
});

test('performance shows measured and not-measured metrics with reasons', async () => {
  current = { ...approved, status: 'PUBLISHED' };
  renderAt(<ContentStudioPage />, '/content/geo-studio?view=performance&content=cnt_1');
  expect(await screen.findByText('The target keyword is not rank-tracked.')).toBeInTheDocument();
  expect(screen.getByText('AI citations of the page').parentElement!.parentElement!).toHaveTextContent('Before 0 → after 3');
  expect(screen.getAllByText('Install the Dristik site tag.').length).toBe(3);
});

test('outreach has seven screens; opportunity shows selection reasons and unmeasured factors', async () => {
  renderAt(<OutreachPage />, '/geo/outreach?view=opportunities&prospect=prs_1');
  expect(screen.getByRole('link', { name: 'Download GEO content & outreach report as PDF' })).toBeInTheDocument();
  const nav = screen.getByRole('navigation', { name: 'Outreach screens' });
  expect(within(nav).getAllByRole('button')).toHaveLength(7);
  expect(await screen.findByText('Not sourced: run discovery with the backlink gap.')).toBeInTheDocument();
  expect(screen.getByText('n/m')).toBeInTheDocument();
  expect(screen.getAllByText('Cited in 3 live AI answers', { exact: false }).length).toBeGreaterThan(0);
  expect(screen.getAllByText('editor@crmreviews.net', { exact: false }).length).toBeGreaterThan(0);
});

test('outreach approval queue sends approved messages and shows why sending failed', async () => {
  post.mockImplementation(async (path: string) => {
    if (path.endsWith('/send')) throw apiErr('External outreach needs an active authorisation from the customer.');
    return {};
  });
  renderAt(<OutreachPage />, '/geo/outreach?view=approvals');
  expect(await screen.findByText('AcmeCRM for your list')).toBeInTheDocument();
  fireEvent.click(screen.getByText('Send'));
  expect(await screen.findByText('External outreach needs an active authorisation from the customer.')).toBeInTheDocument();
});

test('campaign manager records the customer authorisation', async () => {
  renderAt(<OutreachPage />, '/geo/outreach?view=campaigns');
  fireEvent.change(await screen.findByPlaceholderText('Sender name'), { target: { value: 'Sam' } });
  fireEvent.change(screen.getByPlaceholderText('Reply-to email'), { target: { value: 'sam@acmecrm.io' } });
  fireEvent.change(screen.getByPlaceholderText(/Authorisation statement/), { target: { value: 'I approve outreach on behalf of AcmeCRM.' } });
  fireEvent.click(screen.getByText('Record authorisation'));
  await waitFor(() => expect(post).toHaveBeenCalledWith(`${P}/outreach/authorisation`, expect.objectContaining({
    sender_name: 'Sam', reply_to: 'sam@acmecrm.io', outreach_types: ['product_inclusion', 'correction_request'], daily_limit: 20 })));
});

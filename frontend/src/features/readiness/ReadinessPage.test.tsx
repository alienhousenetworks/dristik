import { fireEvent, render, screen, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';

const project = { project_id: 'prj_1', name: 'Acme', primary_domain: 'acmecrm.io', markets: [], competitors: [], domains: [] };
const now = new Date().toISOString();
const concepts = [
  { key: 'readiness', label: 'Readiness score', meaning: 'Deterministic evaluation. Not a probability.' },
  { key: 'likelihood', label: 'Citation likelihood', meaning: 'Shown only when the model passed validation.' },
  { key: 'actual', label: 'Actual citation', meaning: 'Observed, never inferred.' },
];
const dims = ['crawlability', 'parseability', 'structured_data', 'token_efficiency', 'trust', 'quotability'];
const check = (id: string, label: string, status: string, detail: string, evidence: unknown = {}) => ({ id, label, status, score: status === 'pass' ? 1 : status === 'fail' ? 0 : null, weight: 1, detail, evidence });
const result = {
  scoring_version: 'readiness-1.0', extractor_version: 'extract-1.0', page_type: 'article', overall: 72.5, band: 'fair',
  note: 'Readiness measures how accessible and usable the page is to AI systems. It is not a probability of being cited.',
  quotable_passages: [{ index: 0, heading: 'What is CRM?', text: 'CRM software is a system that stores customer interactions.', words: 9, score: 1, strengths: ['defines a term'], weaknesses: [] }],
  tokens: {},
  dimensions: Object.fromEntries(dims.map((d) => [d, {
    key: d, label: d === 'structured_data' ? 'Structured data' : d, about: 'About.', weight: 15, score: 70, band: 'fair', counts: {},
    checks: d === 'structured_data'
      ? [check('schema_syntax', 'Schema syntax', 'fail', '2 JSON-LD block(s); 1 cannot be parsed.', { errors: [{ index: 1, error: 'Expecting property name' }] })]
      : d === 'crawlability' ? [check('sitemap', 'Sitemap inclusion', 'not_measured', 'The sitemap was not read.')]
        : [check(`${d}_ok`, `${d} check`, 'pass', 'Fine.')],
  }])),
};
const gradeLight = { grade_id: 'grd_1', url: 'https://acmecrm.io/blog/crm', url_key: 'acmecrm.io/blog/crm', owner: 'own', source: 'live', batch_id: null,
  scoring_version: 'readiness-1.0', content_sha256: 'c'.repeat(64), html_sha256: 'h'.repeat(64), status_code: 200, overall: 72.5, band: 'fair', page_type: 'article',
  title: 'What is CRM?', created_at: now, created_by: 'u', dimensions: Object.fromEntries(dims.map((d) => [d, 70])) };
const factors = [
  { key: 'direct_answerability', label: 'Direct answerability', weight: 15, score: 80, detail: 'Best passage covers 80% of the prompt.', evidence: {}, basis: null },
  { key: 'entity_coverage', label: 'Entity coverage', weight: 10, score: 33, detail: 'Missing: Salesforce, HubSpot.', evidence: {}, basis: 'cited_pages' },
];
const citation = { citation_version: 'citation-1.0', prompt: 'What is CRM software?', url: gradeLight.url, score: 61, band: 'fair', factors, best_passages: [],
  compared_with: ['https://rival.com/crm'], note: 'Citation readiness is a deterministic quality score for this prompt. It is not the probability of being cited.' };
const rec = {
  rec_id: 'rec_1', rec_key: 'k', kind: 'readiness', check_id: 'schema_syntax', dimension: 'structured_data', status: 'open',
  finding: 'Schema syntax: 1 JSON-LD block cannot be parsed.', url: gradeLight.url, url_key: gradeLight.url_key, prompt_id: 'prm_1', prompt_text: 'What is CRM software?',
  evidence: { grade_id: 'grd_1', check: 'schema_syntax', status: 'fail', data: { errors: [] } }, business_impact: 'A JSON-LD block that does not parse is ignored entirely.',
  suggested_correction: 'Fix the JSON-LD syntax errors.', priority: 'P1', priority_score: 0.7, expected_outcome: 'Check “Schema syntax” passes; overall readiness 72.5 → 78 (+5.5).',
  validation: 'Re-grade the URL; the check must report pass.', assignee: null, note: null, verified_grade_id: null,
  history: [{ at: now, event: 'found', by: 'grader' }], created_at: now, updated_at: now,
};
const responses: Record<string, unknown> = {
  '/overview': { pages_graded: 1, average: 72.5, bands: { fair: 1 }, dimensions: dims.map((d) => ({ key: d, label: d, weight: 15, average: 70 })),
    lowest: [{ grade_id: 'grd_1', url: gradeLight.url, overall: 72.5, band: 'fair', page_type: 'article', created_at: now }],
    queue: { by_status: { open: 3, verified: 1 }, open_by_priority: { P1: 2 } }, batch: null, actual_citations: { runs_30d: 10, runs_citing_you: 3, rate: 0.3 },
    model: { status: 'insufficient_data', reason: 'Not enough observed data: rows 12 of 200.' }, scoring_version: 'readiness-1.0', weights: {}, concepts },
  '/pages': [gradeLight],
  '/grades/grd_1': { ...gradeLight, result },
  '/grades/grd_1/evidence': { ...gradeLight, result, html_chars: 5000, html_truncated: false, context: { robots_txt: 'User-agent: *', sitemap_url_count: 2 },
    extraction: { main_method: 'main_element', headings: [{ level: 1, text: 'What is CRM?' }], faq: [], tables: [], stats: {}, external_links: [], dates: {}, byline: {},
      blocks: [{ type: 'p', text: 'CRM software is a system.' }], canonicals: [], metas: {},
      jsonld: [{ index: 0, ok: true, error: null, chars: 10, items: [{ '@type': 'BlogPosting' }] }, { index: 1, ok: false, error: 'Expecting property name', chars: 9, items: [], excerpt: '{bad json' }] } },
  '/citation': { concepts, model: { status: 'insufficient_data', reason: 'Not enough data.', model_id: null, metrics: null },
    prompts: [{ prompt_id: 'prm_1', prompt_text: 'What is CRM software?', tracked: true, readiness: { score: 61, url: gradeLight.url, assessment_id: 'cra_1', at: now },
      actual: { runs: 3, runs_citing_you: 1, rate: 0.333 }, likelihood: null }] },
  '/citation/assessments/cra_1': { assessment_id: 'cra_1', grade_id: 'grd_1', url: gradeLight.url, url_key: gradeLight.url_key, prompt_id: 'prm_1',
    prompt_text: 'What is CRM software?', score: 61, created_at: now, created_by: 'u', competitor_grade_ids: ['grd_c'],
    result: { ...citation, observed: { runs: 3, this_page_cited: 1, any_own_page_cited: 1, engines: {} }, prediction: { available: false, reason: 'No citation model has been trained for this project.' } } },
  '/model': { current: { model_id: 'mdl_1', status: 'insufficient_data', reason: 'Not enough observed data: rows 12 of 200.', trained_at: now, rows: 12, dataset_sha256: 'x' },
    in_use: null, history: [], requirements: { rows: 200, cited: 30 }, acceptance: { auc: 0.65, brier_skill: 0.05, ece: 0.1 }, concepts,
    dataset: { sufficiency: { have: { rows: 12, cited: 4 }, need: { rows: 200, cited: 30 }, short: {}, sufficient: false },
      coverage: { engine: [{ value: 'perplexity', rows: 12, cited: 4, cited_rate: 0.33 }], topic: [], market: [{ value: 'DE', rows: 12, cited: 4, cited_rate: 0.33 }], week: [], page_owner: [], from: now, to: now } } },
  '/compare': [{ comparison_id: 'cmp_1', prompt_id: 'prm_1', prompt_text: 'What is CRM software?', created_at: now }],
  '/compare/cmp_1': { comparison_id: 'cmp_1', prompt_id: 'prm_1', prompt_text: 'What is CRM software?', created_at: now, result: {
    status: 'compared', prompt_text: 'What is CRM software?', observed: { runs: 3, engines: {}, own_cited_runs: 1 }, own_pages_cited: {},
    columns: [
      { role: 'you', url: gradeLight.url, title: 'CRM', grade_id: 'grd_1', times_cited: 1, citation, profile: { answer_structure: { question_headings: 0, tables: 0, lists: 1, words: 400 }, evidence: { figures: 1, external_domains: 0 }, freshness: { latest_date: null, age_days: null }, schema: [], readiness: 72.5 } },
      { role: 'cited_competitor', url: 'https://rival.com/crm', title: 'Rival', grade_id: 'grd_c', times_cited: 3, engines: ['perplexity'], citation: { ...citation, score: 80 }, profile: { answer_structure: { question_headings: 3, tables: 1, lists: 2, words: 900 }, evidence: { figures: 6, external_domains: 3 }, freshness: { latest_date: '2026-11-01', age_days: 39 }, schema: ['article'], readiness: 85 } },
    ],
    missing_entities: ['Salesforce', 'HubSpot'], missing_subtopics: ['Data migration'], structure_and_evidence_gaps: ['1 of 1 cited page(s) use tables; yours has none.'],
    factor_gaps: [{ factor: 'entity_coverage', label: 'Entity coverage', you: 33, best_cited: 90, gap: 57, fix: 'Mention the missing entities.' }], failures: [], recommendations: [], note: 'Scores are deterministic.' } },
  '/queue': { items: [rec], counts: { by_status: { open: 1 }, open_by_priority: { P1: 1 } } },
};

const { get, post, patch } = vi.hoisted(() => ({
  get: vi.fn(async (_path: string, _q?: unknown): Promise<unknown> => ({})),
  post: vi.fn(async (_path: string, _b?: unknown): Promise<unknown> => ({})),
  patch: vi.fn(async (_path: string, _b?: unknown): Promise<unknown> => ({})),
}));
get.mockImplementation(async (path: string) => responses[path.replace('/projects/prj_1/readiness', '')] ?? {});
vi.mock('@/stores/projectStore', () => ({ useActiveProject: () => ({ project, isLoading: false }) }));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return { ...actual, api: { ...actual.api, get, post, patch } };
});

import { ReadinessPage } from './ReadinessPage';

function renderAt(q: string) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[`/geo/readiness?${q}`]}><ReadinessPage /></MemoryRouter>
    </QueryClientProvider>,
  );
}

test('overview has the ten screens and keeps readiness, likelihood and actual citation apart', async () => {
  renderAt('');
  expect(await screen.findByText('3 of 10 observed AI answers cited your site')).toBeInTheDocument();
  expect(screen.getByRole('link', { name: 'Download AI readiness report as PDF' })).toBeInTheDocument();
  expect(within(screen.getByRole('navigation', { name: 'AI readiness screens' })).getAllByRole('button')).toHaveLength(10);
  const legend = screen.getByLabelText('What the numbers mean');
  expect(within(legend).getByText('Readiness score')).toBeInTheDocument();
  expect(within(legend).getByText('Citation likelihood')).toBeInTheDocument();
  expect(screen.getByText('Not in use')).toBeInTheDocument();
});

test('score breakdown explains each check in words and proves reproducibility', async () => {
  post.mockResolvedValueOnce({ grade_id: 'grd_1', identical: true, overall: { stored: 72.5, recomputed: 72.5 }, differences: [], scoring_version: 'readiness-1.0' });
  renderAt('view=breakdown&focus=grd_1');
  expect(await screen.findByText('2 JSON-LD block(s); 1 cannot be parsed.')).toBeInTheDocument();
  expect(screen.getByText('Not measured')).toBeInTheDocument();
  expect(screen.getByText(/It is not a probability of being cited/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Reproduce score' }));
  expect(await screen.findByRole('status')).toHaveTextContent('identical score (72.5)');
  expect(post).toHaveBeenCalledWith('/projects/prj_1/readiness/grades/grd_1/reproduce', {});
});

test('citation dashboard shows actual citations and no likelihood without a validated model', async () => {
  renderAt('view=citation&focus=cra_1');
  expect(await screen.findByText('1 of 3 answers')).toBeInTheDocument();
  expect(screen.getByText('No validated model')).toBeInTheDocument();
  expect(await screen.findByText(/Citation likelihood: No citation model has been trained/)).toBeInTheDocument();
  expect(screen.getByText('Missing: Salesforce, HubSpot.')).toBeInTheDocument();
  expect(await screen.findByText(/Not trained: not enough data/)).toBeInTheDocument();
  expect(screen.getByText(/market:/).parentElement).toHaveTextContent('DE 12 (4 cited)');
});

test('competitor comparison lists cited pages, missing information and gaps', async () => {
  renderAt('view=compare&focus=cmp_1');
  expect(await screen.findByText('Salesforce, HubSpot')).toBeInTheDocument();
  expect(screen.getByText('Data migration')).toBeInTheDocument();
  expect(screen.getByText('cited 3× · perplexity')).toBeInTheDocument();
  expect(screen.getByText('Entity coverage: you 33, best cited page 90')).toBeInTheDocument();
});

test('evidence viewer shows the JSON-LD that failed to parse', async () => {
  renderAt('view=evidence&focus=grd_1');
  expect(await screen.findByText(/does not parse: Expecting property name/)).toBeInTheDocument();
  expect(screen.getByLabelText('JSON-LD block 2')).toHaveTextContent('{bad json');
  expect(screen.getByRole('link', { name: 'Stored HTML' })).toHaveAttribute('href', '/api/v1/projects/prj_1/readiness/grades/grd_1/source');
});

test('queue items show all nine fields and can be re-checked', async () => {
  post.mockResolvedValueOnce({ ...rec, status: 'verified', verified_grade_id: 'grd_2' });
  renderAt('view=queue&focus=rec_1');
  expect(await screen.findByText('Expected measurable outcome')).toBeInTheDocument();
  for (const f of ['Finding', 'Affected URL', 'Related prompt', 'Evidence', 'Business impact', 'Suggested correction', 'Priority', 'Validation procedure']) {
    expect(screen.getAllByText(f).length).toBeGreaterThan(0);
  }
  expect(screen.getByRole('button', { name: /Grade grd_1 · check “schema_syntax” \(fail\)/ })).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Re-check now' }));
  expect(await screen.findByText('Verified: the re-grade shows the check passing.')).toBeInTheDocument();
});

test('draft evaluation compares with the live page', async () => {
  post.mockResolvedValueOnce({ grade: { ...gradeLight, source: 'draft', overall: 80, result }, prompts: [],
    live: { grade_id: 'grd_1', overall: 72.5, dimensions: gradeLight.dimensions, created_at: now, delta: Object.fromEntries(dims.map((d) => [d, 5])) } });
  renderAt('view=draft');
  fireEvent.change(await screen.findByLabelText('Draft content'), { target: { value: '# CRM\n\nCRM software is a system.' } });
  fireEvent.click(screen.getByRole('button', { name: 'Evaluate draft' }));
  expect(await screen.findByText('+7.5')).toBeInTheDocument();
  expect(post).toHaveBeenLastCalledWith('/projects/prj_1/readiness/drafts', expect.objectContaining({ text: '# CRM\n\nCRM software is a system.' }));
});

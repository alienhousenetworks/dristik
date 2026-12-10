import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { vi } from 'vitest';

class RO { observe() {} unobserve() {} disconnect() {} }
(globalThis as unknown as { ResizeObserver: typeof RO }).ResizeObserver ??= RO;

const now = new Date().toISOString();
const project = { project_id: 'prj_1', primary_domain: 'acmecrm.io', is_default: true };
const metric = (key: string, label: string, dataset: string, unit = '', extra: Record<string, unknown> = {}) => ({
  key, label, dataset, aggregation: 'rate', definition: `${label} definition`, unit, lower_is_better: false, dimensions: ['date', 'competitor', 'prompt', 'ai_engine'],
  source: 'AI visibility observations', evidence: 'MEASURED', freshness_hours: 168, entity_scoped: true, ...extra,
});
const catalog = {
  groups: ['AI Visibility', 'CRO and Revenue'],
  datasets: [
    { key: 'ai_visibility', label: 'AI Visibility', group: 'AI Visibility', description: 'Answers from AI engines.', source: 'Tracked prompts', evidence: 'MEASURED',
      freshness_hours: 168, dimensions: ['date', 'competitor', 'prompt', 'ai_engine'], link: '/ai-visibility', windowed: false, sensitive: false,
      metrics: ['ai_visibility_pct', 'share_of_voice'], allowed: true },
    { key: 'conversions', label: 'Conversions and Revenue', group: 'CRO and Revenue', description: 'First-party conversions.', source: 'Dristik snippet', evidence: 'MEASURED',
      freshness_hours: 24, dimensions: ['date', 'page'], link: '/cro', windowed: false, sensitive: true, metrics: ['revenue'], allowed: false },
  ],
  dimensions: [{ key: 'date', label: 'Date' }, { key: 'competitor', label: 'Competitor' }, { key: 'prompt', label: 'Prompt' }, { key: 'ai_engine', label: 'AI engine' },
    { key: 'page', label: 'Page' }],
  metrics: [metric('ai_visibility_pct', 'AI Visibility %', 'ai_visibility', '%'), metric('share_of_voice', 'Share of Voice', 'ai_visibility', '%'),
    metric('revenue', 'Revenue', 'conversions', 'currency', { dimensions: ['date', 'page'] })],
  presets: ['last_28_days', 'last_90_days', 'custom'],
  examples: ['Which competitor gained the most AI citations this month?', 'Which prompts have the lowest brand visibility?'],
};
const coverage = [{ dataset: 'ai_visibility', label: 'AI Visibility', status: 'MEASURED', reason: null, rows_scanned: 42, last_data_at: now, evidence: 'MEASURED', freshness_hours: 168 },
  { dataset: 'conversions', label: 'Conversions and Revenue', status: 'RESTRICTED', reason: 'Your role cannot view this dataset.', rows_scanned: 0, last_data_at: null, evidence: 'MEASURED', freshness_hours: 24 }];
const plan = { metrics: ['ai_visibility_pct'], dimensions: ['competitor'], filters: [], date_range: { preset: 'last_28_days' }, compare: null, sort: null, limit: 50, chart: 'auto', granularity: 'day' };
const result = {
  plan, interpretation: 'AI Visibility % by competitor, 2026-11-13 to 2026-12-10.', date_range: { start: '2026-11-13', end: '2026-12-10', days: 28, compare: null },
  columns: [{ key: 'competitor', label: 'Competitor', kind: 'dimension' }, { key: 'ai_visibility_pct', label: 'AI Visibility %', kind: 'metric', unit: '%', lower_is_better: false }],
  rows: [{ competitor: 'Rival', ai_visibility_pct: 100 }, { competitor: 'AcmeCRM', ai_visibility_pct: 33.3 }], totals: { ai_visibility_pct: 33.3 }, rows_total: 2, truncated: false,
  metrics: [catalog.metrics[0]], coverage: [{ ...coverage[0], observations: { scheduled: 4, valid: 3 } }],
  warnings: ['AI Visibility: only 3 of 4 scheduled observations succeeded.'], explanations: ['AI Visibility % = answers mentioning ÷ valid answers: 1 ÷ 3 = 33.3%.'],
  sources: [{ dataset: 'ai_visibility', label: 'AI Visibility', source: 'Tracked prompts', evidence: 'MEASURED', link: '/ai-visibility' }],
  references: [{ dataset: 'ai_visibility', row: { competitor: 'Rival' }, records: [{ prompt: 'best crm', ai_engine: 'ChatGPT', url: 'https://rival.com/crm' }] }],
  chart: { type: 'bar', x: 'competitor', series: null, y: ['ai_visibility_pct'], compare: false, units: { ai_visibility_pct: '%' } },
  validation: { passed: true, checks: [{ check: 'tenant scope applied', passed: true }] }, executed_at: now, duration_ms: 12,
};
const answer = {
  seq: 1, question: 'Which competitor gained the most AI citations this month?', intent: 'query', interpreter: 'rules',
  headline: '**Rival** recorded the largest increase in Competitor Citations: 1 → 3 (+2).', interpretation: result.interpretation, metrics_used: result.metrics,
  date_range: result.date_range, coverage: result.coverage, result: { columns: result.columns, rows: result.rows, totals: result.totals, rows_total: 2, truncated: false, chart: result.chart },
  chart: result.chart, sources: result.sources, references: result.references, evidence: [{ prompt: 'crm with email sync', ai_engine: 'Gemini', url: 'https://rival.com/sync' }],
  warnings: result.warnings, explanations: result.explanations, validation: result.validation, plan, focus: { competitor: 'Rival' },
  suggestions: ['Which prompts caused the increase?', 'How was this calculated?'],
};
const report = { report_id: 'bir_1', title: 'Monthly AI', description: 'For the board', widgets: [{ widget_id: 'w1', title: 'Visibility', plan }], created_by: 'o@x.io', created_at: now, updated_at: now };
const share = { share_id: 'bish_1', report_id: 'bir_1', title: 'Monthly AI', expires_at: new Date(Date.now() + 7 * 86400000).toISOString(), revoked_at: null, views: 3,
  last_viewed_at: now, created_by: 'o@x.io', created_at: now, active: true, token: 'tok_live' };

let current: Record<string, unknown> = {};
function responses(path: string): unknown {
  if (path === '/bi/catalog') return catalog;
  if (path === '/bi/settings') return { sensitive_roles: ['owner', 'admin', 'analyst', 'system_admin'], analyst_llm: true, roles: ['system_admin', 'owner', 'admin', 'analyst', 'viewer'], sensitive_datasets: ['conversions'] };
  if (path.endsWith('/bi/coverage')) return coverage;
  if (path.endsWith('/bi/sessions')) return current.sessions ?? [];
  if (path.includes('/bi/sessions/')) return { session_id: 'bis_1', title: 'Q', created_at: now, updated_at: now, turns: current.turns ?? [] };
  if (path.endsWith('/bi/queries')) return [{ query_id: 'biq_1', title: 'Visibility by competitor', question: null, plan, chart: {}, created_by: 'o@x.io', created_at: now, updated_at: now }];
  if (path.endsWith('/bi/reports')) return [report];
  if (path.endsWith('/bi/shares')) return [share];
  if (path.endsWith('/bi/exports')) return [{ export_id: 'bix_1', kind: 'report', format: 'pdf', title: 'Monthly AI', ref_id: 'bir_1', status: 'ready', error: null, filename: 'Monthly AI.pdf',
    media_type: 'application/pdf', size_bytes: 20480, rows: 4, created_by: 'o@x.io', created_at: now, expires_at: now }];
  if (path.endsWith('/bi/history')) return [{ log_id: 'l1', user_id: 'o@x.io', source: 'analyst', question: 'Which pages lost citations?', plan, status: 'ok', error: null, rows: 2, duration_ms: 30, created_at: now },
    { log_id: 'l2', user_id: 'o@x.io', source: 'builder', question: null, plan: null, status: 'invalid', error: 'Unknown metric', rows: null, duration_ms: null, created_at: now }];
  if (path.startsWith('/public/bi-reports/')) {
    if (current.publicError) throw current.publicError;
    return { title: 'Monthly AI', description: 'For the board', generated_at: now, expires_at: share.expires_at, summary: ['Visibility: **Rival** has the highest AI Visibility %: **100%**.'],
      widgets: [{ title: 'Visibility', note: 'Tracked prompts only', error: null, result }] };
  }
  return undefined;
}

const { get, post, put, del } = vi.hoisted(() => ({
  get: vi.fn(async (_p: string, _q?: unknown): Promise<unknown> => ({})),
  post: vi.fn(async (_p: string, _b?: unknown): Promise<unknown> => ({})),
  put: vi.fn(async (_p: string, _b?: unknown): Promise<unknown> => ({})),
  del: vi.fn(async (_p: string): Promise<unknown> => ({})),
}));
get.mockImplementation(async (path: string) => responses(path) ?? {});
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return { ...actual, api: { ...actual.api, get, post, put, delete: del } };
});
vi.mock('@/stores/projectStore', () => ({ useActiveProject: () => ({ project, isLoading: false }) }));

import { ApiError } from '@/api/client';
import { BiPage } from './BiPage';
import { PublicBiReportPage } from './PublicBiReportPage';

function renderAt(url: string) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[url]}>
        <Routes>
          <Route path="/bi" element={<BiPage />} />
          <Route path="/r/bi/:token" element={<PublicBiReportPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function postRoutes(path: string, body?: unknown): unknown {
  if (path.endsWith('/bi/sessions')) return { session_id: 'bis_1', title: 'New analysis', created_at: now, updated_at: now };
  if (path.endsWith('/ask')) {
    const q = (body as { question: string }).question;
    current.turns = [...((current.turns as unknown[]) ?? []), { turn_id: `t${q}`, seq: 1, question: q, intent: 'query', interpreter: 'rules', answer: { ...answer, question: q }, created_at: now }];
    return { ...answer, question: q };
  }
  if (path.endsWith('/bi/query')) return result;
  if (path.endsWith('/bi/drill')) return { records: [{ prompt: 'best crm', ai_engine: 'ChatGPT', url: 'https://rival.com/crm', observed_at: now }], row: { competitor: 'Rival' }, note: null };
  if (path.endsWith('/dimension-values')) return { values: ['Rival', 'Beta'] };
  if (path.endsWith('/share')) return { ...share, share_id: 'bish_2', token: 'tok_new' };
  if (path.endsWith('/exports')) return { export_id: 'bix_2', kind: 'query', format: 'csv', title: 'q', status: 'ready', filename: 'q.csv' };
  return {};
}

beforeEach(() => {
  current = {};
  post.mockReset();
  post.mockImplementation(async (p: string, b?: unknown) => postRoutes(p, b));
});

test('eight BI screens; the explorer shows datasets, their status and the metric catalogue', async () => {
  renderAt('/bi');
  const nav = screen.getByRole('navigation', { name: 'BI screens' });
  expect(within(nav).getAllByRole('button').map((b) => b.textContent)).toEqual(['Data Explorer', 'Conversational Analyst', 'Query Builder', 'Chart Builder', 'Saved Reports',
    'Report Sharing', 'Export Center', 'Query History']);
  const ds = await screen.findByTestId('dataset-ai_visibility');
  await waitFor(() => expect(within(ds).getByText('measured')).toBeInTheDocument());
  expect(within(screen.getByTestId('dataset-conversions')).getByText('restricted')).toBeInTheDocument();
  expect(within(screen.getByTestId('dataset-conversions')).getByRole('button', { name: 'Revenue' })).toBeDisabled();
  expect(screen.getByText('AI Visibility % definition')).toBeInTheDocument();
  expect(screen.getByText('Data access policy')).toBeInTheDocument();
});

test('the analyst answers with a headline, every answer element and evidence, and follows up', async () => {
  renderAt('/bi?view=analyst');
  fireEvent.click(await screen.findByRole('button', { name: 'Which competitor gained the most AI citations this month?' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/projects/prj_1/bi/sessions/bis_1/ask', { question: 'Which competitor gained the most AI citations this month?' }));
  const a = await screen.findByTestId('answer');
  expect(within(a).getByText('Rival', { selector: 'strong' })).toBeInTheDocument();
  expect(within(a).getByTestId('interpretation')).toHaveTextContent('AI Visibility % by competitor');
  expect(within(a).getByText(/^Dates: 2026-11-13 to 2026-12-10/)).toBeInTheDocument();
  expect(within(a).getByLabelText('Missing-data warnings')).toHaveTextContent('only 3 of 4');
  expect(within(a).getByText(/1 ÷ 3 = 33.3%/)).toBeInTheDocument();
  expect(within(a).getByRole('link', { name: 'https://rival.com/sync' })).toHaveAttribute('rel', 'noreferrer noopener');
  for (const s of ['Metrics used', 'Data coverage', 'Sources', 'Source references', 'Validation checks']) expect(within(a).getByRole('button', { name: new RegExp(s) })).toBeInTheDocument();
  fireEvent.click(within(a).getByRole('button', { name: 'Which prompts caused the increase?' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/projects/prj_1/bi/sessions/bis_1/ask', { question: 'Which prompts caused the increase?' }));
  expect(post.mock.calls.filter(([p]) => p === '/projects/prj_1/bi/sessions')).toHaveLength(1); // the follow-up stays in the same session
});

test('the query builder runs a validated plan, shows the result and drills into evidence', async () => {
  renderAt('/bi?view=builder');
  fireEvent.click(await screen.findByLabelText('Competitor'));
  fireEvent.change(screen.getByLabelText('Date range'), { target: { value: 'last_90_days' } });
  fireEvent.click(screen.getByRole('button', { name: /Run query/ }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/projects/prj_1/bi/query', expect.objectContaining({
    plan: expect.objectContaining({ metrics: ['ai_visibility_pct'], dimensions: ['competitor'], date_range: { preset: 'last_90_days' } }) })));
  expect(await screen.findByText('33.3%')).toBeInTheDocument();
  fireEvent.click(screen.getAllByRole('button', { name: 'Evidence' })[0]!);
  await waitFor(() => expect(post).toHaveBeenCalledWith('/projects/prj_1/bi/drill', { plan, row: { competitor: 'Rival', ai_visibility_pct: 100 }, metric: undefined }));
  expect(await screen.findByText('Drill-down records')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: /CSV/ }));
  expect(await screen.findByRole('link', { name: 'download q.csv' })).toHaveAttribute('href', '/api/v1/projects/prj_1/bi/exports/bix_2/download');
});

test('restricted datasets cannot be chosen in the builder', async () => {
  renderAt('/bi?view=builder');
  const opt = (await screen.findByRole('option', { name: /Conversions and Revenue \(restricted\)/ })) as HTMLOptionElement;
  expect(opt.disabled).toBe(true);
});

test('report sharing creates and revokes snapshot links; exports and history are listed', async () => {
  renderAt('/bi?view=sharing');
  await screen.findByRole('option', { name: 'Monthly AI' });
  fireEvent.change(screen.getByLabelText('Report to share'), { target: { value: 'bir_1' } });
  fireEvent.change(screen.getByLabelText('Expiry days'), { target: { value: '7' } });
  fireEvent.click(screen.getByRole('button', { name: 'Create link' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/projects/prj_1/bi/reports/bir_1/share', { expires_days: 7 }));
  expect(await screen.findByText(/\/r\/bi\/tok_new/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Revoke' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/projects/prj_1/bi/shares/bish_1/revoke'));
  fireEvent.click(screen.getByRole('button', { name: 'Export Center' }));
  expect(await screen.findByRole('link', { name: /Download/ })).toHaveAttribute('href', '/api/v1/projects/prj_1/bi/exports/bix_1/download');
  fireEvent.click(screen.getByRole('button', { name: 'Query History' }));
  expect(await screen.findByText('Which pages lost citations?')).toBeInTheDocument();
  expect(screen.getByText('Unknown metric')).toBeInTheDocument();
});

test('the public report shows the snapshot, and an expired link says so', async () => {
  const { unmount } = renderAt('/r/bi/tok_live');
  expect(await screen.findByRole('heading', { name: 'Monthly AI' })).toBeInTheDocument();
  expect(screen.getByText('Tracked prompts only')).toBeInTheDocument();
  expect(screen.getByText(/1 ÷ 3 = 33.3%/)).toBeInTheDocument();
  unmount();
  current.publicError = new ApiError({ status: 410, endpoint: 'x', detail: 'This report link has expired.', requestId: null });
  renderAt('/r/bi/tok_old');
  expect(await screen.findByText('This report link is no longer available')).toBeInTheDocument();
  expect(screen.getByText('This report link has expired.')).toBeInTheDocument();
});

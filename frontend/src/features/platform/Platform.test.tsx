import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { vi } from 'vitest';

const now = new Date().toISOString();
const agg = (key: string, cost: number | null, extra: Record<string, unknown> = {}) => ({ key, calls: 3, requests: 3, input_tokens: 1000, output_tokens: 500,
  cached_tokens: 0, cost_usd: cost, actual_usd: 0.01, unpriced: 1, errors: 0, cache_hits: 0, ...extra });
const usage = {
  days: 30, since: now, totals: { ...agg('', 0.5), estimated_usd: 0.49 }, features: { content_studio: 'GEO Content Studio', workflows: 'Workflows' },
  by_feature: [agg('content_studio', 0.4, { label: 'GEO Content Studio' }), agg('workflows', 0.1, { label: 'Workflows' })], by_model: [agg('openai / gpt-4o', 0.5)],
  by_workflow: [agg('wf_1', 0.1)], by_day: [{ ...agg('', 0.5), key: undefined, day: now.slice(0, 10) }], by_execution: [agg('job_1', 0.3)], budgets: [],
};
const unit = { samples: 2, p50_usd: 0.01, p90_usd: 0.02, mean_usd: 0.015, max_usd: 0.02, total_usd: 0.03 };
const unitCosts = { days: 30, scope: 'org', calls_read: 2, truncated: false, notes: 'Measured from the ledger.', per_call: [{ ...unit, feature: 'ai_visibility', label: 'AI visibility' }],
  per_check_by_engine: [{ ...unit, engine: 'gemini' }], per_execution: [], per_project_month: { ...unit, samples: 0, p90_usd: 0, p50_usd: 0, top: [] }, unpriced_calls: {} };
const budget = { budget_id: 'bud_1', scope: 'ai', feature: 'content_studio', period: 'month', limit_usd: 1, limit_calls: null, limit_jobs: null, max_concurrent: null,
  enforcement: 'block', warn_at_pct: 80, updated_by: 'o', updated_at: now, spent_usd: 0.4, spent_calls: 3, used_pct: 40, state: 'ok' };
const execs = {
  since: now, dead_letter: 1, unavailable_sources: {}, counts: { running: 1, failed: 1, queued: 0, waiting: 0, succeeded: 0, partial: 0, cancelled: 0 },
  items: [
    { source: 'job', id: 'job_run', kind: 'audit.execute', feature: 'site_audit', label: 'audit.execute', subject: 'an_1', project_id: null, status: 'running', raw_status: 'running',
      created_at: now, started_at: now, finished_at: null, duration_s: 12, attempts: 1, max_attempts: 3, error: null, dead_letter: false, cancel_requested: false,
      can_cancel: true, can_retry: false, ai: { calls: 2, cost_usd: 0.3, unpriced_calls: 0, input_tokens: 10, output_tokens: 10 } },
    { source: 'job', id: 'job_dead', kind: 'report.generate', feature: 'reports', label: 'report.generate', subject: null, project_id: null, status: 'failed', raw_status: 'failed',
      created_at: now, started_at: now, finished_at: now, duration_s: 3, attempts: 3, max_attempts: 3, error: 'ValueError: template missing', dead_letter: true,
      cancel_requested: false, can_cancel: false, can_retry: true, ai: null },
  ],
};
const envelope = {
  kind: 'factcheck', id: 'fc1', label: 'CONTRADICTED: Starter costs $49', classification: 'DERIVED', classification_meaning: 'Computed deterministically.',
  presentable_as_measurement: false, value: 'CONTRADICTED', state: 'collected', tenant: { org_id: 'org_1', project_id: 'prj_1' }, source: 'Dristik FactCheck',
  collected_at: now, method: 'deterministic_value_match', method_kind: 'deterministic', reference: 'brand_factchecks/fc1', processing_version: 'brand-registry abc',
  confidence: 0.9, confidence_basis: 'Price differs', freshness: { age_hours: 1, expected_within_hours: 720, stale: false }, supporting_content: 'Starter costs $49',
  supporting_content_sha256: 'a'.repeat(64), methodology: 'Compared with approved claims.', fields: { issue_type: 'price' }, synthetic: false, validation: [],
  links: [{ kind: 'ai_observation', id: 'obs_1', label: 'The AI answer checked', relation: 'checks', traceable: true },
    { kind: 'web_page', id: 'https://acme.io/pricing', label: 'https://acme.io/pricing', relation: 'supported by', traceable: false }],
};
const failedObs = { ...envelope, kind: 'ai_observation', id: 'obs_1', label: 'gemini answer', classification: 'RAW', presentable_as_measurement: true, state: 'not_collected',
  value: null, supporting_content: null, links: [], methodology: 'The query did not produce an answer. This is not evidence that the brand is absent.' };
const health = {
  latest: { run_id: 'dpi_1', started_at: now, status: 'fail', summary: { pass: 3, warn: 1, fail: 1, error: 0, not_applicable: 2 }, checks: [
    { key: 'missing_read_as_negative', title: 'Failed answers recorded as brand not mentioned', category: 'status_truth', status: 'fail', count: 1,
      detail: 'Missing data must be empty, not negative.', samples: ['obs_1'], evidence_kind: 'ai_observation' },
    { key: 'operational_without_success', title: 'Integrations shown as working that never succeeded', category: 'status_truth', status: 'pass', count: 0, detail: 'No problems found.', samples: [] },
  ] },
  history: [],
};

const { get, post, put, del } = vi.hoisted(() => ({
  get: vi.fn(async (_p: string, _q?: unknown): Promise<unknown> => ({})),
  post: vi.fn(async (_p: string, _b?: unknown): Promise<unknown> => ({})),
  put: vi.fn(async (_p: string, _b?: unknown): Promise<unknown> => ({})),
  del: vi.fn(async (_p: string): Promise<unknown> => ({})),
}));
post.mockImplementation(async (path: string) => (path === '/platform/data-health/run' ? health.latest : { state: 'cancelling' }));
get.mockImplementation(async (path: string, q?: unknown) => {
  if (path === '/platform/ai-usage') return usage;
  if (path === '/platform/ai-usage/unit-costs') return unitCosts;
  if (path === '/platform/budgets') return { budgets: [budget], features: usage.features, job_features: ['reports', 'site_audit'] };
  if (path === '/platform/ai-usage/calls') return { calls: [] };
  if (path === '/platform/executions') return execs;
  if (path === '/platform/evidence/classes') return { classes: [{ key: 'RAW', description: 'Original artefact.', presentable_as_measurement: true }], kinds: ['ai_observation', 'factcheck'] };
  if (path.startsWith('/platform/evidence/') && path.endsWith('/trace')) return (q as { id: string }).id === 'fc1' ? envelope : failedObs;
  if (path.startsWith('/platform/evidence/')) return { items: [{ id: 'fc1', label: 'Starter costs $49', at: now, status: 'CONTRADICTED' }] };
  if (path === '/platform/data-health') return health;
  if (path === '/platform/entities') return { entities: [{ key: 'ai_response', label: 'AI response', storage: 'AI visibility', table: 'ai_visibility_observations',
    identity: 'observation_id', tenant: 'org_id', history: 'append_only', evidence: 'RAW', count: 42, last_at: now, available: true }] };
  return {};
});
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return { ...actual, api: { ...actual.api, get, post, put, delete: del } };
});

import { PlatformPage } from './PlatformPage';

function renderAt(url: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}><MemoryRouter initialEntries={[url]}><Routes><Route path="/platform" element={<PlatformPage />} /></Routes></MemoryRouter></QueryClientProvider>);
}

beforeEach(() => vi.clearAllMocks());

it('shows AI cost by feature with billed vs estimated split, and saves a budget', async () => {
  renderAt('/platform');
  expect(await screen.findByText('$0.50')).toBeInTheDocument();
  expect(screen.getByText(/\$0\.01 billed by providers · \$0\.49 estimated/)).toBeInTheDocument();
  expect(screen.getAllByText('GEO Content Studio').length).toBeGreaterThan(0);
  expect(screen.getByText('$1.00 / month')).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText('Budget feature'), { target: { value: 'workflows' } });
  fireEvent.change(screen.getByLabelText('Limit value'), { target: { value: '25' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save limit' }));
  await waitFor(() => expect(put).toHaveBeenCalledWith('/platform/budgets', expect.objectContaining({ scope: 'ai', feature: 'workflows', limit_usd: 25, enforcement: 'block' })));
});

it('lists executions with dead letters, cost, cancel and retry', async () => {
  renderAt('/platform?view=executions');
  const rows = await screen.findAllByRole('row');
  const running = rows.find((r) => within(r).queryByText('audit.execute'))!;
  expect(within(running).getByText(/\$0\.3000 \(2 calls\)/)).toBeInTheDocument();
  fireEvent.click(within(running).getByRole('button', { name: 'Cancel' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/platform/executions/job/job_run/cancel'));
  const dead = rows.find((r) => within(r).queryByText('report.generate'))!;
  expect(within(dead).getByText('dead letter')).toBeInTheDocument();
  fireEvent.click(within(dead).getByRole('button', { name: 'Retry' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/platform/executions/job/job_dead/retry'));
  fireEvent.click(within(dead).getByRole('button', { name: 'report.generate' }));
  expect(await screen.findByText('Error: ValueError: template missing')).toBeInTheDocument();
});

it('traces a value to its evidence and shows missing data as not collected', async () => {
  renderAt('/platform?view=evidence&kind=factcheck&id=fc1');
  expect(await screen.findByText('CONTRADICTED: Starter costs $49')).toBeInTheDocument();
  expect(screen.getByText('brand_factchecks/fc1')).toBeInTheDocument();
  expect(screen.getByText(/90% — Price differs/)).toBeInTheDocument();
  expect(screen.getByText(/Not presented as a measurement/)).toBeInTheDocument();
  expect(screen.getByRole('link', { name: 'https://acme.io/pricing' })).toHaveAttribute('rel', 'noreferrer noopener');
  fireEvent.click(screen.getByRole('button', { name: 'The AI answer checked' }));
  expect(await screen.findByText(/Not collected: no value is shown, and this is not a negative result/)).toBeInTheDocument();
  expect(get).toHaveBeenCalledWith('/platform/evidence/ai_observation/trace', { id: 'obs_1' });
});

it('shows data health problems linked to their evidence and runs checks on demand', async () => {
  renderAt('/platform?view=health');
  expect(await screen.findByText('Failed answers recorded as brand not mentioned')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'obs_1' }));
  await waitFor(() => expect(get).toHaveBeenCalledWith('/platform/evidence/ai_observation/trace', { id: 'obs_1' }));
});

it('runs data health checks and lists entities with live counts', async () => {
  renderAt('/platform?view=health');
  fireEvent.click(await screen.findByRole('button', { name: 'Run checks now' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/platform/data-health/run'));
  fireEvent.click(screen.getByRole('button', { name: 'Entities' }));
  expect(await screen.findByText('42')).toBeInTheDocument();
  expect(screen.getByText('append_only')).toBeInTheDocument();
});

it('shows unmeasured unit costs as unavailable, and survives a partial answer', async () => {
  const normal = get.getMockImplementation()!;
  get.mockImplementation((path: string, q?: unknown) => (path === '/platform/ai-usage/unit-costs' ? { calls_read: 3 } : (normal as (p: string, q?: unknown) => unknown)(path, q)) as never);
  try {
    renderAt('/platform');
    const label = await screen.findByText('One AI check (p90)');
    expect(label.parentElement).toHaveTextContent('—');
    expect(label.parentElement).not.toHaveTextContent('$0.0000');
  } finally {
    get.mockImplementation(normal);
  }
});

import { fireEvent, render, screen, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';

const project = { project_id: 'prj_1', name: 'Acme', primary_domain: 'acme.in', markets: [], competitors: [], domains: [], brand: { brand_name: 'Acme' } };
const rate = (n: number, d: number) => ({ value: d ? Math.round((n / d) * 1000) / 10 : null, numerator: n, denominator: d, status: d ? 'MEASURED' : 'NOT_MEASURED' });
const statuses = { VERIFIED: 1, CONTRADICTED: 2, OUTDATED: 1, PARTIALLY_SUPPORTED: 0, UNVERIFIABLE: 5, OMITTED: 0, IMPERSONATION_RISK: 1 };
const claim = {
  claim_id: 'clm_2', lineage_id: 'lin_1', version: 2, category: 'pricing', subject: 'Starter plan price', statement: 'The Starter plan costs ₹39,999 per month.',
  value: '₹39,999', disallowed_values: [], entity: '', status: 'approved', source_type: 'manual', is_exhaustive: false, key_fact: true,
  valid_from: null, valid_until: null, review_interval_days: 180, last_verified_at: null, created_by: 'u1', created_at: '2026-11-01T00:00:00Z',
  approved_by: 'u1', approved_at: '2026-11-02T00:00:00Z', superseded_by: null, note: '', evidence: [{ kind: 'url', url: 'https://acme.in/pricing' }],
  review_due_at: '2027-05-01T00:00:00Z', validity: 'current',
};
const result = {
  result_id: 'r1', observation_id: 'o1', engine_key: 'google_ai_overviews', location_key: 'IN||en', observed_at: new Date().toISOString(), prompt_text: 'Acme pricing',
  statement: 'Plans start at ₹49,999 per month.', span_start: 0, span_end: 10, category: 'pricing', issue_type: 'incorrect_pricing', status: 'OUTDATED',
  claim_ids: ['clm_1', 'clm_2'], ai_values: [{ type: 'money', raw: '₹49,999', norm: 'INR 49999', outcome: 'outdated' }],
  explanation: '₹49,999 was correct before; the current approved value is ₹39,999', confidence: 0.7, method: 'factcheck_v1',
};
const proposed = { ...claim, claim_id: 'clm_3', status: 'proposed', source_type: 'document', evidence: [], validity: 'inactive', subject: 'Founding year', statement: 'Acme was founded in 2015.', replaces: null };

const responses: Record<string, unknown> = {
  '/overview': {
    profile: { approved_version: 3, approved_at: '2026-11-02T00:00:00Z', draft_pending: true },
    claims: { by_status: { proposed: 1, approved: 4, rejected: 0, superseded: 1, retired: 0 }, approved_by_category: { pricing: 1, company: 3 }, validity: { current: 4 }, awaiting_review: 1, review_overdue: 0, expired: 0 },
    documents: { count: 2, chunks: 9, claims_proposed: 3, embeddings: { none: 2 } },
    factcheck: { answers_checked: 6, statuses, accuracy: rate(1, 4), error_rate: rate(3, 4) },
    impersonation: { candidates: 3, high: 1, medium: 0, unchecked: 1 }, consumers: { content_studio: 2 },
  },
  '/access-log': { access: [{ consumer: 'content_studio', actor: 'u1', profile_version: 3, claims: 4, registry_hash: 'abc', at: new Date().toISOString() }], consumers: [] },
  '/factcheck': {
    days: 30, results: 10, answers_checked: 6, statuses, accuracy: rate(1, 4), error_rate: rate(3, 4), unverifiable_share: rate(5, 10),
    accuracy_basis: 'UNVERIFIABLE statements are excluded: missing evidence is not an error.',
    issues: [{ issue_type: 'incorrect_pricing', label: 'Incorrect pricing', count: 2 }],
    engines: [{ engine_key: 'google_ai_overviews', statuses, accuracy: rate(1, 4) }], most_contested_claims: [], recent_problems: [result],
  },
  '/factcheck/results': { results: [result], total: 1 },
  '/alerts/outdated': {
    open: 1,
    alerts: [{ key: 'k1', status_type: 'OUTDATED', issue_type: 'incorrect_pricing', issue_label: 'Incorrect pricing', severity: 'critical',
      claim: { claim_id: 'clm_2', subject: 'Starter plan price', statement: 'The Starter plan costs ₹39,999 per month.', value: '₹39,999', status: 'approved', version: 2 },
      ai_values: result.ai_values, explanation: result.explanation, answers: 1, engines: ['google_ai_overviews'], first_seen: result.observed_at, last_seen: result.observed_at,
      results: [result], status: 'open', status_detail: null }],
  },
  '/review': { proposed_claims: [proposed], profile_draft: null, due_for_reverification: [] },
  '/claims': { claims: [claim], categories: [{ key: 'pricing', label: 'Pricing' }] },
};

const { get, post } = vi.hoisted(() => ({
  get: vi.fn(async (_path: string, _q?: unknown): Promise<unknown> => ({})),
  post: vi.fn(async (_path: string, _b?: unknown): Promise<unknown> => ({})),
}));
get.mockImplementation(async (path: string) => responses[path.replace('/projects/prj_1/brand-vault', '')] ?? {});

vi.mock('@/stores/projectStore', () => ({ useActiveProject: () => ({ project, isLoading: false }) }));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return { ...actual, api: { ...actual.api, get, post } };
});

import { BrandVaultPage } from './BrandVaultPage';

function renderAt(view: string) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[`/geo/brand-vault?view=${view}`]}><BrandVaultPage /></MemoryRouter>
    </QueryClientProvider>,
  );
}

test('overview shows the approved version, all 11 screens, and does not count unverifiable as errors', async () => {
  renderAt('overview');
  expect((await screen.findAllByText('v3')).length).toBe(2); // tile and the access log
  expect(within(screen.getByRole('navigation', { name: 'Brand vault screens' })).getAllByRole('button')).toHaveLength(11);
  expect(screen.getByText(/It is not counted as an error/)).toBeInTheDocument();
  expect(screen.getByText('content studio')).toBeInTheDocument();
});

test('FactCheck dashboard labels statuses in words and lists the statement', async () => {
  renderAt('factcheck');
  expect(await screen.findByText('Incorrect pricing')).toBeInTheDocument();
  expect(screen.getAllByText('Contradicted').length).toBeGreaterThan(0);
  expect(screen.getByText(/missing evidence is not an error/)).toBeInTheDocument();
  expect(await screen.findByText('Plans start at ₹49,999 per month.')).toBeInTheDocument();
});

test('outdated alert compares what AI said with the approved fact', async () => {
  renderAt('outdated');
  expect(await screen.findByText('₹49,999')).toBeInTheDocument();
  expect(screen.getByText('The Starter plan costs ₹39,999 per month.')).toBeInTheDocument();
  expect(screen.getByText('critical')).toBeInTheDocument();
});

test('a proposed claim without evidence cannot be approved until evidence is added', async () => {
  renderAt('review');
  const approve = await screen.findByRole('button', { name: 'Approve' });
  expect(approve).toBeDisabled();
  expect(screen.getByText(/No evidence yet/)).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText('Evidence URL for Founding year'), { target: { value: 'https://acme.in/about' } });
  fireEvent.click(screen.getByRole('button', { name: 'Add evidence' }));
  await vi.waitFor(() => expect(post).toHaveBeenCalledWith('/projects/prj_1/brand-vault/claims/clm_3/evidence', { kind: 'url', url: 'https://acme.in/about' }));
});

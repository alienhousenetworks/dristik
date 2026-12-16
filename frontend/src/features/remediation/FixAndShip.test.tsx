import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { vi } from 'vitest';

const get = vi.fn();
const post = vi.fn();
vi.mock('@/api/client', async (orig) => {
  const real = await orig<typeof import('@/api/client')>();
  return { ...real, api: { get: (...a: unknown[]) => get(...a), post: (...a: unknown[]) => post(...a) } };
});
vi.mock('@/lib/useActiveAudit', () => ({ useActiveAudit: () => ({ auditId: 'an_1' }) }));
vi.mock('@/features/dashboard/api', () => ({
  useAnalysesList: () => ({
    isLoading: false,
    data: [
      { analysis_id: 'an_1', domain: 'example.com', status: 'completed', score_overall: 71, completed_at: '2026-12-10T00:00:00Z' },
      { analysis_id: 'an_0', domain: 'www.example.com', status: 'completed', score_overall: 64, completed_at: '2026-11-10T00:00:00Z' },
      { analysis_id: 'other', domain: 'other.com', status: 'completed', score_overall: 50 },
    ],
  }),
}));

import { FindingWorkPanel } from '@/components/drawers/FindingWorkPanel';
import { AuditInsightsPanel } from '@/features/audits/AuditInsightsPanel';
import { ShipPanel } from './ShipPanel';

function wrap(ui: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

beforeEach(() => {
  get.mockReset();
  post.mockReset();
});

describe('finding work panel', () => {
  const finding = { finding_id: 'f1', title: 'Missing canonical', severity: 'HIGH' as const, url: 'https://example.com/a', recommended_solution: 'Add a canonical tag' };

  it('assigns, verifies against the live page and builds a ticket', async () => {
    get.mockResolvedValue({ total_retests: 0, latest_status: null, assignee_id: null, assigned_by: null, assigned_at: null, due_date: null, retest_history: [] });
    post.mockImplementation((path: string) => {
      if (path.endsWith('/verify-finding'))
        return Promise.resolve({
          status: 'RESOLVED', target_url: 'https://example.com/a', checks: [{ name: 'Canonical present', passed: true, detail: 'found' }],
          passed_checks_count: 1, total_checks_count: 1, technical_verification: 'verified', visibility_verification: 'not_measured',
          business_verification: 'not_measured', verification_scope_note: 'Technical only.', verified_at: '2026-12-16T00:00:00Z',
        });
      if (path.includes('/jira/')) return Promise.resolve({ summary: '[HIGH] Missing canonical', description: 'Add a canonical tag', priority: 'High' });
      return Promise.resolve({});
    });
    wrap(<FindingWorkPanel finding={finding} />);
    expect(await screen.findByText(/Not assigned/)).toBeInTheDocument();
    expect(get).toHaveBeenCalledWith('/remediation/findings/an_1/f1/retest-history');

    fireEvent.change(screen.getByLabelText('Owner'), { target: { value: 'dev@example.com' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save assignment' }));
    await waitFor(() => expect(post).toHaveBeenCalledWith('/remediation/findings/an_1/f1/assign', expect.objectContaining({ assignee_id: 'dev@example.com' })));

    fireEvent.click(screen.getByRole('button', { name: 'Run check' }));
    await waitFor(() => expect(post).toHaveBeenCalledWith('/remediation/verify-finding', { finding_id: 'f1', analysis_id: 'an_1', target_url: 'https://example.com/a' }));
    expect(await screen.findByText('resolved')).toBeInTheDocument();
    expect(screen.getByText('Canonical present')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Build ticket' }));
    expect(await screen.findByText(/\[HIGH\] Missing canonical/)).toBeInTheDocument();
    expect(post).toHaveBeenCalledWith('/remediation/jira/create-issue', expect.objectContaining({ finding_id: 'f1', remediation_advice: 'Add a canonical tag' }));
  });

  it('stays hidden when the finding is not in the active audit', async () => {
    const { ApiError } = await import('@/api/client');
    get.mockRejectedValue(new ApiError({ status: 404, endpoint: 'x', detail: 'not found', requestId: null }));
    const { container } = wrap(<FindingWorkPanel finding={finding} />);
    await waitFor(() => expect(get).toHaveBeenCalled());
    await waitFor(() => expect(container.querySelector('[aria-label="Work on this finding"]')).toBeNull());
  });
});

describe('audit insights', () => {
  it('explains the score and compares with the earlier audit of the same site', async () => {
    get.mockImplementation((path: string) => {
      if (path.endsWith('/score-explanation'))
        return Promise.resolve({
          overall_index: 71, score_band: 'GOOD', ai_visibility_state: 'PARTIAL', evidence_count: 40, top_deductions: [],
          dimensions: [{ dimension_key: 'seo', dimension_label: 'Search', score_or_band: '68', weight: 0.4, deduction: 12, status_notice: '', supporting_evidence_ids: [] }],
        });
      if (path.endsWith('/score-diff'))
        return Promise.resolve({ comparable: true, changes: [{ kind: 'score_movement', scope: 'seo', before: 60, after: 68, delta: 8, explanation: 'Canonicals fixed' }] });
      return Promise.reject(new Error(path));
    });
    wrap(<AuditInsightsPanel analysisId="an_1" domain="https://example.com" />);
    expect(await screen.findByText('Search')).toBeInTheDocument();
    expect(screen.getByText('−12')).toBeInTheDocument();
    expect(await screen.findByText('Canonicals fixed')).toBeInTheDocument();
    expect(get).toHaveBeenCalledWith('/analyses/an_1/score-diff', { against: 'an_0' });
  });
});

describe('ship panel', () => {
  it('previews pack files and submits deployed pages to IndexNow', async () => {
    get.mockResolvedValue({ domain: 'example.com', files: { 'llms.txt': '# Example', 'robots.txt': 'User-agent: *' }, file_names: ['llms.txt', 'robots.txt'] });
    post.mockResolvedValue({ status: 'SUBMISSION_ACCEPTED', accepted: true, submitted_count: 1 });
    wrap(<ShipPanel auditId="an_1" domain="example.com" deployedUrls={['https://example.com/a']} />);
    expect(await screen.findByText('# Example')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('tab', { name: 'robots.txt' }));
    expect(screen.getByText('User-agent: *')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Submit 1 page' }));
    await waitFor(() => expect(post).toHaveBeenCalledWith('/seo/indexnow/submit', { host: 'example.com', urls: ['https://example.com/a'] }));
    expect(await screen.findByText(/Accepted: 1 pages sent/)).toBeInTheDocument();
  });
});

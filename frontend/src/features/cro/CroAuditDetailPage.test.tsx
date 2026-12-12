import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { CroAuditDetailPage } from './CroAuditDetailPage';

const get = vi.fn();
const post = vi.fn();
vi.mock('@/api/client', () => {
  class ApiError extends Error {
    status: number;
    detail: string;
    constructor(o: { status: number; detail: string }) {
      super(o.detail);
      this.status = o.status;
      this.detail = o.detail;
    }
  }
  return { api: { get: (...a: unknown[]) => get(...a), post: (...a: unknown[]) => post(...a) }, ApiError };
});

const audit = (over: Record<string, unknown> = {}) => ({
  audit_id: 'cro_audit_1', domain: 'acme.io', target_url: 'https://acme.io', profile_id: null, mode: 'standard',
  status: 'completed', current_stage: 'done', safe_mode: true, browser_testing_enabled: true, analytics_connected: false,
  experience_score: 72.4, measurement_score: null, pages_audited: 12, findings_count: 2, critical_findings_count: 1,
  scope_coverage_pct: 90, test_coverage_pct: 40, evidence_coverage_pct: 85, qa_status: 'passed_with_warnings',
  limitations: ['Checkout was not tested.'], started_at: '2026-12-01T10:00:00Z', completed_at: null, created_at: '2026-12-01T10:00:00Z',
  ...over,
});

const finding = (id: string, severity: string, score: number) => ({
  finding_id: id, category: 'forms', title: `Finding ${id}`, description: `Description ${id}`, root_cause: 'Too many fields',
  severity, measurement_status: 'observed_heuristic', business_impact: null, recommendation: 'Remove optional fields',
  implementation_instructions: '', affected_urls: ['https://acme.io/signup'], acceptance_criteria: ['Form has 4 fields'],
  effort: 'low', owner_role: 'Product', priority_score: score, claim_boundary: '',
});

function renderPage() {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={['/p/prj_1/cro/audits/cro_audit_1']}>
        <Routes>
          <Route path="/p/:projectId/cro/audits/:auditId" element={<CroAuditDetailPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  get.mockReset();
  post.mockReset().mockResolvedValue({});
});

describe('CroAuditDetailPage', () => {
  it('shows scores, limitations and findings ordered by priority', async () => {
    get.mockImplementation((path: string) =>
      Promise.resolve(
        path === '/cro/audits/cro_audit_1'
          ? { audit: audit(), scorecard: null, qa_report: null }
          : { audit_id: 'cro_audit_1', items: [finding('low1', 'low', 10), finding('crit1', 'critical', 95)], count: 2 },
      ),
    );
    renderPage();
    expect(await screen.findByText('CRO audit · acme.io')).toBeInTheDocument();
    expect(screen.getByText('72')).toBeInTheDocument();
    expect(screen.getByText('Checkout was not tested.')).toBeInTheDocument();
    const titles = (await screen.findAllByText(/^Finding /)).map((n) => n.textContent);
    expect(titles).toEqual(['Finding crit1', 'Finding low1']);
    fireEvent.click(screen.getByText('Finding crit1'));
    expect(screen.getByText('Form has 4 fields')).toBeInTheDocument();
    expect(get).toHaveBeenCalledWith('/cro/audits/cro_audit_1/findings');
  });

  it('asks before cancelling a running audit', async () => {
    get.mockImplementation((path: string) =>
      Promise.resolve(path === '/cro/audits/cro_audit_1' ? { audit: audit({ status: 'running', current_stage: 'crawl' }) } : { items: [] }),
    );
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: /^cancel$/i }));
    expect(post).not.toHaveBeenCalled();
    fireEvent.click(await screen.findByRole('button', { name: 'Cancel audit' }));
    await waitFor(() => expect(post).toHaveBeenCalledWith('/cro/audits/cro_audit_1/cancel'));
    expect(screen.queryByRole('button', { name: /resume/i })).not.toBeInTheDocument();
  });

  it('offers resume for a partial audit and loads other sections on demand', async () => {
    get.mockImplementation((path: string) =>
      Promise.resolve(path === '/cro/audits/cro_audit_1' ? { audit: audit({ status: 'partial' }) } : { audit_id: 'cro_audit_1', items: [{ url: 'https://acme.io/pricing', page_type: 'pricing' }], count: 1 }),
    );
    renderPage();
    expect(await screen.findByRole('button', { name: /resume/i })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('tab', { name: 'Pages' }));
    expect(await screen.findByText('https://acme.io/pricing')).toBeInTheDocument();
  });

  it('says when the audit does not exist', async () => {
    const { ApiError } = await import('@/api/client');
    get.mockRejectedValue(new (ApiError as unknown as new (o: { status: number; detail: string }) => Error)({ status: 404, detail: 'CRO audit not found.' }));
    renderPage();
    expect(await screen.findByText('CRO audit not found')).toBeInTheDocument();
  });
});

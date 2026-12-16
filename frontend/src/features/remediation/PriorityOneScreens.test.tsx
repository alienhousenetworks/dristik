import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { vi } from 'vitest';

const get = vi.fn();
const post = vi.fn();
const patch = vi.fn();
const del = vi.fn();
vi.mock('@/api/client', async (orig) => {
  const real = await orig<typeof import('@/api/client')>();
  return {
    ...real,
    api: {
      get: (...a: unknown[]) => get(...a),
      post: (...a: unknown[]) => post(...a),
      patch: (...a: unknown[]) => patch(...a),
      delete: (...a: unknown[]) => del(...a),
    },
  };
});
vi.mock('@/lib/useActiveAudit', () => ({
  useActiveAudit: () => ({
    isLoading: false,
    error: null,
    auditId: 'an_1',
    audit: { analysis_id: 'an_1', domain: 'example.com', status: 'completed', completed_at: '2026-10-01T00:00:00Z' },
  }),
}));
vi.mock('@/features/dashboard/api', () => ({
  useAnalysesList: () => ({
    isLoading: false,
    data: [
      { analysis_id: 'an_1', domain: 'example.com', status: 'completed', completed_at: '2026-10-01T00:00:00Z' },
      { analysis_id: 'an_2', domain: 'www.example.com', status: 'completed', completed_at: '2026-11-15T00:00:00Z' },
    ],
  }),
}));
vi.mock('@/features/geo/useGeoWorkspaceData', () => ({
  useGeoAuditList: () => ({
    data: {
      audits: [
        { audit_id: 'g1', domain: 'example.com', status: 'completed', completed_at: '2026-10-01T00:00:00Z' },
        { audit_id: 'g2', domain: 'example.com', status: 'completed', completed_at: '2026-11-20T00:00:00Z' },
      ],
    },
  }),
}));

import { OutcomesPage } from '@/features/dashboard/OutcomesPage';
import { MembersPanel } from '@/features/organisation/MembersPanel';
import { GeoExperimentsSection, metricsFromScorecard } from '@/features/geo/GeoExperimentsSection';
import { DeepCrawlsPanel } from '@/features/intelligence/DeepCrawlsPanel';
import { GEO_SECTION_BY_ID } from '@/features/geo/geoSections';

function wrap(ui: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

beforeEach(() => {
  [get, post, patch, del].forEach((f) => f.mockReset());
});

describe('outcomes page', () => {
  it('runs a scheduled check against a later audit of the same site', async () => {
    get.mockImplementation((path: string) => {
      if (path === '/outcomes/an_1')
        return Promise.resolve({ jobs: [{ job_id: 'oj1', analysis_id: 'an_1', horizon_days: 30, due_at: 1_700_000_000, status: 'scheduled' }], records: [] });
      if (path === '/outcomes/due') return Promise.resolve({ jobs: [] });
      if (path === '/outcomes/benchmark/table') return Promise.resolve({ rows: [] });
      return Promise.reject(new Error(path));
    });
    post.mockResolvedValue({ records: [] });
    wrap(<OutcomesPage />);
    expect(await screen.findByText('30-day check')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Run check' }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith('/outcomes/run', { analysis_id: 'an_1', job_id: 'oj1', horizon_days: 30, current_analysis_id: 'an_2' }),
    );
  });
});

describe('team members', () => {
  it('changes a role, removes after confirming, and never offers to edit yourself', async () => {
    patch.mockResolvedValue({});
    del.mockResolvedValue({});
    wrap(
      <MembersPanel
        currentUserId="u1"
        members={[
          { user_id: 'u1', email: 'me@example.com', role: 'admin' },
          { user_id: 'u2', email: 'dev@example.com', role: 'analyst' },
        ]}
      />,
    );
    expect(screen.queryByLabelText('Role for me@example.com')).toBeNull();
    fireEvent.change(screen.getByLabelText('Role for dev@example.com'), { target: { value: 'auditor' } });
    await waitFor(() => expect(patch).toHaveBeenCalledWith('/orgs/me/members/u2', { role: 'auditor' }));
    fireEvent.click(screen.getByRole('button', { name: 'Remove' }));
    expect(del).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Confirm remove' }));
    await waitFor(() => expect(del).toHaveBeenCalledWith('/orgs/me/members/u2'));
  });
});

describe('GEO experiments', () => {
  it('maps a scorecard to the metrics the backend compares', () => {
    const m = metricsFromScorecard({ readiness_score: 60, observed_metrics: { brand_mention_rate_pct: 22 } });
    expect(m.readiness_score).toBe(60);
    expect(m.brand_mention_rate_pct).toBe(22);
  });

  it('records a result from a later GEO audit', async () => {
    get.mockImplementation((path: string) => {
      if (path === '/geo/experiments')
        return Promise.resolve({
          experiments: [
            {
              experiment_id: 'gexp1', audit_id: 'g1', title: 'Pricing FAQ', hypothesis: 'More citations', target_urls: [], change_description: '',
              baseline_metrics: { brand_mention_rate_pct: 20 }, retest_metrics: {}, observed_delta: {}, platforms_tested: [], repetitions: 1,
              confidence_note: '', causation_disclaimer: 'Not causal.', limitations: [], status: 'baseline_captured',
            },
          ],
        });
      if (path === '/geo/audits/g2/scores') return Promise.resolve({ scorecard: { observed_metrics: { brand_mention_rate_pct: 31 } } });
      return Promise.reject(new Error(path));
    });
    post.mockResolvedValue({});
    const audit = { audit_id: 'g1', domain: 'example.com' };
    wrap(<GeoExperimentsSection section={GEO_SECTION_BY_ID.experiments} audit={audit} data={{} as never} />);
    expect(await screen.findByText('Pricing FAQ')).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Compare with a later GEO audit'), { target: { value: 'g2' } });
    fireEvent.click(screen.getByRole('button', { name: 'Record result' }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith(
        '/geo/experiments/gexp1/results',
        expect.objectContaining({ retest_metrics: expect.objectContaining({ brand_mention_rate_pct: 31, source_audit_id: 'g2' }) }),
      ),
    );
  });
});

describe('deep crawls', () => {
  it('lists crawls, stops a running one and shows site-wide problems for a finished one', async () => {
    const base = { max_pages: 100, max_depth: 3, discovered: 10, failed: 0, excluded: 0, remaining: 0, partial: false, cancel_requested: false, updated_at: '' };
    get.mockImplementation((path: string) => {
      if (path === '/deep-crawls')
        return Promise.resolve({
          crawls: [
            { ...base, job_id: 'c2', status: 'RUNNING', origin_url: 'https://example.com/', crawled: 4, remaining: 6, completion_percent: 40, created_at: '2026-12-02' },
            { ...base, job_id: 'c1', status: 'COMPLETED', origin_url: 'https://example.org/', crawled: 10, completion_percent: 100, created_at: '2026-12-01' },
          ],
        });
      if (path === '/deep-crawls/c1/findings')
        return Promise.resolve({
          pages_crawled: 10, pages_rendered: 0, pages_render_failed: 0, indexable_pages: 9, sitemap_urls: 9, ranking_basis: 'severity',
          findings: [{ key: 'dup_title', title: 'Duplicate titles', severity: 'HIGH', affected: 4, clicks_at_stake: null, examples: [], fix: 'Write unique titles' }],
        });
      if (path === '/deep-crawls/c1/changes') return Promise.resolve({ new: [], changed: ['https://example.org/a'] });
      return Promise.reject(new Error(path));
    });
    post.mockResolvedValue({});
    wrap(<DeepCrawlsPanel />);
    expect(await screen.findByText('https://example.com/')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Stop' }));
    await waitFor(() => expect(post).toHaveBeenCalledWith('/deep-crawls/c2/cancel'));
    fireEvent.click(screen.getByRole('button', { name: 'Results' }));
    expect(await screen.findByText('Duplicate titles')).toBeInTheDocument();
    expect(await screen.findByText('https://example.org/a')).toBeInTheDocument();
  });
});

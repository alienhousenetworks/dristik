import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { IntelligenceWorkspacePage } from './IntelligenceWorkspacePage';

const get = vi.fn();
const post = vi.fn();
vi.mock('@/api/client', () => ({
  api: { get: (...a: unknown[]) => get(...a), post: (...a: unknown[]) => post(...a), delete: vi.fn() },
  ApiError: class extends Error {},
}));
vi.mock('@/lib/useActiveAudit', () => ({ useActiveAudit: () => ({ auditId: null }) }));
vi.mock('@/features/remediation/AuthorityCampaignsPanel', () => ({ AuthorityCampaignsPanel: () => null }));

// Shapes exactly as the backend returns them.
const responses: Record<string, unknown> = {
  '/recurring-audits': {
    schedules: [{ schedule_id: 'ras_1', website_url: 'https://acme.io', cadence_days: 30, max_pages: 10, status: 'ACTIVE',
      next_run_at: '2027-01-11T00:00:00+00:00', last_run_at: null, last_analysis_id: null, last_error: null, run_count: 0 }],
  },
  '/radar/subscriptions': [{ subscription_id: 'sub_1', target_url: 'https://acme.io', domain: 'acme.io', plan_id: 'monthly_pulse',
    status: 'active', frequency: 'monthly', last_run_at: null, next_run_at: null }],
  '/continuous-intelligence/profiles': { profiles: [{ profile_id: 'wip_1', website_url: 'https://acme.io', domain: 'acme.io', max_pages: 25, schedule_enabled: false, last_scheduled_month: null }] },
  '/continuous-intelligence/runs': { runs: [] },
};

function renderTab(tab: 'schedules' | 'radar' | 'deep-crawls') {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <IntelligenceWorkspacePage initialTab={tab} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  get.mockReset().mockImplementation((path: string) => Promise.resolve(responses[path]));
  post.mockReset().mockResolvedValue({});
});

describe('IntelligenceWorkspacePage', () => {
  it('shows schedule cadence and next run from the backend fields', async () => {
    renderTab('schedules');
    expect(await screen.findByText('https://acme.io')).toBeInTheDocument();
    expect(screen.getByRole('cell', { name: 'Monthly' })).toBeInTheDocument();
    expect(screen.queryByText('Not provided')).not.toBeInTheDocument();
    expect(screen.queryByRole('option', { name: 'Daily' })).not.toBeInTheDocument();
  });

  it('sends a body with the radar pulse request (the endpoint requires one)', async () => {
    renderTab('radar');
    fireEvent.click(await screen.findByRole('button', { name: /run pulse/i }));
    await waitFor(() => expect(post).toHaveBeenCalledWith('/radar/subscriptions/sub_1/pulse', {}));
  });

  it('shows whether a deep-crawl profile is scheduled or paused', async () => {
    renderTab('deep-crawls');
    expect(await screen.findByText(/Schedule: Paused · Up to 25 pages/)).toBeInTheDocument();
  });
});

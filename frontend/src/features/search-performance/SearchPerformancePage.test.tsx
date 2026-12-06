import { fireEvent, render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';
import type { SearchPerformancePayload } from '@/features/projects/api';

const project = {
  project_id: 'prj_1', org_id: 'org_1', name: 'Acme', primary_domain: 'acme.com', status: 'ACTIVE', is_default: true,
  site_type: '', created_at: '', updated_at: '', archived_at: null, domains: [], competitors: [], markets: [], brand: null,
};

const env = (metric_id: string, value: number | null, status: string, unit = 'clicks') => ({
  metric_id, label: metric_id, value, unit, measurement_status: status, evidence_class: value === null ? 'NONE' : 'OBSERVED',
  source: { provider: 'google_search_console', adapter: 'external_authority' }, scope: {},
  observed_at: value === null ? null : new Date().toISOString(), reason: value === null ? 'Connect Google Analytics 4 to see this data.' : null,
  action: value === null ? { type: 'connect', provider: 'google_analytics_4' } : null,
});

const payload: SearchPerformancePayload = {
  project_id: 'prj_1', domain: 'acme.com', period_days: 28, periods: [7, 28, 90],
  sources: {
    google_search_console: {
      provider: 'google_search_console', label: 'Google Search Console', status: 'MEASURED', reason: null, action: null,
      connection: { linked: true, source: 'integrations_catalog', status: 'CONNECTED' }, bound_property: null,
      available_properties: [{ property_id: 'sc-domain:acme.com', label: 'sc-domain:acme.com' }],
      snapshot: { snapshot_id: 's', collected_at: new Date().toISOString(), data_state: 'MEASURED', period_start: '2026-11-08',
        period_end: '2026-12-06', note: null, partial_errors: [], property_id: 'sc-domain:acme.com' },
    },
    google_analytics_4: {
      provider: 'google_analytics_4', label: 'Google Analytics 4', status: 'NOT_CONNECTED',
      reason: 'Connect Google Analytics 4 to see this data.', action: { type: 'connect', provider: 'google_analytics_4' },
      connection: { linked: false, source: null, status: 'NOT_CONNECTED' }, bound_property: null, available_properties: [], snapshot: null,
    },
  },
  kpis: {
    search: [{ envelope: env('search.clicks', 165, 'MEASURED') as never, previous: 210, change: -45, change_pct: -21.4, higher_is_better: true }],
    analytics: [{ envelope: env('analytics.organic_sessions', null, 'NOT_CONNECTED', 'sessions') as never, previous: null, change: null, change_pct: null, higher_is_better: true }],
  },
  queries: { rows: [{ query: 'crm for startups', clicks: 30, impressions: 2400, ctr: 1.25, position: 8.2, previous_clicks: 50, clicks_change: -20, position_change: 2.1 }], row_count: 1, cap_reached: false, status: 'MEASURED' },
  pages: { rows: [], row_count: 0, search_console_rows: 0, joined_rows: 0, cap_reached: false, join_rule: 'path' },
  countries: [], devices: [], search_appearance: [],
  branded: { status: 'NOT_CONFIGURED', reason: 'Add a brand name to the project.', terms: [] },
  opportunities: [{
    id: 'OPP-001', type: 'striking_distance', query: 'crm for startups', page: null, impact: 2400,
    title: '“crm for startups” ranks at 8.2', detail: '2,400 impressions', rule: 'Average position 4–20 and at least 100 impressions in 28 days.',
    evidence: {}, measurement_status: 'DERIVED',
  }],
  sitemaps: [], notes: ['Search Console finalises data with a delay.'],
};

vi.mock('@/stores/projectStore', () => ({
  useActiveProject: () => ({ project, projects: [project], isLoading: false, error: null, marketCountry: null }),
}));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return { ...actual, api: { ...actual.api, get: vi.fn(async () => payload), post: vi.fn(), put: vi.fn() } };
});

import { SearchPerformancePage } from './SearchPerformancePage';

const wrap = () =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <SearchPerformancePage />
      </MemoryRouter>
    </QueryClientProvider>,
  );

describe('SearchPerformancePage', () => {
  it('shows measured totals with change, and reasons instead of numbers for an unconnected source', async () => {
    wrap();
    expect(await screen.findByText('165')).toBeInTheDocument();
    expect(screen.getByText('21.4%')).toBeInTheDocument();
    expect(screen.getAllByText('Connect Google Analytics 4 to see this data.').length).toBeGreaterThan(0);
    expect(screen.queryByText('0')).not.toBeInTheDocument();
  });

  it('lists opportunities with the rule that produced them, and queries on their tab', async () => {
    wrap();
    expect(await screen.findByText('Rule: Average position 4–20 and at least 100 impressions in 28 days.')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('tab', { name: 'Queries' }));
    expect(screen.getByText('crm for startups')).toBeInTheDocument();
    expect(screen.getByText(/Google omits anonymised queries/)).toBeInTheDocument();
  });
});

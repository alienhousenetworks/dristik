import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';
import type { AiTrafficPayload } from '@/features/projects/api';

const project = {
  project_id: 'prj_1', org_id: 'org_1', name: 'Shop', primary_domain: 'shop.com', status: 'ACTIVE', is_default: true,
  site_type: '', created_at: '', updated_at: '', archived_at: null, domains: [], competitors: [], markets: [], brand: null,
};
const kpi = (value: number | null, previous: number | null = null) => ({ value, previous, change_pct: null, change_pts: null });

const state: { traffic: AiTrafficPayload } = { traffic: { status: 'NOT_CONFIGURED', reason: 'Install the Dristik snippet on your site.', period_days: 28, model: 'last_touch', currency: 'USD', has_site_key: false } };

vi.mock('@/stores/projectStore', () => ({
  useActiveProject: () => ({ project, projects: [project], isLoading: false, error: null, marketCountry: null }),
}));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  const get = vi.fn(async (path: string) => (path.endsWith('/site-keys') ? { keys: [] } : state.traffic));
  return { ...actual, api: { ...actual.api, get, post: vi.fn(), delete: vi.fn() } };
});

import { AiTrafficPage } from './AiTrafficPage';

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <AiTrafficPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

test('without a site key it explains and offers the snippet, never a zero', async () => {
  renderPage();
  expect(await screen.findByText(/Install the Dristik snippet/)).toBeInTheDocument();
  expect(screen.getByRole('button', { name: /Create site key/ })).toBeInTheDocument();
  expect(screen.queryByText('AI-referred sessions')).not.toBeInTheDocument();
});

test('measured traffic shows platforms, revenue and the unattributable count', async () => {
  state.traffic = {
    status: 'MEASURED', reason: null, period_days: 28, model: 'last_touch', currency: 'USD', has_site_key: true,
    observed_at: new Date().toISOString(),
    kpis: { sessions: kpi(3), ai_sessions: kpi(2), ai_share_pct: kpi(66.67), ai_conversions: kpi(1), ai_revenue: kpi(120), all_conversions: kpi(1), ai_conversion_rate_pct: kpi(50) },
    not_attributable_sessions: 1, reconciled_conversions: 0,
    by_platform: [{ platform: 'ChatGPT', sessions: 1, conversions: 1, assisted_conversions: 0, revenue: 120, conversion_rate_pct: 100, revenue_per_session: 120, detected_by: { OBSERVED_REFERRER: 1 } }],
    top_pages: [{ landing_page: '/pricing', ai_sessions: 2, platforms: { ChatGPT: 2 } }],
    daily: [{ date: '2026-12-06', sessions: 3, ai_sessions: 2 }],
    disclosure: 'AI sessions are counted only when the visit carried an AI assistant referrer.',
  };
  renderPage();
  expect(await screen.findByText('ChatGPT')).toBeInTheDocument();
  expect(screen.getByText(/1 of 3 sessions had no AI referrer/)).toBeInTheDocument();
  expect(screen.getByText('via referrer (1)')).toBeInTheDocument();
  expect(screen.getAllByText('$120.00').length).toBeGreaterThan(0);
  expect(screen.getByText('/pricing')).toBeInTheDocument();
});

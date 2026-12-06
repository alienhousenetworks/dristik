import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';

const project = {
  project_id: 'prj_1', org_id: 'org_1', name: 'Acme', primary_domain: 'acme.io', status: 'ACTIVE', is_default: true,
  site_type: '', created_at: '', updated_at: '', archived_at: null, domains: [], competitors: [], markets: [], brand: null,
};
const now = new Date().toISOString();
const alert = {
  alert_id: 'alt_1', rule: 'site_health_drop', severity: 'high', title: 'Site health fell 11 points', detail: 'Score went from 72 to 61.',
  evidence: {}, created_at: now, acknowledged_at: null, acknowledged_by: null, delivery_status: 'NOT_CONFIGURED', delivery_error: null,
};
const { post } = vi.hoisted(() => ({ post: vi.fn(async () => ({})) }));

vi.mock('@/stores/projectStore', () => ({
  useActiveProject: () => ({ project, projects: [project], isLoading: false, error: null, marketCountry: null }),
}));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  const get = vi.fn(async (path: string) => {
    if (path.endsWith('/alerts')) return { alerts: [alert], last_evaluated_at: now, rule_labels: { site_health_drop: 'Site health score dropped' } };
    if (path.endsWith('/monitoring'))
      return { rules: { site_health_drop: { enabled: true, threshold: 5 } }, webhook_url: null, has_webhook_secret: false, last_evaluated_at: now, rule_labels: { site_health_drop: 'Site health score dropped' } };
    if (path.endsWith('/trend')) return { project_id: 'prj_1', since: '', series: [{ source: 'dristik', label: 'Audits', status: 'MEASURED', metrics: { site_health: [{ t: now, v: 72, observation_id: 'run_old' }, { t: now, v: 61, observation_id: 'run_new' }] } }] };
    if (path.endsWith('/history/compare'))
      return { baseline: { analysis_id: 'run_old' }, current: { analysis_id: 'run_new' }, scores: [{ key: 'score_overall', label: 'Site health', baseline: 72, current: 61, change: -11, status: 'MEASURED' }], findings: { status: 'MEASURED', reason: null, new: [{ title: 'Slow LCP', severity: 'critical', rule_id: 'R3', affected_count: 1 }], resolved: [], persisting: 1 }, notes: [] };
    return {};
  });
  return { ...actual, api: { ...actual.api, get, post, put: vi.fn() } };
});

import { ProjectAlertsPage } from './ProjectAlertsPage';

test('lists alerts, acknowledges, shows compare and rules', async () => {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <ProjectAlertsPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  expect(await screen.findByText('Site health fell 11 points')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: /Acknowledge/ }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/projects/prj_1/alerts/alt_1/acknowledge'));
  expect(await screen.findByText('-11')).toBeInTheDocument();
  expect(screen.getByText('Slow LCP')).toBeInTheDocument();
  expect(screen.getByLabelText('Site health score dropped threshold')).toHaveValue(5);
});

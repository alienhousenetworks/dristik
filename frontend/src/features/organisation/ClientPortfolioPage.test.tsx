import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';

const portfolio = {
  clients: [
    { project_id: 'prj_a', name: 'Acme', domain: 'acme.io', status: 'ATTENTION', status_reason: '2 open high-severity alert(s).', site_health: 71, score_band: 'B', ai_visibility: 18, rank_visibility: 9.5, tracked_keywords: 20, open_alerts: 3, critical_alerts: 2, last_audit_at: '2026-12-01T00:00:00Z' },
    { project_id: 'prj_b', name: 'Beta', domain: 'beta.com', status: 'NO_AUDIT', status_reason: 'No completed audit yet.', site_health: null, score_band: null, ai_visibility: null, rank_visibility: null, tracked_keywords: null, open_alerts: 0, critical_alerts: 0, last_audit_at: null },
  ],
  archived: [{ project_id: 'prj_c', name: 'Old', domain: 'old.com', archived_at: null }],
  totals: { clients: 2, needs_attention: 1, without_audit: 1, open_alerts: 3, average_site_health: { value: 71, clients_measured: 1, clients: 2 }, average_ai_visibility: { value: 18, clients_measured: 1, clients: 2 } },
  branding: { brand_name: 'Acme Agency', enabled: true, custom_domain: null, domain_verified: false },
  note: 'Site health is canonical.',
};
const { post, setActiveProject } = vi.hoisted(() => ({ post: vi.fn(async () => ({})), setActiveProject: vi.fn() }));
vi.mock('@/stores/projectStore', () => ({ useProjectStore: (sel: (s: { setActiveProject: typeof setActiveProject }) => unknown) => sel({ setActiveProject }) }));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return { ...actual, api: { ...actual.api, get: vi.fn(async () => portfolio), post, delete: vi.fn(async () => ({})) } };
});

import { ClientPortfolioPage } from './ClientPortfolioPage';

test('shows real per-client data, honest averages, add and restore', async () => {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter><ClientPortfolioPage /></MemoryRouter>
    </QueryClientProvider>,
  );
  expect(await screen.findByText('Needs attention')).toBeInTheDocument();
  expect(screen.getAllByText('1 of 2 clients measured')).toHaveLength(2);
  expect(screen.getByText('No audit yet')).toBeInTheDocument();

  fireEvent.change(screen.getByLabelText('Client name'), { target: { value: 'Gamma' } });
  fireEvent.change(screen.getByLabelText('Domain'), { target: { value: 'gamma.io' } });
  fireEvent.click(screen.getByRole('button', { name: /Add client/ }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/intelligence/agency/clients', { client_name: 'Gamma', domain: 'gamma.io' }));

  fireEvent.click(screen.getByText('Acme'));
  expect(setActiveProject).toHaveBeenCalledWith('prj_a');
  fireEvent.click(screen.getByRole('button', { name: /Restore/ }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/intelligence/agency/clients/prj_c/restore', {}));
});

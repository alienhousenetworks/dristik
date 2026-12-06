import { fireEvent, render, screen, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';

const defs = {
  widget_catalog: [
    { widget_id: 'seo.position_tracking', label: 'Position tracking', pillar: 'SEO' },
    { widget_id: 'geo.ai_search', label: 'Google AI Overviews & AI Mode', pillar: 'GEO' },
  ],
  reports: [{ report_id: 'rpt_1', name: 'Monthly', widgets: ['seo.position_tracking'], period_days: 28, schedule_cadence: 'none', recipients: [] }],
};
const run = {
  run_id: 'r1', report_id: 'rpt_1', name: 'Monthly', status: 'GENERATED', delivery_channel: 'in_app', error: null,
  created_at: '2026-12-06T10:00:00+00:00', period_days: 28, html: '<html></html>',
  highlights: [{ severity: 'bad', text: '“best crm” down 3 places (now 7).', section: 'Position tracking' }],
  sections: [
    { widget_id: 'seo.position_tracking', title: 'Position tracking', pillar: 'SEO', status: 'OBSERVED', reason: null, link: '/seo/position-tracking',
      kpis: [{ label: 'Visibility', value: 12.5, unit: '%', delta: -2, delta_unit: 'pts', good_when: 'up', note: null }],
      tables: [{ title: 'Tracked keywords', columns: [{ key: 'keyword', label: 'Keyword', align: 'left' }, { key: 'position', label: 'Position', align: 'right' }], rows: [{ keyword: 'best crm', position: 7 }], total: 40 }],
      findings: [], evidence: { class: 'OBSERVED', source: 'Google SERP', method: null, as_of: null } },
    { widget_id: 'seo.backlinks', title: 'Backlink profile', pillar: 'SEO', status: 'NOT_MEASURED', reason: 'Not fetched recently.', link: null,
      kpis: [], tables: [], findings: [], evidence: { class: null, source: null, method: null, as_of: null } },
  ],
};
const { post } = vi.hoisted(() => ({ post: vi.fn(async () => run) }));
vi.mock('@/stores/projectStore', () => ({ useProjectStore: (sel: (s: { activeProjectId: string }) => unknown) => sel({ activeProjectId: 'prj_1' }) }));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return { ...actual, api: { ...actual.api, get: vi.fn(async () => defs), post } };
});

import { CustomReportsPage } from './CustomReportsPage';

test('catalog comes from the backend; preview renders structured sections with evidence and a PDF link', async () => {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter><CustomReportsPage /></MemoryRouter>
    </QueryClientProvider>,
  );
  expect(await screen.findByRole('button', { name: 'Google AI Overviews & AI Mode' })).toBeInTheDocument();
  expect(screen.getByRole('link', { name: /PDF/ })).toHaveAttribute('href', '/api/v1/projects/prj_1/reports/custom/rpt_1/pdf');
  expect(screen.getByRole('button', { name: /Generate & email/ })).toBeDisabled();

  fireEvent.click(screen.getByRole('button', { name: /Preview/ }));
  const pos = await screen.findByRole('region', { name: 'Position tracking' });
  expect(within(pos).getByText('Observed')).toBeInTheDocument();
  expect(within(pos).getByText(/2 pts vs previous/)).toBeInTheDocument();
  expect(within(pos).getByText('Showing 1 of 40.')).toBeInTheDocument();
  expect(within(screen.getByRole('region', { name: 'Highlights' })).getByText(/best crm/)).toBeInTheDocument();
  const bl = screen.getByRole('region', { name: 'Backlink profile' });
  expect(within(bl).getByText('No data yet')).toBeInTheDocument();
  expect(within(bl).getByText('Not fetched recently.')).toBeInTheDocument();
});

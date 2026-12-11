import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';

const project = { project_id: 'prj_1', name: 'Acme', primary_domain: 'acme.io', markets: [], competitors: [], domains: [] };
const audit = {
  status: 'ESTIMATED', reason: null, method: 'Rule-based flags.',
  summary: { referring_domains_analysed: 2, total_referring_domains: 2, risk_counts: { high: 1, medium: 0 }, reviewed: 0, disavowed: 0 },
  domains: [
    { domain: 'spammy.xyz', domain_rank: 10, backlinks: 400, referring_pages: 1, spam_score: 75, first_seen: null, lost_date: null, nofollow_only: false, flags: [{ rule: 'spam_high', severity: 'high', description: 'Link index spam score ≥ 60' }], risk: 'high', decision: null },
    { domain: 'news.com', domain_rank: 600, backlinks: 3, referring_pages: 1, spam_score: 2, first_seen: null, lost_date: null, nofollow_only: false, flags: [], risk: 'none', decision: null },
  ],
  anchors: { distribution: { branded: { referring_domains: 6, share: 0.6 }, exact_match: { referring_domains: 3, share: 0.3 } }, exact_match_share: 0.3, warning: 'Exact-match commercial anchors exceed 10%', method: 'Anchors classified.' },
};
const { get, put } = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn(async () => ({ decisions: {} })) }));

vi.mock('@/stores/projectStore', () => ({ useActiveProject: () => ({ project, isLoading: false }) }));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  get.mockImplementation(async () => audit);
  return { ...actual, api: { ...actual.api, get, put } };
});

import { BacklinkResearchPage } from './BacklinkResearchPage';

test('audit runs only on request, shows flagged domains and records a disavow decision', async () => {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={['/seo/backlink-research?tab=audit']}><BacklinkResearchPage /></MemoryRouter>
    </QueryClientProvider>,
  );
  expect(get).not.toHaveBeenCalled();
  expect(screen.getByRole('link', { name: 'Download backlinks report as PDF' })).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: /Run backlink audit/ }));
  expect(await screen.findByText('spammy.xyz')).toBeInTheDocument();
  expect(screen.queryByText('news.com')).not.toBeInTheDocument(); // default view: flagged only
  expect(screen.getByText(/Exact-match commercial anchors exceed/)).toBeInTheDocument();
  fireEvent.click(screen.getByLabelText('Select spammy.xyz'));
  fireEvent.click(screen.getByRole('button', { name: /Mark disavow \(1\)/ }));
  await waitFor(() => expect(put).toHaveBeenCalledWith('/projects/prj_1/backlinks/decisions', { domains: ['spammy.xyz'], decision: 'disavow' }));
});

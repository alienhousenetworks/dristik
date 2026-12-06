import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';

const project = {
  project_id: 'prj_1', org_id: 'org_1', name: 'Acme', primary_domain: 'acme.io', status: 'ACTIVE', is_default: true,
  site_type: '', created_at: '', updated_at: '', archived_at: null, domains: [], competitors: [], markets: [], brand: null,
};
const { upload } = vi.hoisted(() => ({ upload: vi.fn(async () => ({})) }));

vi.mock('@/stores/projectStore', () => ({
  useActiveProject: () => ({ project, projects: [project], isLoading: false, error: null, marketCountry: null }),
}));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  const get = vi.fn(async (path: string) => {
    if (path.endsWith('/geo/pages'))
      return {
        status: 'DERIVED', reason: null, crawl_audit: { analysis_id: 'run_g', completed_at: new Date().toISOString() },
        citations: { status: 'DERIVED', reason: null, answers: 2, audit: 'run_g', pages_cited: 1 },
        passages: { status: 'DERIVED', scanned: 3, pages_with_text: 1, readiness_score: 62.5, method: '', reason: null },
        pages: [{ path: '/pricing', url: 'https://acme.io/pricing', ai_citations: 2, cited_by_engines: ['ChatGPT', 'Perplexity'], cited_for_queries: ['crm price'], passages: 2, avg_passage_score: 55, highly_citable: 0, weakest: [{ text: 'We are passionate about synergy.', score: 20, tier: 'WEAK', issues: ['has_specific_fact'] }] }],
      };
    return {
      status: 'MEASURED', reason: null, identity_note: 'Bots are identified by user agent.',
      uploads: [{ upload_id: 'clog_1', filename: 'access.log', uploaded_at: new Date().toISOString(), uploaded_by: 'u', summary: { lines_parsed: 5, lines_unparsed: 1, ai_requests: 4, first_seen: '2026-12-01T10:00:00+00:00', last_seen: '2026-12-02T09:00:00+00:00', top_paths: [], suspicious_ips: 0, bots: [{ bot: 'GPTBot', operator: 'OpenAI', purpose: 'training', requests: 2, blocked: 1, errors: 0, blocked_pct: 50, top_paths: [{ path: '/pricing', requests: 1 }] }] } }],
    };
  });
  return { ...actual, api: { ...actual.api, get, upload, delete: vi.fn() } };
});

import { GeoPagesPage } from './GeoPagesPage';

test('shows cited pages with passages and crawler activity; uploads a log', async () => {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <GeoPagesPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  expect((await screen.findAllByText('/pricing'))[0]).toBeInTheDocument();
  expect(screen.getByText('ChatGPT, Perplexity')).toBeInTheDocument();
  fireEvent.click(screen.getAllByText('/pricing')[0]!);
  expect(screen.getByText('We are passionate about synergy.')).toBeInTheDocument();
  expect(await screen.findByText('1 (50%)')).toBeInTheDocument();
  const file = new File(['line'], 'access.log', { type: 'text/plain' });
  fireEvent.change(screen.getByLabelText('Access log file'), { target: { files: [file] } });
  await waitFor(() => expect(upload).toHaveBeenCalledWith('/projects/prj_1/ai-crawlers/logs', file, { 'X-Filename': 'access.log' }));
});

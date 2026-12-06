import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { vi } from 'vitest';
import type { GraderRun } from './PublicGraderPage';

const technical = {
  domain: 'acme.com', geo_score: 62, grade: 'C', grade_label: 'Fair', coverage_note: 'Bounded homepage check.',
  ai_crawler_access_score: 100, machine_readability_score: 50, structured_data_score: null, content_citability_score: 40,
  trust_eeat_score: 70, has_robots_txt: true, has_sitemap_xml: false, has_llms_txt: null, title_text: 'Acme', description_text: null,
  top_findings: [], locked_findings_count: 2, checks_not_run: ['Backlinks'], fetch_error: null,
};

const run = (ai: Partial<GraderRun['live_ai']>): GraderRun => ({
  grade_id: 'gr_1', domain: 'acme.com', created_at: '2026-12-06T10:00:00Z', share_path: '/grader/r/gr_1', technical,
  live_ai: { status: 'QUEUED', reason: null, topic: 'crm for startups', topic_source: 'visitor', prompts: ['What are the best options for crm for startups?'],
    engines: ['perplexity'], finished_at: null, result: null, poll: true, ...ai },
});

const measured = run({
  status: 'MEASURED', poll: false,
  result: {
    status: 'MEASURED', measured_probes: 3, attempted_probes: 4, cited_probes: 1, mentioned_probes: 1, visibility_pct: 33.3,
    per_engine: [{ engine: 'perplexity', label: 'Perplexity', measured: 3, attempted: 4, cited: 1, visibility_pct: 33.3, status: 'MEASURED' }],
    cited_instead: [{ domain: 'g2.com', answers: 3 }],
    probes: [{ engine: 'perplexity', prompt: 'What are the best options for crm for startups?', status: 'MEASURED', cited: true, mentioned: true, rank: 2, cited_domains: [], reason: null }],
    budget_stopped: false, method: 'Share of live answers citing the domain.',
  },
});

const get = vi.fn();
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return { ...actual, api: { ...actual.api, get: (...a: unknown[]) => get(...a), post: vi.fn() } };
});

import { PublicGraderPage } from './PublicGraderPage';

const renderAt = (path: string) =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/grader/r/:gradeId" element={<PublicGraderPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );

describe('PublicGraderPage', () => {
  it('shows progress with the exact prompts while the AI check runs', async () => {
    get.mockResolvedValue(run({}));
    renderAt('/grader/r/gr_1');
    expect(await screen.findByText('Asking AI engines…')).toBeInTheDocument();
    expect(screen.getByText(/What are the best options for crm for startups\?/)).toBeInTheDocument();
    expect(screen.getByText('Not measured')).toBeInTheDocument(); // structured data has no value
  });

  it('shows measured visibility with its sample, competitors and per-answer outcome', async () => {
    get.mockResolvedValue(measured);
    renderAt('/grader/r/gr_1');
    expect(await screen.findByText('cited in 1 of 3 live answers (1 returned no answer)')).toBeInTheDocument();
    expect(screen.getByText('g2.com')).toBeInTheDocument();
    expect(screen.getByText('Cited (source #2)')).toBeInTheDocument();
  });

  it('explains a reached limit instead of showing a number', async () => {
    get.mockResolvedValue(run({ status: 'BUDGET_EXCEEDED', poll: false, reason: "Today's budget for free live AI checks is used up." }));
    renderAt('/grader/r/gr_1');
    expect(await screen.findByText("Today's budget for free live AI checks is used up.")).toBeInTheDocument();
    expect(screen.queryByText(/%$/)).not.toBeInTheDocument();
  });
});

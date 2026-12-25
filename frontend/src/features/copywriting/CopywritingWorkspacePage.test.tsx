import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { vi } from 'vitest';
import { NAV_GROUPS } from '@/components/shell/navigation';
import { COPY_SECTIONS, resolveCopySectionFromPath } from './copySections';
import { CopywritingWorkspacePage } from './CopywritingWorkspacePage';

const report = {
  page_reports: [
    {
      url: 'https://acme.example/pricing',
      page_type: 'pricing',
      is_homepage: false,
      ai_analysis: {
        status: 'ok', summary: 'Clear prices, no proof.', words_read: 900, words_total: 900,
        issues: [{ pillar: 'cro', area: 'body', severity: 'HIGH', issue: 'No proof near the price', quote: 'Best in class', fix: 'Add a customer result' }],
      },
      copywriting: { llm_status: 'failed', llm_failure_reason: 'LLM timeout', python_observations: ['Only 1 CTA found'] },
    },
    {
      url: 'https://acme.example/',
      page_type: 'homepage',
      is_homepage: true,
      copywriting: {
        llm_status: 'ok',
        score: 74,
        analysis: 'Title lacks category keyword; pricing question unanswered.',
        analysis_inputs: {
          findings_total: 2,
          findings_by_pillar: { seo: 1, competitor: 1 },
          findings: [
            { id: 'f_seo_1', pillar: 'seo', severity: 'HIGH', title: 'Homepage title is too short', scope: 'page' },
            { id: 'f_cmp_1', pillar: 'competitor', severity: 'MEDIUM', title: 'Rival explains pricing more clearly', scope: 'site' },
          ],
          aeo_unanswered_questions: 1,
          ai_answer_gaps: 0,
          competitors_considered: ['Rival'],
          competitive_gaps: 1,
        },
        ai_rewritten_copy: {
          title: 'Acme Cloud | Kubernetes Deployment Monitoring',
          sections: [
            {
              section_id: 'sec_hero',
              section_name: 'Monitor Deployments',
              status: 'CHANGE_RECOMMENDED',
              current_preview: 'Monitor Deployments',
              suggested_copy: 'Monitor Kubernetes deployments with instant rollback alerts.',
              addresses_findings: ['f_seo_1'],
              insight_sources: ['seo', 'competitor'],
            },
          ],
        },
      },
    },
  ],
};

vi.mock('@/api/client', () => ({
  api: {
    get: vi.fn((path: string) => {
      if (path === '/analyses' || path.startsWith('/analyses?')) {
        return Promise.resolve([{ analysis_id: 'aud_1', domain: 'acme.example', status: 'completed' }]);
      }
      if (path === '/analyses/aud_1/report') return Promise.resolve(report);
      return Promise.resolve({});
    }),
  },
  ApiError: class extends Error {},
}));

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/copywriting/*" element={<CopywritingWorkspacePage />} />
          <Route path="/copywriting" element={<CopywritingWorkspacePage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('Copywriting workspace', () => {
  it('is linked from the consolidated Pillars sidebar group and resolves all section paths', () => {
    // Copywriting lives inside the "Conversion & Content" sidebar group.
    const group = NAV_GROUPS.find((g) => g.id === 'cro');
    for (const s of COPY_SECTIONS) expect(group?.items.some((i) => i.to === s.path)).toBe(true);
    for (const s of COPY_SECTIONS) expect(resolveCopySectionFromPath(s.path)).toBe(s.id);
  });

  it('section rewrites show the findings each rewrite resolves (homepage selected first)', async () => {
    renderAt('/copywriting/sections');
    expect(await screen.findByText('Resolves findings')).toBeInTheDocument();
    expect(screen.getByText('Homepage title is too short')).toBeInTheDocument();
    expect(screen.getByText(/instant rollback alerts/)).toBeInTheDocument();
  });

  it('analysis inputs list what the copywriter read, including competitors', async () => {
    renderAt('/copywriting/inputs');
    expect(await screen.findByText('Findings the copywriter read')).toBeInTheDocument();
    expect(screen.getByText(/Competitors considered: Rival/)).toBeInTheDocument();
    expect(screen.getByText('Rival explains pricing more clearly')).toBeInTheDocument();
  });

  it('shows the page analysis even when the rewrite failed', async () => {
    renderAt('/copywriting/observations?page=1');
    expect(await screen.findByText('No proof near the price')).toBeInTheDocument();
    expect(screen.getByText('Read all 900 words.')).toBeInTheDocument();
  });

  it('never shows AI copy for a page whose rewrite failed', async () => {
    renderAt('/copywriting/serp?page=1');
    expect(await screen.findByText('LLM timeout')).toBeInTheDocument();
    expect(screen.queryByText('Title tag')).not.toBeInTheDocument();
  });
});

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';
import { NAV_GROUPS } from '@/components/shell/navigation';
import { SEO_SECTIONS, resolveSeoSectionFromPath } from './seoSections';
import { SeoWorkspacePage } from './SeoWorkspacePage';

vi.mock('@/api/client', () => ({
  API_BASE: '/api/v1',
  ApiError: class extends Error {},
  api: {
    get: vi.fn((path: string) => {
      if (path === '/analyses' || path.startsWith('/analyses?')) {
        return Promise.resolve([
          { analysis_id: 'aud_123', domain: 'example.com', status: 'completed' },
        ]);
      }
      if (path === '/analyses/aud_123/report') {
        return Promise.resolve({
          analysis_id: 'aud_123',
          domain: 'example.com',
          category_scores: { technical_seo: 84, on_page_seo: 78 },
          crawl_summary: { pages_planned: 20, pages_fetched: 20, pages_failed: 0 },
          crawl_manifest: {
            total_pages_discovered: 20,
            total_pages_crawled: 20,
            robots_txt_found: true,
            sitemap_found: true,
            sitemap_urls: ['https://example.com/'],
            pages: [{ url: 'https://example.com/', status_code: 200, viewport: 'width=device-width' }],
          },
          security_audit: {
            score: 88,
            grade: 'B+',
            hsts_enabled: true,
            csp_enabled: false,
          },
        });
      }
      if (path === '/analyses/aud_123/findings') {
        return Promise.resolve([
          {
            finding_id: 'f1',
            title: 'Missing CSP header',
            pillar: 'seo',
            category: 'SECURITY',
            severity: 'MEDIUM',
            recommendation: 'Add a Content-Security-Policy response header.',
          },
        ]);
      }
      if (path === '/seo/audits/aud_123') {
        return Promise.resolve({
          audit_id: 'aud_123',
          domain: 'example.com',
          status: 'COMPLETED',
          findings_count: 1,
        });
      }
      if (path === '/seo/audits/aud_123/scores') {
        return Promise.resolve({
          overall_health_score: 82,
          score_status: 'MEASURED',
          dimensions: [
            {
              dimension_id: 'technical_crawlability',
              name: 'Technical SEO and crawlability',
              configured_weight: 0.2,
              score: 86,
              passed_checks_count: 9,
              executed_checks_count: 10,
              interpretation: 'Strong',
            },
          ],
        });
      }
      if (path === '/seo/audits/aud_123/findings') {
        return Promise.resolve({ audit_id: 'aud_123', count: 0, findings: [] });
      }
      if (path === '/seo/audits/aud_123/history') {
        return Promise.resolve({
          audit_id: 'aud_123',
          domain: 'example.com',
          has_history: false,
          historical_runs: [],
        });
      }
      if (path === '/external-authority/report') {
        return Promise.resolve({ domain: 'example.com', backlinks: null, coverage: [] });
      }
      if (path === '/seo/connectors') {
        return Promise.resolve([]);
      }
      return Promise.resolve({});
    }),
  },
}));

function renderWorkspace(initialPath = '/seo') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[initialPath]}>
        <SeoWorkspacePage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('SEO Intelligence Workspace (20-section architecture)', () => {
  it('registers all 20 sections and keeps consolidated sidebar entry in sync', () => {
    expect(SEO_SECTIONS).toHaveLength(21);
    const pillarsGroup = NAV_GROUPS.find((g) => g.id === 'pillars');
    expect(pillarsGroup?.items.some((item) => item.to === '/seo')).toBe(true);
    for (const s of SEO_SECTIONS) {
      expect(resolveSeoSectionFromPath(s.path)).toBe(s.id);
    }
  });

  it('renders all 21 tabs and switches cleanly to SEO Engine 9-dimension scorecard', async () => {
    renderWorkspace('/seo');
    await waitFor(() => expect(screen.getByText('SEO Intelligence Workspace')).toBeInTheDocument());

    expect(screen.getAllByRole('tab')).toHaveLength(21);

    fireEvent.click(screen.getByRole('button', { name: 'SEO Engine' }));
    await waitFor(() =>
      expect(screen.getByText('SEO Engine 9-Dimension Mathematical Scorecard')).toBeInTheDocument(),
    );
    expect(screen.getByText('Technical SEO and crawlability')).toBeInTheDocument();
  });

  it('renders honest NotMeasured disclosures for unconnected backlinks and single-run change monitoring', async () => {
    renderWorkspace('/seo/backlinks');
    await waitFor(() =>
      expect(
        screen.getByText(/No authorized backlink intelligence provider/i),
      ).toBeInTheDocument(),
    );

    fireEvent.click(screen.getByRole('tab', { name: /Change Monitoring/i }));
    await waitFor(() =>
      expect(
        screen.getByText(/At least two completed audits for this domain are required/i),
      ).toBeInTheDocument(),
    );
  });
});

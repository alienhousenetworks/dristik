import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { vi } from 'vitest';
import { NAV_GROUPS } from '@/components/shell/navigation';
import { GEO_SECTIONS, resolveGeoSectionFromPath } from './geoSections';
import { GeoWorkspacePage } from './GeoWorkspacePage';

const AUDIT = {
  audit_id: 'geo_1',
  domain: 'example.com',
  brand_name: 'Example',
  status: 'completed',
  mode: 'standard',
  prompts_planned: 4,
  prompts_succeeded: 0,
  platforms_tested: [],
  platforms_unconfigured: ['chatgpt'],
};

let auditsResponse: { audits: unknown[] } = { audits: [AUDIT] };

vi.mock('@/api/client', () => ({
  API_BASE: '/api/v1',
  api: {
    get: vi.fn((path: string) => {
      if (path === '/geo/audits') return Promise.resolve(auditsResponse);
      if (path.startsWith('/analyses')) return Promise.resolve([]);
      if (path === '/geo/audits/geo_1') {
        return Promise.resolve({
          audit: AUDIT,
          scorecard: {
            readiness_score: 72,
            readiness_grade: 'B',
            readiness_status: 'OBSERVED',
            observed_performance_score: null,
            observed_performance_status: 'NOT_CONFIGURED',
            observed_metrics: {},
            readiness_metrics: {},
            dimensions: [],
          },
        });
      }
      if (path === '/geo/audits/geo_1/visibility') return Promise.resolve({ visibility: { status: 'NOT_CONFIGURED' } });
      if (path === '/geo/audits/geo_1/platforms') return Promise.resolve({ platforms: [] });
      if (path === '/geo/audits/geo_1/recommendations') return Promise.resolve({ recommendations: [] });
      if (path === '/geo/audits/geo_1/citations') {
        return Promise.resolve({
          citations: [
            {
              citation_id: 'c1',
              response_id: 'r1',
              prompt_id: 'p1',
              platform_id: 'perplexity',
              cited_url: 'https://example.com/pricing',
              domain: 'example.com',
              source_ownership: 'owned',
              citation_position: 1,
              url_valid: true,
              http_status: null,
            },
          ],
          citation_graph: { summary: { total_citations: 1 } },
        });
      }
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
          <Route path="/geo" element={<GeoWorkspacePage />} />
          <Route path="/geo/*" element={<GeoWorkspacePage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('GEO section registry', () => {
  it('defines 20 uniquely numbered sections with unique paths', () => {
    expect(GEO_SECTIONS).toHaveLength(20);
    expect(new Set(GEO_SECTIONS.map((s) => s.path)).size).toBe(20);
    expect(GEO_SECTIONS.map((s) => s.number)).toEqual(
      Array.from({ length: 20 }, (_, i) => String(i + 1).padStart(2, '0')),
    );
  });

  it('resolves every section path, trailing slash and the legacy live-citations path', () => {
    for (const s of GEO_SECTIONS) expect(resolveGeoSectionFromPath(s.path)).toBe(s.id);
    expect(resolveGeoSectionFromPath('/geo/citations/')).toBe('citations');
    expect(resolveGeoSectionFromPath('/geo/live-citations')).toBe('visibility');
    expect(resolveGeoSectionFromPath('/geo/unknown')).toBe('overview');
  });

  it('consolidated Pillars sidebar group links to /geo', () => {
    const pillars = NAV_GROUPS.find((g) => g.id === 'geo');
    expect(pillars?.items.some((i) => i.to === '/geo')).toBe(true);
  });
});

describe('GeoWorkspacePage honesty rules', () => {
  beforeEach(() => {
    auditsResponse = { audits: [AUDIT] };
  });

  it('shows readiness and observed visibility separately, never 0 for unmeasured observed score', async () => {
    renderAt('/geo');
    await waitFor(() => expect(screen.getByText(/System A · Site AI Readiness \(audit/)).toBeInTheDocument());
    expect(screen.getByText(/System B · Observed AI Visibility/)).toBeInTheDocument();
    expect(screen.getAllByText('72').length).toBeGreaterThan(0);
    expect(screen.getByText(/No AI provider configured/)).toBeInTheDocument();
  });

  it('opens the section matching the URL (sidebar ↔ page sync)', async () => {
    renderAt('/geo/citations');
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Citations & Sources' })).toBeInTheDocument());
    const pager = screen.getByRole('navigation', { name: 'GEO Engine sections' });
    expect(within(pager).getByText('Observed in AI')).toBeInTheDocument();
    expect(within(pager).getByRole('button', { name: /Next section: Citation Gaps/ })).toBeEnabled();
    // Original URL retained; verification not fabricated
    expect(await screen.findByText('https://example.com/pricing')).toBeInTheDocument();
    expect(screen.getAllByText(/Not measured/).length).toBeGreaterThan(0);
  });

  it('shows NOT_CONFIGURED with run action when no GEO audit exists', async () => {
    auditsResponse = { audits: [] };
    renderAt('/geo/share-of-voice');
    await waitFor(() => expect(screen.getByText('Not configured')).toBeInTheDocument());
    expect(screen.getByRole('button', { name: 'Select an audit first' })).toBeInTheDocument();
  });
});

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';
import { NAV_GROUPS } from '@/components/shell/navigation';
import { CRO_SECTIONS, resolveCroSectionFromPath } from './croSections';
import { CroWorkspacePage } from './CroWorkspacePage';

vi.mock('@/api/client', () => ({
  API_BASE: '/api/v1',
  api: {
    get: vi.fn((path: string) => {
      if (path === '/analyses') {
        return Promise.resolve([
          { analysis_id: 'aud_cro_1', domain: 'example.com', status: 'completed', score_cro: 74 },
        ]);
      }
      if (path === '/analyses/aud_cro_1/report') {
        return Promise.resolve({
          analysis_id: 'aud_cro_1',
          domain: 'example.com',
          cro_audit: {
            overall_cro_score: 74,
            cro_grade: 'C+',
            cta_analysis: { total_ctas_detected: 4, high_intent_count: 2, passive_generic_count: 2, ctas: [] },
          },
          wcag_audit: {
            total_checks_performed: 24,
            violations_count: 1,
            passed_checks_count: 23,
            compliance_score: 92,
            conformance_status: 'NEEDS_ATTENTION',
            violations: [
              {
                rule_id: 'wcag-1-4-3',
                wcag_criterion: '1.4.3 Contrast (Minimum)',
                level: 'AA',
                principle: 'Perceivable',
                category: 'contrast',
                severity: 'HIGH',
                description: 'Primary CTA button contrast ratio 2.8:1 is below 4.5:1.',
                url: 'https://example.com/',
                recommendation: 'Darken button background or lighten text.',
              },
            ],
          },
          lifecycle_revenue: { ga4: { is_connected: false } },
        });
      }
      if (path === '/analyses/aud_cro_1/findings') return Promise.resolve([]);
      if (path === '/cro/analytics/connectors') return Promise.resolve({ connectors: [] });
      if (path === '/cro/analytics/funnels') return Promise.resolve({ items: [] });
      if (path === '/cro/analytics/events') return Promise.resolve({ items: [] });
      if (path === '/cro/experiments') return Promise.resolve({ items: [] });
      return Promise.resolve({});
    }),
  },
}));

function renderCro(initialPath = '/cro') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[initialPath]}>
        <CroWorkspacePage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('CRO & Conversion Intelligence (16-section + Exports architecture)', () => {
  it('registers 16 sections + Exports and keeps consolidated sidebar entry in sync', () => {
    expect(CRO_SECTIONS).toHaveLength(17);
    const pillarsGroup = NAV_GROUPS.find((g) => g.id === 'cro');
    expect(pillarsGroup?.items.some((item) => item.to === '/cro')).toBe(true);
    for (const s of CRO_SECTIONS) {
      expect(resolveCroSectionFromPath(s.path)).toBe(s.id);
    }
  });

  it('renders WCAG Accessibility independently from conversion score', async () => {
    renderCro('/cro/wcag');
    await waitFor(() =>
      expect(screen.getByText('1.4.3 Contrast (Minimum)')).toBeInTheDocument(),
    );
    expect(
      screen.getByText(/never blended into the conversion score/i),
    ).toBeInTheDocument();
  });

  it('opens the right section under a project URL', async () => {
    renderCro('/p/prj_1/cro/wcag');
    await waitFor(() => expect(screen.getByText('1.4.3 Contrast (Minimum)')).toBeInTheDocument());
  });

  it('renders honest NotMeasured states for disconnected Behavioural Analytics and Funnels', async () => {
    renderCro('/cro/behavioural');
    await waitFor(() =>
      expect(
        screen.getByText(/No behavioural analytics provider/i),
      ).toBeInTheDocument(),
    );

    fireEvent.click(screen.getByRole('tab', { name: /Journeys & Funnels/i }));
    await waitFor(() =>
      expect(
        screen.getByText(/No observed funnel telemetry is connected/i),
      ).toBeInTheDocument(),
    );
  });
});

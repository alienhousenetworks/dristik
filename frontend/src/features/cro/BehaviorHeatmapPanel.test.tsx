import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { BehaviorHeatmapPanel } from './BehaviorHeatmapPanel';

const mockGet = vi.fn();
const mockPost = vi.fn();
vi.mock('@/api/client', () => ({
  api: { get: (...a: unknown[]) => mockGet(...a), post: (...a: unknown[]) => mockPost(...a) },
  API_BASE: '/api/v1',
}));

function renderPanel() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <BehaviorHeatmapPanel auditId="run_1" onNavigate={() => undefined} />
    </QueryClientProvider>,
  );
}

describe('BehaviorHeatmapPanel', () => {
  beforeEach(() => {
    mockGet.mockReset();
    mockPost.mockReset();
  });

  it('shows setup steps and no fetch button when nothing is connected', async () => {
    mockGet.mockResolvedValue({ connected: { posthog: false, clarity: false }, behavior: null });
    renderPanel();
    expect(await screen.findByText('Connect PostHog or Clarity')).toBeInTheDocument();
    expect(screen.getByText(/Data Export → Generate new API token/)).toBeInTheDocument();
    expect(screen.queryByText(/Fetch visitor data/)).not.toBeInTheDocument();
    expect(mockGet).toHaveBeenCalledWith('/analyses/run_1/behavior');
  });

  it('renders the heatmap, scroll reach and Clarity metrics when data exists', async () => {
    mockGet.mockResolvedValue({
      connected: { posthog: true, clarity: true },
      behavior: {
        status: 'MEASURED',
        providers: {
          posthog: {
            state: 'MEASURED',
            pages: {
              'shop.example/': {
                url: 'https://shop.example/',
                devices: {
                  desktop: {
                    total_clicks: 45,
                    clicks: [{}],
                    rage_clicks: [{ n: 3 }],
                    scroll: [
                      { depth_px: 0, visitors: 200 },
                      { depth_px: 900, visitors: 100 },
                    ],
                  },
                },
              },
            },
          },
          clarity: {
            state: 'MEASURED',
            window_days: 3,
            audited_pages: { 'https://shop.example/': { mobile: { sessions: 120, avg_scroll_depth_pct: 41.5 } } },
          },
        },
        heatmaps: [{ url: 'https://shop.example/', device: 'desktop', heatmap_url: '/api/v1/analyses/run_1/behavior/heatmap?url=x' }],
      },
    });
    renderPanel();
    const img = await screen.findByAltText('Desktop click heatmap for /');
    expect(img).toHaveAttribute('src', '/api/v1/analyses/run_1/behavior/heatmap?url=x');
    expect(screen.getByText('45 desktop clicks · 3 rage clicks')).toBeInTheDocument();
    expect(screen.getByText('50%')).toBeInTheDocument();
    expect(screen.getByText('41.5%')).toBeInTheDocument();
    expect(screen.getByText('Refresh visitor data')).toBeInTheDocument();
  });

  it('fetches now when connected but the audit has no behaviour data yet', async () => {
    mockGet.mockResolvedValue({ connected: { posthog: true, clarity: false }, behavior: null });
    mockPost.mockResolvedValue({ connected: { posthog: true, clarity: false }, behavior: { status: 'CONNECTED_NOT_MEASURED', providers: { posthog: { state: 'CONNECTED_NO_DATA' } } } });
    renderPanel();
    (await screen.findByText('Fetch visitor data')).click();
    await waitFor(() => expect(mockPost).toHaveBeenCalledWith('/analyses/run_1/behavior/refresh', {}));
    expect(await screen.findByText('Connected, no data for these pages')).toBeInTheDocument();
  });
});

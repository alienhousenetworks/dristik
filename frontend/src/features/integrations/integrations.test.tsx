import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';
import type { ProviderEntry } from '@/api/integrations';
import { ConnectDialog } from './ConnectDialog';
import { tabFromPath } from './IntegrationsWorkspacePage';
import { StatusBadge } from './StatusBadge';
import { SsoButtons } from '@/features/auth-public/SsoButtons';

const getMock = vi.fn();
vi.mock('@/api/client', () => ({
  API_BASE: '/api/v1',
  ApiError: class extends Error {},
  api: {
    get: (...args: unknown[]) => getMock(...args),
    post: vi.fn(),
    put: vi.fn(),
    delete: vi.fn(),
  },
}));

function wrap(node: React.ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>{node}</MemoryRouter>
    </QueryClientProvider>,
  );
}

const ahrefs: ProviderEntry = {
  key: 'ahrefs',
  label: 'Ahrefs',
  category: 'authority',
  description: 'Domain Rating and referring domains.',
  modes: ['byok'],
  available_modes: ['byok'],
  byok_fields: [{ name: 'api_key', label: 'API v3 key', secret: true, required: true, placeholder: '', help: '' }],
  builtin: { supported: false, configured: false, cost_credits_per_call: 0, cost_note: '' },
  oauth: { supported: false, configured: false, needs_shop: false },
  live_verification: true,
  docs_url: '',
  unimplemented: [],
  status: 'NOT_CONNECTED',
  connection: null,
};

describe('integration status honesty', () => {
  it('labels CONNECTED as not verified', () => {
    render(<StatusBadge status="CONNECTED" />);
    expect(screen.getByText('Connected, not verified')).toBeInTheDocument();
  });

  it('labels unimplemented providers as coming soon', () => {
    render(<StatusBadge status="REQUIRES_IMPLEMENTATION" />);
    expect(screen.getByText('Coming soon')).toBeInTheDocument();
  });
});

describe('integrations tabs follow the URL', () => {
  it.each([
    ['/integrations', 'catalog'],
    ['/integrations/connected', 'connected'],
    ['/integrations/providers', 'providers'],
    ['/integrations/usage', 'usage'],
    ['/integrations/mcp/', 'mcp'],
    ['/integrations/unknown', 'catalog'],
  ])('%s -> %s', (path, tab) => {
    expect(tabFromPath(path)).toBe(tab);
  });
});

describe('ConnectDialog', () => {
  it('renders secret fields as password inputs and never prefills them', () => {
    wrap(<ConnectDialog provider={ahrefs} creditBalance={10} open onClose={() => undefined} />);
    const input = screen.getByLabelText(/API v3 key/i) as HTMLInputElement;
    expect(input.type).toBe('password');
    expect(input.value).toBe('');
    expect(screen.getByRole('button', { name: /Verify and connect/i })).toBeInTheDocument();
  });

  it('disables modes the deployment has not configured', () => {
    const dfs: ProviderEntry = {
      ...ahrefs,
      key: 'dataforseo',
      label: 'DataForSEO',
      modes: ['byok', 'builtin'],
      available_modes: ['byok'],
      builtin: { supported: true, configured: false, cost_credits_per_call: 2, cost_note: '' },
    };
    wrap(<ConnectDialog provider={dfs} creditBalance={10} open onClose={() => undefined} />);
    expect(screen.getByRole('tab', { name: /Dristik key/i })).toBeDisabled();
  });
});

describe('SsoButtons', () => {
  it('shows only providers configured on the backend', async () => {
    getMock.mockResolvedValueOnce({
      providers: { google: { name: 'Google', configured: true }, github: { name: 'GitHub', configured: false } },
    });
    wrap(<SsoButtons returnTo="/dashboard" />);
    const google = await screen.findByText(/Continue with Google/i);
    expect(google.closest('a')?.getAttribute('href')).toBe('/api/v1/auth/oauth/google/authorize?redirect=%2Fdashboard');
    expect(screen.queryByText(/GitHub/i)).not.toBeInTheDocument();
  });

  it('renders nothing when no provider is configured', async () => {
    getMock.mockResolvedValueOnce({ providers: { google: { name: 'Google', configured: false } } });
    const { container } = wrap(<SsoButtons />);
    await waitFor(() => expect(getMock).toHaveBeenCalled());
    expect(container.querySelector('a')).toBeNull();
  });

  it('refuses off-site return targets', async () => {
    getMock.mockResolvedValueOnce({ providers: { github: { name: 'GitHub', configured: true } } });
    wrap(<SsoButtons returnTo="//evil.example" />);
    const link = await screen.findByText(/Continue with GitHub/i);
    expect(link.closest('a')?.getAttribute('href')).toContain('redirect=%2Fdashboard');
  });
});

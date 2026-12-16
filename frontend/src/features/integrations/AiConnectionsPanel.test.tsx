import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { vi } from 'vitest';

const conn = { id: 'aic_1', name: 'Team Claude', connection_email: 'c@x', grant_profile: 'read_only', scopes: [], status: 'active', expires_at: 2e9, created_at: 1.7e9, last_used_at: null };
const { get, post, del } = vi.hoisted(() => ({
  get: vi.fn(async () => ({ connections: [conn] })),
  post: vi.fn(async (path: string) =>
    path === '/connect/ai-onboarding/kit'
      ? { connection: { id: 'aic_2', name: 'New', connection_email: 'n@x', api_key: 'dstk_secret_once', mcp_config: { url: '/mcp' } }, prompt: 'Paste me' }
      : {},
  ),
  del: vi.fn(async () => ({})),
}));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return { ...actual, api: { ...actual.api, get, post, delete: del } };
});

import { AiConnectionsPanel } from './AiConnectionsPanel';

const wrap = () =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <AiConnectionsPanel />
    </QueryClientProvider>,
  );

test('creates a scoped connection and shows the key and setup prompt once', async () => {
  wrap();
  expect(await screen.findByText('Team Claude')).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText('Connection name'), { target: { value: 'New' } });
  fireEvent.click(screen.getByRole('button', { name: 'Create connection' }));
  await waitFor(() =>
    expect(post).toHaveBeenCalledWith('/connect/ai-onboarding/kit', { name: 'New', provider: 'claude', grant_profile: 'read_only', expires_in_days: 30 }),
  );
  expect(await screen.findByText('dstk_secret_once')).toBeInTheDocument();
  expect(screen.getByText('Paste me')).toBeInTheDocument();
  expect(screen.getByText(/not shown again/)).toBeInTheDocument();
});

test('turns a connection off', async () => {
  wrap();
  fireEvent.click(await screen.findByRole('button', { name: 'Turn off' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/connect/ai-connections/aic_1/revoke'));
});

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { vi } from 'vitest';

const status = {
  base_url: 'https://app.example.com/api/v1/scim/v2',
  tokens: [{ token_id: 'scim_1', created_by: 'u1', created_at: '2026-12-01T00:00:00Z', revoked_at: null }],
  provisioned_users: 3, provisioned_active: 2,
  groups: [{ id: 'analyst', display_name: 'Dristik Analysts' }],
  notes: ['New users start as viewers.'],
};
const { post } = vi.hoisted(() => ({ post: vi.fn(async () => ({ token_id: 'scim_2', bearer_token: 'drk_scim_secret', note: 'Copy this token now; it will not be shown again.' })) }));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return { ...actual, api: { ...actual.api, get: vi.fn(async () => status), post, delete: vi.fn(async () => ({})) } };
});

import { ScimPanel } from './ScimPanel';

test('shows SCIM setup, reveals a new token once, and states SAML honestly', async () => {
  render(<QueryClientProvider client={new QueryClient()}><ScimPanel /></QueryClientProvider>);
  expect(await screen.findByText('https://app.example.com/api/v1/scim/v2')).toBeInTheDocument();
  expect(screen.getByText('Dristik Analysts')).toBeInTheDocument();
  expect(screen.getByText(/SAML single sign-on:/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: /Create SCIM token/ }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/orgs/scim/tokens', {}));
  expect(await screen.findByText('drk_scim_secret')).toBeInTheDocument();
});

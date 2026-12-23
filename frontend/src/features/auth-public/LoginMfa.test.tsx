import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';

const { post } = vi.hoisted(() => ({ post: vi.fn() }));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return { ...actual, api: { ...actual.api, post, get: vi.fn(async () => ({ providers: [] })) } };
});
vi.mock('./SsoButtons', () => ({ SsoButtons: () => null }));
vi.mock('./SamlSignIn', () => ({ SamlSignIn: () => null }));

import { LoginPage } from './LoginPage';

test('asks for the authenticator code when the account uses two-factor', async () => {
  post.mockImplementation(async (path: string) =>
    path === '/auth/login' ? { user: null, mfa_required: true, challenge: 'chal_123456789' } : { user: { id: 'u1', email: 'a@b.co' } });
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter><LoginPage /></MemoryRouter>
    </QueryClientProvider>,
  );
  fireEvent.change(screen.getByLabelText(/email/i), { target: { value: 'a@b.co' } });
  fireEvent.change(screen.getByLabelText(/^password/i), { target: { value: 'OwnerPass1' } });
  fireEvent.click(screen.getByRole('button', { name: 'Sign in' }));
  const box = await screen.findByLabelText('Authentication code');
  fireEvent.change(box, { target: { value: '123456' } });
  fireEvent.click(screen.getByRole('button', { name: 'Verify' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/auth/login/2fa', { challenge: 'chal_123456789', code: '123456' }));
});

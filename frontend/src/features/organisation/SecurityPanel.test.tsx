import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { vi } from 'vitest';

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return { ...actual, api: { ...actual.api, get, post, put: vi.fn() } };
});
vi.mock('@/features/auth-public/useAuth', () => ({ AUTH_QUERY_KEY: ['auth', 'me'], useAuth: () => ({ user: { id: 'u1', email: 'a@b.co', auth_provider: 'local' } }) }));

import { TwoFactorCard } from './SecurityPanel';

test('sets up two-factor and shows the recovery codes once', async () => {
  get.mockResolvedValue({ enabled: false, enabled_at: null, recovery_codes_left: 0, org_requires: false });
  post.mockImplementation(async (path: string) =>
    path === '/auth/2fa/setup'
      ? { secret: 'JBSWY3DPEHPK3PXPJBSWY3DP', otpauth_uri: 'otpauth://totp/Dristik:a%40b.co?secret=JBSWY3DPEHPK3PXPJBSWY3DP' }
      : { enabled: true, recovery_codes: ['aaa111-bbb222', 'ccc333-ddd444'] });
  render(<QueryClientProvider client={new QueryClient()}><TwoFactorCard /></QueryClientProvider>);
  fireEvent.click(await screen.findByRole('button', { name: 'Set up two-factor' }));
  expect(await screen.findByLabelText('Setup key')).toHaveTextContent('JBSW Y3DP EHPK 3PXP JBSW Y3DP');
  expect(screen.getByRole('link', { name: /authenticator app/ })).toHaveAttribute('href', expect.stringContaining('otpauth://totp/'));
  fireEvent.change(screen.getByLabelText('Code from your app'), { target: { value: '123456' } });
  fireEvent.click(screen.getByRole('button', { name: 'Turn on' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/auth/2fa/enable', { code: '123456' }));
  expect(await screen.findByLabelText('Recovery codes')).toHaveTextContent('aaa111-bbb222');
});

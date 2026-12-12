import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { vi } from 'vitest';

const { post } = vi.hoisted(() => ({ post: vi.fn(async () => ({ login_url: '/api/v1/auth/saml/org_1/login' })) }));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return { ...actual, api: { ...actual.api, post } };
});

import { SamlSignIn } from './SamlSignIn';

test('looks up the email domain and starts SAML sign-in with a safe return path', async () => {
  const assign = vi.fn();
  Object.defineProperty(window, 'location', { value: { ...window.location, assign }, writable: true });
  render(<SamlSignIn returnTo="//evil.example" />);
  fireEvent.click(screen.getByRole('button', { name: /Sign in with SSO/ }));
  fireEvent.change(screen.getByLabelText('Work email'), { target: { value: 'me@acme.com' } });
  fireEvent.click(screen.getByRole('button', { name: /Continue with SSO/ }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/auth/saml/discover', { email: 'me@acme.com' }));
  await waitFor(() => expect(assign).toHaveBeenCalledWith('/api/v1/auth/saml/org_1/login?next=%2Fdashboard'));
});

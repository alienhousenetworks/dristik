import { render, screen } from '@testing-library/react';
import { RouterProvider } from 'react-router-dom';

const user = { id: 'u', user_id: 'u', email: 'u@x.io', org_id: 'o', role: 'admin', permissions: [], mfa_setup_required: true };
afterEach(() => vi.unstubAllGlobals());

async function open(url: string, me: () => Response) {
  vi.resetModules();
  window.history.replaceState(null, '', url);
  vi.stubGlobal('fetch', vi.fn(async (path: string) => (String(path).includes('/auth/me') ? me() : new Response('{"detail":"no"}', { status: 403 }))));
  const { AppProviders } = await import('./providers');
  const { router } = await import('./router');
  render(<AppProviders><RouterProvider router={router} /></AppProviders>);
}

it('two-factor setup is reachable for an account that must set it up, even when other requests are refused', async () => {
  await open('/account/security', () => new Response(JSON.stringify({ user })));
  expect(await screen.findByRole('heading', { name: 'Sign-in methods' }, { timeout: 10_000 })).toBeInTheDocument();
  expect(screen.getByRole('heading', { name: 'Two-factor sign-in' })).toBeInTheDocument();
}, 20_000);

it('offers a retry, not the sign-in page, while the server is unreachable', async () => {
  await open('/dashboard', () => new Response('<html>502</html>', { status: 502 }));
  expect(await screen.findByRole('button', { name: /retry|try again/i }, { timeout: 10_000 })).toBeInTheDocument();
  expect(window.location.pathname).not.toBe('/login');
}, 20_000);

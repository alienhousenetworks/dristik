import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { vi } from 'vitest';

const { get, post, del } = vi.hoisted(() => ({
  get: vi.fn(async (path: string) => {
    if (path.endsWith('/suggestions')) return { suggestions: [{ domain: 'rival.com', name: 'Rival', score: 0.8, reasons: [], sources: [] }] };
    if (path.endsWith('/rejections')) return { rejected: ['old-partner.com'] };
    return {};
  }),
  post: vi.fn(async () => ({})),
  del: vi.fn(async () => ({})),
}));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return { ...actual, api: { ...actual.api, get, post, delete: del } };
});

import { CompetitorsPanel } from './CompetitorsPanel';

test('rejects a suggested competitor and restores a rejected one for this site', async () => {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <CompetitorsPanel analysisId={null} domain="acme.io" />
    </QueryClientProvider>,
  );
  fireEvent.click(await screen.findByRole('button', { name: 'Not a competitor' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/intelligence/competitors/reject', { target_domain: 'acme.io', rejected_domain: 'rival.com' }));
  fireEvent.click(await screen.findByRole('button', { name: 'restore' }));
  await waitFor(() => expect(del).toHaveBeenCalledWith('/intelligence/competitors/rejections?domain=acme.io&rejected_domain=old-partner.com'));
});

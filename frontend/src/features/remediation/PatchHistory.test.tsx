import { fireEvent, render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { vi } from 'vitest';

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return { ...actual, api: { ...actual.api, get } };
});

import { PatchHistory } from './PatchHistory';

test('loads patch history on open, newest first, with code per version', async () => {
  get.mockResolvedValue({
    patch_id: 'p1', current_version: 3,
    version_history: [
      { version: 1, action: 'edit', actor: 'ana', timestamp: '2026-12-01T10:00:00Z', after_snippet: '<title>A</title>' },
      { version: 2, action: 'approve', actor: 'ben', timestamp: '2026-12-02T10:00:00Z', approval_status: 'approved', notes: 'Looks right' },
    ],
  });
  render(<QueryClientProvider client={new QueryClient()}><PatchHistory patchId="p1" /></QueryClientProvider>);
  expect(get).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: /History/ }));
  expect(await screen.findByText('approve')).toBeInTheDocument();
  expect(get).toHaveBeenCalledWith('/remediation/patches/p1/versions');
  const items = screen.getAllByRole('listitem');
  expect(items[0]).toHaveTextContent('v2');
  expect(screen.getByText('Looks right')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Show code at this version' }));
  expect(screen.getByText('<title>A</title>')).toBeInTheDocument();
});

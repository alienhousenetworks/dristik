import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { vi } from 'vitest';

const { del } = vi.hoisted(() => ({ del: vi.fn(async () => ({ request_id: 'dsar_1', records_deleted: 4 })) }));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return { ...actual, api: { ...actual.api, delete: del } };
});

import { VisitorPrivacyPanel } from './VisitorPrivacyPanel';

test('erasing a visitor needs a second click and reports what was removed', async () => {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <VisitorPrivacyPanel />
    </QueryClientProvider>,
  );
  fireEvent.change(screen.getByLabelText('Visitor ID'), { target: { value: 'v 42' } });
  fireEvent.click(screen.getByRole('button', { name: 'Erase their data' }));
  expect(del).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: 'Erase for good' }));
  await waitFor(() => expect(del).toHaveBeenCalledWith('/enterprise/privacy/dsar/v%2042'));
  expect(await screen.findByText('Erased 4 records. Request dsar_1.')).toBeInTheDocument();
});

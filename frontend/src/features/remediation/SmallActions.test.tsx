import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { vi } from 'vitest';

const { post } = vi.hoisted(() => ({ post: vi.fn(async () => ({})) }));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return { ...actual, api: { ...actual.api, post } };
});

import { AddAuthorityTarget, RevokePacket } from './SmallActions';

const wrap = (ui: React.ReactNode) => render(<QueryClientProvider client={new QueryClient()}>{ui}</QueryClientProvider>);

test('revoking a client link asks once more', async () => {
  const done = vi.fn();
  wrap(<RevokePacket packetId="pkt 1" onDone={done} />);
  fireEvent.click(screen.getByRole('button', { name: 'Revoke link' }));
  expect(post).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: 'Revoke now' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/agency-desk/packets/pkt%201/revoke'));
  await waitFor(() => expect(done).toHaveBeenCalled());
});

test('adds an authority target with only the fields given', async () => {
  wrap(<AddAuthorityTarget auditId="a1" onDone={() => undefined} />);
  fireEvent.change(screen.getByLabelText('Kind of target'), { target: { value: 'unlinked_mention' } });
  fireEvent.change(screen.getByLabelText('Site'), { target: { value: ' g2.com ' } });
  fireEvent.click(screen.getByRole('button', { name: 'Add' }));
  await waitFor(() =>
    expect(post).toHaveBeenCalledWith('/authority-growth/a1/targets', { campaign_type: 'unlinked_mention', target_domain: 'g2.com', target_url: undefined, target_query: undefined }),
  );
});

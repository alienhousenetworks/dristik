import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';

const project = { project_id: 'prj_1', name: 'Acme', primary_domain: 'acme.io', markets: [], competitors: [], domains: [] };
const submitted = { change_id: 'gbc_1', kind: 'description', location: 'accounts/1/locations/2', payload: { description: 'New text' }, status: 'submitted', created_by: 'u1', created_at: new Date().toISOString(), approved_by: null, self_approved: false, rejected_reason: null, published_at: null, verified: null, verification_detail: null, before_state: null, error: null };
const { post } = vi.hoisted(() => ({ post: vi.fn(async () => ({})) }));
vi.mock('@/stores/projectStore', () => ({ useActiveProject: () => ({ project, isLoading: false }) }));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  const get = vi.fn(async (path: string) => (path.endsWith('/locations') ? { locations: [{ location: 'accounts/1/locations/2', title: 'Acme Store', address: '' }] } : { changes: [submitted] }));
  return { ...actual, api: { ...actual.api, get, post } };
});

import { GbpChangesPage } from './GbpChangesPage';

test('drafts a post and approves a submitted change with self-approval acknowledgement', async () => {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter><GbpChangesPage /></MemoryRouter>
    </QueryClientProvider>,
  );
  expect(await screen.findByText('New text')).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText('Text'), { target: { value: 'Spring sale' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save draft' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/projects/prj_1/gbp/changes', { kind: 'post', location: 'accounts/1/locations/2', payload: { summary: 'Spring sale' } }));
  fireEvent.click(screen.getByLabelText(/approve it myself/));
  fireEvent.click(screen.getByRole('button', { name: 'Approve' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/projects/prj_1/gbp/changes/gbc_1/approve', { acknowledge_self_approval: true }));
});

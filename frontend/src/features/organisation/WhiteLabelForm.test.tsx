import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { vi } from 'vitest';

const cfg = {
  brand_name: 'Acme Agency', custom_domain: 'reports.acme.io', logo_url: null, primary_color: '#112233',
  footer_text: 'By Acme', is_enabled: true, dns_verification_token: 'dristik-verify=abc', dns_verified_at: null,
};
const { put, post } = vi.hoisted(() => ({
  put: vi.fn(async () => ({ config: cfg, dns_instructions: null })),
  post: vi.fn(async () => ({ verified: false, domain: 'reports.acme.io', reason: 'Expected verification token was not found in TXT records.', observed_records: ['other'] })),
}));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return { ...actual, api: { ...actual.api, get: vi.fn(async () => cfg), put, post } };
});

import { WhiteLabelForm } from './WhiteLabelForm';

test('loads saved config, saves every field, and reports DNS verification result', async () => {
  render(<QueryClientProvider client={new QueryClient()}><WhiteLabelForm /></QueryClientProvider>);
  expect(await screen.findByText('_dristik-verify.reports.acme.io')).toBeInTheDocument();
  expect(await screen.findByDisplayValue('Acme Agency')).toBeInTheDocument();

  fireEvent.click(screen.getByRole('button', { name: 'Save branding' }));
  await waitFor(() => expect(put).toHaveBeenCalledWith('/tenancy/white-label', {
    brand_name: 'Acme Agency', custom_domain: 'reports.acme.io', logo_url: null, primary_color: '#112233', footer_text: 'By Acme', is_enabled: true,
  }));

  fireEvent.click(screen.getByRole('button', { name: 'Verify now' }));
  expect(await screen.findByText(/token was not found/)).toBeInTheDocument();
  expect(screen.getByText('Found: other')).toBeInTheDocument();
});

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';

const { post } = vi.hoisted(() => ({
  post: vi.fn(async () => ({
    source_item_id: 'i1', source_title: 'CRM guide', source_url: '',
    assets: {
      gbp_post: { format: 'google_business_profile_post', content: 'CRM guide: short', cta_url: '' },
      youtube_script: { format: 'youtube_outline', title: 'CRM guide', chapters: [{ timestamp: '00:00', topic: 'Hook' }] },
    },
  })),
}));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return { ...actual, api: { ...actual.api, post } };
});

import { RepurposePanel, assetText } from './RepurposePanel';

test('sends selected formats and renders paste-ready drafts', async () => {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter><RepurposePanel itemId="i1" /></MemoryRouter>
    </QueryClientProvider>,
  );
  fireEvent.click(screen.getByRole('button', { name: 'LinkedIn post' }));
  fireEvent.click(screen.getByRole('button', { name: 'Create drafts' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/content-studio/items/i1/repurpose', { formats: ['newsletter', 'gbp_post', 'youtube_script', 'faq_jsonld'] }));
  expect(await screen.findByText('CRM guide: short')).toBeInTheDocument();
  expect(screen.getByText('00:00 Hook', { exact: false })).toBeInTheDocument();
  expect(screen.getByRole('link', { name: /Send for approval/ })).toHaveAttribute('href', '/local/profile-changes');
});

test('assetText formats each asset type', () => {
  expect(assetText({ format: 'newsletter_section', subject: 'S', body: 'B' })).toBe('Subject: S\n\nB');
  expect(assetText({ format: 'faq_jsonld', schema: '{}' })).toBe('{}');
});

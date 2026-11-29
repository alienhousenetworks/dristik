import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { vi } from 'vitest';
import { FiveBooksPanel } from './FiveBooksPanel';

vi.mock('@/api/client', () => ({
  API_BASE: '/api/v1',
  ApiError: class extends Error {},
  api: {
    get: vi.fn(() =>
      Promise.resolve({
        analysis_id: 'run_abc123',
        domain: 'example.com',
        audit_status: 'completed',
        certification_status: 'CERTIFIED',
        books: [
          {
            key: 'master',
            title: 'Master Audit Book',
            pillar: 'COMPLETE',
            status: 'ready',
            reason: null,
            cached_on_disk: true,
            file_size_bytes: 512000,
            preview_url: '/api/v1/reports/run_abc123/audit-book?format=pdf&download=false',
            download_url: '/api/v1/reports/run_abc123/audit-book?format=pdf&download=true',
            regenerate_url: '/api/v1/reports/run_abc123/audit-book?format=pdf&download=false&regenerate=true',
            html_url: '/api/v1/reports/run_abc123/audit-book?format=html',
            json_url: '/api/v1/reports/run_abc123/audit-book?format=json',
          },
          {
            key: 'cro',
            title: 'CRO Conversion Optimization Book',
            pillar: 'CRO',
            status: 'blocked',
            reason: 'CRO report publication blocked: 0 rendered pages available.',
            cached_on_disk: false,
            file_size_bytes: null,
            preview_url: '/api/v1/reports/run_abc123/cro-report?format=pdf&download=false',
            download_url: '/api/v1/reports/run_abc123/cro-report?format=pdf&download=true',
            regenerate_url: '/api/v1/reports/run_abc123/cro-report?format=pdf&download=false&regenerate=true',
            html_url: '/api/v1/reports/run_abc123/cro-report?format=html',
            json_url: '/api/v1/reports/run_abc123/cro-report?format=json',
          },
        ],
        extras: {
          executive_deck_pptx: '/api/v1/reports/run_abc123/deck.pptx',
          csv_exports: { urls: '/api/v1/reports/run_abc123/export/urls.csv' },
        },
      }),
    ),
  },
}));

describe('FiveBooksPanel', () => {
  it('renders preview/download for ready books and exact backend reason for blocked books', async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <FiveBooksPanel auditId="run_abc123" />
      </QueryClientProvider>,
    );

    await waitFor(() => expect(screen.getByText('Master Audit Book')).toBeInTheDocument());
    expect(screen.getByText('CRO report publication blocked: 0 rendered pages available.')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Preview/i }));
    expect(screen.getByRole('dialog', { name: /Preview Master Audit Book/i })).toBeInTheDocument();
  });
});

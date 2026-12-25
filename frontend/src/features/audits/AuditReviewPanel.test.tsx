import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import { vi } from 'vitest';
import { AuditReviewPanel } from './AuditReviewPanel';

vi.mock('@/api/client', () => ({
  ApiError: class extends Error {},
  api: {
    get: vi.fn((path: string) =>
      Promise.resolve(
        path.endsWith('/adjudication')
          ? { queue: [], decided: [] }
          : {
              books: {
                SEO: { state: 'READY', blockers: [], warnings: ['Old evidence'], override: null, pdf_warnings: ['Blank page detected at physical page 4.'] },
                GEO: { state: 'READY', blockers: [], warnings: [], override: null, pdf_warnings: null },
              },
            },
      ),
    ),
  },
}));

it('shows PDF problems as notes and still marks the book ready', async () => {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <AuditReviewPanel analysisId="a1" />
    </QueryClientProvider>,
  );
  expect(await screen.findByText('Blank page detected at physical page 4.')).toBeInTheDocument();
  expect(screen.getByText('Worth checking (1)')).toBeInTheDocument();
  expect(screen.getAllByText('In the finished PDF (1)')).toHaveLength(1);
  expect(screen.getAllByText('Ready to publish')).toHaveLength(2);
});

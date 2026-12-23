import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import { FindingDetailContent } from './FindingDetailContent';

function renderWithQuery(ui: React.ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

describe('FindingDetailContent 15-section forensic anatomy', () => {
  it('renders header, raw JSON L3, and marks empty optional sections as Not provided', () => {
    renderWithQuery(
      <FindingDetailContent
        finding={{
          finding_id: 'f-101',
          title: 'Missing canonical tag on pricing page',
          severity: 'HIGH',
          pillar: 'seo',
          observed_value: 'No <link rel="canonical"> found',
          ai_understanding: 'Duplicate indexing risk across query params.',
          narrative_mode: 'deterministic_fallback',
        }}
      />,
    );

    expect(screen.getByText('Missing canonical tag on pricing page')).toBeInTheDocument();
    expect(screen.getByText(/Deterministic text — AI narrative unavailable/i)).toBeInTheDocument();
    expect(screen.getByText('Raw JSON (L3)')).toBeInTheDocument();
    expect(screen.getAllByText('Not provided').length).toBeGreaterThan(0);
  });
});

it('offers no control that marks a finding verified without checking the page', () => {
  renderWithQuery(<FindingDetailContent finding={{ finding_id: 'f-1', title: 'T', acceptance_criteria: 'Canonical present' }} />);
  expect(screen.queryByRole('button', { name: /retest/i })).not.toBeInTheDocument();
});

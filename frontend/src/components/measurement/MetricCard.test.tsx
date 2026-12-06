import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { MetricCard, actionLink } from './MetricCard';
import { formatMetricValue, type MetricEnvelope } from './types';

const base: MetricEnvelope = {
  metric_id: 'search.organic_clicks',
  label: 'Organic clicks',
  value: null,
  unit: 'clicks',
  measurement_status: 'NOT_CONNECTED',
  evidence_class: 'NONE',
  source: { provider: 'google_search_console', adapter: '' },
  scope: {},
  reason: 'Connect Google Search Console to see Search Console clicks.',
  action: { type: 'connect', provider: 'google_search_console' },
};

const renderCard = (env: MetricEnvelope) =>
  render(
    <MemoryRouter>
      <MetricCard env={env} />
    </MemoryRouter>,
  );

describe('MetricCard honesty', () => {
  it('shows the reason and a connect link, never a number, when not connected', () => {
    renderCard(base);
    expect(screen.getByText('Not connected')).toBeInTheDocument();
    expect(screen.getByText(base.reason!)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /connect/i })).toHaveAttribute(
      'href',
      '/integrations?provider=google_search_console',
    );
    expect(screen.queryByText('0')).not.toBeInTheDocument();
  });

  it('ignores a stray value on a status that cannot carry one', () => {
    renderCard({ ...base, value: 0, measurement_status: 'FAILED', reason: 'Sync failed.' });
    expect(screen.queryByText('0')).not.toBeInTheDocument();
    expect(screen.getByLabelText('No value')).toBeInTheDocument();
  });

  it('renders a measured value with its source, sample and observation time', () => {
    renderCard({
      ...base,
      value: 1234,
      measurement_status: 'MEASURED',
      evidence_class: 'OBSERVED',
      observed_at: new Date(Date.now() - 2 * 3600_000).toISOString(),
      sample: { valid: 12, denominator_label: 'pages inspected' },
      reason: null,
      action: null,
    });
    expect(screen.getByText('1,234')).toBeInTheDocument();
    expect(screen.getByText('Search Console')).toBeInTheDocument();
    expect(screen.getByText('2h ago')).toBeInTheDocument();
    expect(screen.getByText(/n=12 pages inspected/)).toBeInTheDocument();
  });

  it('labels third-party estimates with their method', () => {
    renderCard({
      ...base,
      metric_id: 'authority.referring_domains',
      value: 87,
      measurement_status: 'ESTIMATED',
      evidence_class: 'ESTIMATED_THIRD_PARTY',
      source: { provider: 'ahrefs', adapter: 'external_authority', method: 'ahrefs backlink index count' },
      observed_at: new Date().toISOString(),
      reason: null,
      action: null,
    });
    expect(screen.getByText('Third-party estimate')).toBeInTheDocument();
    expect(screen.getByText(/ahrefs backlink index count/)).toBeInTheDocument();
  });

  it('formats units without inventing precision', () => {
    expect(formatMetricValue({ value: 71.26, unit: 'score' })).toBe('71.3');
    expect(formatMetricValue({ value: 40, unit: 'percent' })).toBe('40%');
    expect(formatMetricValue({ value: 25_400, unit: 'clicks' })).toBe('25.4K');
    expect(formatMetricValue({ value: null, unit: 'clicks' })).toBe('—');
  });

  it('maps actions to real routes', () => {
    expect(actionLink({ type: 'start_audit', url: 'https://a.com' })?.to).toBe('/audits/new?url=https%3A%2F%2Fa.com');
    expect(actionLink({ type: 'edit_brand', project_id: 'prj_1' })?.to).toBe('/projects/prj_1');
    expect(actionLink({ type: 'unknown' })).toBeNull();
  });
});

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { CroExperimentCreatePage, CroExperimentDetailPage, type CroExperiment } from './CroExperimentPages';

const get = vi.fn();
const post = vi.fn();
vi.mock('@/api/client', () => ({
  api: { get: (...a: unknown[]) => get(...a), post: (...a: unknown[]) => post(...a) },
  ApiError: class extends Error {},
}));
vi.mock('@/lib/useActiveAudit', () => ({ useActiveAudit: () => ({ auditId: 'aud_1' }) }));

const experiment = (over: Partial<CroExperiment> = {}): CroExperiment => ({
  experiment_id: 'CRO-EXP-1', title: 'Shorter signup form', experiment_type: 'form',
  hypothesis_statement: 'If we remove optional fields…', target_audience: 'All', primary_metric: 'Signup rate',
  guardrail_metrics: ['Qualified lead rate'], baseline_rate_input: 0.03, minimum_detectable_effect: 0.15,
  required_sample_per_variant: 24000, total_required_sample: 48000, planned_duration_days: 14,
  start_date: null, end_date: null, decision_criteria: 'p < 0.05', owner: 'Growth Lead',
  approval_status: 'pending', approved_by: null, status: 'draft', variants: [], latest_result: null, ...over,
});

function Where() {
  return <div data-testid="where">{useLocation().pathname}</div>;
}

function renderAt(url: string) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[url]}>
        <Routes>
          <Route path="/p/:projectId/cro/experiments/new" element={<CroExperimentCreatePage />} />
          <Route path="/p/:projectId/cro/experiments/:experimentId" element={<><CroExperimentDetailPage /><Where /></>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  get.mockReset();
  post.mockReset();
});

describe('CroExperimentCreatePage', () => {
  it('requires the hypothesis, sends rates as fractions and opens the new experiment', async () => {
    post.mockResolvedValue(experiment());
    get.mockResolvedValue(experiment());
    renderAt('/p/prj_1/cro/experiments/new');
    const submit = screen.getByRole('button', { name: /create experiment/i });
    expect(submit).toBeDisabled();
    fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'Shorter signup form' } });
    fireEvent.change(screen.getByLabelText('If we change…'), { target: { value: 'Remove optional fields' } });
    fireEvent.change(screen.getByLabelText('Because'), { target: { value: 'Audit finding CRO-12' } });
    expect(submit).toBeEnabled();
    fireEvent.click(submit);
    await waitFor(() => expect(post).toHaveBeenCalled());
    const [path, body] = post.mock.calls[0]!;
    expect(path).toBe('/cro/experiments/create');
    expect(body).toMatchObject({ audit_id: 'aud_1', baseline_rate_input: 0.03, minimum_detectable_effect: 0.15, planned_duration_days: 14, guardrail_metrics: ['Revenue', 'Qualified lead rate', 'Checkout errors'] });
    expect(await screen.findByTestId('where')).toHaveTextContent('/p/prj_1/cro/experiments/CRO-EXP-1');
  });

  it('rejects a duration under 7 days', () => {
    renderAt('/p/prj_1/cro/experiments/new');
    fireEvent.change(screen.getByLabelText('Planned duration (days)'), { target: { value: '3' } });
    expect(screen.getByText(/a duration of at least 7 days/)).toBeInTheDocument();
  });
});

describe('CroExperimentDetailPage', () => {
  it('approves a draft, and only offers Start once there is a control and a variant', async () => {
    get.mockResolvedValueOnce(experiment());
    post.mockResolvedValue({});
    renderAt('/p/prj_1/cro/experiments/CRO-EXP-1');
    fireEvent.click(await screen.findByRole('button', { name: /approve/i }));
    await waitFor(() => expect(post).toHaveBeenCalledWith('/cro/experiments/CRO-EXP-1/approve'));
    expect(screen.queryByRole('button', { name: /start/i })).not.toBeInTheDocument();
  });

  it('starts an approved experiment after confirmation', async () => {
    get.mockResolvedValue(experiment({
      approval_status: 'approved', status: 'approved',
      variants: [
        { variant_id: 'v1', name: 'Control', is_control: true, traffic_allocation_pct: 50, description: '' },
        { variant_id: 'v2', name: 'Short form', is_control: false, traffic_allocation_pct: 50, description: '4 fields' },
      ],
    }));
    post.mockResolvedValue({});
    renderAt('/p/prj_1/cro/experiments/CRO-EXP-1');
    fireEvent.click(await screen.findByRole('button', { name: /^start$/i }));
    expect(post).not.toHaveBeenCalled();
    fireEvent.click(await screen.findByRole('button', { name: 'Start' }));
    await waitFor(() => expect(post).toHaveBeenCalledWith('/cro/experiments/CRO-EXP-1/start'));
  });

  it('shows the decision and which checks failed', async () => {
    get.mockResolvedValue(experiment({
      status: 'inconclusive', approval_status: 'approved',
      latest_result: {
        control_visitors: 1000, control_conversions: 30, variant_visitors: 1000, variant_conversions: 36,
        control_rate: 0.03, variant_rate: 0.036, relative_lift: 0.2, p_value: 0.44, adjusted_p_value: 0.44,
        confidence_interval_95: null, is_statistically_significant: false, sample_size_met: false, duration_met: true,
        srm_detected: false, peeking_warning: false, guardrail_breached: false, decision: 'inconclusive',
        decision_rationale: 'Required sample not reached.',
      },
    }));
    renderAt('/p/prj_1/cro/experiments/CRO-EXP-1');
    expect(await screen.findByText('Required sample not reached.')).toBeInTheDocument();
    expect(screen.getByText('20.0%')).toBeInTheDocument();
    expect(screen.getByText(/✗ Required sample reached/)).toBeInTheDocument();
  });
});

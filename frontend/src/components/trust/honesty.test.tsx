import { render, screen } from '@testing-library/react';
import { ScoreRing } from './ScoreRing';
import { AiStatusBanner, EngineChip } from './IntegrityStrip';
import { NotMeasured } from './NotMeasured';
import { PermissionState } from '@/components/states/DataStates';

describe('Mandatory Honesty Rules', () => {
  it('never renders 0 for a null score — shows Not measured with reason', () => {
    render(
      <ScoreRing
        label="AI Visibility"
        value={{ score: null, status: 'NOT_CONFIGURED', reason: 'No AI provider configured' }}
      />,
    );
    expect(screen.getByText('Not measured')).toBeInTheDocument();
    expect(screen.getByText('No AI provider configured')).toBeInTheDocument();
    expect(screen.queryByText('0')).not.toBeInTheDocument();
  });

  it('renders numeric 0 only when the backend explicitly returns 0', () => {
    render(<ScoreRing label="Google" value={{ score: 0, status: 'MEASURED' }} />);
    expect(screen.getAllByText('0').length).toBeGreaterThan(0);
  });

  it('shows deterministic fallback banner when narrative_mode is deterministic_fallback', () => {
    render(<AiStatusBanner mode="deterministic_fallback" />);
    expect(
      screen.getByText(/Deterministic text — AI narrative unavailable/i),
    ).toBeInTheDocument();
  });

  it('renders distinct engine chips for separate engines', () => {
    render(
      <div>
        <EngineChip engine="Core" />
        <EngineChip engine="SEO Engine" />
      </div>,
    );
    expect(screen.getByText('Core')).toBeInTheDocument();
    expect(screen.getByText('SEO Engine')).toBeInTheDocument();
  });

  it('displays NOT_CONFIGURED cleanly via NotMeasured', () => {
    render(<NotMeasured status="NOT_CONFIGURED" reason="Connect Google Search Console" />);
    expect(screen.getByText('Not configured')).toBeInTheDocument();
    expect(screen.getByText('Connect Google Search Console')).toBeInTheDocument();
  });

  it('renders distinct 402 and 403 permission states', () => {
    const { rerender } = render(<PermissionState status={402} reason="Insufficient credits" />);
    expect(screen.getByText(/402/)).toBeInTheDocument();
    expect(screen.getByText('Insufficient credits')).toBeInTheDocument();

    rerender(<PermissionState status={403} reason="Admin role required" />);
    expect(screen.getByText(/403/)).toBeInTheDocument();
    expect(screen.getByText('Admin role required')).toBeInTheDocument();
  });
});

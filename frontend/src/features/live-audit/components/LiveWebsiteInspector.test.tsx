import { act, fireEvent, render, screen } from '@testing-library/react';
import { vi } from 'vitest';
import { LiveWebsiteInspector } from './LiveWebsiteInspector';

const frame = () => screen.getByTitle(/Live view of/) as HTMLIFrameElement;

describe('LiveWebsiteInspector', () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it('shows the live site in a sandbox that cannot reach the Dristik session', () => {
    render(<LiveWebsiteInspector analysisId="run_1" websiteUrl="https://acme.com" />);
    expect(frame().getAttribute('sandbox')).toBe('allow-scripts');
    expect(frame().getAttribute('src')).toContain('/analyses/run_1/pages/render?url=https%3A%2F%2Facme.com');
    expect(screen.queryByText('Screenshot')).not.toBeInTheDocument();
  });

  it('explains when the page cannot be shown, and recovers on reload', () => {
    render(<LiveWebsiteInspector analysisId="run_1" websiteUrl="acme.com" />);
    fireEvent.load(frame());
    act(() => void vi.advanceTimersByTime(2000));
    expect(screen.getByRole('alert')).toHaveTextContent('could not be shown');
    expect(screen.getByRole('link', { name: /new tab/ })).toHaveAttribute('href', 'https://acme.com');
    fireEvent.click(screen.getByRole('button', { name: 'Reload the page' }));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('trusts the ready message only from its own frame', () => {
    render(<LiveWebsiteInspector analysisId="run_1" websiteUrl="https://acme.com" />);
    const ready = (source: Window | null) =>
      act(() => void window.dispatchEvent(new MessageEvent('message', { data: { type: 'DRISTIK_FRAME_READY' }, source })));
    ready(window);
    fireEvent.load(frame());
    ready(frame().contentWindow);
    act(() => void vi.advanceTimersByTime(2000));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});

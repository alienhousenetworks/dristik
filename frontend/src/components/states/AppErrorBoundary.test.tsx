import { render, screen } from '@testing-library/react';
import { vi } from 'vitest';
import { AppErrorBoundary } from './AppErrorBoundary';

function Boom(): JSX.Element {
  throw new Error('render failed');
}

test('shows a recovery screen instead of a blank page when a child crashes', () => {
  const spy = vi.spyOn(console, 'error').mockImplementation(() => undefined);
  render(<AppErrorBoundary><Boom /></AppErrorBoundary>);
  expect(screen.getByRole('alert')).toHaveTextContent('Something went wrong on this page');
  expect(screen.getByRole('button', { name: 'Reload' })).toBeInTheDocument();
  spy.mockRestore();
});

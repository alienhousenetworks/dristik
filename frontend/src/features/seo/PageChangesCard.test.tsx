import { render, screen } from '@testing-library/react';
import { PageChangesCard } from './PageChangesCard';

const change = { url: 'https://example.com/a', field: 'robots', previous: 'index', current: 'noindex', severity: 'HIGH' };

it('lists each page change with its old and new value', () => {
  render(<PageChangesCard data={{ total: 1, pages_changed: 1, changes: [change] }} />);
  expect(screen.getByText('Robots directive')).toBeInTheDocument();
  expect(screen.getByText('noindex')).toBeInTheDocument();
  expect(screen.queryByText(/most serious/)).toBeNull();
});

it('says when the list is cut short', () => {
  render(<PageChangesCard data={{ total: 240, pages_changed: 90, changes: [change] }} />);
  expect(screen.getByText(/1 most serious of 240 changes/)).toBeInTheDocument();
});

it('says so when nothing changed', () => {
  render(<PageChangesCard data={{ total: 0, pages_changed: 0, changes: [] }} />);
  expect(screen.getByText('No page changes')).toBeInTheDocument();
});

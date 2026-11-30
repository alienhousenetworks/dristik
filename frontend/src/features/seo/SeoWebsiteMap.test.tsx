import { render, screen } from '@testing-library/react';
import { SeoWebsiteMap } from './SeoWebsiteMap';

describe('SeoWebsiteMap', () => {
  it('renders the interactive Internal Link Architecture Explorer with stats and orphan isolation', () => {
    render(
      <SeoWebsiteMap
        graph={{
          domain: 'example.com',
          nodes: [
            { id: 'a', url: 'https://example.com/', title: 'Home', click_depth: 0, in_degree: 4, out_degree: 10, http_status: 200, status: 'healthy' },
            { id: 'b', url: 'https://example.com/blog/post-1', title: 'Post', click_depth: 1, in_degree: 1, out_degree: 2, http_status: 200, status: 'weak' },
            { id: 'c', url: 'https://example.com/orphan-page', title: 'Orphan', click_depth: null, in_degree: 0, out_degree: 5, http_status: 200, status: 'orphan' },
          ],
          edges: [{ source: 'a', target: 'b', anchor: 'Read post' }],
        }}
      />,
    );
    expect(screen.getByRole('region', { name: 'Internal Link Architecture Explorer' })).toBeInTheDocument();
    expect(screen.getByText(/Total discovered pages:/i)).toBeInTheDocument();
    expect(screen.getByText(/1 Orphan isolated/i)).toBeInTheDocument();
    expect(screen.getByText('Page Inspection')).toBeInTheDocument();
  });

  it('states the exact reason when the backend returned no pages', () => {
    render(<SeoWebsiteMap graph={{ nodes: [] }} />);
    expect(screen.getByText(/returned 0 crawled pages/i)).toBeInTheDocument();
  });
});

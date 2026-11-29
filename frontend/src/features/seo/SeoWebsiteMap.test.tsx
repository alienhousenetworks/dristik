import { render, screen } from '@testing-library/react';
import { SeoWebsiteMap } from './SeoWebsiteMap';

describe('SeoWebsiteMap', () => {
  it('builds a URL-hierarchy tree from link-graph nodes', () => {
    render(
      <SeoWebsiteMap
        graph={{
          domain: 'example.com',
          nodes: [
            { id: 'a', url: 'https://example.com/', title: 'Home', click_depth: 0, in_degree: 0, out_degree: 2, status: 'healthy' },
            { id: 'b', url: 'https://example.com/blog/post-1', title: 'Post', click_depth: 2, in_degree: 1, out_degree: 0, status: 'weak' },
          ],
        }}
      />,
    );
    expect(screen.getByRole('tree', { name: 'Website map' })).toBeInTheDocument();
    expect(screen.getByText('blog')).toBeInTheDocument();
    expect(screen.getByText('post-1')).toBeInTheDocument();
  });

  it('states the exact reason when the backend returned no pages', () => {
    render(<SeoWebsiteMap graph={{ nodes: [] }} />);
    expect(screen.getByText(/returned 0 crawled pages/i)).toBeInTheDocument();
  });
});

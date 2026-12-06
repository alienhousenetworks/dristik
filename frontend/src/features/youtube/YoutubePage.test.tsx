import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';

const project = { project_id: 'prj_1', name: 'Acme', primary_domain: 'acme.io', markets: [], competitors: [], domains: [] };
const audit = {
  video_id: 'dQw4w9WgXcQ', status: 'OBSERVED', reason: null, target_keyword: 'compost',
  video: { title: 'How to compost', channel_name: 'Acme', url: 'https://www.youtube.com/watch?v=dQw4w9WgXcQ', views: 10000, likes: 400, comments: 100, tags: ['compost'], engagement_rate: 5, description_excerpt: '' },
  checks: [{ rule: 'chapters', status: 'fail', detail: 'Description has timestamps, so YouTube can show chapters.', weight: 2 }],
  score: 80, score_method: 'Weighted share of checks.',
};
const { post } = vi.hoisted(() => ({ post: vi.fn() }));
vi.mock('@/stores/projectStore', () => ({ useActiveProject: () => ({ project, isLoading: false }) }));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  post.mockImplementation(async () => audit);
  return { ...actual, api: { ...actual.api, get: vi.fn(async () => ({ channel: '@acme' })), post, put: vi.fn() } };
});

import { YoutubePage } from './YoutubePage';

test('audits a video and shows the score and failed checks', async () => {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter><YoutubePage /></MemoryRouter>
    </QueryClientProvider>,
  );
  expect(await screen.findByDisplayValue('@acme')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('tab', { name: 'Video audit' }));
  fireEvent.change(screen.getByLabelText('Video'), { target: { value: 'https://youtu.be/dQw4w9WgXcQ' } });
  fireEvent.change(screen.getByLabelText('Target keyword'), { target: { value: 'compost' } });
  fireEvent.click(screen.getByRole('button', { name: 'Audit video' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/projects/prj_1/youtube/video-audit', { video: 'https://youtu.be/dQw4w9WgXcQ', target_keyword: 'compost' }));
  expect(await screen.findByText('80')).toBeInTheDocument();
  expect(screen.getByText(/Description has timestamps/)).toBeInTheDocument();
});

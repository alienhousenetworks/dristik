import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { useProjectStore } from '@/stores/projectSelection';
import { AskAiPanel } from './AskAiPanel';
import { useAskAiStore } from './askAiStore';

const get = vi.fn();
const post = vi.fn();
vi.mock('@/api/client', () => ({
  API_BASE: '/api/v1',
  api: { get: (...a: unknown[]) => get(...a), post: (...a: unknown[]) => post(...a) },
  ApiError: class extends Error {},
}));

const project = { project_id: 'prj_a', name: 'Alpha', primary_domain: 'alpha.io', markets: [], competitors: [], domains: [], is_default: true };
const option = (o: Record<string, unknown>) => ({ description: '', style: 'secondary', ...o });
const reply = (id: string, text: string, agent: Record<string, unknown> | null) => ({
  session_id: 's1', message_id: id, answer_markdown: text, intents: [], mode: 'ai', simple_terms_glossary: [],
  follow_up_suggestions: [], data_coverage: [],
  execution_steps: [{ stage: 'Checked your plan, credits and connected tools', status: 'completed', detail: '', duration_ms: 3 }],
  agent: agent ? { options: [], analysis_ids: [], ...agent } : null,
});

function Where() {
  return <div data-testid="where">{useLocation().pathname}</div>;
}

function renderAt(url: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[url]}>
        <Routes>
          <Route path="*" element={<><Where /><AskAiPanel /></>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  get.mockReset();
  post.mockReset();
  useProjectStore.setState({ activeProjectId: 'prj_a', marketCountry: null });
  useAskAiStore.setState({ panelOpen: false, sessions: {}, pendingConnect: null, autoSend: null });
  get.mockImplementation((url: string) => {
    if (url.startsWith('/projects/prj_a/ask-ai/sessions/')) return Promise.resolve({ session_id: 's1', messages: [] });
    if (url.endsWith('/ask-ai/sessions')) return Promise.resolve({ sessions: [] });
    if (url.startsWith('/projects')) return Promise.resolve({ projects: [project], count: 1 });
    if (url === '/analyses/run_9') return Promise.resolve({ website_url: 'https://alpha.io', status: 'specialist_execution', progress_percentage: 40 });
    return Promise.resolve({});
  });
});

async function ask(text: string) {
  fireEvent.click(await screen.findByRole('button', { name: 'Ask AI' }));
  const box = await screen.findByLabelText('Message Ask AI');
  fireEvent.change(box, { target: { value: text } });
  fireEvent.keyDown(box, { key: 'Enter' });
}

describe('Ask AI on every page', () => {
  it('goes from a request to a running audit by clicking options', async () => {
    const start = { name: 'start_audit', params: { confirm_id: 'c1' } };
    post
      .mockResolvedValueOnce(reply('m1', 'You have **50 credits**.', {
        kind: 'suggestions',
        options: [
          option({ id: 'a', label: 'Start the audit', style: 'primary', action: start }),
          option({ id: 'b', label: 'Audit everything', action: start, disabled_reason: 'Needs 130 credits; you have 50.' }),
        ],
      }))
      .mockResolvedValueOnce(reply('m2', 'Started.', { kind: 'audit_started', analysis_ids: ['run_9'] }));
    renderAt('/p/prj_a/seo/keyword-research');
    await ask('audit my website');

    const go = await screen.findByRole('button', { name: /Start the audit/ });
    expect(screen.getByText('50 credits').tagName).toBe('STRONG');
    expect(screen.getByText(/Checked your plan/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Audit everything/ })).toBeDisabled();
    expect(post.mock.calls[0]![1]).toMatchObject({ message: 'audit my website', page_path: '/seo/keyword-research' });

    fireEvent.click(go);
    expect(await screen.findByRole('progressbar')).toHaveAttribute('aria-valuenow', '40');
    expect(post.mock.calls[1]![1]).toMatchObject({ action: start, session_id: 's1' });
    expect(screen.getByRole('link', { name: 'Watch it live' })).toHaveAttribute('href', '/p/prj_a/execution/run_9');
    // The used button cannot be pressed again.
    expect(screen.getByRole('button', { name: /Start the audit/ })).toBeDisabled();
  });

  it('continues the waiting step after the provider sign-in returns', async () => {
    const action = { name: 'configure_audit', params: { preset: 'full' } };
    useAskAiStore.setState({
      pendingConnect: { projectId: 'prj_a', provider: 'google_search_console', label: 'Google Search Console', action, at: Date.now() },
    });
    post.mockResolvedValue(reply('m3', 'Ready to start.', null));
    renderAt('/integrations?connector=connected&provider=google_search_console');
    expect(await screen.findByText('Ready to start.')).toBeInTheDocument();
    expect(post).toHaveBeenCalledTimes(1);
    expect(post.mock.calls[0]![1]).toMatchObject({ message: 'Google Search Console is connected', action });
  });

  it('does not continue when the sign-in failed or is old', async () => {
    const pending = { projectId: 'prj_a', provider: 'x', label: 'X', action: { name: 'menu', params: {} }, at: Date.now() };
    useAskAiStore.setState({ pendingConnect: pending });
    const view = renderAt('/integrations?connector=error&reason=cancelled');
    expect(await screen.findByLabelText('Message Ask AI')).toBeInTheDocument();
    view.unmount();
    useAskAiStore.setState({ panelOpen: false, pendingConnect: { ...pending, at: Date.now() - 60 * 60 * 1000 } });
    renderAt('/integrations?connector=connected');
    expect(await screen.findByRole('button', { name: 'Ask AI' })).toBeInTheDocument();
    expect(post).not.toHaveBeenCalled();
  });

  it('never renders model text as HTML', async () => {
    post.mockResolvedValue(reply('m4', '<img src=x onerror=alert(1)> and **bold**', null));
    renderAt('/p/prj_a/dashboard');
    await ask('hi');
    expect(await screen.findByText(/<img src=x/)).toBeInTheDocument();
    expect(document.querySelector('img')).toBeNull();
  });

  it('is hidden on the Ask AI page, which is the same chat full screen', async () => {
    renderAt('/p/prj_a/ask-ai');
    await waitFor(() => expect(get).toHaveBeenCalled());
    expect(screen.queryByRole('button', { name: 'Ask AI' })).not.toBeInTheDocument();
  });
});

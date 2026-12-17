import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { vi } from 'vitest';

const node = (id: string, section: string, title: string, deps: string[], status: string, extra = {}) => ({
  node_id: id,
  section_id: section,
  section_title: section === 'sec_a' ? '1. Ingestion' : '2. SEO',
  title,
  description: `${title} description`,
  agent_name: `${title}Executor`,
  dependencies: deps,
  status,
  can_run_separately: status !== 'running',
  pipeline_only: false,
  missing_dependencies: [],
  started_at: null,
  completed_at: null,
  duration_ms: 1200,
  error_message: null,
  evidence_count: 4,
  claims_count: 0,
  findings_count: 0,
  output_summary: status === 'completed' ? '4 pages' : null,
  ...extra,
});

const agent = (id: string, name: string, deps: string[], status: string, extra = {}) => ({
  agent_id: id,
  agent_name: name,
  domain: 'TECHNICAL_SEO',
  description: `${name} checks things`,
  capabilities: ['seo'],
  allowed_models: ['deterministic', 'reasoning_model'],
  execution_mode: 'hybrid',
  dependencies: deps,
  required_evidence: [],
  forbidden_operations: [],
  token_budget: 1000,
  timeout_sec: 60,
  risk_level: 'LOW',
  wave: deps.length ? 1 : 0,
  node_id: 'node_seo',
  task_card: `${name} task card`,
  status,
  mode: null,
  claims_count: 0,
  unavailable_reason: null,
  missing_dependencies: [],
  can_run_separately: true,
  ...extra,
});

const canvas = {
  analysis_id: 'run_1',
  website_url: 'https://example.com',
  run_status: 'completed',
  can_execute: true,
  graph: {
    progress_percentage: 50,
    completed_nodes: 1,
    total_nodes: 2,
    is_paused: false,
    sections: [
      { section_id: 'sec_a', title: '1. Ingestion', description: 'Crawls the site', order: 1, node_ids: ['node_crawl'] },
      { section_id: 'sec_b', title: '2. SEO', description: 'SEO checks', order: 2, node_ids: ['node_seo'] },
    ],
    nodes: {
      node_crawl: node('node_crawl', 'sec_a', 'Crawler', [], 'completed'),
      node_seo: node('node_seo', 'sec_b', 'SEO Health', ['node_crawl'], 'pending'),
    },
    jobs: { active: null, queued: [], last_result: null, full_run_active: false },
  },
  node_agents: { node_seo: ['seo.html.v3', 'seo.links.v3'] },
  agents: {
    'seo.html.v3': agent('seo.html.v3', 'HTML Auditor', [], 'completed', { claims_count: 1 }),
    'seo.links.v3': agent('seo.links.v3', 'Link Auditor', ['seo.html.v3', 'business.discovery.v3'], 'pending', {
      can_run_separately: false,
      missing_dependencies: ['business.discovery.v3'],
    }),
  },
  node_workers: { node_seo: ['worker.analyzers', 'worker.critic'] },
  workers: {
    'worker.analyzers': { worker_id: 'worker.analyzers', name: 'Deterministic Analyzers', mode: 'code', description: 'Runs the code analyzers',
      node_id: 'node_seo', order: 0, status: 'completed', summary: '12 raw findings', unavailable_reason: null, duration_ms: 800, updated_at: '2026-12-17T10:00:05Z' },
    'worker.critic': { worker_id: 'worker.critic', name: 'Adversarial Critic', mode: 'ai', description: 'Cross-examines every claim',
      node_id: 'node_seo', order: 1, status: 'pending', summary: null, unavailable_reason: null, duration_ms: null, updated_at: null },
  },
  total_workers: 2,
  total_agents: 2,
  total_waves: 2,
  trace_cursor: 10,
};

const htmlTrace = [
  { event_id: 'e1', seq: 1, kind: 'agent.started', node_id: 'node_seo', agent_id: 'seo.html.v3', created_at: '2026-12-17T10:00:00Z',
    payload: { input: { execution_mode: 'hybrid', dependencies: [], evidence_slice: [{ id: 'ev_1', analyzer: 'dom', text: 'H1 missing' }], evidence_slice_count: 1, evidence_total: 9, pages_available: 3, prior_claims_on_blackboard: 0 } } },
  { event_id: 'e2', seq: 2, kind: 'llm.started', node_id: 'node_seo', agent_id: 'seo.html.v3', created_at: '2026-12-17T10:00:01Z',
    payload: { call_id: 'c1', provider: 'anthropic', model: 'claude', system_prompt: 'YOU ARE THE HTML AUDITOR', user_prompt: 'Evidence pack' } },
  { event_id: 'e3', seq: 3, kind: 'llm.completed', node_id: 'node_seo', agent_id: 'seo.html.v3', created_at: '2026-12-17T10:00:03Z',
    payload: { call_id: 'c1', thinking: 'The H1 is missing on 2 pages', content: '{"claims":[]}', duration_ms: 2000 } },
  { event_id: 'e4', seq: 4, kind: 'agent.finished', node_id: 'node_seo', agent_id: 'seo.html.v3', created_at: '2026-12-17T10:00:04Z',
    payload: { status: 'completed', duration_ms: 4000, output: { status: 'completed', claims_count: 1, claims: [{ statement: 'Two pages lack an H1' }] } } },
];

const analyzerTrace = [
  { event_id: 'w1', seq: 5, kind: 'agent.started', node_id: 'node_seo', agent_id: 'worker.analyzers', created_at: '2026-12-17T10:00:04Z',
    payload: { worker: true, input: { pages: 3 } } },
  { event_id: 'w2', seq: 6, kind: 'agent.finished', node_id: 'node_seo', agent_id: 'worker.analyzers', created_at: '2026-12-17T10:00:05Z',
    payload: { worker: true, status: 'completed', duration_ms: 800, output: { status: 'completed', summary: '12 raw findings', observations: { count: 12 }, claims: [], claims_count: 0 } } },
];

const { get, post } = vi.hoisted(() => ({
  get: vi.fn(async (_p: string, _q?: Record<string, unknown>): Promise<unknown> => ({})),
  post: vi.fn(async (_p: string, _b?: unknown, _q?: unknown): Promise<unknown> => ({})),
}));
get.mockImplementation(async (path: string, query?: Record<string, unknown>) => {
  if (path === '/analyses') return [{ analysis_id: 'run_1', domain: 'example.com', status: 'completed' }];
  if (path.endsWith('/pipeline-canvas')) return canvas;
  if (path.endsWith('/trace')) {
    if (query?.agent_id === 'seo.html.v3') return { events: htmlTrace, cursor: 4 };
    if (query?.agent_id === 'worker.analyzers') return { events: analyzerTrace, cursor: 6 };
    return { events: [], cursor: 0 };
  }
  if (path.includes('/agents/') && path.endsWith('/io')) return { agent_id: 'x', result: null, prompt_templates: { specialist_system: 'SHARED SYSTEM', task_card: 'card' } };
  return {};
});
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return { ...actual, api: { ...actual.api, get, post } };
});

import { PipelineCanvasPage } from './PipelineCanvasPage';

function renderPage() {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={['/execution/run_1/canvas']}>
        <Routes>
          <Route path="/execution/:id/canvas" element={<PipelineCanvasPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function card(title: string) {
  const el = screen.getAllByText(title).find((n) => n.closest('.react-flow__node'));
  if (!el) throw new Error(`no canvas card ${title}`);
  return el.closest('.react-flow__node')!.firstElementChild as HTMLElement;
}

describe('PipelineCanvasPage', () => {
  beforeEach(() => post.mockClear());

  it('drills phases → steps → agents and shows the recorded prompt and thinking', async () => {
    renderPage();
    expect(await screen.findByText('Pipeline Canvas')).toBeInTheDocument();
    expect(screen.getByText(/2 phases · 2 steps · 2 agents in 2 waves · 2 workers/)).toBeInTheDocument();

    fireEvent.doubleClick(card('2. SEO'));
    fireEvent.doubleClick(await waitFor(() => card('SEO Health')));
    fireEvent.click(await waitFor(() => card('HTML Auditor')));

    const inspector = screen.getByRole('tablist').parentElement!;
    expect(within(inspector).getByText('HTML Auditor checks things')).toBeInTheDocument();

    fireEvent.click(within(inspector).getByRole('tab', { name: /Prompt/ }));
    expect(await within(inspector).findByText('YOU ARE THE HTML AUDITOR')).toBeInTheDocument();

    fireEvent.click(within(inspector).getByRole('tab', { name: /Thinking/ }));
    expect(within(inspector).getByText('The H1 is missing on 2 pages')).toBeInTheDocument();

    fireEvent.click(within(inspector).getByRole('tab', { name: /Output/ }));
    expect(within(inspector).getByText('Two pages lack an H1')).toBeInTheDocument();

    fireEvent.click(within(inspector).getByRole('button', { name: /Run agent/ }));
    await waitFor(() => expect(post).toHaveBeenCalledWith('/analyses/run_1/agents/seo.html.v3/run'));
  });

  it('locks an agent whose upstream work is missing', async () => {
    renderPage();
    await screen.findByText('Pipeline Canvas');
    fireEvent.doubleClick(card('2. SEO'));
    fireEvent.doubleClick(await waitFor(() => card('SEO Health')));
    fireEvent.click(await waitFor(() => card('Link Auditor')));
    const runButton = screen.getByRole('button', { name: /Run agent/ });
    expect(runButton).toBeDisabled();
    expect(screen.getByText(/Waiting for: business.discovery.v3/, { selector: 'p' })).toBeInTheDocument();
  });

  it('shows a step\'s workers and inspects one; running it runs its step', async () => {
    renderPage();
    await screen.findByText('Pipeline Canvas');
    fireEvent.doubleClick(card('2. SEO'));
    fireEvent.doubleClick(await waitFor(() => card('SEO Health')));
    expect(await waitFor(() => card('Adversarial Critic'))).toBeInTheDocument();
    fireEvent.click(card('Deterministic Analyzers'));

    const inspector = screen.getByRole('tablist').parentElement!;
    expect(within(inspector).getByText('Runs the code analyzers')).toBeInTheDocument();
    fireEvent.click(within(inspector).getByRole('tab', { name: /Output/ }));
    expect(await within(inspector).findByText('12 raw findings')).toBeInTheDocument();
    fireEvent.click(within(inspector).getByRole('tab', { name: /Prompt/ }));
    expect(within(inspector).getByText(/runs code only and sends no prompt/)).toBeInTheDocument();

    fireEvent.click(within(inspector).getByRole('button', { name: /Run step/ }));
    await waitFor(() => expect(post).toHaveBeenCalledWith('/analyses/run_1/nodes/node_seo/run'));
  });

  it('lists a step\'s agents by name on its card in the phase view', async () => {
    renderPage();
    await screen.findByText('Pipeline Canvas');
    fireEvent.doubleClick(card('2. SEO'));
    const seo = await waitFor(() => card('SEO Health'));
    expect(within(seo).getByText('• HTML Auditor')).toBeInTheDocument();
    expect(within(seo).getByText('• Link Auditor')).toBeInTheDocument();
    expect(within(seo).getByText('• Adversarial Critic (worker)')).toBeInTheDocument();
  });

  it('shows every agent in its wave in the Agent waves view', async () => {
    renderPage();
    await screen.findByText('Pipeline Canvas');
    fireEvent.click(screen.getByRole('button', { name: /Agent waves/ }));
    expect(await waitFor(() => card('Wave 1 of 2'))).toBeInTheDocument();
    expect(card('Wave 2 of 2')).toBeInTheDocument();
    expect(card('HTML Auditor')).toBeInTheDocument();
    expect(card('Link Auditor')).toBeInTheDocument();
    // Selecting an agent keeps the waves view and opens it in the inspector.
    fireEvent.click(card('Link Auditor'));
    expect(within(screen.getByRole('tablist').parentElement!).getByText('Link Auditor checks things')).toBeInTheDocument();
    expect(card('Wave 1 of 2')).toBeInTheDocument();
  });

  it('runs "run from here" for a step', async () => {
    renderPage();
    await screen.findByText('Pipeline Canvas');
    fireEvent.doubleClick(card('1. Ingestion'));
    fireEvent.click(await waitFor(() => card('Crawler')));
    fireEvent.click(screen.getByRole('button', { name: 'Run from here' }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith('/analyses/run_1/nodes/node_crawl/run-plan', undefined, { mode: 'downstream' }),
    );
  });
});

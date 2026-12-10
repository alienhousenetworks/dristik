import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';

const project = { project_id: 'prj_1', name: 'Acme', primary_domain: 'acmecrm.io', markets: [], competitors: [], domains: [] };
const now = new Date().toISOString();
const B = '/projects/prj_1/workflows';

const meta = {
  node_types: {
    trigger: { label: 'Trigger', category: 'start', summary: 'Start execution.', ports: ['out'], start: true, fields: [
      { key: 'mode', label: 'Starts when', type: 'select', required: true, default: 'manual', options: [['manual', 'Someone runs it'], ['event', 'An event happens']] },
      { key: 'inputs', label: 'Inputs asked when run by hand', type: 'list', default: [] }] },
    ai_agent: { label: 'AI Agent', category: 'ai', summary: 'Perform a reasoning task with permitted tools.', ports: ['out'], fields: [
      { key: 'objective', label: 'Objective', type: 'textarea', required: true },
      { key: 'model', label: 'Model', type: 'model', default: 'platform' },
      { key: 'allowed_tools', label: 'Allowed tools', type: 'tools', default: [] },
      { key: 'max_cost_usd', label: 'Maximum cost (USD)', type: 'number', default: 0.5 }] },
    condition: { label: 'Condition', category: 'logic', summary: 'Branch.', ports: ['true', 'false'], fields: [{ key: 'rules', label: 'Rules', type: 'condition', default: [] }] },
    notification: { label: 'Notification', category: 'output', summary: 'Send an alert.', ports: ['out'], fields: [
      { key: 'subject', label: 'Subject', type: 'template', required: true }] },
  },
  events: { citation_lost: { label: 'Citation is lost', source: 'AI Visibility' } },
  operators: { eq: 'equals', gt: 'is greater than' },
  tools: [{ key: 'brand_facts', label: 'Canonical brand facts', description: 'Facts AI answers must match.', permission: 'audit:read', args: [], vault: true },
    { key: 'keyword_overview', label: 'Keyword demand (paid data)', description: 'Search volume.', permission: 'audit:create', args: [], external_cost: true }],
  models: [{ id: 'platform', label: 'Dristik default', available: true }, { id: 'conn:1', label: 'Our Claude key', available: false }],
  can: { edit: true, approve: true, run_paid_tools: true },
};
const graph = {
  nodes: [{ id: 'start', type: 'trigger', name: 'Start', position: { x: 0, y: 0 }, config: { mode: 'manual' } },
    { id: 'agent', type: 'ai_agent', name: 'Analyst', position: { x: 260, y: 0 }, config: { objective: 'Summarise', allowed_tools: ['brand_facts'] } }],
  edges: [{ id: 'e1', source: 'start', target: 'agent', port: 'out' }], settings: {},
};
const wf = { workflow_id: 'wf_1', name: 'Weekly brief', description: '', status: 'active', published_version: 2, template_key: null, start_type: 'manual',
  trigger_event: null, next_fire_at: null, created_by: 'a@x.io', created_at: now, updated_at: now, has_unpublished_changes: false,
  start: { type: 'trigger', config: { mode: 'manual' } }, graph, versions: [], node_count: 2,
  stats: { runs: 3, succeeded: 2, failed: 1, last_run_at: now, cost_usd: 0.0123 } };
const progress = { current: ['Analyst'], completed: 1, failed: [], skipped: 0, total: 2, retries: 1, duration_s: 12 };
const run = { run_id: 'run_1', workflow_id: 'wf_1', workflow_name: 'Weekly brief', version: 2, status: 'running', trigger_type: 'manual', trigger: { inputs: {} },
  created_by: 'a@x.io', created_at: now, started_at: now, finished_at: null, error: null, input_tokens: 100, output_tokens: 50, cost_usd: 0.002,
  unpriced_calls: 0, model_calls: 1, api_calls: 2, external_api_calls: 0, resume_count: 0, estimated_max_cost_usd: 1.5, is_test: 0, progress,
  cancel_requested: 0, pause_requested: 0 };
const nodeRun = (id: string, status: string, extra = {}) => ({ node_id: id, node_type: id === 'start' ? 'trigger' : 'ai_agent', status, attempt: 1, port: 'out',
  started_at: now, finished_at: null, next_attempt_at: null, input: { config: {} }, output: null, error: null, input_tokens: 0, output_tokens: 0, cost_usd: 0,
  unpriced_calls: 0, model: null, model_calls: 0, api_calls: 0, external_api_calls: 0, logs: [], duration_s: 1, ...extra });
const approval = { approval_id: 'apr_1', run_id: 'run_1', workflow_id: 'wf_1', workflow_name: 'Weekly brief', node_id: 'ok', status: 'pending',
  message: 'Approve the refresh of /pricing', approvers: [], context: { output: { content: 'Draft' } }, requested_at: now, expires_at: now,
  decided_by: null, decided_at: null, note: null };

const responses: Record<string, unknown> = {
  '/meta': meta,
  '': { workflows: [wf] },
  '/templates': { templates: [{ key: 'weekly_ai_visibility_brief', name: 'Weekly AI Visibility Brief', description: 'Every Monday.', category: 'reporting',
    builtin: true, node_count: 6, graph }] },
  '/wf_1': wf,
  '/wf_new': { ...wf, workflow_id: 'wf_new', name: 'Weekly AI Visibility Brief', status: 'draft', published_version: null },
  '-runs': { runs: [run, { ...run, run_id: 'run_0', status: 'succeeded', progress: { ...progress, current: [], completed: 2 } }] },
  '-runs/run_1': { ...run, graph, nodes: { start: nodeRun('start', 'succeeded', { output: { type: 'manual' } }),
    agent: nodeRun('agent', 'retry_wait', { attempt: 2, error: 'The model call failed: provider 503', model: 'test/m', model_calls: 1 }) },
    approvals: [], artifacts: [{ artifact_id: 'art_1', node_id: 'report', kind: 'report', title: 'Weekly brief', mime: 'text/markdown', created_at: now, size: 1200 }],
    audit: [{ audit_id: 'a1', workflow_id: 'wf_1', run_id: 'run_1', actor: 'engine', action: 'node.retry_scheduled', at: now, detail: { node_id: 'agent' } }] },
  '-approvals': { approvals: [approval] },
  '-costs': { days: 30, note: 'Costs are provider-billed when reported.', totals: { runs: 3, cost_usd: 0.0123, input_tokens: 1000, output_tokens: 500,
    model_calls: 4, api_calls: 9, external_api_calls: 1, unpriced_calls: 2, estimated_max_cost_usd: 4.5 },
    by_workflow: [{ workflow_id: 'wf_1', name: 'Weekly brief', runs: 3, cost_usd: 0.0123, tokens: 1500, model_calls: 4, api_calls: 9, estimated_max_cost_usd: 4.5, unpriced_calls: 2 }],
    by_day: [{ day: now.slice(0, 10), runs: 3, cost_usd: 0.0123, tokens: 1500 }],
    by_model: [{ model: 'test/m', calls: 4, input_tokens: 1000, output_tokens: 500, cost_usd: 0.0123, unpriced_calls: 2 }] },
  '-events': { events: [], detectors: { citation_lost: { label: 'Citation is lost', source: 'AI Visibility', listening: true, detector: null } } },
};

const { get, post, put } = vi.hoisted(() => ({
  get: vi.fn(async (_p: string, _q?: unknown): Promise<unknown> => ({})),
  post: vi.fn(async (_p: string, _b?: unknown): Promise<unknown> => ({})),
  put: vi.fn(async (_p: string, _b?: unknown): Promise<unknown> => ({})),
}));
get.mockImplementation(async (path: string) => responses[path.replace(B, '')] ?? {});
post.mockImplementation(async (path: string) => (path === `${B}/validate`
  ? { valid: false, errors: [{ node_id: 'agent', field: 'objective', message: '“Objective” is required.' }], warnings: [], order: [], parallel_groups: [['start'], ['agent']],
    estimated_max_cost_usd: 1.5, permissions_needed: ['audit:read'] }
  : {}));
vi.mock('@/stores/projectStore', () => ({ useActiveProject: () => ({ project, isLoading: false }) }));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return { ...actual, api: { ...actual.api, get, post, put } };
});

import { WorkflowsPage } from './WorkflowsPage';

function renderAt(q: string) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[`/agents/workflows?${q}`]}><WorkflowsPage /></MemoryRouter>
    </QueryClientProvider>,
  );
}

test('gallery has the nine screens, lists workflows and starts one from a template', async () => {
  post.mockImplementationOnce(async () => ({ ...wf, workflow_id: 'wf_new' }));
  renderAt('');
  const nav = screen.getByRole('navigation', { name: 'Workflow screens' });
  expect(within(nav).getAllByRole('button')).toHaveLength(9);
  expect(await within(nav).findByText('Approval Inbox (1)')).toBeInTheDocument();
  expect(await screen.findByText('Weekly brief')).toBeInTheDocument();
  expect(screen.getByText('1 failed', { exact: false })).toBeInTheDocument();
  fireEvent.click(screen.getByText('Weekly AI Visibility Brief'));
  await waitFor(() => expect(post).toHaveBeenCalledWith(B, { template_key: 'weekly_ai_visibility_brief' }));
  expect(await screen.findByLabelText('Workflow name')).toHaveValue('Weekly AI Visibility Brief');
});

test('builder shows steps, live validation and blocks publishing until problems are fixed', async () => {
  renderAt('view=builder&focus=wf_1');
  expect(await screen.findByLabelText('Workflow name')).toHaveValue('Weekly brief');
  expect(await screen.findByTestId('step-agent')).toHaveTextContent('Analyst');
  expect(await screen.findByText('1 problem to fix')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Publish' })).toBeDisabled();
  fireEvent.click(within(screen.getByLabelText('Validation')).getByText('“Objective” is required.', { exact: false }));
  expect(await screen.findByLabelText('Step name')).toHaveValue('Analyst');
  expect(screen.getByRole('option', { name: 'Our Claude key (unavailable)' })).toBeDisabled();
  fireEvent.click(within(screen.getByRole('navigation', { name: 'Add a step' })).getByText('Notification'));
  expect(await screen.findByTestId('step-notification_1')).toBeInTheDocument();
  expect(screen.getByText('Unsaved changes')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Save draft' }));
  await waitFor(() => expect(put).toHaveBeenCalled());
  const body = put.mock.calls[0]![1] as { graph: { nodes: { id: string }[]; edges: { source: string; target: string }[] } };
  expect(body.graph.nodes.map((n) => n.id)).toEqual(['start', 'agent', 'notification_1']);
  expect(body.graph.edges).toContainEqual(expect.objectContaining({ source: 'agent', target: 'notification_1', port: 'out' }));
});

test('agent configuration shows only permitted tools, flags paid and vault tools', async () => {
  renderAt('view=agents&focus=wf_1');
  expect(await screen.findByText(/Agents can use only the tools ticked below/)).toBeInTheDocument();
  expect(screen.getByRole('checkbox', { name: /Canonical brand facts/ })).toBeChecked();
  expect(screen.getByRole('checkbox', { name: /Keyword demand/ })).not.toBeChecked();
  expect(screen.getByText('· paid API')).toBeInTheDocument();
});

test('node inspector shows the step state, retries, artifacts and controls', async () => {
  renderAt('view=inspector&focus=run_1');
  expect(await screen.findByText('Weekly brief', { selector: 'h3' })).toBeInTheDocument();
  expect(screen.getByText('retrying')).toBeInTheDocument();
  fireEvent.click(screen.getByTestId('step-agent'));
  expect(await screen.findByText('The model call failed: provider 503')).toBeInTheDocument();
  expect(screen.getByRole('link', { name: 'Download' })).toHaveAttribute('href', `/api/v1${B}-artifacts/art_1?download=true`);
  fireEvent.click(screen.getByRole('button', { name: 'Pause' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(`${B}-runs/run_1/pause`, {}));
});

test('approval inbox requires a reason to reject', async () => {
  renderAt('view=approvals');
  const card = await screen.findByLabelText('Approval Approve the refresh of /pricing');
  const reject = within(card).getByRole('button', { name: 'Reject' });
  expect(reject).toBeDisabled();
  fireEvent.change(within(card).getByLabelText('Decision note'), { target: { value: 'Off-brand' } });
  expect(reject).toBeEnabled();
  fireEvent.click(reject);
  await waitFor(() => expect(post).toHaveBeenCalledWith(`${B}-approvals/apr_1`, { decision: 'rejected', note: 'Off-brand' }));
});

test('cost dashboard separates actual, estimated and unpriced', async () => {
  renderAt('view=costs');
  expect(await screen.findByText('2 unpriced calls not included')).toBeInTheDocument();
  expect(screen.getAllByText('$4.50').length).toBe(2); // total and per-workflow estimate
  expect(screen.getAllByText('$0.01').length).toBeGreaterThan(0);
});

test('monitor and history list runs with progress', async () => {
  renderAt('view=monitor');
  expect(await screen.findByText('In progress')).toBeInTheDocument();
  expect((await screen.findAllByText('Analyst')).length).toBeGreaterThan(0);
  renderAt('view=history&focus=wf_1');
  expect(await screen.findByText('Trigger events')).toBeInTheDocument();
});

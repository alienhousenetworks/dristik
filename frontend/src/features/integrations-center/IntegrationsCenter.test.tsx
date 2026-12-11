import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { vi } from 'vitest';

const now = new Date().toISOString();
const project = { project_id: 'prj_1', primary_domain: 'acmecrm.io', is_default: true };
const provider = (key: string, label: string, category: string, extra: Record<string, unknown> = {}) => ({
  key, label, category, description: `${label} connector.`, docs_url: 'https://x', auth_types: ['oauth'], oauth_configured: true, oauth_env: [`${key.toUpperCase()}_CLIENT_ID`],
  credential_fields: [], entities: [], operations: [{ operation: 'read_contacts', description: 'Read contacts' }], default_interval_minutes: 360, ...extra,
});
const conn = (id: string, prov: string, label: string, category: string, status: string, extra: Record<string, unknown> = {}) => ({
  connection_id: id, project_id: 'prj_1', provider: prov, provider_label: label, category, label, auth_type: 'oauth', status, status_meaning: status === 'OPERATIONAL' ? 'Verified working' : 'Failed',
  status_reason: status === 'FAILED' ? 'HubSpot denied access (403): check the granted scopes and permissions.' : 'All checks passed.', stage: 'MONITOR', has_credentials: true,
  token_expires_at: now, scopes: [], account: { name: `${label} account` }, settings: {}, discovery: {}, checks: [{ check: 'read deals', passed: status !== 'FAILED', detail: 'x', required: true }],
  sync_interval_minutes: 360, last_validated_at: now, last_sync_at: now, last_success_at: now, last_error: null, consecutive_failures: status === 'FAILED' ? 2 : 0,
  next_sync_at: now, created_by: 'o@x.io', created_at: now, disconnected_at: null, ...extra,
});
const overview = {
  providers: [provider('adobe_analytics', 'Adobe Analytics', 'analytics', { oauth_configured: false }),
    provider('hubspot', 'HubSpot', 'crm', { auth_types: ['oauth', 'credentials'], credential_fields: [{ key: 'access_token', label: 'Private app access token', secret: true, required: true, help: 'pat-…' }] }),
    provider('slack', 'Slack', 'collaboration'), provider('monday', 'monday.com', 'collaboration')],
  connections: [conn('c_hs', 'hubspot', 'HubSpot', 'crm', 'FAILED'),
    conn('c_sl', 'slack', 'Slack', 'collaboration', 'OPERATIONAL', { discovery: { channels: [{ id: 'C1', name: 'seo-alerts' }] } }),
    conn('c_mo', 'monday', 'monday.com', 'collaboration', 'OPERATIONAL')],
  health: { connections: 3, by_status: { FAILED: 1, OPERATIONAL: 2 } }, statuses: {}, stages: [], oauth_redirect_uri: 'https://api.x/api/v1/integrations-center/oauth/callback',
  credentials_encryption: { ready: true }, mcp: { endpoint: 'https://api.x/api/v1/mcp', protocol: '2025-03-26' }, bi: { rest: '', odata: '' }, catalog: {},
};

const { get, post, patch, del, assign } = vi.hoisted(() => ({
  get: vi.fn(async (_p: string, _q?: unknown): Promise<unknown> => ({})),
  post: vi.fn(async (_p: string, _b?: unknown): Promise<unknown> => ({})),
  patch: vi.fn(async (_p: string, _b?: unknown): Promise<unknown> => ({})),
  del: vi.fn(async (_p: string): Promise<unknown> => ({})),
  assign: vi.fn(),
}));
function responses(path: string): unknown {
  if (path.endsWith('/overview')) return overview;
  if (path.endsWith('/runs')) return { runs: [{ run_id: 'r1', connection_id: 'c_hs', kind: 'sync', trigger: 'schedule', status: 'failed', stage: 'SYNC', attempt: 2,
    started_at: now, finished_at: now, records_in: 0, records_stored: 0, by_entity: null, error: 'HubSpot rate limit reached; retry after 10s.', rate_limited: 1, retry_at: now }] };
  if (path.endsWith('/api-keys')) return { keys: [{ token_id: 'key_1', kind: 'api_key', name: 'Power BI', scopes: ['bi:read'], project_ids: [], role: 'admin', prefix: 'dak_abcdef',
    expires_at: now, revoked_at: null, revoked_by: null, last_used_at: now, last_ip: '1.2.3.4', use_count: 9, rate_per_minute: 120, daily_rows: 1000000, created_by: 'o', created_at: now }],
    scopes: ['bi:read', 'mcp:read'] };
  if (path.endsWith('/oauth-clients')) return { clients: [] };
  if (path.endsWith('/connected-clients')) return { clients: [{ family_id: 'fam_1', client_id: 'dcl_1', client_name: 'Claude', client_kind: 'public', email: 'o@x.io',
    scopes: ['mcp:read'], project_ids: [], first_at: now, last_used_at: now, uses: 4, expires_at: now, active: true }] };
  if (path.endsWith('/mcp')) return { endpoint: 'https://api.x/api/v1/mcp', protocol: '2025-03-26', transport: 'Streamable HTTP',
    auth: { oauth_metadata: 'https://api.x/.well-known/oauth-authorization-server', protected_resource: '', methods: ['OAuth 2.0', 'API key'] },
    tools: [{ name: 'get_ai_visibility', description: 'Brand visibility.' }], resources: [{ uriTemplate: 'dristik://projects/{project_id}/brand-profile', name: 'Brand Profile', description: 'x' }],
    clients: { cursor: { mcpServers: {} } } };
  if (path.endsWith('/subscriptions')) return { subscriptions: [], events: { ai_visibility_dropped: 'AI visibility dropped', workflow_failed: 'Workflow execution failed' }, default_thresholds: {} };
  if (path.endsWith('/deliveries')) return { deliveries: [{ delivery_id: 'd1', target: 'C1', channel_name: 'seo-alerts', kind: 'alert', status: 'failed', attempts: 1,
    error: 'Slack refused the request (not_in_channel).', created_at: now, delivered_at: null, next_attempt_at: null }] };
  if (path.endsWith('/alerts')) return { alerts: [{ alert_id: 'a1', project_id: 'prj_1', event: 'workflow_failed', title: 'Workflow “Weekly” failed', detail: {}, created_at: now }] };
  if (path.endsWith('/tasks')) return { tasks: [] };
  if (path.endsWith('/boards')) return { boards: [{ id: '77', name: 'SEO', groups: [{ id: 'g', title: 'To do' }], columns: [], mapping: { status: 'status', people: null, date: null } }],
    users: [{ id: '5', name: 'Bo' }] };
  if (path.endsWith('/reports')) return [];
  if (path === '/oauth2/consent') return { client: { client_id: 'dcl_1', name: 'Claude', kind: 'public', software: null, redirect_host: 'claude.ai', registered_by_org: false },
    scopes: [{ scope: 'mcp:read', description: 'Read Dristik intelligence through MCP (read-only).' }], projects: [{ project_id: 'prj_1', name: 'Acme', domain: 'acmecrm.io' }],
    consent_token: 'ct', account: { email: 'o@x.io', role: 'owner' }, params: { client_id: 'dcl_1', state: 's' } };
  return {};
}
get.mockImplementation(async (path: string) => responses(path));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return { ...actual, api: { ...actual.api, get, post, patch, delete: del } };
});
vi.mock('@/stores/projectStore', () => ({ useActiveProject: () => ({ project, isLoading: false }) }));

import { IntegrationsCenterPage } from './IntegrationsCenterPage';
import { OAuthConsentPage } from './OAuthConsentPage';

function renderAt(url: string, el = <IntegrationsCenterPage />, path = '/integrations/center') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}><MemoryRouter initialEntries={[url]}><Routes><Route path={path} element={el} /></Routes></MemoryRouter></QueryClientProvider>);
}

beforeEach(() => {
  vi.clearAllMocks();
  get.mockImplementation(async (path: string) => responses(path));
  Object.defineProperty(window, 'location', { configurable: true, value: { ...window.location, assign, search: '' } });
});

test('shows every category with honest statuses, failing checks and the reason', async () => {
  renderAt('/integrations/center');
  const hs = await screen.findByTestId('conn-c_hs');
  expect(screen.getByRole('link', { name: 'Download revenue attribution report as PDF' })).toBeInTheDocument();
  expect(within(hs).getByText('FAILED')).toBeInTheDocument();
  expect(within(hs).getByText(/denied access \(403\)/)).toBeInTheDocument();
  expect(within(hs).getByText(/✗ read deals/)).toBeInTheDocument();
  expect(within(hs).getByText(/2 failed attempt/)).toBeInTheDocument();
  for (const cat of ['Analytics', 'CRM', 'Collaboration', 'BI', 'AI Connectivity', 'Commerce']) expect(screen.getByRole('heading', { name: cat })).toBeInTheDocument();
  expect(screen.getByText(/not a native Tableau connector/)).toBeInTheDocument();
  expect(screen.getByText(/No commerce connector is available yet/)).toBeInTheDocument();
  fireEvent.click(within(hs).getByRole('button', { name: 'Disconnect' }));
  fireEvent.click(within(screen.getByRole('dialog', { name: 'Confirm disconnect' })).getByRole('checkbox'));
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Disconnect' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/integrations-center/connections/c_hs/disconnect', { purge: true }));
});

test('connection setup starts OAuth, explains missing server config, and verifies credentials', async () => {
  post.mockImplementation(async (path: string) => (path.endsWith('/oauth/start') ? { connection_id: 'c_new', authorize_url: 'https://app.hubspot.com/oauth/authorize?x=1' }
    : { connection: { ...overview.connections[0], connection_id: 'c_new', status: 'OPERATIONAL', status_reason: 'All checks passed.' } }));
  renderAt('/integrations/center?view=setup&provider=hubspot');
  fireEvent.click(await screen.findByRole('button', { name: 'Sign in with HubSpot' }));
  await waitFor(() => expect(assign).toHaveBeenCalledWith('https://app.hubspot.com/oauth/authorize?x=1'));
  expect(post).toHaveBeenCalledWith('/integrations-center/connections/oauth/start', expect.objectContaining({ provider: 'hubspot', project_id: 'prj_1' }));
  fireEvent.change(screen.getByLabelText('Private app access token'), { target: { value: 'pat-na1-x' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save and verify' }));
  expect(await screen.findByText('OPERATIONAL')).toBeInTheDocument();
  expect(screen.getByText(/Saving does not make the connection operational/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Adobe Analytics' }));
  expect(await screen.findByText(/Sign-in is not configured on this server/)).toBeInTheDocument();
  expect(screen.getByText('ADOBE_ANALYTICS_CLIENT_ID')).toBeInTheDocument();
});

test('sync history shows failures, retries and rate limiting', async () => {
  renderAt('/integrations/center?view=sync');
  expect(await screen.findByText(/rate limit reached/)).toBeInTheDocument();
  expect(screen.getByText(/Rate-limited by the provider/)).toBeInTheDocument();
  expect(screen.getByText('(attempt 2)', { exact: false })).toBeInTheDocument();
});

test('API keys are shown once, listed by prefix and revocable', async () => {
  post.mockResolvedValue({ token_id: 'key_2', name: 'Looker', scopes: ['bi:read'], project_ids: ['prj_1'], token: 'dak_secret_value' });
  renderAt('/integrations/center?view=permissions');
  expect(await screen.findByText('dak_abcdef…')).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText('Key name'), { target: { value: 'Looker' } });
  fireEvent.click(screen.getByRole('button', { name: 'Create key' }));
  expect(await screen.findByText('dak_secret_value')).toBeInTheDocument();
  expect(post).toHaveBeenCalledWith('/integrations-center/api-keys', expect.objectContaining({ name: 'Looker', scopes: ['bi:read'], project_ids: ['prj_1'] }));
  fireEvent.click(screen.getByRole('button', { name: 'Revoke' }));
  await waitFor(() => expect(del).toHaveBeenCalledWith('/integrations-center/api-keys/key_1'));
});

test('MCP settings list tools and let admins revoke connected clients; alerts show delivery failures', async () => {
  renderAt('/integrations/center?view=mcp');
  expect(await screen.findByText('get_ai_visibility')).toBeInTheDocument();
  fireEvent.click(await screen.findByRole('button', { name: 'Revoke access' }));
  await waitFor(() => expect(del).toHaveBeenCalledWith('/integrations-center/connected-clients/fam_1'));
});

test('alerts: subscribe a Slack channel and create a monday.com task from an alert', async () => {
  post.mockResolvedValue({ task: { link_id: 'l1', item_id: '9001', created: true } });
  renderAt('/integrations/center?view=alerts');
  expect(await screen.findByText(/not_in_channel/)).toBeInTheDocument();
  fireEvent.change(await screen.findByLabelText('Channel'), { target: { value: 'C1' } });
  fireEvent.click(screen.getByRole('button', { name: 'Subscribe channel' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/integrations-center/subscriptions', expect.objectContaining({ channel_id: 'C1', connection_id: 'c_sl' })));
  fireEvent.click(screen.getByRole('button', { name: 'Create monday.com task' }));
  await screen.findByRole('option', { name: 'SEO' });
  fireEvent.change(screen.getByLabelText('Board'), { target: { value: '77' } });
  expect(await screen.findByText(/no people, date column/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Create task' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/integrations-center/tasks', expect.objectContaining({ board_id: '77', source_kind: 'alert', source_id: 'a1' })));
  expect(await screen.findByText('Created item 9001.')).toBeInTheDocument();
});

test('OAuth consent: approve with a project restriction redirects back to the client', async () => {
  post.mockResolvedValue({ redirect_to: 'https://claude.ai/cb?code=abc&state=s' });
  renderAt('/oauth/consent?client_id=dcl_1&state=s', <OAuthConsentPage />, '/oauth/consent');
  expect(await screen.findByText(/This client registered itself/)).toBeInTheDocument();
  fireEvent.click(screen.getByLabelText(/Only these projects/));
  expect(screen.getByRole('button', { name: 'Allow' })).toBeDisabled();
  fireEvent.click(screen.getByLabelText(/Acme/));
  fireEvent.click(screen.getByRole('button', { name: 'Allow' }));
  await waitFor(() => expect(assign).toHaveBeenCalledWith('https://claude.ai/cb?code=abc&state=s'));
  expect(post).toHaveBeenCalledWith('/oauth2/consent', expect.objectContaining({ approve: true, project_ids: ['prj_1'], consent_token: 'ct' }));
});

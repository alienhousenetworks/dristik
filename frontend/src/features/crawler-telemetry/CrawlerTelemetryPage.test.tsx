import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';

const project = { project_id: 'prj_1', name: 'Acme', primary_domain: 'acmeshoes.in', markets: [], competitors: [], domains: [], brand: { brand_name: 'Acme' } };
const now = new Date().toISOString();
const rate = (n: number, d: number) => ({ value: d ? Math.round((n / d) * 1000) / 10 : null, numerator: n, denominator: d, status: d ? 'MEASURED' : 'NOT_MEASURED' });
const event = {
  event_id: 'cte_1', source_id: 'cts_1', batch_id: 'ctb_1', line_no: 3, provider: 'cloudflare', ts: now, host: 'acmeshoes.in', method: 'GET', path: '/',
  query: '', url_key: 'acmeshoes.in/', status: 200, bytes: 5000, latency_ms: 40, cache: 'hit', waf: 0, ip: '203.0.113.9',
  ua: 'GPTBot/1.2', bot: 'GPTBot', operator: 'OpenAI', ai: 1, intent: 'TRAINING', confidence: 0.25,
  evidence: ['User agent names GPTBot (OpenAI): training-oriented crawling.', "Client IP failed the operator's verification: the user agent is probably spoofed."],
  verification: 'UNVERIFIED_IP', verification_method: 'published IP ranges', verification_detail: "203.0.113.9 is not in OpenAI's published ranges.",
  request_id: 'a3', edge: 'BOM', is_product: 0,
};
const registry = [{ token: 'GPTBot', operator: 'OpenAI', intent: 'TRAINING', ai: true, note: 'Training.', ranges: ['https://openai.com/gptbot.json'], rdns: [], robots_token_only: false, verification_method: 'published IP ranges', verifiable: true },
  { token: 'ClaudeBot', operator: 'Anthropic', intent: 'TRAINING', ai: true, note: 'Training.', ranges: [], rdns: [], robots_token_only: false, verification_method: 'none published', verifiable: false }];
const responses: Record<string, unknown> = {
  '/meta': { providers: { cloudflare: 'Cloudflare Logpush', vercel: 'Vercel Log Drains' }, waf_reported: {}, intents: {}, verification_states: [], rules: {}, registry, fastly_format: '', cloudfront_realtime_fields: [] },
  '/summary': {
    has_data: true, sources: 1, open_alerts: 1,
    totals: { requests: 5, ai_crawler_requests: 5, verified_requests: 3, unverified_ip_requests: 1, user_agent_only_requests: 1, unknown_requests: 0, unique_urls: 4,
      ai_unique_urls: 4, bytes: 25000, requests_per_day: 0.17, active_days: 1, first_seen: now, last_seen: now, ai_verified_share: rate(3, 5),
      errors: { '403': 1, '404': 0, '5xx': 0, waf_blocks: 0, waf_reporting: { reported_by: ['Prod zone'], not_reported_by: [] } },
      latency_ms: { p50: 40, p95: 110, n: 5 }, share_of_all_traffic: rate(5, 6) },
    bots: [{ bot: 'GPTBot', operator: 'OpenAI', ai: 1, requests: 4, verified: 3, unverified: 1, urls: 3, errors: 1, bytes: 20000, last_seen: now, first_seen: now, verified_share: rate(3, 4), requests_per_day: 0.13 }],
    intents: [{ intent: 'TRAINING', label: 'Training-oriented crawling', requests: 5, avg_confidence: 0.8, share: rate(5, 5), sample_event_ids: ['cte_1'] }],
    verification: [{ verification: 'VERIFIED_IP', requests: 3 }, { verification: 'UNVERIFIED_IP', requests: 1 }, { verification: 'USER_AGENT_ONLY', requests: 1 }],
    statuses: [], trend: [{ day: now.slice(0, 10), requests: 5, verified: 3, unverified: 1, unverifiable: 1, bytes: 25000 }],
    top_urls: [{ url_key: 'acmeshoes.in/', requests: 2, bots: 1, last_seen: now, errors: 0 }], crawl_frequency: [],
    product_coverage: { status: 'NOT_MEASURED', reason: 'No product catalogue is connected.' },
  },
  '/verification': { rule: 'Only IP-verified requests count as verified.', registry, custom_ranges: {}, range_lists: [],
    bots: [{ bot: 'GPTBot', requests: 4, states: { VERIFIED_IP: 3, UNVERIFIED_IP: 1, USER_AGENT_ONLY: 0, UNKNOWN: 0 }, methods: { 'published IP ranges': 4 }, registry: registry[0],
      custom_ranges: [], spoofed_ips: [{ ip: '203.0.113.9', requests: 1, last_seen: now, detail: 'not in ranges' }], sample_event_ids: { UNVERIFIED_IP: ['cte_1'] } }] },
  '/settings': { important_urls: [], custom_ranges: {}, raw_retention_days: 14, event_retention_days: 180, rate_limit_per_minute: 600, max_events_per_day: 5000000, muted_rules: [], thresholds: {} },
  '/sources': { providers: { cloudflare: 'Cloudflare Logpush' }, sources: [{ source_id: 'cts_1', provider: 'cloudflare', name: 'Prod zone', status: 'active', token_hint: 'abcd', config: {},
    created_at: now, rotated_at: null, last_received_at: now, last_status: 'partial', last_error: 'not valid JSON', has_secret: true,
    setup: { endpoint: 'https://api/x', steps: ['Destination: https://api/x?header_X-Dristik-Token=…'] }, recent: { batches: 3, stored: 5, rejected: 1, duplicates: 1 } }] },
  '/batches': { batches: [{ batch_id: 'ctb_1', source_id: 'cts_1', provider: 'cloudflare', received_at: now, auth_method: 'header_token', delivery_id: null, bytes: 900, status: 'duplicate',
    lines: 7, parsed: 0, automation: 0, stored: 0, duplicates: 0, human: 0, rejected: 0, foreign_host: 0, errors: [], first_event_at: null, last_event_at: null, raw_expires_at: null, duration_ms: 2, detail: 'Same delivery as ctb_0; not processed again.' }] },
  '/events/cte_1': { ...event, batch: { batch_id: 'ctb_1', received_at: now, auth_method: 'header_token', status: 'partial', lines: 7, provider: 'cloudflare', raw_expires_at: now },
    raw_line: '{"RayID":"a3","ClientIP":"203.0.113.9"}', raw_status: 'available' },
  '/alerts': { rules: { repeated_403: 'AI crawler receives repeated 403 responses' }, thresholds: { repeated_403: 5 }, alerts: [{ alert_id: 'cta_1', rule: 'repeated_403', subject: 'GPTBot', severity: 'critical',
    title: 'GPTBot received 6 × 403 in the last 24 hours (IP-verified requests)', detail: { action: 'Check WAF rules.' }, evidence: ['cte_1'], status: 'open', first_seen: now, last_seen: now,
    occurrences: 2, acknowledged_by: null, acknowledged_at: null, resolved_at: null, resolution: null }] },
  '/urls/detail': { url_key: 'acmeshoes.in/', never_crawled: false, history: [{ day: now.slice(0, 10), bot: 'GPTBot', n: 2, max_status: 200, min_status: 200 }],
    crawlers: [{ bot: 'GPTBot', operator: 'OpenAI', requests: 2, first_seen: now, last_seen: now, days: 1, failures: 0, bytes: 10000, verified: 1, unverified: 1, unverifiable: 0, requests_per_day: 0.07, statuses: { '200': 2 } }],
    status_changes: [{ at: now, from: null, to: 200, bot: 'GPTBot', event_id: 'cte_1' }], recent_events: [event] },
};

const { get, post } = vi.hoisted(() => ({
  get: vi.fn(async (_path: string, _q?: unknown): Promise<unknown> => ({})),
  post: vi.fn(async (_path: string, _b?: unknown): Promise<unknown> => ({})),
}));
get.mockImplementation(async (path: string) => responses[path.replace('/projects/prj_1/crawler-telemetry', '')] ?? {});
vi.mock('@/stores/projectStore', () => ({ useActiveProject: () => ({ project, isLoading: false }) }));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return { ...actual, api: { ...actual.api, get, post } };
});

import { CrawlerTelemetryPage } from './CrawlerTelemetryPage';

function renderAt(q: string) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[`/geo/ai-crawlers?${q}`]}><CrawlerTelemetryPage /></MemoryRouter>
    </QueryClientProvider>,
  );
}

test('dashboard separates verified from unverified traffic and lists the nine screens', async () => {
  renderAt('');
  expect(await screen.findByText('Crawler requests')).toBeInTheDocument();
  expect(within(screen.getByRole('navigation', { name: 'Crawler telemetry screens' })).getAllByRole('button')).toHaveLength(9);
  expect(screen.getByText('Verified (IP)')).toBeInTheDocument();
  expect(screen.getByText('1 failed IP check · 1 user agent only')).toBeInTheDocument();
  expect(screen.getByRole('link', { name: 'Download AI crawler telemetry report as PDF' })).toHaveAttribute('href', '/api/v1/projects/prj_1/reports/modules/crawler_telemetry?format=pdf&download=true');
});

test('a figure opens its source event with the raw log line', async () => {
  renderAt('');
  fireEvent.click(await screen.findByRole('button', { name: 'Open source event 1' }));
  const dialog = await screen.findByRole('dialog', { name: 'Source event' });
  expect(await within(dialog).findByText('{"RayID":"a3","ClientIP":"203.0.113.9"}')).toBeInTheDocument();
  expect(within(dialog).getByText('Unverified IP')).toBeInTheDocument();
  expect(within(dialog).getByText(/probably spoofed/)).toBeInTheDocument();
});

test('IP verification shows spoofed IPs and never counts user-agent-only as verified', async () => {
  renderAt('view=verification');
  expect(await screen.findByText('Only IP-verified requests count as verified.')).toBeInTheDocument();
  expect(screen.getByText('IPs that claimed a crawler and failed verification')).toBeInTheDocument();
  expect(screen.getByText('203.0.113.9')).toBeInTheDocument();
  expect(screen.getAllByText('none published').length).toBeGreaterThan(0);
});

test('provider integrations show setup steps, ingestion history and duplicates', async () => {
  renderAt('view=integrations');
  expect(await screen.findByText('not valid JSON')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Setup & history' }));
  expect(await screen.findByText('Destination: https://api/x?header_X-Dristik-Token=…')).toBeInTheDocument();
  expect(await screen.findByText('Same delivery as ctb_0; not processed again.')).toBeInTheDocument();
});

test('creating a source shows its token once', async () => {
  post.mockResolvedValueOnce({ ...((responses['/sources'] as { sources: unknown[] }).sources[0] as object), token: 'ctk_secret', signing_secret: 'cts_sign', notice: 'Copy the token and signing secret now: they are not shown again.' });
  renderAt('view=integrations');
  fireEvent.click(await screen.findByRole('button', { name: 'Create source' }));
  expect(await screen.findByText('ctk_secret')).toBeInTheDocument();
  expect(screen.getByText('cts_sign')).toBeInTheDocument();
  expect(post).toHaveBeenCalledWith('/projects/prj_1/crawler-telemetry/sources', expect.objectContaining({ provider: 'cloudflare' }));
});

test('URL explorer shows who crawled a page, responses and changes', async () => {
  renderAt('view=urls&focus=acmeshoes.in%2F');
  expect(await screen.findByText('Crawlers that accessed it')).toBeInTheDocument();
  expect(screen.getByText('200×2')).toBeInTheDocument();
  expect(screen.getByText('Response changes')).toBeInTheDocument();
});

test('alert manager acknowledges with evidence links', async () => {
  renderAt('view=alerts');
  expect(await screen.findByText(/GPTBot received 6 × 403/)).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Open source event 1' })).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Acknowledge' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/projects/prj_1/crawler-telemetry/alerts/cta_1/acknowledge', {}));
});

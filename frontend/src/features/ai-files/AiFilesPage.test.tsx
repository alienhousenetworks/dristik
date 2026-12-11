import { fireEvent, render, screen, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';

const project = { project_id: 'prj_1', name: 'Acme', primary_domain: 'acmecrm.io', markets: [], competitors: [], domains: [] };
const now = new Date().toISOString();
const crawlers = [
  { token: 'GPTBot', operator: 'OpenAI', purpose: 'training', purpose_label: 'Model training', effect: 'Training.', note: null },
  { token: 'OAI-SearchBot', operator: 'OpenAI', purpose: 'search', purpose_label: 'AI search and citations', effect: 'ChatGPT search.', note: null },
  { token: 'Googlebot', operator: 'Google', purpose: 'search_engine', purpose_label: 'Classic search engine', effect: 'Google Search.', note: null },
];
const meta = {
  crawlers, purposes: {}, statuses: {}, exclusion_reasons: {}, sections: ['Overview', 'Pricing', 'Pages'],
  modes: { inherit: 'Follow the rules for all crawlers', allow: 'Allow', block: 'Block', restrict: 'Allow, except some paths' },
  targets: { cloudflare_worker: { label: 'Cloudflare Worker', kind: 'pull_or_push', summary: 'Worker.' }, github_pr: { label: 'GitHub pull request', kind: 'push', summary: 'PR.' } },
};
const settings = {
  manage_robots: true, manage_llms: true, manage_llms_full: true, max_links: 60, max_full_pages: 40, overrides: {}, extra_urls: [],
  require_separate_approver: false, validation_interval_hours: 24, targets: {}, published_release_id: 'aifr_1', last_validation_at: now,
  last_success_at: now, last_validation_status: 'failed',
};
const checks = {
  robots: { valid: true, issues: [] }, conflicts: [{ code: 'search_blocked_training_allowed', severity: 'warning', message: 'OpenAI: OAI-SearchBot (search) is blocked but GPTBot (training) is allowed.' }],
  llms: { valid: true, issues: [], links: 2, bytes: 300 }, llms_full: { valid: true, issues: [], links: 2, bytes: 3000 },
  llms_full_stats: { pages: 2, skipped_no_text: [], truncated: [], chars: 3000 }, blocking: [],
};
const source = { analysis_id: 'an_1', crawled_pages: 12, sitemap_urls: 3, brand_profile_version: 2, header_source: 'approved_brand_profile', live_robots_found: true, signals: { freshness: 'measured' }, generated_at: now };
const light = (n: number, status: string) => ({
  release_id: `aifr_${n}`, version_no: n, status, hashes: { robots_txt: 'h', llms_txt: 'h', llms_full_txt: 'h' }, checks, source, base_release_id: null, note: null,
  created_by: 'u', created_at: now, approved_by: null, approved_at: null, review_note: null, published_at: status === 'published' || status === 'superseded' ? now : null,
});
const rows = [
  { url: 'https://acmecrm.io/pricing', url_key: 'acmecrm.io/pricing', type: 'pricing', section: 'Pricing', title: 'Pricing', description: 'Plans.', word_count: 600, in_sitemap: true,
    score: { importance: 92, quality: 90, relevance: 50, freshness: 100, lastmod: '2026-11-01', citations: 3, total: 82.1 }, reasons: [], reason_text: [], override: null, optional: false, manual: false, included: true },
  { url: 'https://acmecrm.io/account', url_key: 'acmecrm.io/account', type: 'other', section: 'Pages', title: 'Account', description: '', word_count: 200, in_sitemap: false,
    score: { importance: 30, quality: 40, relevance: null, freshness: null, lastmod: null, citations: 0, total: 30 }, reasons: ['private'], reason_text: ['Account, cart, checkout, admin or login page.'], override: null, optional: false, manual: false, included: false },
];
const release = {
  ...light(2, 'draft'), robots_txt: 'User-agent: *\nDisallow:\n', llms_txt: '# Acme CRM\n\n> CRM.\n\n## Pricing\n- [Pricing](https://acmecrm.io/pricing): Plans.\n',
  llms_full_txt: '# Acme CRM\n', policy: {}, selection: { rows, included: 1, excluded: 1 }, is_published: false,
};
const policyEval = {
  source: 'latest_release', live_robots_txt: null,
  policy: { crawlers: { GPTBot: { mode: 'allow' }, 'OAI-SearchBot': { mode: 'block' }, Googlebot: { mode: 'inherit' } }, custom_agents: [], global_disallow: [], inherit_default_rules: true, sitemaps: [], base: 'User-agent: *\nDisallow:\n' },
  robots_txt: 'User-agent: *\nDisallow:\n\n# BEGIN Dristik AI crawler policy\nUser-agent: OAI-SearchBot\nDisallow: /\n# END Dristik AI crawler policy\n',
  syntax: { valid: true, issues: [], groups: 2, bytes: 100 }, conflicts: checks.conflicts,
  matrix: [
    { token: 'GPTBot', operator: 'OpenAI', purpose: 'training', purpose_label: 'Model training', access: 'allowed', root_allowed: true, matched_rule: null, source: 'own group', blocked_samples: [], blocked_count: 0, sampled: 1, note: null },
    { token: 'OAI-SearchBot', operator: 'OpenAI', purpose: 'search', purpose_label: 'AI search', access: 'blocked', root_allowed: false, matched_rule: 'Disallow: /', source: 'own group', blocked_samples: ['/pricing'], blocked_count: 1, sampled: 1, note: null },
  ],
};
const validation = {
  validation_id: 'v1', expected_release_id: 'aifr_1', detected_release_id: null, status: 'failed', drift: true, trigger: 'scheduled', actor: 'system', created_at: now,
  results: { status: 'failed', drift: true, base_url: 'https://acmecrm.io', sitemap: { files: [], urls: 3, truncated: false },
    files: { robots_txt: { file: 'robots.txt', url: 'https://acmecrm.io/robots.txt', status: 200, error: null, final_url: '', content_type: 'text/plain', bytes: 120, detected: null, expected: { release_id: 'aifr_1', version_no: 1 }, managed: true, served_by_dristik: null } },
    checks: [{ code: 'release', label: 'robots.txt is the published release', status: 'fail', detail: 'Live file does not match any Dristik release (v1 is published).', file: 'robots.txt', data: null },
      { code: 'llms_links', label: 'Pages in llms.txt resolve', status: 'fail', detail: '1 of 2 checked link(s) broken.', file: 'llms.txt', data: [{ url: 'https://acmecrm.io/gone', status: 404 }] }] },
};
const responses: Record<string, unknown> = {
  '/meta': meta, '/settings': settings,
  '/overview': { settings, published: light(1, 'published'), latest: light(2, 'draft'), pending_review: 1, approved_unpublished: 0, releases: 2,
    last_validation: { validation_id: 'v1', status: 'failed', drift: true, created_at: now, detected_release_id: null, expected_release_id: 'aifr_1', trigger: 'scheduled' },
    live_files: { robots_txt: { status: 200, detected: null, managed: true, url: 'https://acmecrm.io/robots.txt' } }, deployments: [] },
  '/releases': { releases: [light(2, 'draft'), light(1, 'published')], published_release_id: 'aifr_1' },
  '/releases/aifr_2': release,
  '/releases/aifr_1/diff/aifr_2': { from: { release_id: 'aifr_1', version_no: 1 }, to: { release_id: 'aifr_2', version_no: 2 },
    files: { 'robots.txt': { diff: '--- a\n+++ b\n-User-agent: GPTBot\n+User-agent: OAI-SearchBot', added: 1, removed: 1 } },
    policy_changes: [{ token: 'GPTBot', from: 'block', to: 'allow' }], pages_added: ['acmecrm.io/pricing'], pages_removed: [] },
  '/policy': policyEval,
  '/validations': { validations: [validation] },
  '/deployments': { deployments: [{ deploy_id: 'd1', release_id: 'aifr_1', action: 'publish', target: 'github_pr', status: 'pr_opened', detail: { pr_url: 'https://github.com/acme/site/pull/9', pr_number: 9 }, actor: 'u', created_at: now }], keys: [] },
  '/integrations': { integrations: [] },
  '/deploy/cloudflare_worker/instructions': { target: 'cloudflare_worker', label: 'Cloudflare Worker', kind: 'pull_or_push', summary: '', filename: 'worker.js', language: 'javascript',
    code: 'const API = "https://api";', steps: ['Add routes for example.com/robots.txt'], notes: ['Rollback takes effect within five minutes.'] },
};

const { get, post } = vi.hoisted(() => ({
  get: vi.fn(async (_path: string, _q?: unknown): Promise<unknown> => ({})),
  post: vi.fn(async (_path: string, _b?: unknown): Promise<unknown> => ({})),
}));
get.mockImplementation(async (path: string) => responses[path.replace('/projects/prj_1/ai-files', '')] ?? {});
post.mockImplementation(async () => policyEval);
vi.mock('@/stores/projectStore', () => ({ useActiveProject: () => ({ project, isLoading: false }) }));
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return { ...actual, api: { ...actual.api, get, post } };
});

import { AiFilesPage } from './AiFilesPage';

function renderAt(q: string) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[`/geo/ai-files?${q}`]}><AiFilesPage /></MemoryRouter>
    </QueryClientProvider>,
  );
}

test('overview lists the nine screens, drift and the next step', async () => {
  renderAt('');
  expect(await screen.findByText('No (drift)')).toBeInTheDocument();
  expect(screen.getByRole('link', { name: 'Download AI files report as PDF' })).toBeInTheDocument();
  const nav = screen.getByRole('navigation', { name: 'AI files screens' });
  expect(within(nav).getAllByRole('button')).toHaveLength(9);
  expect(screen.getByText('1 release(s) waiting for review.')).toBeInTheDocument();
  expect(screen.getByText('Not from Dristik')).toBeInTheDocument();
});

test('generator shows ranked pages with reasons and lets the customer override', async () => {
  renderAt('view=generator&focus=aifr_2');
  expect(await screen.findByText('Account, cart, checkout, admin or login page.')).toBeInTheDocument();
  expect(screen.getByText('3 AI citation(s)')).toBeInTheDocument();
  fireEvent.change(screen.getByRole('combobox', { name: 'Include acmecrm.io/account' }), { target: { value: 'yes' } });
  expect(screen.getByText('Unsaved review changes.')).toBeInTheDocument();
});

test('preview shows the llms.txt with its checks', async () => {
  renderAt('view=preview&focus=aifr_2');
  expect(await screen.findByLabelText('llms.txt content')).toHaveTextContent('- [Pricing](https://acmecrm.io/pricing): Plans.');
  fireEvent.click(screen.getByRole('button', { name: 'robots.txt' }));
  expect(screen.getByLabelText('robots.txt content')).toHaveTextContent('User-agent: *');
});

test('policy editor previews the final file, conflicts and applies presets', async () => {
  renderAt('view=policy');
  expect(await screen.findByLabelText('robots.txt preview')).toHaveTextContent('User-agent: OAI-SearchBot');
  expect(screen.getByText(/OAI-SearchBot \(search\) is blocked but GPTBot \(training\) is allowed/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Allow AI search, block training' }));
  expect(screen.getByRole('combobox', { name: 'Policy for GPTBot' })).toHaveValue('block');
  expect(screen.getByRole('combobox', { name: 'Policy for OAI-SearchBot' })).toHaveValue('allow');
});

test('permission matrix separates search from training', async () => {
  renderAt('view=matrix');
  expect(await screen.findByText('By operator and purpose')).toBeInTheDocument();
  expect(screen.getAllByText('Blocked').length).toBeGreaterThan(0);
  expect(screen.getByText('1 of 1: /pricing')).toBeInTheDocument();
});

test('validation history explains what failed', async () => {
  renderAt('view=validation');
  expect(await screen.findByText(/does not match any Dristik release/)).toBeInTheDocument();
  expect(screen.getByText('acmecrm.io/gone (HTTP 404)')).toBeInTheDocument();
});

test('diff, releases and deployment screens render', async () => {
  const d = renderAt('view=diff');
  expect(await screen.findByText('block → allow', { exact: false })).toBeInTheDocument();
  d.unmount();
  const r = renderAt('view=rollback');
  expect(await screen.findByRole('button', { name: 'Approve' })).toBeInTheDocument();
  r.unmount();
  renderAt('view=deploy');
  expect(await screen.findByText('PR #9')).toBeInTheDocument();
  expect(screen.getByText('Add routes for acmecrm.io/robots.txt')).toBeInTheDocument();
});

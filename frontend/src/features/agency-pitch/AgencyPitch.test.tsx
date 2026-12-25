import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { vi } from 'vitest';

const now = new Date().toISOString();
const later = new Date(Date.now() + 5 * 86400000).toISOString();
const branding = { agency_name: 'Bright Agency', logo_url: '', primary_color: '#123456', accent_color: '#F59E0B', contact_name: 'Sam', contact_email: 'hi@bright.example',
  contact_phone: '', website: '', footer_text: 'Confidential', hide_platform_branding: true };
const quotaLabels = { max_prompts: 'Prompts', max_engines: 'AI engines', max_pages: 'Pages per analysis', crawl_budget: 'Crawl budget (pages)', max_reports: 'Reports',
  max_concurrent_jobs: 'Concurrent jobs', max_ai_answers: 'AI answers (all runs)', retention_days: 'Data retention after expiry (days)' };
const caps = { max_prompts: 25, max_engines: 4, max_pages: 50, crawl_budget: 250, max_reports: 5, max_concurrent_jobs: 2, max_ai_answers: 750, retention_days: 30, max_active_pitches: 10 };
const capabilities = [
  ['ai_visibility', 'AI Visibility', []], ['competitor_visibility', 'Competitor Visibility', ['ai_visibility']], ['seo_audit', 'SEO Audit', []], ['geo_audit', 'GEO Audit', []],
  ['website_intelligence', 'Website Intelligence', []], ['citation_opportunities', 'Citation Opportunities', []], ['ai_readiness', 'AI Readiness', []],
  ['content_opportunities', 'Content Opportunities', ['ai_visibility']],
].map(([key, label, requires]) => ({ key, label, summary: `${label} summary`, requires, uses_audit: false }));
const summary = { pitch_id: 'pit_1', project_id: 'prj_9', prospect_name: 'Northwind CRM', website: 'northwind-crm.io', contact_name: '', contact_email: '', notes: '',
  status: 'ACTIVE', capabilities: ['ai_visibility', 'competitor_visibility', 'seo_audit'], engines: ['chatgpt'], prompts: ['best crm for small teams'], competitors: ['rival.com'],
  quotas: { max_prompts: 5, max_engines: 2, max_pages: 20, crawl_budget: 40, max_reports: 2, max_concurrent_jobs: 2, max_ai_answers: 100, retention_days: 30 }, analysis_ids: [],
  created_by: 'owner@x.io', created_at: now, expires_at: later, expired_at: null, purge_after: null, purged_at: null, converted_at: null, days_left: 5,
  usage_summary: { cost_usd: 0.2, pages: 0, reports: 1, running_jobs: 0 } };
const sections = [
  { key: 'ai_visibility', title: 'AI Visibility', evidence_class: 'MEASURED', reason: '', kpis: [{ label: 'Answers mentioning the brand', value: 25, unit: '%', evidence_class: 'MEASURED', basis: '' }],
    tables: [{ title: 'By AI engine', columns: ['Engine', 'Answers'], rows: [['Chatgpt', 4]] }], findings: [], method: '4 live answers', as_of: now },
  { key: 'seo_audit', title: 'SEO Audit', evidence_class: 'NOT_MEASURED', reason: 'The website audit has not completed.', kpis: [], tables: [], findings: [], method: '', as_of: null },
];
const legend = { MEASURED: 'Measured — observed directly.', DERIVED: 'Derived — calculated.', ESTIMATED: 'Estimated — modelled.', NOT_MEASURED: 'Not available — not run.' };
const detail = {
  ...summary, capability_labels: { ai_visibility: 'AI Visibility', competitor_visibility: 'Competitor Visibility', seo_audit: 'SEO Audit' },
  usage: { quotas: [
    { key: 'max_prompts', label: 'Prompts', limit: 5, used: 1, kind: 'consumable', pct: 20 },
    { key: 'max_pages', label: 'Pages per analysis', limit: 20, used: null, kind: 'setting' },
    { key: 'max_ai_answers', label: 'AI answers (all runs)', limit: 100, used: 95, kind: 'consumable', pct: 95 },
  ], used: { ai_answers: 4 }, by_kind: {}, cost_note: 'Estimated at $0.050 per AI answer.' },
  jobs: [{ job_id: 'job_1', capability: 'ai_visibility', status: 'succeeded', params: {}, result: { answers: 4, mentioned: 1, cited: 0 }, error: null, est_cost_usd: 0.2, pages: 0,
    created_by: 'owner', created_at: now, started_at: now, finished_at: now }],
  reports: [{ report_id: 'rep_1', title: 'Pitch report', prospect_name: 'Northwind CRM', branding, expires_at: later, revoked_at: null, revoked_reason: null, views: 3,
    last_viewed_at: now, created_by: 'owner', created_at: now, link_active: true }],
  events: [{ action: 'pitch.created', actor: 'owner@x.io', at: now, detail: {} }], conversion: null,
};
const overview = { agency: { mode: 'AGENCY', caps }, branding, active: 1, expiring_soon: [], running_jobs: 0, estimated_cost_usd: 0.2, report_views: 3,
  conversion: { by_status: { ACTIVE: 1 }, pitches: 1, converted: 0, conversion_rate: null, deal_value: {}, note: '' }, recent: [summary],
  catalog: { capabilities, quota_labels: quotaLabels, platform_max: { ...caps, max_pages: 200 }, default_caps: caps, duration_days: 7, cost_per_answer_usd: 0.05, cost_per_page_usd: 0.01 },
  engines: [{ id: 'chatgpt', name: 'ChatGPT', configured: true }, { id: 'claude', name: 'Claude', configured: false }] };

let current: Record<string, unknown> = {};
function responses(path: string): unknown {
  if (path === '/agency/overview') return current.overview ?? overview;
  if (path === '/agency/pitches') return [summary];
  if (path === '/agency/pitches/pit_1') return current.detail ?? detail;
  if (path === '/agency/branding') return { branding, saved: {} };
  if (path === '/agency/conversions') return { by_status: { CONVERTED: 1, EXPIRED: 1 }, pitches: 2, converted: 1, conversion_rate: 50, deal_value: { USD: 4500 }, note: 'Finished pitches only.',
    conversions: [{ pitch_id: 'pit_0', prospect_name: 'Old Co', website: 'old.co', plan: 'Retainer', deal_value: 4500, currency: 'USD', notes: '', kept: {}, converted_by: 'owner', at: now, days_to_convert: 4 }] };
  if (path === '/agency/pitches/pit_1/report-preview') return { sections, branding, legend };
  if (path === '/agency/pitches/pit_1/reports/rep_1') return { ...detail.reports[0], sections, legend, token: 'tok_abc' };
  if (path.startsWith('/public/pitch-reports/')) {
    if (current.publicError) throw current.publicError;
    return { title: 'Pitch report', prospect_name: 'Northwind CRM', branding, sections, legend, generated_at: now, expires_at: later };
  }
  return undefined;
}

const { get, post, put, del } = vi.hoisted(() => ({
  get: vi.fn(async (_p: string, _q?: unknown): Promise<unknown> => ({})),
  post: vi.fn(async (_p: string, _b?: unknown): Promise<unknown> => ({})),
  put: vi.fn(async (_p: string, _b?: unknown): Promise<unknown> => ({})),
  del: vi.fn(async (_p: string): Promise<unknown> => ({})),
}));
get.mockImplementation(async (path: string) => responses(path) ?? {});
vi.mock('@/api/client', async (orig) => {
  const actual = await orig<typeof import('@/api/client')>();
  return { ...actual, api: { ...actual.api, get, post, put, delete: del } };
});

import { ApiError } from '@/api/client';
import { AgencyPitchPage } from './AgencyPitchPage';
import { PublicPitchReportPage } from './PublicPitchReportPage';

const apiErr = (message: string, status = 422) => new ApiError({ status, endpoint: 'x', detail: message, requestId: null, rawBody: { detail: { message } } });

function renderAt(url: string) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={[url]}>
        <Routes>
          <Route path="/agency/pitches" element={<AgencyPitchPage />} />
          <Route path="/r/pitch/:token" element={<PublicPitchReportPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => { current = {}; post.mockReset(); post.mockImplementation(async () => ({})); put.mockReset(); put.mockImplementation(async () => ({})); });

test('agency dashboard has seven screens and shows pitches and totals', async () => {
  renderAt('/agency/pitches');
  const nav = screen.getByRole('navigation', { name: 'Agency screens' });
  expect(within(nav).getAllByRole('button')).toHaveLength(7);
  expect(await screen.findByText('Northwind CRM')).toBeInTheDocument();
  expect(screen.getAllByText('$0.20')).toHaveLength(2); // total tile and the pitch row
  expect(screen.getByText('Report views')).toBeInTheDocument();
});

test('standard organisations are told to enable agency mode', async () => {
  current.overview = { ...overview, agency: { mode: 'STANDARD', caps } };
  renderAt('/agency/pitches?view=create');
  expect(await screen.findByText(/STANDARD mode/)).toBeInTheDocument();
  expect(screen.getByText('Create pitch workspace')).toBeDisabled();
});

test('creating a pitch posts prospect, analyses, engines, prompts and limits; errors are shown', async () => {
  post.mockImplementationOnce(async () => { throw apiErr('Pages per analysis cannot exceed your agency limit of 50.'); });
  renderAt('/agency/pitches?view=create');
  fireEvent.change(await screen.findByLabelText('Company name'), { target: { value: 'Northwind CRM' } });
  fireEvent.change(screen.getByLabelText('Website'), { target: { value: 'northwind-crm.io' } });
  fireEvent.click(screen.getByLabelText('ChatGPT'));
  fireEvent.change(screen.getByLabelText('Buyer prompts'), { target: { value: 'best crm\ncrm with email sync\n' } });
  fireEvent.change(screen.getByLabelText('Pages per analysis'), { target: { value: '20' } });
  expect(screen.getByText(/2 prompts × 1 engines = 2 AI answers/)).toBeInTheDocument();
  expect(screen.getByText(/not connected/)).toBeInTheDocument();
  fireEvent.click(screen.getByText('Create pitch workspace'));
  expect(await screen.findByText('Pages per analysis cannot exceed your agency limit of 50.')).toBeInTheDocument();
  expect(post).toHaveBeenCalledWith('/agency/pitches', expect.objectContaining({
    prospect_name: 'Northwind CRM', website: 'northwind-crm.io', engines: ['chatgpt'], prompts: ['best crm', 'crm with email sync'],
    capabilities: ['ai_visibility', 'competitor_visibility', 'seo_audit'], quotas: { max_pages: 20 },
  }));
});

test('prospect manager runs permitted analyses and shows execution', async () => {
  renderAt('/agency/pitches?view=prospects&pitch=pit_1');
  expect(await screen.findByText('4 answers · mentioned in 1 · cited in 0')).toBeInTheDocument();
  expect(screen.queryByText(/Per-page AI readiness/)).not.toBeInTheDocument(); // not permitted
  const row = screen.getByText(/Website audit/).closest('tr')!;
  fireEvent.change(within(row).getByRole('spinbutton'), { target: { value: '15' } });
  fireEvent.click(within(row).getByText('Run'));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/agency/pitches/pit_1/jobs', { kind: 'audit', pages: 15 }));
});

test('usage screen shows consumed limits in units and says cost is an estimate', async () => {
  renderAt('/agency/pitches?view=usage&pitch=pit_1');
  expect(await screen.findByText('AI answers (all runs)')).toBeInTheDocument();
  expect(screen.getByRole('progressbar', { name: 'AI answers (all runs) used' })).toHaveAttribute('aria-valuenow', '95');
  expect(screen.getByText(/Estimated at \$0.050 per AI answer/)).toBeInTheDocument();
});

test('report sharing shows the link, evidence classes, and revokes', async () => {
  renderAt('/agency/pitches?view=sharing&pitch=pit_1');
  fireEvent.click(await screen.findByText('Pitch report'));
  expect(await screen.findByDisplayValue(/\/r\/pitch\/tok_abc$/)).toBeInTheDocument();
  expect(screen.getAllByText('Not available').length).toBeGreaterThan(0);
  expect(screen.getAllByText('Measured').length).toBeGreaterThan(0);
  fireEvent.click(screen.getByText('Revoke'));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/agency/pitches/pit_1/reports/rep_1/revoke', {}));
});

test('white-label settings save branding', async () => {
  renderAt('/agency/pitches?view=white-label');
  fireEvent.change(await screen.findByLabelText('Primary colour'), { target: { value: '#0F766E' } });
  fireEvent.click(screen.getByText('Save branding'));
  await waitFor(() => expect(put).toHaveBeenCalledWith('/agency/branding', { branding: expect.objectContaining({ primary_color: '#0F766E', agency_name: 'Bright Agency' }) }));
});

test('conversion tracking converts a prospect with deal details', async () => {
  renderAt('/agency/pitches?view=conversions&pitch=pit_1');
  expect(await screen.findByText('50%')).toBeInTheDocument();
  expect(screen.getByText('Old Co')).toBeInTheDocument();
  fireEvent.change(await screen.findByLabelText('Plan'), { target: { value: 'Growth retainer' } });
  fireEvent.change(screen.getByLabelText('Deal value'), { target: { value: '4500' } });
  fireEvent.click(screen.getByText('Convert to customer'));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/agency/pitches/pit_1/convert',
    { plan: 'Growth retainer', deal_value: 4500, currency: 'USD', notes: '', project_name: undefined }));
});

test('public report shows branded snapshot; expired links explain why', async () => {
  const { unmount } = renderAt('/r/pitch/tok_abc');
  expect(await screen.findByText('Pitch report')).toBeInTheDocument();
  expect(screen.getByText(/by Bright Agency/)).toBeInTheDocument();
  expect(screen.getByText('Download PDF')).toHaveAttribute('href', '/api/v1/public/pitch-reports/tok_abc/pdf');
  expect(screen.getByText('Confidential')).toBeInTheDocument();
  unmount();
  current.publicError = apiErr('This report link has expired.', 410);
  renderAt('/r/pitch/tok_old');
  expect(await screen.findByText('This report link is no longer available')).toBeInTheDocument();
  expect(screen.getByRole('alert')).toHaveTextContent('This report link has expired.');
});

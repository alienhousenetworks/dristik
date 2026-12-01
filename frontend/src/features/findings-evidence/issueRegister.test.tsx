import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';
import { CategoryRegisterPanel } from './issueRegister';

const payload = {
  analysis_id: 'aud_1',
  domain: 'example.com',
  pillar: null,
  tiers: [],
  summary: {
    tier_counts: { ALL: { CRITICAL: 0, HIGH: 1, MEDIUM: 1, LOW: 0, MINOR: 0 }, SEO: { CRITICAL: 0, HIGH: 1, MEDIUM: 0, LOW: 0, MINOR: 0 } },
    passed: { ALL: 1, SEO: 1 },
    not_tested: { ALL: 0, SEO: 0 },
    hypotheses: { ALL: 1, SEO: 0, CRO: 1 },
    pillar_names: { SEO: 'Technical & On-Page SEO', GEO: 'GEO', AEO: 'AEO', CRO: 'Conversion & Experience' },
  },
  filters: { templates: [], sources: [] },
  total: 3,
  offset: 0,
  limit: 500,
  issues: [
    {
      iid: 'SEO-01', key: 'finding:F-META', pillar: 'SEO', pillars: [], tier: 'HIGH', tier_label: 'High', triage: 'broken',
      title: 'Meta description missing on 1 page', observed: '', expected: '', fix: '', analysis: '', analysis_is_ai: false,
      source: 'Confirmed finding', source_refs: [], instances: [], instance_total: 0, url_count: 1, templates: {},
      finding_ref: '', is_finding: true, confidence: 0.85,
    },
    {
      iid: 'SEO-R001', key: 'meta:too_long_titles', pillar: 'SEO', pillars: [], tier: 'LOW', tier_label: 'Low', triage: 'risk',
      title: 'Title longer than 60 characters', observed: '3 titles too long.', expected: '30–60 characters.', fix: 'Shorten it.',
      analysis: 'Google truncates the brand suffix.', analysis_is_ai: true, source: 'Metadata audit', source_refs: ['meta_rollup.too_long_titles'],
      instances: [{ path: '/', detail: '“Very long title” · 98 chars · 786px', selector: '' }], instance_total: 3, url_count: 3,
      templates: { Homepage: 1 }, finding_ref: 'SEO-01', is_finding: false, confidence: null,
    },
    {
      iid: 'CRO-R001', key: 'wcag:1.4.3', pillar: 'CRO', pillars: [], tier: 'MEDIUM', tier_label: 'Medium', triage: 'risk',
      title: 'WCAG 1.4.3 Contrast', observed: '', expected: '', fix: '', analysis: '', analysis_is_ai: false,
      source: 'Accessibility scan', source_refs: [], instances: [], instance_total: 0, url_count: 1, templates: {},
      finding_ref: '', is_finding: false, confidence: null,
    },
  ],
  passed: [{ pillar: 'SEO', name: 'Organization schema present', source: 'Scoring check', observed: '' }],
  not_tested: [],
  hypotheses: [
    {
      hid: 'HYP-01', statement: 'Shipping fees drive checkout abandonment', pillar: 'CRO', source: 'Exploratory analysis',
      supporting: ['Shipping cost appears only at the last step.'], contradicting: [], evidence_ids: ['EV_9'], confidence: 0.45,
      confidence_label: '', why_unverified: ['Reported by a single detector.'], validate_with: ['GA4 funnel drop-off at shipping.'],
      analysis: '', source_ref: 'H-1',
    },
  ],
  business_context: [],
  recon: [],
  coverage: {},
  answer_quality: [],
  growth_opportunities: [],
};

vi.mock('@/api/client', () => ({
  API_BASE: '/api/v1',
  api: { get: vi.fn(() => Promise.resolve(payload)) },
}));

function renderPanel(pillar: 'SEO' | 'CRO', sectionId: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <CategoryRegisterPanel auditId="aud_1" pillar={pillar} sectionId={sectionId} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('CategoryRegisterPanel', () => {
  it('shows only the issues that belong to the section, with evidence and per-URL detail', async () => {
    renderPanel('SEO', 'on-page');
    expect(await screen.findByText('Title longer than 60 characters')).toBeInTheDocument();
    expect(screen.queryByText('WCAG 1.4.3 Contrast')).not.toBeInTheDocument();
    expect(screen.queryByText('Meta description missing on 1 page')).not.toBeInTheDocument();
    fireEvent.click(screen.getByText('Title longer than 60 characters'));
    expect(screen.getByText('Adds detail to SEO-01')).toBeInTheDocument();
    expect(screen.getByText('Google truncates the brand suffix.')).toBeInTheDocument();
    expect(screen.getByText('AI analysis')).toBeInTheDocument();
    expect(screen.getByText('“Very long title” · 98 chars · 786px')).toBeInTheDocument();
    expect(screen.getByText('Show all 3 affected rows')).toBeInTheDocument();
  });

  it('keeps hypotheses in their own block with why-unverified and validation steps', async () => {
    renderPanel('CRO', 'experiments');
    expect(await screen.findByText('Shipping fees drive checkout abandonment')).toBeInTheDocument();
    expect(screen.getByText('Why it remains unverified')).toBeInTheDocument();
    expect(screen.getByText('GA4 funnel drop-off at shipping.')).toBeInTheDocument();
    expect(screen.queryByText('WCAG 1.4.3 Contrast')).not.toBeInTheDocument();
  });

  it('renders nothing for a section without register data', () => {
    const { container } = renderPanel('SEO', 'history');
    expect(container).toBeEmptyDOMElement();
  });
});

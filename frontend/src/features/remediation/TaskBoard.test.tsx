import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { vi } from 'vitest';
import { TaskBoard } from './TaskBoard';
import {
  croStage,
  domainVariants,
  fromSeo,
  geoStage,
  groupByStage,
  patchStage,
  seoStage,
  fromCro,
} from './taskBoardModel';

// ------------------------------------------------------------------ model

describe('task board stage mapping', () => {
  it('keeps deployed work out of Verified until verification passes', () => {
    expect(croStage({ task_id: 'a', title: 't', status: 'deployed', approval_status: 'approved' })).toBe('deployed');
    expect(croStage({ task_id: 'a', title: 't', status: 'awaiting_verification', approval_status: 'approved' })).toBe('deployed');
    expect(croStage({ task_id: 'a', title: 't', status: 'verified', approval_status: 'approved', verification_status: 'verified' })).toBe('verified');
    expect(geoStage({ task_id: 'g', title: 't', status: 'deployed', approval_status: 'approved' })).toBe('deployed');
    expect(geoStage({ task_id: 'g', title: 't', status: 'verified', approval_status: 'approved' })).toBe('verified');
    expect(patchStage({ patch_id: 'p', approval_status: 'APPLIED' })).toBe('deployed');
  });

  it('puts unapproved work in To approve and failures in Needs attention', () => {
    expect(croStage({ task_id: 'a', title: 't', status: 'backlog', approval_status: 'pending' })).toBe('approve');
    expect(croStage({ task_id: 'a', title: 't', status: 'deployed', verification_status: 'regression_detected' })).toBe('attention');
    expect(geoStage({ task_id: 'g', title: 't', status: 'open', approval_status: 'pending' })).toBe('approve');
    expect(geoStage({ task_id: 'g', title: 't', status: 'failed_verification', approval_status: 'approved' })).toBe('attention');
    expect(seoStage({ task_id: 'REM_1', status: 'STILL_OPEN', approval_status: 'APPROVED' })).toBe('attention');
    expect(seoStage({ task_id: 'REM_1', status: 'VERIFIED_FIXED', approval_status: 'APPROVED' })).toBe('verified');
    expect(seoStage({ task_id: 'REM_1' })).toBe('approve');
    expect(patchStage({ patch_id: 'p', approval_status: 'ROLLED_BACK' })).toBe('attention');
  });

  it('marks bundle-only SEO tasks as not yet saved and recovers the finding id', () => {
    const t = fromSeo({ task_id: 'REM_f9', problem: 'Missing title' }, 'an_1');
    expect(t.persisted).toBe(false);
    expect(t.findingId).toBe('f9');
    expect(fromSeo({ task_id: 'REM_f9', approval_status: 'APPROVED' }, 'an_1').persisted).toBe(true);
  });

  it('sorts each column by priority', () => {
    const cols = groupByStage([
      fromCro({ task_id: 'b', title: 'Low', priority: 'P3', status: 'backlog' }, 'c1'),
      fromCro({ task_id: 'a', title: 'Urgent', priority: 'P0', status: 'backlog' }, 'c1'),
    ]);
    expect(cols.approve.map((t) => t.title)).toEqual(['Urgent', 'Low']);
  });

  it('queries both bare and www domain variants', () => {
    expect(domainVariants('https://www.Example.com/path')).toEqual(['example.com', 'www.example.com']);
    expect(domainVariants(null)).toEqual([]);
  });
});

// ------------------------------------------------------------------ component

const get = vi.fn();
const post = vi.fn();
const patch = vi.fn();

vi.mock('@/api/client', () => ({
  API_BASE: '/api/v1',
  ApiError: class extends Error {},
  api: {
    get: (...a: unknown[]) => get(...a),
    post: (...a: unknown[]) => post(...a),
    patch: (...a: unknown[]) => patch(...a),
  },
}));

function setup() {
  get.mockImplementation((path: string, query?: Record<string, unknown>) => {
    if (path === '/cro/audits') return Promise.resolve({ items: query?.domain === 'shop.example' ? [{ audit_id: 'cro_1' }] : [] });
    if (path === '/geo/audits') return Promise.resolve({ audits: [] });
    if (path === '/cro/remediation/tasks') {
      return Promise.resolve({
        items: [
          { task_id: 'CRO-TASK-1', title: 'Rename vague CTA on pricing', status: 'backlog', approval_status: 'pending', priority: 'P0', affected_urls: ['https://shop.example/pricing'] },
          { task_id: 'CRO-TASK-2', title: 'Add returns policy near checkout button', status: 'deployed', approval_status: 'approved', priority: 'P1', deployment_ref: 'rel-7' },
        ],
      });
    }
    if (path === '/seo/audits/an_1/tasks') return Promise.resolve({ tasks: [{ task_id: 'REM_f9', finding_id: 'f9', problem: 'Missing title tag', priority: 'P1' }] });
    if (path.startsWith('/cro/remediation/tasks/')) return Promise.resolve({ task: {}, verifications: [] });
    return Promise.resolve({});
  });
  post.mockResolvedValue({});
  patch.mockResolvedValue({});
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const onOpenPatch = vi.fn();
  render(
    <QueryClientProvider client={qc}>
      <TaskBoard
        auditId="an_1"
        domain="shop.example"
        patches={[{ patch_id: 'P-1', title: 'Add canonical tag', approval_status: 'PENDING_APPROVAL', target_url: 'https://shop.example/' }]}
        onOpenPatch={onOpenPatch}
      />
    </QueryClientProvider>,
  );
  return { onOpenPatch };
}

function column(label: string) {
  return screen.getByText(label, { selector: 'span' }).closest('div.flex.min-h-\\[200px\\]') as HTMLElement;
}

describe('TaskBoard', () => {
  beforeEach(() => {
    get.mockReset();
    post.mockReset();
    patch.mockReset();
  });

  it('shows site, SEO and CRO work in the right columns', async () => {
    setup();
    expect(await screen.findByText('Rename vague CTA on pricing')).toBeInTheDocument();
    expect(within(column('To approve')).getByText('Rename vague CTA on pricing')).toBeInTheDocument();
    expect(within(column('To approve')).getByText('Missing title tag')).toBeInTheDocument();
    expect(within(column('To approve')).getByText('Add canonical tag')).toBeInTheDocument();
    expect(within(column('Deployed, not yet checked')).getByText('Add returns policy near checkout button')).toBeInTheDocument();
    expect(screen.getByText(/GEO: 0 \(no GEO audit for shop\.example\)/)).toBeInTheDocument();
  });

  it('approves a CRO task through the CRO endpoint', async () => {
    setup();
    fireEvent.click(await screen.findByText('Rename vague CTA on pricing'));
    fireEvent.click(await screen.findByRole('button', { name: 'Approve fix' }));
    await waitFor(() => expect(post).toHaveBeenCalledWith('/cro/remediation/tasks/CRO-TASK-1/approve', {}));
  });

  it('creates an SEO task when approving one that exists only in the audit', async () => {
    setup();
    fireEvent.click(await screen.findByText('Missing title tag'));
    fireEvent.click(await screen.findByRole('button', { name: 'Approve fix' }));
    await waitFor(() => expect(post).toHaveBeenCalledWith('/seo/findings/f9/tasks', { audit_id: 'an_1', priority: 'P1' }));
    expect(patch).not.toHaveBeenCalled();
  });

  it('verifies a deployed CRO task and shows the separate outcomes', async () => {
    setup();
    post.mockImplementation((path: string) =>
      path.endsWith('/verify')
        ? Promise.resolve({ implementation_verified: 'passed', functional_verification: 'passed', analytics_verification: 'unavailable', business_outcome: 'insufficient_data', regressions_detected: [] })
        : Promise.resolve({}),
    );
    fireEvent.click(await screen.findByText('Add returns policy near checkout button'));
    fireEvent.click(await screen.findByRole('button', { name: 'Run check' }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith('/cro/remediation/tasks/CRO-TASK-2/verify', { expected_text_present: undefined, use_live_browser: true }),
    );
    expect(await screen.findByText('insufficient data')).toBeInTheDocument();
    expect(screen.getByText('Change is live')).toBeInTheDocument();
  });

  it('sends site fixes to the patch review instead of duplicating its actions', async () => {
    const { onOpenPatch } = setup();
    fireEvent.click(await screen.findByText('Add canonical tag'));
    fireEvent.click(await screen.findByRole('button', { name: 'Open in patch review' }));
    expect(onOpenPatch).toHaveBeenCalledWith('P-1');
  });
});

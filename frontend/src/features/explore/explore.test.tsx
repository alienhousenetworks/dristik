import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import manifestJson from './capabilities.json';
import { contextValue, extractOptions, initialBody, initialParams, type WorkContext } from './context';
import { buildPath, buildQuery } from './execute';
import { missingRequired } from './SchemaForm';
import { OperationPanel } from './OperationPanel';
import type { CapabilityManifest, Operation } from './types';

const manifest = manifestJson as unknown as CapabilityManifest;

const ctx: WorkContext = { projectId: 'prj_1', domain: 'acme.io', brandName: 'Acme', competitors: ['rival.io'], auditId: 'aud_9' };

const op = (over: Partial<Operation>): Operation => ({
  id: 'GET /x', method: 'GET', path: '/x', tag: 'Analyses', area: 'audit', summary: 'X', description: '',
  params: [], body: null, bodyRequired: false, danger: false, ...over,
});

describe('capability manifest', () => {
  it('covers every operation with a known area and unique id', () => {
    const areas = new Set(manifest.areas.map((a) => a.id));
    const ids = new Set<string>();
    expect(manifest.operations.length).toBeGreaterThan(400);
    for (const o of manifest.operations) {
      expect(areas.has(o.area)).toBe(true);
      expect(ids.has(o.id)).toBe(false);
      ids.add(o.id);
      for (const name of o.path.match(/\{([^}]+)\}/g) ?? []) {
        expect(o.params.some((p) => p.in === 'path' && `{${p.name}}` === name)).toBe(true);
      }
    }
  });

  it('marks every DELETE as needing confirmation', () => {
    for (const o of manifest.operations.filter((x) => x.method === 'DELETE')) expect(o.danger).toBe(true);
  });
});

describe('request building', () => {
  const o = op({
    path: '/projects/{project_id}/items/{item_id}',
    params: [
      { name: 'project_id', in: 'path', required: true, description: '', schema: { type: 'string' } },
      { name: 'item_id', in: 'path', required: true, description: '', schema: { type: 'string' } },
      { name: 'limit', in: 'query', required: false, description: '', schema: { type: 'integer' } },
      { name: 'q', in: 'query', required: false, description: '', schema: { type: 'string' } },
    ],
  });

  it('encodes path values and skips empty query values', () => {
    expect(buildPath(o, { project_id: 'prj_1', item_id: 'a/b c' })).toBe('/projects/prj_1/items/a%2Fb%20c');
    expect(buildQuery(o, { limit: 5, q: '' })).toBe('?limit=5');
  });

  it('refuses to build a path with a missing value', () => {
    expect(() => buildPath(o, { project_id: 'prj_1' })).toThrow(/item_id/);
  });

  it('fills ids from the current project and audit', () => {
    expect(initialParams(o, ctx)).toEqual({ project_id: 'prj_1' });
    expect(missingRequired(o, initialParams(o, ctx), undefined)).toEqual(['Item id']);
  });
});

describe('work context', () => {
  it('treats audit_id as an audit run only for audit areas', () => {
    expect(contextValue('audit_id', op({ tag: 'Analyses' }), ctx)).toBe('aud_9');
    expect(contextValue('audit_id', op({ tag: 'CRO Enterprise Intelligence' }), ctx)).toBeUndefined();
  });

  it('prefills body fields it knows and schema defaults', () => {
    const body = initialBody(
      { type: 'object', properties: { website_url: { type: 'string' }, competitors: { type: 'array', items: { type: 'string' } }, depth: { type: 'integer', default: 2 }, note: { type: 'string' } } },
      op({}),
      ctx,
    );
    expect(body).toEqual({ website_url: 'https://acme.io', competitors: ['rival.io'], depth: 2 });
  });

  it('fills run_id with the audit only on audit-run operations', () => {
    expect(contextValue('run_id', op({ tag: 'Workflows' }), ctx)).toBeUndefined();
    expect(contextValue('run_id', op({ tag: 'Continuous Website Intelligence' }), ctx)).toBeUndefined();
    expect(contextValue('run_id', op({ tag: 'Analyses' }), ctx)).toBe('aud_9');
  });

  it('does not put competitor domains into fields that expect objects or a map', () => {
    const body = initialBody(
      { type: 'object', properties: {
        competitors: { type: 'array', items: { type: 'object', properties: { domain: { type: 'string' } } } },
        competitor_domains: { type: 'object' },
      } },
      op({}),
      ctx,
    );
    expect(body).toEqual({});
  });

  it('turns list responses into labelled options', () => {
    const opts = extractOptions({ items: [{ goal_id: 'g1', name: 'Signup' }, { goal_id: 'g2' }, { goal_id: 'g1', name: 'dup' }] }, 'goal_id');
    expect(opts).toEqual([{ value: 'g1', label: 'Signup — g1' }, { value: 'g2', label: 'g2' }]);
  });
});

describe('operation panel', () => {
  const fetchMock = vi.fn();
  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal('fetch', fetchMock);
  });
  afterEach(() => vi.unstubAllGlobals());

  const renderPanel = (o: Operation) =>
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })}>
        <MemoryRouter>
          <OperationPanel op={o} ctx={ctx} />
        </MemoryRouter>
      </QueryClientProvider>,
    );

  it('runs a read and shows rows as a table', async () => {
    fetchMock.mockResolvedValue(new Response(JSON.stringify([{ name: 'alpha', score: 91 }]), { status: 200, headers: { 'content-type': 'application/json', 'x-request-id': 'req_1' } }));
    renderPanel(op({ path: '/analyses/{analysis_id}/thing', params: [{ name: 'analysis_id', in: 'path', required: true, description: '', schema: { type: 'string' } }] }));
    fireEvent.click(screen.getByRole('button', { name: /load/i }));
    expect(await screen.findByText('alpha')).toBeInTheDocument();
    expect(screen.getByText('request_id: req_1')).toBeInTheDocument();
    expect(fetchMock.mock.calls[0]![0]).toBe('/api/v1/analyses/aud_9/thing');
  });

  it('asks before running a destructive operation, and sends nothing on cancel', async () => {
    renderPanel(op({ id: 'DELETE /things/1', method: 'DELETE', path: '/things/1', summary: 'Delete thing', danger: true }));
    fireEvent.click(screen.getByRole('button', { name: /run/i }));
    expect(await screen.findByText('Run “Delete thing”?')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(fetchMock).not.toHaveBeenCalled();

    fetchMock.mockResolvedValue(new Response(null, { status: 204 }));
    fireEvent.click(screen.getByRole('button', { name: /run/i }));
    fireEvent.click(await screen.findByRole('button', { name: 'Yes, run it' }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    expect(fetchMock.mock.calls[0]![1]).toMatchObject({ method: 'DELETE', credentials: 'include' });
  });

  it('shows the server error detail', async () => {
    fetchMock.mockResolvedValue(new Response(JSON.stringify({ detail: 'Plan does not include this.' }), { status: 403, headers: { 'content-type': 'application/json' } }));
    renderPanel(op({}));
    fireEvent.click(screen.getByRole('button', { name: /load/i }));
    expect(await screen.findByText(/Plan does not include this\./)).toBeInTheDocument();
  });

  it('blocks running until required body fields are filled', () => {
    renderPanel(op({ method: 'POST', body: { type: 'object', required: ['title'], properties: { title: { type: 'string' } } }, bodyRequired: true }));
    expect(screen.getByRole('button', { name: /run/i })).toBeDisabled();
    expect(screen.getByText('Needed: Title')).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText(/^Title/), { target: { value: 'Q3 plan' } });
    expect(screen.getByRole('button', { name: /run/i })).toBeEnabled();
  });
});

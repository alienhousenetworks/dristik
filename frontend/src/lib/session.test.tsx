import { fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react';
import { QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import type { ReactNode } from 'react';
import { ApiError, apiRequest } from '@/api/client';
import { createQueryClient, shouldRetry } from '@/app/providers';
import { AUTH_QUERY_KEY, useAuth } from '@/features/auth-public/useAuth';
import { useUiStore } from '@/stores/uiStore';
import { useActiveAudit } from './useActiveAudit';
import { claimDevice } from './session';

const reply = (body: unknown, status = 200) =>
  new Response(typeof body === 'string' ? body : JSON.stringify(body), { status, statusText: status === 502 ? 'Bad Gateway' : '' });
const fetchMock = vi.fn<(url: string) => Promise<Response>>();
const userA = { id: 'a', user_id: 'a', email: 'a@x.io', org_id: 'org_a' };
const userB = { id: 'b', user_id: 'b', email: 'b@y.io', org_id: 'org_b' };

beforeEach(() => {
  localStorage.clear();
  useUiStore.getState().setContext({ auditId: null, domain: null, auditStatus: null, workspaceId: null, workspaceName: null });
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => {
  fetchMock.mockReset();
  vi.unstubAllGlobals();
});

describe('account switch', () => {
  it('drops the previous account cache when someone else signs in after an expired session', async () => {
    const qc = createQueryClient();
    qc.setQueryData(['projects', 'list'], { projects: ['tenant A'] });
    qc.setQueryData(AUTH_QUERY_KEY, null);
    fetchMock.mockImplementation(async () => reply({ user: userB }));
    function Login() {
      const { login } = useAuth();
      return <button onClick={() => login.mutate({ email: 'b@y.io', password: 'x' })}>go</button>;
    }
    render(<QueryClientProvider client={qc}><Login /></QueryClientProvider>);
    fireEvent.click(screen.getByText('go'));
    await waitFor(() => expect(qc.getQueryData(AUTH_QUERY_KEY)).toEqual(userB));
    expect(qc.getQueryData(['projects', 'list'])).toBeUndefined();
  });

  it('forgets the stored workspace and audit only when the account changes', () => {
    claimDevice(userA);
    useUiStore.getState().setContext({ workspaceName: 'Tenant A', auditId: 'an_a' });
    claimDevice(userA);
    expect(useUiStore.getState().context.workspaceName).toBe('Tenant A');
    claimDevice(userB);
    expect(useUiStore.getState().context).toMatchObject({ workspaceName: null, auditId: null });
  });

  it('re-checks the session when any request answers 401', async () => {
    const qc = createQueryClient();
    qc.setQueryData(AUTH_QUERY_KEY, userA);
    await qc.fetchQuery({ queryKey: ['x'], queryFn: () => Promise.reject(new ApiError({ status: 401, endpoint: '/x', detail: 'Sign in', requestId: null })) }).catch(() => undefined);
    expect(qc.getQueryState(AUTH_QUERY_KEY)?.isInvalidated).toBe(true);
  });
});

describe('requests', () => {
  it('retries server faults once and never a 4xx', () => {
    const err = (status: number) => new ApiError({ status, endpoint: '', detail: '', requestId: null });
    expect(shouldRetry(0, err(402))).toBe(false);
    expect(shouldRetry(0, err(503))).toBe(true);
    expect(shouldRetry(1, err(503))).toBe(false);
  });

  it('keeps plain-text errors, hides proxy HTML and reads structured details', async () => {
    const detail = async (body: unknown, status: number) => {
      fetchMock.mockResolvedValueOnce(reply(body, status));
      return apiRequest('/x').catch((e: ApiError) => e.detail);
    };
    expect(await detail('upstream said no', 500)).toBe('upstream said no');
    expect(await detail('<html><h1>502</h1></html>', 502)).toBe('HTTP 502 Bad Gateway');
    expect(await detail({ detail: { code: 'MFA_SETUP_REQUIRED', message: 'Set up two-factor.' } }, 403)).toBe('Set up two-factor.');
  });
});

describe('useActiveAudit', () => {
  const run = (url: string, analyses: unknown[]) => {
    fetchMock.mockImplementation(async () => reply(analyses));
    const qc = createQueryClient();
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={qc}><MemoryRouter initialEntries={[url]}>{children}</MemoryRouter></QueryClientProvider>
    );
    return renderHook(() => useActiveAudit(null, 50), { wrapper });
  };

  it("never offers the last project's audit in a project without audits", async () => {
    useUiStore.getState().setContext({ auditId: 'an_other_project' });
    const { result } = run('/p/prj_new/seo', []);
    expect(result.current.auditId).toBeNull();
    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(result.current.auditId).toBeNull();
  });

  it('keeps a linked audit that is older than the list instead of showing another one', async () => {
    const { result } = run('/p/prj_1/findings?audit=an_old', [{ analysis_id: 'an_new', domain: 'x.io', status: 'completed' }]);
    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(result.current.auditId).toBe('an_old');
    expect(result.current.audit).toBeNull();
  });
});

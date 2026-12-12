import { fireEvent, render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { Link, useNavigate } from '@/lib/projectRouting';
import { useProjectStore } from '@/stores/projectSelection';
import { HomeRedirect, LegacyProjectRedirect, ProjectScope, ProjectSettingsRedirect } from './ProjectRoutes';

const get = vi.fn();
vi.mock('@/api/client', () => ({ api: { get: (...a: unknown[]) => get(...a) }, ApiError: class extends Error {} }));

const mk = (id: string, name: string, extra: Record<string, unknown> = {}) => ({
  project_id: id, name, primary_domain: `${name.toLowerCase()}.io`, markets: [], competitors: [], domains: [], is_default: false, ...extra,
});

function Where() {
  const { pathname, search } = useLocation();
  return <div data-testid="where">{`${pathname}${search}`}</div>;
}

function Page({ label }: { label: string }) {
  const navigate = useNavigate();
  return (
    <div>
      <h1>{label}</h1>
      <Link to="/audits/new">new audit</Link>
      <Link to="/billing">billing</Link>
      <button type="button" onClick={() => navigate('/findings?severity=high')}>go findings</button>
      <Where />
    </div>
  );
}

function renderAt(url: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[url]}>
        <Routes>
          <Route path="/" element={<HomeRedirect />} />
          <Route path="/p/:projectId" element={<ProjectScope />}>
            <Route path="dashboard" element={<Page label="home" />} />
            <Route path="seo/keyword-research" element={<Page label="keywords" />} />
            <Route path="settings" element={<Page label="settings" />} />
            <Route path="*" element={<Page label="other project page" />} />
          </Route>
          <Route path="/seo/keyword-research" element={<LegacyProjectRedirect />} />
          <Route path="/projects/:id" element={<ProjectSettingsRedirect />} />
          <Route path="/projects" element={<><h1>projects</h1><Where /></>} />
          <Route path="/billing" element={<><h1>billing page</h1><Where /></>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  get.mockReset();
  useProjectStore.setState({ activeProjectId: null, marketCountry: null });
});

describe('project routes', () => {
  it('renders a project page for a project of the organization and remembers it', async () => {
    get.mockResolvedValue({ projects: [mk('prj_a', 'Alpha'), mk('prj_b', 'Beta')], count: 2 });
    renderAt('/p/prj_b/seo/keyword-research');
    expect(await screen.findByRole('heading', { name: 'keywords' })).toBeInTheDocument();
    expect(useProjectStore.getState().activeProjectId).toBe('prj_b');
  });

  it('shows "project not found" for an unknown or foreign project and keeps the stored project', async () => {
    useProjectStore.setState({ activeProjectId: 'prj_a' });
    get.mockResolvedValue({ projects: [mk('prj_a', 'Alpha')], count: 1 });
    renderAt('/p/prj_other_org/dashboard');
    expect(await screen.findByText('Project not found')).toBeInTheDocument();
    expect(useProjectStore.getState().activeProjectId).toBe('prj_a');
    fireEvent.click(screen.getByRole('button', { name: 'Go to projects' }));
    expect(await screen.findByRole('heading', { name: 'projects' })).toBeInTheDocument();
  });

  it('sends old URLs to the active project, keeping the query', async () => {
    useProjectStore.setState({ activeProjectId: 'prj_b' });
    get.mockResolvedValue({ projects: [mk('prj_a', 'Alpha', { is_default: true }), mk('prj_b', 'Beta')], count: 2 });
    renderAt('/seo/keyword-research?kw=crm');
    expect(await screen.findByRole('heading', { name: 'keywords' })).toBeInTheDocument();
    expect(screen.getByTestId('where')).toHaveTextContent('/p/prj_b/seo/keyword-research?kw=crm');
  });

  it('sends old URLs to project setup when there is no project', async () => {
    get.mockResolvedValue({ projects: [], count: 0 });
    renderAt('/seo/keyword-research');
    expect(await screen.findByRole('heading', { name: 'projects' })).toBeInTheDocument();
    expect(screen.getByTestId('where')).toHaveTextContent('/projects?new=1');
  });

  it('opens the default project home from /', async () => {
    get.mockResolvedValue({ projects: [mk('prj_a', 'Alpha'), mk('prj_d', 'Delta', { is_default: true })], count: 2 });
    renderAt('/');
    expect(await screen.findByRole('heading', { name: 'home' })).toBeInTheDocument();
    expect(screen.getByTestId('where')).toHaveTextContent('/p/prj_d/dashboard');
  });

  it('redirects the old project settings URL', async () => {
    get.mockResolvedValue({ projects: [mk('prj_a', 'Alpha')], count: 1 });
    renderAt('/projects/prj_a');
    expect(await screen.findByRole('heading', { name: 'settings' })).toBeInTheDocument();
    expect(screen.getByTestId('where')).toHaveTextContent('/p/prj_a/settings');
  });

  it('links and navigation inside a project stay in that project; workspace links do not', async () => {
    get.mockResolvedValue({ projects: [mk('prj_a', 'Alpha'), mk('prj_b', 'Beta')], count: 2 });
    renderAt('/p/prj_b/dashboard');
    await screen.findByRole('heading', { name: 'home' });
    expect(screen.getByRole('link', { name: 'new audit' })).toHaveAttribute('href', '/p/prj_b/audits/new');
    expect(screen.getByRole('link', { name: 'billing' })).toHaveAttribute('href', '/billing');
    fireEvent.click(screen.getByRole('button', { name: 'go findings' }));
    expect(await screen.findByRole('heading', { name: 'other project page' })).toBeInTheDocument();
    expect(screen.getByTestId('where')).toHaveTextContent('/p/prj_b/findings?severity=high');
  });
});

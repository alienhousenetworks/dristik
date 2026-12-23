import { fireEvent, render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { useProjectStore } from '@/stores/projectSelection';
import { useUiStore } from '@/stores/uiStore';
import { Sidebar } from './Sidebar';

const project = { project_id: 'prj_a', name: 'Alpha', primary_domain: 'alpha.io', markets: [], competitors: [], domains: [], is_default: true };
vi.mock('@/api/client', () => ({
  api: { get: () => Promise.resolve({ projects: [project], count: 1 }) },
  ApiError: class extends Error {},
}));

function renderAt(url: string) {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={[url]}>
        <Sidebar isStaff={false} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}
const group = (name: string) => screen.queryByRole('button', { name });

beforeEach(() => {
  useProjectStore.setState({ activeProjectId: 'prj_a', marketCountry: null });
  useUiStore.setState({ appMode: 'audit', sidebarCollapsed: false });
});

describe('sidebar modes', () => {
  it('shows only the menu of the mode and switches with one click', async () => {
    renderAt('/p/prj_a/audits');
    expect(await screen.findByRole('link', { name: 'Audit mode' })).toHaveAttribute('aria-current', 'true');
    expect(group('Audits')).toBeInTheDocument();
    expect(group('Search & SEO')).toBeNull();
    expect(group('Workspace')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('link', { name: 'Report mode' }));
    expect(group('Reports & PDFs')).toBeInTheDocument();
    expect(group('Scorecards & Progress')).toBeInTheDocument();
    expect(group('Verification & Appendices')).toBeInTheDocument();
    expect(group('Audits')).toBeNull();

    fireEvent.click(screen.getByRole('link', { name: 'Analysis mode' }));
    expect(group('Search & SEO')).toBeInTheDocument();
    expect(group('AI Visibility (GEO & AEO)')).toBeInTheDocument();
    expect(group('Conversion & Content')).toBeInTheDocument();
    expect(group('Investigate & Fix')).toBeInTheDocument();
  });

  it('keeps the last mode on pages shared by all modes', async () => {
    useUiStore.setState({ appMode: 'report' });
    renderAt('/p/prj_a/ask-ai');
    expect(await screen.findByRole('link', { name: 'Report mode' })).toHaveAttribute('aria-current', 'true');
    expect(screen.getByRole('link', { name: 'Ask AI' })).toHaveAttribute('aria-current', 'page');
  });
});

describe('sidebar sub-sections', () => {
  it('opens the sub-section holding the current page and collapses the others', async () => {
    useUiStore.setState({ appMode: 'analysis', expandedGroups: {} });
    renderAt('/p/prj_a/geo/citations');
    const observed = await screen.findByRole('button', { name: /GEO · Observed in AI/ });
    expect(observed).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByRole('link', { name: 'Citations & Sources' })).toHaveAttribute('aria-current', 'page');
    const readiness = screen.getByRole('button', { name: /GEO · Site Readiness/ });
    expect(readiness).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByRole('link', { name: 'Knowledge Graph' })).toBeNull();

    fireEvent.click(readiness);
    expect(screen.getByRole('link', { name: 'Knowledge Graph' })).toBeInTheDocument();
    fireEvent.click(observed);
    expect(screen.queryByRole('link', { name: 'Citations & Sources' })).toBeNull();
  });
});

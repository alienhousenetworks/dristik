import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';
import { NAV_GROUPS, allGroupItems } from '@/components/shell/navigation';
import { AEO_SECTIONS, resolveAeoSectionFromPath } from './aeoSections';
import { AeoWorkspacePage } from './AeoWorkspacePage';

vi.mock('@/api/client', () => ({
  API_BASE: '/api/v1',
  api: {
    get: vi.fn((path: string) => {
      if (path === '/analyses') {
        return Promise.resolve([
          { analysis_id: 'aud_aeo_1', domain: 'example.com', status: 'completed' },
        ]);
      }
      if (path === '/analyses/aud_aeo_1/report') {
        return Promise.resolve({
          analysis_id: 'aud_aeo_1',
          domain: 'example.com',
          competitor_bakeoff: null,
          dynamic_sandbox_evaluations: [
            {
              question_id: 'Q-1',
              generated_question: 'How does pricing work?',
              crawled_answer: 'Plans start at $49/month billed annually.',
              rag_answer: 'AI-synthesized summary that must NOT be shown in Q&A.',
              evidence_url: 'https://example.com/pricing',
              answerability_status: 'ANSWERABLE',
            },
          ],
        });
      }
      if (path === '/analyses/aud_aeo_1/findings') {
        return Promise.resolve([]);
      }
      if (path === '/reports/aud_aeo_1/aeo-analytics') {
        return Promise.resolve({
          pillar_a_content_readiness: { composite_readiness_score: 79, question_coverage_pct: 75 },
          pillar_b_technical_eligibility: { composite_eligibility_score: 91, crawlability_score: 95 },
          core_metrics: [],
        });
      }
      if (path === '/reports/aud_aeo_1/aeo-intelligence') {
        return Promise.resolve({
          status: 'MEASURED',
          summary: {
            total_questions: 1,
            fully_answered_count: 1,
            partially_answered_count: 0,
            unanswered_count: 0,
            competing_pages_count: 0,
            avg_answer_completeness_pct: 88,
            avg_passage_extractability_score: 82,
          },
          question_page_graph: {
            total_questions: 1,
            fully_answered_count: 1,
            partially_answered_count: 0,
            unanswered_count: 0,
            nodes: [
              {
                question_id: 'Q-1',
                question_text: 'How does pricing work?',
                target_url: 'https://example.com/pricing',
                answer_passage: 'Plans start at $49/month billed annually.',
                coverage_status: 'FULLY_ANSWERED',
                completeness_pct: 90,
                factual_confidence: 0.92,
              },
            ],
          },
          question_universe: { questions: [] },
          answer_completeness: [],
          passage_extractability: [],
          conversational_voice: [],
        });
      }
      if (path === '/reports/aud_aeo_1/aeo-analytics/history') {
        return Promise.resolve({ total_snapshots: 1, history: [] });
      }
      return Promise.resolve({});
    }),
  },
}));

function renderAeo(initialPath = '/aeo') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[initialPath]}>
        <AeoWorkspacePage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('AEO Intelligence Workspace (15-section + Exports architecture)', () => {
  it('registers 15 sections + Exports and keeps consolidated sidebar entry in sync', () => {
    expect(AEO_SECTIONS).toHaveLength(16);
    // AEO lives inside the "AI Visibility (GEO & AEO)" sidebar group.
    const group = NAV_GROUPS.find((g) => g.id === 'geo');
    for (const s of AEO_SECTIONS) expect(allGroupItems(group!).some((item) => item.to === s.path)).toBe(true);
    for (const s of AEO_SECTIONS) {
      expect(resolveAeoSectionFromPath(s.path)).toBe(s.id);
    }
  });

  it('shows actual extracted page answers (never AI RAG answers) in Questions & Answers', async () => {
    renderAeo('/aeo/questions');
    await waitFor(() =>
      expect(screen.getByText('Plans start at $49/month billed annually.')).toBeInTheDocument(),
    );
    expect(screen.queryByText(/AI-synthesized summary/i)).not.toBeInTheDocument();
  });

  it('renders honest disclosures for Answer Library, Competitor Answers, and 8 real Exports', async () => {
    renderAeo('/aeo/answer-library');
    await waitFor(() =>
      expect(screen.getByText(/Read-only audit repository/i)).toBeInTheDocument(),
    );

    // Jump through the pager (the full section list lives in the sidebar).
    fireEvent.click(screen.getByRole('button', { name: /Next section: Content Structure/i }));
    await waitFor(() =>
      expect(screen.getByRole('button', { name: /Previous section: Answer Library/i })).toBeInTheDocument(),
    );
    cleanup();
    renderAeo('/aeo/competitors');
    await waitFor(() =>
      expect(screen.getByText(/No competitor answer bakeoff was executed/i)).toBeInTheDocument(),
    );

    cleanup();
    renderAeo('/aeo/exports');
    await waitFor(() =>
      expect(screen.getByText('Certified AEO Reports & CSV Deliverables')).toBeInTheDocument(),
    );
    expect(screen.getAllByRole('link', { name: /Download/i })).toHaveLength(8);
  });
});

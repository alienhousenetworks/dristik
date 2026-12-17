import { useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useMutation, useQuery } from '@tanstack/react-query';
import { PenTool, CheckCircle2, AlertTriangle, TrendingDown, Gauge } from 'lucide-react';
import { api } from '@/api/client';
import { useProjectStore } from '@/stores/projectStore';
import { MeasurementBadge } from '@/components/measurement/MetricCard';
import { ErrorState } from '@/components/states/DataStates';
import type { MeasurementStatus } from '@/components/measurement/types';

type Tab = 'optimizer' | 'decay';

/** Response of POST /content-studio/analyze (app/content_studio/pipeline.py analyze_draft). */
interface DraftAnalysis {
  score: number;
  word_count: number;
  sentence_count: number;
  avg_sentence_words: number;
  h1_count: number;
  h2_count: number;
  keyword_occurrences: number;
  keyword_in_intro: boolean;
  checks: { id: string; passed: boolean; label: string }[];
  lint_issues: { rule: string; severity: string; message: string }[];
  method: string;
}

interface DecayingPage {
  url: string | null;
  clicks: number | null;
  previous_clicks: number | null;
  clicks_change_pct: number;
  impressions: number | null;
  average_position: number | null;
  organic_sessions: number | null;
  recommended_status: string;
  reason: string;
}

/** Response of GET /content-studio/project/{id}/decay (app/workspace/content_decay.py). */
interface ContentDecay {
  project_id: string;
  period_days: number;
  status: 'MEASURED' | 'NOT_MEASURED';
  reason: string | null;
  pages_evaluated?: number;
  decaying_count?: number;
  decaying_pages: DecayingPage[];
  source?: string;
}

export function ContentOptimizerPage() {
  const activeProjectId = useProjectStore((s) => s.activeProjectId);
  const [tab, setTab] = useState<Tab>('optimizer');
  const [searchParams] = useSearchParams();
  const [targetQuery, setTargetQuery] = useState(() => searchParams.get('keyword') ?? '');
  const [markdown, setMarkdown] = useState(
    '# Direct Answer Guide\n\n## Direct Answer\nWrite a clear 40-60 word answer here...\n\n## Key Points\n- Fact-grounded bullet point\n\n## Frequently Asked Questions\n### Question?\nAnswer here.',
  );

  const analyzeMut = useMutation({
    mutationFn: () =>
      api.post<DraftAnalysis>('/content-studio/analyze', {
        markdown,
        target_query: targetQuery,
      }),
  });

  const decayQ = useQuery({
    queryKey: ['content-decay', activeProjectId],
    enabled: Boolean(activeProjectId && tab === 'decay'),
    queryFn: () => api.get<ContentDecay>(`/content-studio/project/${activeProjectId}/decay`, { period_days: 28 }),
  });

  return (
    <div className="space-y-6 p-6">
      <div>
        <h1 className="text-xl font-semibold text-ink-primary flex items-center gap-2">
          <PenTool className="h-5 w-5 text-accent" /> Content Intelligence &amp; Live Optimizer
        </h1>
        <p className="text-xs text-ink-secondary mt-1">
          Deterministic SEO, AI citability, and draft-linter fabrication checks + GSC/GA4 Content Decay detection (reusing existing Google connectors).
        </p>
      </div>

      <div className="flex gap-2 border-b border-line-subtle pb-2">
        {([
          ['optimizer', 'Live Content Optimizer'],
          ['decay', 'Content Decay (GSC + GA4)'],
        ] as [Tab, string][]).map(([id, label]) => (
          <button
            key={id}
            onClick={() => setTab(id)}
            className={`rounded-md px-3 py-1.5 text-xs font-medium transition ${
              tab === id ? 'bg-accent text-white' : 'bg-elevated text-ink-secondary hover:text-ink-primary'
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {tab === 'optimizer' && (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
          <div className="lg:col-span-2 space-y-3">
            <div className="flex gap-2">
              <input
                value={targetQuery}
                onChange={(e) => setTargetQuery(e.target.value)}
                placeholder="Target keyword or buyer question…"
                className="flex-1 rounded-lg border border-line-subtle bg-surface px-3 py-1.5 text-sm text-ink-primary"
              />
              <button
                onClick={() => analyzeMut.mutate()}
                disabled={analyzeMut.isPending || !markdown.trim()}
                className="rounded-lg bg-accent px-4 py-1.5 text-xs font-medium text-white flex items-center gap-1.5 disabled:opacity-50"
              >
                <Gauge className="h-3.5 w-3.5" /> {analyzeMut.isPending ? 'Scoring…' : 'Score draft'}
              </button>
            </div>
            <textarea
              value={markdown}
              onChange={(e) => setMarkdown(e.target.value)}
              rows={18}
              className="w-full rounded-xl border border-line-subtle bg-surface p-4 font-mono text-xs text-ink-primary"
            />
          </div>

          <div className="rounded-xl border border-line-subtle bg-surface p-4 space-y-4">
            <h2 className="text-sm font-medium text-ink-primary">Deterministic Quality &amp; Citability</h2>
            {analyzeMut.error ? <ErrorState error={analyzeMut.error} /> : null}
            {!analyzeMut.data ? (
              <div className="text-xs text-ink-secondary">Click “Score Draft” to run deterministic SEO, readability, and fabrication-risk checks.</div>
            ) : (
              <>
                <div className="flex items-baseline justify-between">
                  <span className="text-3xl font-semibold tabular-nums text-ink-primary">{analyzeMut.data.score}%</span>
                  <span className="text-xs text-ink-secondary">
                    {analyzeMut.data.word_count} words · {analyzeMut.data.avg_sentence_words} words/sent
                  </span>
                </div>
                <div className="space-y-1.5">
                  {(analyzeMut.data.checks || []).map((c) => (
                    <div key={c.id} className="flex items-center gap-2 text-xs">
                      {c.passed ? (
                        <CheckCircle2 className="h-3.5 w-3.5 text-status-ok shrink-0" />
                      ) : (
                        <AlertTriangle className="h-3.5 w-3.5 text-status-degraded shrink-0" />
                      )}
                      <span className={c.passed ? 'text-ink-secondary' : 'text-ink-primary font-medium'}>{c.label}</span>
                    </div>
                  ))}
                </div>
                {(analyzeMut.data.lint_issues || []).length > 0 && (
                  <div className="border-t border-line-subtle pt-3 space-y-1">
                    <div className="text-xs font-semibold text-status-degraded">Draft Linter Warnings</div>
                    {analyzeMut.data.lint_issues.map((iss, idx) => (
                      <div key={idx} className="text-[11px] text-ink-secondary">
                        [{iss.severity}] {iss.message}
                      </div>
                    ))}
                  </div>
                )}
              </>
            )}
          </div>
        </div>
      )}

      {tab === 'decay' && (
        <div className="space-y-4">
          {!activeProjectId && (
            <div className="text-xs text-ink-secondary">Select a project from the top bar to inspect GSC+GA4 Content Decay.</div>
          )}
          {decayQ.isLoading && <div className="text-xs text-ink-secondary">Checking GSC+GA4 period deltas…</div>}
          {decayQ.error ? <ErrorState error={decayQ.error} onRetry={() => void decayQ.refetch()} /> : null}
          {decayQ.data && (
            <>
              <div className="flex items-center gap-2 text-xs">
                <MeasurementBadge status={(decayQ.data.status || 'NOT_MEASURED') as MeasurementStatus} />
                <span className="text-ink-secondary">
                  {decayQ.data.reason || `${decayQ.data.decaying_count} decaying page(s) out of ${decayQ.data.pages_evaluated} evaluated`}
                </span>
              </div>
              {(decayQ.data.decaying_pages || []).length > 0 && (
                <div className="overflow-x-auto rounded-xl border border-line-subtle bg-surface">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-line-subtle bg-elevated text-ink-secondary">
                      <tr>
                        <th className="px-3 py-2">Page</th>
                        <th className="px-3 py-2">Clicks</th>
                        <th className="px-3 py-2">Prior</th>
                        <th className="px-3 py-2">Delta</th>
                        <th className="px-3 py-2">Reason</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-line-subtle">
                      {decayQ.data.decaying_pages.map((p, idx) => (
                        <tr key={idx}>
                          <td className="px-3 py-2 font-medium text-ink-primary max-w-xs truncate">{p.url}</td>
                          <td className="px-3 py-2">{p.clicks ?? '—'}</td>
                          <td className="px-3 py-2">{p.previous_clicks ?? '—'}</td>
                          <td className="px-3 py-2 text-status-failed flex items-center gap-1">
                            <TrendingDown className="h-3.5 w-3.5" /> {p.clicks_change_pct}%
                          </td>
                          <td className="px-3 py-2 text-ink-secondary">{p.reason}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
}

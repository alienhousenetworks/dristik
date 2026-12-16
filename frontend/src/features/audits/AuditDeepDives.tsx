import { useState, type FormEvent } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { ApiError, api } from '@/api/client';
import { cn } from '@/lib/cn';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';

/** Buyer journeys that break on this site, and a head-to-head against one competitor on six buyer questions. */

interface IntentPath {
  path_id: string;
  user_problem: string;
  search_query: string;
  intent_type: string;
  matched_page_url: string | null;
  status: string;
  revenue_risk: string;
}
interface Bakeoff {
  competitor_domain: string;
  status: string;
  message: string | null;
  target_wins: number;
  competitor_wins: number;
  ties: number;
  executive_takeaway: string;
  evaluations: { question_key: string; question_title: string; target_status: string; target_score: number | null; competitor_status: string; competitor_score: number | null }[];
}

const BROKEN: Record<string, string> = {
  BROKEN_NO_PAGE: 'No page answers this',
  BROKEN_NO_ANSWER: 'Page exists but does not answer',
  BROKEN_NO_CTA: 'Answers but gives no next step',
};

export function BuyerJourneys({ analysisId }: { analysisId: string }) {
  const q = useQuery({ queryKey: ['analyses', 'intent-graph', analysisId], queryFn: () => api.get<IntentPath[]>(`/analyses/${analysisId}/intent-graph`), retry: false });
  const rows = (q.data ?? []).slice().sort((a, b) => Number(a.status === 'HEALTHY') - Number(b.status === 'HEALTHY'));
  const broken = rows.filter((r) => r.status !== 'HEALTHY').length;
  return (
    <section className="rounded-card border border-line-subtle bg-surface p-5 text-[13px]" aria-label="Buyer journeys">
      <h2 className="text-[14px] font-semibold text-ink-primary">Buyer journeys</h2>
      <p className="text-[12px] text-ink-secondary">{q.data ? `${broken} of ${rows.length} likely searches end without an answer or a next step.` : 'Problems buyers search for, and where the site takes them.'}</p>
      {q.isLoading ? <LoadingSkeleton rows={3} /> : null}
      {q.error && !(q.error instanceof ApiError && q.error.status === 404) ? <ErrorState error={q.error} /> : null}
      <ul className="mt-2 max-h-80 divide-y divide-line-subtle overflow-y-auto">
        {rows.map((p) => (
          <li key={p.path_id} className="py-1.5">
            <div className="flex flex-wrap gap-x-3">
              <span className="text-ink-primary">{p.search_query}</span>
              <span className={cn('ml-auto text-[12px]', p.status === 'HEALTHY' ? 'text-status-ok' : p.revenue_risk === 'CRITICAL' || p.revenue_risk === 'HIGH' ? 'text-status-failed' : 'text-status-degraded')}>
                {p.status === 'HEALTHY' ? 'Works' : BROKEN[p.status] ?? p.status}
              </span>
            </div>
            <p className="text-[12px] text-ink-muted">{p.intent_type} · {p.matched_page_url ?? 'no matching page'}</p>
          </li>
        ))}
      </ul>
    </section>
  );
}

export function CompetitorBakeoff({ analysisId }: { analysisId: string }) {
  const [url, setUrl] = useState('');
  const run = useMutation({ mutationFn: () => api.post<Bakeoff>(`/analyses/${analysisId}/competitor-bakeoff`, { competitor_url: url }) });
  const r = run.data;
  const locked = run.error instanceof ApiError && run.error.status === 403;
  return (
    <section className="rounded-card border border-line-subtle bg-surface p-5 text-[13px]" aria-label="Head-to-head with a competitor">
      <h2 className="text-[14px] font-semibold text-ink-primary">Head-to-head with a competitor</h2>
      <p className="text-[12px] text-ink-secondary">Can AI answer six buyer questions better from your site or theirs?</p>
      <form
        className="mt-2 flex flex-wrap gap-2"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          run.mutate();
        }}
      >
        <input className="min-w-[200px] flex-1 rounded-control border border-line-subtle bg-surface px-2.5 py-1.5" aria-label="Competitor" placeholder="competitor.com" required value={url} onChange={(e) => setUrl(e.target.value)} />
        <button type="submit" className="rounded-control bg-accent px-3 py-1.5 font-medium text-white hover:bg-accent-hover disabled:opacity-50" disabled={run.isPending}>{run.isPending ? 'Comparing…' : 'Compare'}</button>
      </form>
      {locked ? <p className="mt-2 text-[12px] text-status-degraded">Head-to-head comparisons are part of paid plans.</p> : run.error ? <ErrorState error={run.error} /> : null}
      {r ? (
        <div className="mt-3 space-y-2">
          {r.status !== 'AVAILABLE' && r.message ? <p className="text-status-degraded">{r.message}</p> : null}
          <p className="tabular-nums text-ink-primary">You win {r.target_wins} · {r.competitor_domain} wins {r.competitor_wins} · {r.ties} tied</p>
          {r.executive_takeaway ? <p className="text-ink-secondary">{r.executive_takeaway}</p> : null}
          <table className="w-full text-[12px]">
            <thead><tr className="text-left text-ink-muted"><th className="py-1 font-normal">Question</th><th className="py-1 text-right font-normal">You</th><th className="py-1 text-right font-normal">Them</th></tr></thead>
            <tbody className="divide-y divide-line-subtle">
              {r.evaluations.map((e) => (
                <tr key={e.question_key}>
                  <td className="py-1">{e.question_title}</td>
                  <td className="py-1 text-right">{e.target_status}{e.target_score != null ? ` (${e.target_score})` : ''}</td>
                  <td className="py-1 text-right">{e.competitor_status}{e.competitor_score != null ? ` (${e.competitor_score})` : ''}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </section>
  );
}

interface SalesPageGap {
  opportunity_id: string;
  title: string;
  market_rationale: string;
  content_void: string;
  impact_level: string;
  generated_spec: { page_slug: string; page_title: string; meta_description: string; value_pillars: string[]; primary_cta: string };
}

/** Pages buyers look for before they buy (solutions, comparison, pricing) that the crawl did not find. */
export function MissingSalesPages({ analysisId }: { analysisId: string }) {
  const q = useQuery({
    queryKey: ['analyses', 'lead-gen', analysisId],
    queryFn: () => api.get<SalesPageGap[]>('/intelligence/lead-gen', { analysis_id: analysisId }),
    retry: false,
  });
  const rows = Array.isArray(q.data) ? q.data : [];
  if (q.isLoading) return null;
  return (
    <section className="rounded-card border border-line-subtle bg-surface p-5 text-[13px]" aria-label="Missing sales pages">
      <h2 className="text-[14px] font-semibold text-ink-primary">Missing sales pages</h2>
      {q.error ? <ErrorState error={q.error} /> : null}
      {q.data && !rows.length ? <p className="text-[12px] text-ink-secondary">The crawl found solution, comparison and pricing pages, or there is no crawl yet.</p> : null}
      <ul className="mt-2 space-y-2">
        {rows.map((o) => (
          <li key={o.opportunity_id}>
            <details>
              <summary className="cursor-pointer text-ink-primary">{o.title}</summary>
              <div className="mt-1 space-y-1 pl-4 text-[12px] text-ink-secondary">
                <p>{o.content_void}</p>
                <p>{o.market_rationale}</p>
                <p className="text-ink-primary">Suggested page: <code className="font-mono">{o.generated_spec.page_slug}</code> · {o.generated_spec.page_title}</p>
                <ul className="list-disc pl-4">
                  {o.generated_spec.value_pillars.map((v) => <li key={v}>{v}</li>)}
                </ul>
              </div>
            </details>
          </li>
        ))}
      </ul>
    </section>
  );
}

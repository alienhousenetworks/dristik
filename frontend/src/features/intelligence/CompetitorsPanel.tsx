import { useState, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';
import { cn } from '@/lib/cn';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';

/**
 * Who this site competes with, where they are ahead, and a live side-by-side check of two of them.
 * Suggestions the team rejects are remembered for this organisation and can be restored.
 */

interface Suggestion {
  domain: string;
  brand?: string | null;
  category: string;
  scale_score?: number | null;
}
interface GapRow {
  dimension_name: string;
  target_score: number | null;
  competitor_scores: Record<string, number | null>;
  verdict: string;
}
interface Causal {
  competitor_domain: string;
  competitor_name: string;
  reasons_they_outperform: string[];
  areas_target_wins: string[];
}
interface Report {
  target_domain: string;
  market_niche: string;
  gap_matrix: GapRow[];
  causal_explanations: Causal[];
}
interface Benchmark {
  peers: { domain: string; brand_name: string; is_target: boolean; rank: number; scores: { overall_score: number; search_seo: number; ai_search_geo: number; experience_sxo: number; conversion_cro: number; brand_trust: number } | null; crawl_status: string; error_message?: string | null }[];
  competitive_moats: { title: string; description: string; advantage_delta: string }[];
  vulnerability_gaps: { title: string; description: string; winning_competitor: string; recommendation: string }[];
  strategic_summary: string;
}

const host = (s: string) => s.trim().toLowerCase().replace(/^https?:\/\//, '').replace(/^www\./, '').split('/')[0] ?? '';

export function CompetitorsPanel({ analysisId, domain: initialDomain }: { analysisId: string | null; domain: string | null }) {
  const [input, setInput] = useState(initialDomain ? host(initialDomain) : '');
  const [domain, setDomain] = useState(initialDomain ? host(initialDomain) : '');
  return (
    <div className="space-y-4">
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          setDomain(host(input));
        }}
      >
        <label className="flex min-w-[240px] flex-col gap-1 text-[12px] text-ink-secondary">
          Site
          <input className="rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 text-[13px]" value={input} onChange={(e) => setInput(e.target.value)} placeholder="example.com" />
        </label>
        <button type="submit" className="rounded-control border border-line-subtle px-3 py-1.5 text-[13px] hover:bg-elevated">Show competitors</button>
      </form>
      {!domain ? (
        <EmptyState title="Choose a site" description="Enter a domain, or open this page from an audit to use its site." />
      ) : (
        <>
          <Suggestions domain={domain} analysisId={analysisId} />
          <GapReport domain={domain} analysisId={analysisId} />
          <LiveBenchmark domain={domain} analysisId={analysisId} />
        </>
      )}
    </div>
  );
}

function Suggestions({ domain, analysisId }: { domain: string; analysisId: string | null }) {
  const qc = useQueryClient();
  const sKey = ['competitors', 'suggestions', domain, analysisId];
  const rKey = ['competitors', 'rejections', domain];
  const s = useQuery({ queryKey: sKey, queryFn: () => api.get<{ suggestions: Suggestion[] }>('/intelligence/competitors/suggestions', { domain, analysis_id: analysisId ?? undefined }) });
  const rejected = useQuery({ queryKey: rKey, queryFn: () => api.get<{ rejected: string[] }>('/intelligence/competitors/rejections', { domain }) });
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['competitors'] });
  };
  const reject = useMutation({ mutationFn: (d: string) => api.post('/intelligence/competitors/reject', { target_domain: domain, rejected_domain: d }), onSuccess: refresh });
  const restore = useMutation({ mutationFn: (d: string) => api.delete(`/intelligence/competitors/rejections?${new URLSearchParams({ domain, rejected_domain: d })}`), onSuccess: refresh });
  return (
    <section className="rounded-card border border-line-subtle bg-surface p-5" aria-label="Suggested competitors">
      <h2 className="text-[14px] font-semibold text-ink-primary">Suggested competitors</h2>
      <p className="text-[12px] text-ink-secondary">Peers of similar size and focus. Remove any that are wrong; they will not be suggested again for your organisation.</p>
      {s.isLoading ? <LoadingSkeleton rows={3} /> : null}
      {s.error ? <ErrorState error={s.error} onRetry={() => void s.refetch()} /> : null}
      {s.data && s.data.suggestions.length === 0 ? <p className="mt-2 text-[13px] text-ink-secondary">No competitors found for {domain}.</p> : null}
      <ul className="mt-2 divide-y divide-line-subtle text-[13px]">
        {(s.data?.suggestions ?? []).map((c) => (
          <li key={c.domain} className="flex flex-wrap items-center gap-x-3 py-1.5">
            <span className="font-medium text-ink-primary">{c.brand || c.domain}</span>
            <span className="text-[12px] text-ink-muted">{c.domain} · {c.category}</span>
            <button type="button" className="ml-auto text-[12px] text-ink-secondary hover:text-status-failed hover:underline" disabled={reject.isPending} onClick={() => reject.mutate(c.domain)}>
              Not a competitor
            </button>
          </li>
        ))}
      </ul>
      {reject.error || restore.error ? <ErrorState error={reject.error ?? restore.error} /> : null}
      {rejected.data?.rejected.length ? (
        <p className="mt-2 text-[12px] text-ink-muted">
          Removed:{' '}
          {rejected.data.rejected.map((d, i) => (
            <span key={d}>
              {i ? ', ' : ''}
              {d}{' '}
              <button type="button" className="text-accent hover:underline" onClick={() => restore.mutate(d)}>restore</button>
            </span>
          ))}
        </p>
      ) : null}
    </section>
  );
}

function GapReport({ domain, analysisId }: { domain: string; analysisId: string | null }) {
  const [on, setOn] = useState(false);
  const q = useQuery({
    queryKey: ['competitors', 'report', domain, analysisId],
    queryFn: () => api.get<Report>('/intelligence/competitors/report', analysisId ? { analysis_id: analysisId } : { domain }),
    enabled: on,
  });
  const comps = Array.from(new Set((q.data?.gap_matrix ?? []).flatMap((g) => Object.keys(g.competitor_scores))));
  return (
    <section className="rounded-card border border-line-subtle bg-surface p-5" aria-label="Where competitors are ahead">
      <div className="flex items-center gap-3">
        <h2 className="text-[14px] font-semibold text-ink-primary">Where competitors are ahead</h2>
        {!on ? <button type="button" className="ml-auto rounded-control border border-line-subtle px-3 py-1.5 text-[13px] hover:bg-elevated" onClick={() => setOn(true)}>Build comparison</button> : null}
      </div>
      {q.isLoading ? <LoadingSkeleton rows={4} /> : null}
      {q.error ? <ErrorState error={q.error} onRetry={() => void q.refetch()} /> : null}
      {q.data ? (
        <>
          {q.data.gap_matrix.length === 0 ? <p className="mt-2 text-[13px] text-ink-secondary">Not enough evidence to compare.</p> : (
            <div className="mt-3 overflow-x-auto">
              <table className="w-full text-[13px]">
                <thead>
                  <tr className="text-left text-[12px] text-ink-muted">
                    <th className="py-1 pr-3 font-normal">Area</th>
                    <th className="py-1 pr-3 text-right font-normal">{q.data.target_domain}</th>
                    {comps.map((c) => <th key={c} className="py-1 pr-3 text-right font-normal">{c}</th>)}
                  </tr>
                </thead>
                <tbody className="divide-y divide-line-subtle">
                  {q.data.gap_matrix.map((g) => (
                    <tr key={g.dimension_name}>
                      <td className="py-1 pr-3 text-ink-primary">{g.dimension_name}</td>
                      <td className="py-1 pr-3 text-right tabular-nums">{g.target_score ?? '—'}</td>
                      {comps.map((c) => {
                        const v = g.competitor_scores[c];
                        const ahead = v != null && g.target_score != null && v > g.target_score;
                        return <td key={c} className={cn('py-1 pr-3 text-right tabular-nums', ahead && 'text-status-failed')}>{v ?? '—'}</td>;
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {q.data.causal_explanations.map((c) => (
            <div key={c.competitor_domain} className="mt-3 text-[13px]">
              <h3 className="font-medium text-ink-primary">{c.competitor_name || c.competitor_domain}</h3>
              {c.reasons_they_outperform.length ? <ul className="list-disc pl-5 text-ink-secondary">{c.reasons_they_outperform.map((r) => <li key={r}>{r}</li>)}</ul> : null}
              {c.areas_target_wins.length ? <p className="text-[12px] text-status-ok">You lead on: {c.areas_target_wins.join(', ')}</p> : null}
            </div>
          ))}
        </>
      ) : null}
    </section>
  );
}

function LiveBenchmark({ domain, analysisId }: { domain: string; analysisId: string | null }) {
  const [a, setA] = useState('');
  const [b, setB] = useState('');
  const run = useMutation({
    mutationFn: () => api.post<Benchmark>('/intelligence/competitors/benchmark', { target_domain: domain, competitor_1_url: a, competitor_2_url: b, analysis_id: analysisId ?? undefined }),
  });
  const r = run.data;
  return (
    <section className="rounded-card border border-line-subtle bg-surface p-5" aria-label="Live side-by-side check">
      <h2 className="text-[14px] font-semibold text-ink-primary">Live side-by-side check</h2>
      <p className="text-[12px] text-ink-secondary">Loads two competitors' home pages now and scores them the same way as {domain}.</p>
      <form
        className="mt-2 flex flex-wrap items-end gap-2"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          run.mutate();
        }}
      >
        <input className="min-w-[180px] flex-1 rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 text-[13px]" aria-label="First competitor" placeholder="First competitor" required value={a} onChange={(e) => setA(e.target.value)} />
        <input className="min-w-[180px] flex-1 rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 text-[13px]" aria-label="Second competitor" placeholder="Second competitor" required value={b} onChange={(e) => setB(e.target.value)} />
        <button type="submit" className="rounded-control bg-accent px-3 py-1.5 text-[13px] font-medium text-white hover:bg-accent-hover disabled:opacity-50" disabled={run.isPending}>{run.isPending ? 'Checking…' : 'Compare'}</button>
      </form>
      {run.error ? <ErrorState error={run.error} /> : null}
      {r ? (
        <div className="mt-3 space-y-3 text-[13px]">
          <table className="w-full">
            <thead>
              <tr className="text-left text-[12px] text-ink-muted">
                <th className="py-1 font-normal">Site</th>
                {['Overall', 'SEO', 'AI search', 'Experience', 'Conversion', 'Trust'].map((h) => <th key={h} className="py-1 text-right font-normal">{h}</th>)}
              </tr>
            </thead>
            <tbody className="divide-y divide-line-subtle">
              {r.peers.map((p) => (
                <tr key={p.domain} className={p.is_target ? 'font-medium' : undefined}>
                  <td className="py-1">{p.brand_name || p.domain}{p.crawl_status !== 'SUCCESS' ? <span className="ml-2 text-[12px] text-status-failed">could not load</span> : null}</td>
                  {p.scores ? [p.scores.overall_score, p.scores.search_seo, p.scores.ai_search_geo, p.scores.experience_sxo, p.scores.conversion_cro, p.scores.brand_trust].map((v, i) => <td key={i} className="py-1 text-right tabular-nums">{v}</td>) : <td colSpan={6} className="py-1 text-right text-ink-muted">{p.error_message ?? 'Not scored'}</td>}
                </tr>
              ))}
            </tbody>
          </table>
          {r.strategic_summary ? <p className="text-ink-secondary">{r.strategic_summary}</p> : null}
          {r.vulnerability_gaps.length ? (
            <div>
              <h3 className="font-medium text-ink-primary">Where they win</h3>
              <ul className="space-y-1">
                {r.vulnerability_gaps.map((g) => <li key={g.title}><span className="text-ink-primary">{g.title}</span> <span className="text-ink-muted">({g.winning_competitor})</span>: {g.recommendation}</li>)}
              </ul>
            </div>
          ) : null}
          {r.competitive_moats.length ? (
            <div>
              <h3 className="font-medium text-ink-primary">Where you win</h3>
              <ul className="space-y-1">
                {r.competitive_moats.map((m) => <li key={m.title}><span className="text-ink-primary">{m.title}</span> <span className="text-status-ok">{m.advantage_delta}</span></li>)}
              </ul>
            </div>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}

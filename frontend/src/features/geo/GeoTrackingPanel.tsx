import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';
import { cn } from '@/lib/cn';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { Card, Pill } from './GeoSectionLayout';

/**
 * The same six buyer questions asked of every connected AI engine, run on demand and kept as a history,
 * so the score moves only when the answers move. Battlecards are read from those stored answers.
 */

interface SnapshotSummary {
  snapshot_id: string;
  timestamp: string;
  overall_score: number;
  delta_score: number | null;
  total_queries: number;
  engines_measured_count: number;
  engine_scores: Record<string, number>;
  critical_blindspots: string[];
}
interface QueryRecord {
  query_id: string;
  buyer_query: string;
  engine_name: string;
  raw_response_text: string;
  was_mentioned: boolean;
  was_cited: boolean;
  cited_urls: string[];
  competitor_cited_instead: string | null;
}
interface Trends {
  current_score: number | null;
  latest_delta: number | null;
  total_snapshots: number;
  history: SnapshotSummary[];
}
interface Battlecards {
  status: string;
  responses_analyzed: number;
  battlecards: { competitor: string; sentiment: string; mention_count: number; win_count: number; loss_count: number; summary: string; strengths: string[]; weaknesses: string[] }[];
}

const host = (d: string) => (d.replace(/^https?:\/\//, '').replace(/^www\./, '').split('/')[0] ?? '').toLowerCase();

export function GeoTrackingPanel({ domain, brand }: { domain: string; brand: string | null }) {
  const qc = useQueryClient();
  const d = host(domain);
  const trends = useQuery({ queryKey: ['geo-pipeline', 'trends', d], queryFn: () => api.get<Trends>('/geo-pipeline/trends', { domain: d, limit: 30 }) });
  const [openId, setOpenId] = useState<string | null>(null);
  const run = useMutation({
    mutationFn: () => api.post<SnapshotSummary>('/geo-pipeline/run', { domain: d, brand_name: brand || undefined }),
    onSuccess: (snap) => {
      setOpenId(snap.snapshot_id);
      void qc.invalidateQueries({ queryKey: ['geo-pipeline', 'trends', d] });
    },
  });
  const t = trends.data;
  const history = [...(t?.history ?? [])].reverse();

  return (
    <Card title="Fixed-question tracking">
      <p className="mb-2 text-[12px] text-ink-secondary">Six buyer questions, the same each time, asked of every connected AI engine. Each run uses your AI provider keys.</p>
      <div className="flex flex-wrap items-center gap-3 text-[13px]">
        {t?.current_score != null ? (
          <span className="tabular-nums text-ink-primary">
            Score {t.current_score}
            {t.latest_delta != null ? <span className={cn('ml-1', t.latest_delta >= 0 ? 'text-status-ok' : 'text-status-failed')}>({t.latest_delta >= 0 ? '+' : ''}{t.latest_delta})</span> : null}
            <span className="ml-2 text-ink-muted">{t.total_snapshots} runs</span>
          </span>
        ) : (
          <span className="text-ink-secondary">No runs for {d} yet.</span>
        )}
        <button type="button" className="ml-auto rounded-control bg-accent px-3 py-1.5 font-medium text-white hover:bg-accent-hover disabled:opacity-50" disabled={run.isPending} onClick={() => run.mutate()}>
          {run.isPending ? 'Asking the engines…' : 'Run now'}
        </button>
      </div>
      {run.error ? <ErrorState error={run.error} /> : null}
      {trends.isLoading ? <LoadingSkeleton rows={2} /> : null}
      {trends.error ? <ErrorState error={trends.error} /> : null}
      {history.length ? (
        <table className="mt-3 w-full text-[12px]">
          <thead>
            <tr className="text-left text-ink-muted">
              <th className="py-1 font-normal">When</th>
              <th className="py-1 text-right font-normal">Score</th>
              <th className="py-1 font-normal">By engine</th>
              <th className="py-1 font-normal" />
            </tr>
          </thead>
          <tbody className="divide-y divide-line-subtle">
            {history.map((s) => (
              <tr key={s.snapshot_id}>
                <td className="py-1">{new Date(s.timestamp).toLocaleString()}</td>
                <td className="py-1 text-right tabular-nums">{s.overall_score}{s.delta_score != null ? ` (${s.delta_score >= 0 ? '+' : ''}${s.delta_score})` : ''}</td>
                <td className="py-1 text-ink-secondary">{Object.entries(s.engine_scores).map(([k, v]) => `${k} ${Math.round(v)}`).join(' · ')}</td>
                <td className="py-1 text-right">
                  <button type="button" className="text-accent hover:underline" onClick={() => setOpenId(openId === s.snapshot_id ? null : s.snapshot_id)}>
                    {openId === s.snapshot_id ? 'Hide answers' : 'Answers'}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : null}
      {openId ? <SnapshotAnswers id={openId} brand={brand ?? d.split('.')[0] ?? d} /> : null}
    </Card>
  );
}

function SnapshotAnswers({ id, brand }: { id: string; brand: string }) {
  const q = useQuery({ queryKey: ['geo-pipeline', 'snapshot', id], queryFn: () => api.get<{ query_results: QueryRecord[] }>(`/geo-pipeline/snapshots/${encodeURIComponent(id)}`) });
  if (q.isLoading) return <LoadingSkeleton rows={3} />;
  if (q.error) return <ErrorState error={q.error} />;
  const rows = q.data?.query_results ?? [];
  return (
    <div className="mt-3 space-y-3">
      <ul className="divide-y divide-line-subtle text-[12px]">
        {rows.map((r) => (
          <li key={`${r.query_id}-${r.engine_name}`} className="py-1.5">
            <details>
              <summary className="flex cursor-pointer flex-wrap items-center gap-2">
                <span className="text-ink-primary">{r.buyer_query}</span>
                <span className="text-ink-muted">· {r.engine_name}</span>
                <span className="ml-auto flex gap-1">
                  <Pill tone={r.was_mentioned ? 'good' : 'bad'}>{r.was_mentioned ? 'Mentioned' : 'Not mentioned'}</Pill>
                  {r.was_cited ? <Pill tone="good">Cited</Pill> : null}
                  {r.competitor_cited_instead ? <Pill tone="warn">{r.competitor_cited_instead} cited instead</Pill> : null}
                </span>
              </summary>
              <p className="mt-1 whitespace-pre-wrap rounded-control bg-elevated p-2 text-ink-secondary">{r.raw_response_text}</p>
              {r.cited_urls.length ? <p className="mt-1 break-all text-ink-muted">Sources: {r.cited_urls.join(' · ')}</p> : null}
            </details>
          </li>
        ))}
      </ul>
      <BattlecardsFromAnswers rows={rows} brand={brand} />
    </div>
  );
}

function BattlecardsFromAnswers({ rows, brand }: { rows: QueryRecord[]; brand: string }) {
  const suggested = Array.from(new Set(rows.map((r) => r.competitor_cited_instead).filter((x): x is string => Boolean(x)))).slice(0, 8);
  const [names, setNames] = useState(suggested.join(', '));
  const make = useMutation({
    mutationFn: () =>
      api.post<Battlecards>('/geo-pipeline/battlecards', {
        brand_name: brand,
        competitors: names.split(',').map((s) => s.trim()).filter(Boolean).slice(0, 20),
        responses: rows.map((r) => ({ prompt: r.buyer_query, answer: r.raw_response_text, sources: r.cited_urls })),
      }),
  });
  return (
    <div className="rounded-control border border-line-subtle p-3 text-[12px]">
      <div className="font-medium text-ink-primary">How AI describes your competitors in these answers</div>
      <div className="mt-2 flex flex-wrap gap-2">
        <input className="min-w-[220px] flex-1 rounded-control border border-line-subtle bg-surface px-2.5 py-1.5" aria-label="Competitors" placeholder="Competitor names, comma separated" value={names} onChange={(e) => setNames(e.target.value)} />
        <button type="button" className="rounded-control border border-line-subtle px-3 py-1.5 hover:bg-elevated disabled:opacity-50" disabled={make.isPending || !names.trim()} onClick={() => make.mutate()}>Make battlecards</button>
      </div>
      {make.error ? <ErrorState error={make.error} /> : null}
      {make.data ? (
        <div className="mt-2 grid grid-cols-1 gap-2 md:grid-cols-2">
          {make.data.battlecards.map((b) => (
            <div key={b.competitor} className="rounded-control bg-elevated p-2">
              <div className="flex items-center gap-2">
                <span className="font-medium text-ink-primary">{b.competitor}</span>
                <span className="text-ink-muted">mentioned {b.mention_count} · beat you {b.win_count} · lost to you {b.loss_count}</span>
              </div>
              <p className="mt-1 text-ink-secondary">{b.summary}</p>
              {b.strengths.length ? <p className="mt-1">Seen as strong on: {b.strengths.join(', ')}</p> : null}
              {b.weaknesses.length ? <p>Seen as weak on: {b.weaknesses.join(', ')}</p> : null}
            </div>
          ))}
        </div>
      ) : null}
    </div>
  );
}

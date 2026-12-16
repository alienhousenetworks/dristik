import { useMemo, useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { api, ApiError } from '@/api/client';
import { cn } from '@/lib/cn';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { useAnalysesList } from '@/features/dashboard/api';
import { BuyerJourneys, CompetitorBakeoff, MissingSalesPages } from './AuditDeepDives';

/**
 * Why the score is what it is, and what changed against an earlier audit of the same site.
 * Both read the stored audit records, so they survive restarts and can be shown to a client.
 */

interface Dimension {
  dimension_key: string;
  dimension_label: string;
  score_or_band: string;
  weight: number;
  deduction: number;
  status_notice: string;
  supporting_evidence_ids: string[];
}
interface ScoreExplanation {
  overall_index: number;
  score_band: string;
  ai_visibility_state: string;
  dimensions: Dimension[];
  top_deductions: Array<Record<string, unknown>>;
  evidence_count: number;
}
interface ScoreChange {
  kind: string;
  scope: string;
  before: number | null;
  after: number | null;
  delta: number | null;
  explanation: string;
}
interface ScoreDiff {
  comparable: boolean;
  changes: ScoreChange[];
}

const KIND_LABEL: Record<string, string> = {
  score_movement: 'Real change',
  methodology_change: 'Scoring method changed',
  coverage_change: 'Different pages measured',
  newly_measured: 'Newly measured',
  no_longer_measured: 'No longer measured',
};

const num = (v: number | null | undefined, d = 1) => (typeof v === 'number' && Number.isFinite(v) ? v.toFixed(d).replace(/\.0$/, '') : '—');
const isNotFound = (e: unknown) => e instanceof ApiError && e.status === 404;

export function AuditInsightsPanel({ analysisId, domain }: { analysisId: string; domain: string | null }) {
  return (
    <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
      <WhyThisScore analysisId={analysisId} />
      <WhatChanged analysisId={analysisId} domain={domain} />
      <BuyerQuestions analysisId={analysisId} />
      <BuyerJourneys analysisId={analysisId} />
      <CompetitorBakeoff analysisId={analysisId} />
      <MissingSalesPages analysisId={analysisId} />
    </div>
  );
}

function WhyThisScore({ analysisId }: { analysisId: string }) {
  const q = useQuery({
    queryKey: ['analyses', 'score-explanation', analysisId],
    queryFn: () => api.get<ScoreExplanation>(`/analyses/${analysisId}/score-explanation`),
    retry: false,
  });
  const e = q.data;
  const dims = useMemo(() => [...(e?.dimensions ?? [])].sort((a, b) => b.deduction - a.deduction), [e]);

  return (
    <section className="rounded-card border border-line-subtle bg-surface p-5" aria-label="Why this score">
      <h2 className="text-[14px] font-semibold text-ink-primary">Why this score</h2>
      {q.isLoading ? <LoadingSkeleton rows={3} /> : null}
      {q.error && !isNotFound(q.error) ? <ErrorState error={q.error} /> : null}
      {isNotFound(q.error) ? <p className="mt-2 text-[13px] text-ink-secondary">This audit has no score breakdown yet. It is written when the audit completes.</p> : null}
      {e ? (
        <>
          <p className="mt-1 text-[13px] text-ink-secondary">
            <span className="text-[22px] font-semibold tabular-nums text-ink-primary">{num(e.overall_index)}</span> overall ({e.score_band.toLowerCase()}), built from{' '}
            {e.evidence_count} pieces of evidence. AI visibility: {e.ai_visibility_state.replace(/_/g, ' ').toLowerCase()}.
          </p>
          <table className="mt-3 w-full text-[13px]">
            <thead className="text-left text-[12px] text-ink-muted">
              <tr>
                <th className="py-1.5 pr-3 font-medium">Area</th>
                <th className="py-1.5 pr-3 font-medium">Score</th>
                <th className="py-1.5 pr-3 text-right font-medium">Weight</th>
                <th className="py-1.5 text-right font-medium">Points lost</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line-subtle">
              {dims.map((d) => (
                <tr key={d.dimension_key}>
                  <td className="py-1.5 pr-3">
                    <div className="text-ink-primary">{d.dimension_label}</div>
                    {d.status_notice ? <div className="text-[12px] text-ink-muted">{d.status_notice}</div> : null}
                  </td>
                  <td className="py-1.5 pr-3 text-ink-primary">{d.score_or_band}</td>
                  <td className="py-1.5 pr-3 text-right text-ink-secondary">{Math.round(d.weight * 100)}%</td>
                  <td className={cn('py-1.5 text-right', d.deduction > 0 ? 'text-status-failed' : 'text-ink-muted')}>{d.deduction > 0 ? `−${num(d.deduction)}` : '0'}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {e.top_deductions.length ? (
            <>
              <h3 className="mt-4 text-[13px] font-medium text-ink-primary">Biggest deductions</h3>
              <ul className="mt-1 space-y-1 text-[13px]">
                {e.top_deductions.slice(0, 5).map((d, i) => (
                  <li key={i} className="flex justify-between gap-3">
                    <span className="text-ink-secondary">{String(d.title ?? d.reason ?? d.finding_id ?? 'Deduction')}</span>
                    {typeof d.points === 'number' || typeof d.deduction === 'number' ? (
                      <span className="shrink-0 tabular-nums text-status-failed">−{num((d.points ?? d.deduction) as number)}</span>
                    ) : null}
                  </li>
                ))}
              </ul>
            </>
          ) : null}
        </>
      ) : null}
    </section>
  );
}

function WhatChanged({ analysisId, domain }: { analysisId: string; domain: string | null }) {
  const list = useAnalysesList(50);
  const earlier = useMemo(() => {
    const all = list.data ?? [];
    const me = all.find((a) => a.analysis_id === analysisId);
    const host = (domain ?? me?.domain ?? '').toLowerCase().replace(/^https?:\/\//, '').replace(/^www\./, '').split('/')[0];
    return all.filter(
      (a) =>
        a.analysis_id !== analysisId &&
        String(a.status).toLowerCase() === 'completed' &&
        a.domain.toLowerCase().replace(/^www\./, '') === host,
    );
  }, [list.data, analysisId, domain]);
  const [against, setAgainst] = useState<string>('');
  const chosen = against || earlier[0]?.analysis_id || '';

  const diff = useQuery({
    queryKey: ['analyses', 'score-diff', analysisId, chosen],
    queryFn: () => api.get<ScoreDiff>(`/analyses/${analysisId}/score-diff`, { against: chosen }),
    enabled: Boolean(chosen),
    retry: false,
  });
  const changes = diff.data?.changes ?? [];

  return (
    <section className="rounded-card border border-line-subtle bg-surface p-5" aria-label="What changed">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <h2 className="text-[14px] font-semibold text-ink-primary">What changed since an earlier audit</h2>
        {earlier.length ? (
          <label className="flex items-center gap-2 text-[12px] text-ink-secondary">
            Compare with
            <select
              value={chosen}
              onChange={(e) => setAgainst(e.target.value)}
              className="rounded-control border border-line-subtle bg-surface px-2 py-1 text-[13px] text-ink-primary"
            >
              {earlier.map((a) => (
                <option key={a.analysis_id} value={a.analysis_id}>
                  {(a.completed_at ?? a.started_at) ? new Date((a.completed_at ?? a.started_at) as string).toLocaleDateString() : a.analysis_id}
                  {typeof a.score_overall === 'number' ? ` · ${Math.round(a.score_overall)}` : ''}
                </option>
              ))}
            </select>
          </label>
        ) : null}
      </div>
      {!list.isLoading && earlier.length === 0 ? (
        <p className="mt-2 text-[13px] text-ink-secondary">No earlier completed audit of this site yet. Run another audit after fixes ship to see what moved.</p>
      ) : null}
      {diff.isLoading ? <LoadingSkeleton rows={3} /> : null}
      {diff.error ? <ErrorState error={diff.error} /> : null}
      {diff.data ? (
        <>
          {!diff.data.comparable ? (
            <p className="mt-2 text-[13px] text-status-degraded">
              These two audits were scored differently, so the totals are not directly comparable. Each change below says why it moved.
            </p>
          ) : null}
          {changes.length === 0 ? (
            <p className="mt-2 text-[13px] text-ink-secondary">No score changes between these audits.</p>
          ) : (
            <table className="mt-3 w-full text-[13px]">
              <thead className="text-left text-[12px] text-ink-muted">
                <tr>
                  <th className="py-1.5 pr-3 font-medium">Area</th>
                  <th className="py-1.5 pr-3 text-right font-medium">Before → after</th>
                  <th className="py-1.5 font-medium">Why</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line-subtle">
                {changes.map((c, i) => (
                  <tr key={i}>
                    <td className="py-1.5 pr-3 align-top text-ink-primary">{c.scope.replace(/_/g, ' ')}</td>
                    <td className="whitespace-nowrap py-1.5 pr-3 text-right align-top tabular-nums">
                      {num(c.before)} → {num(c.after)}{' '}
                      {typeof c.delta === 'number' && c.delta !== 0 ? (
                        <span className={c.delta > 0 ? 'text-status-ok' : 'text-status-failed'}>
                          ({c.delta > 0 ? '+' : ''}
                          {num(c.delta)})
                        </span>
                      ) : null}
                    </td>
                    <td className="py-1.5 align-top">
                      <div className="text-ink-primary">{KIND_LABEL[c.kind] ?? c.kind.replace(/_/g, ' ')}</div>
                      <div className="text-[12px] text-ink-muted">{c.explanation}</div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      ) : null}
    </section>
  );
}

interface BuyerAnswer {
  question_key: string;
  question_title: string;
  buyer_query: string;
  before_score: number;
  before_answer: string;
  before_evidence_status: string;
  evidence_snippet?: string | null;
  gap_analysis?: string | null;
  target_url?: string | null;
}

const EVIDENCE_LABEL: Record<string, { text: string; tone: string }> = {
  VERIFIED: { text: 'Answered by your pages', tone: 'text-status-ok' },
  AMBIGUOUS: { text: 'Partly answered', tone: 'text-status-degraded' },
  MISSING: { text: 'Not answered', tone: 'text-status-failed' },
};

function BuyerQuestions({ analysisId }: { analysisId: string }) {
  const sim = useMutation({
    mutationFn: () => api.post<{ status: string; commercial_evaluations: BuyerAnswer[] }>(`/analyses/${analysisId}/simulate-ai-search`),
  });
  const rows = sim.data?.commercial_evaluations ?? [];
  return (
    <section className="rounded-card border border-line-subtle bg-surface p-5 xl:col-span-2" aria-label="Buyer questions">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 className="text-[14px] font-semibold text-ink-primary">Can your pages answer buyers' questions?</h2>
          <p className="text-[12px] text-ink-secondary">
            Six questions buyers ask AI assistants (who you are, who it is for, price, alternatives, trust, return), answered only from what this audit crawled. Simulated from your pages, not observed on AI platforms.
          </p>
        </div>
        <button
          type="button"
          disabled={sim.isPending}
          onClick={() => sim.mutate()}
          className="rounded-control border border-line-subtle px-3 py-1.5 text-[13px] text-ink-primary hover:bg-elevated disabled:opacity-50"
        >
          {sim.isPending ? 'Answering…' : rows.length ? 'Run again' : 'Run the six questions'}
        </button>
      </div>
      {sim.error ? <ErrorState error={sim.error} /> : null}
      {sim.data && rows.length === 0 ? (
        <p className="mt-3 text-[13px] text-ink-secondary">No answers came back ({sim.data.status.replace(/_/g, ' ').toLowerCase()}). An AI provider may not be configured.</p>
      ) : null}
      {rows.length ? (
        <ul className="mt-3 divide-y divide-line-subtle">
          {rows.map((r) => {
            const ev = EVIDENCE_LABEL[r.before_evidence_status] ?? { text: r.before_evidence_status, tone: 'text-ink-secondary' };
            return (
              <li key={r.question_key} className="py-2.5 text-[13px]">
                <div className="flex flex-wrap items-baseline gap-x-3">
                  <span className="font-medium text-ink-primary">{r.question_title}</span>
                  <span className={cn('text-[12px]', ev.tone)}>{ev.text}</span>
                  <span className="ml-auto text-[12px] tabular-nums text-ink-muted">{r.before_score}/10</span>
                </div>
                <p className="text-[12px] text-ink-muted">“{r.buyer_query}”</p>
                <p className="mt-1 text-ink-secondary">{r.before_answer}</p>
                {r.gap_analysis ? <p className="mt-1 text-[12px] text-ink-muted">What is missing: {r.gap_analysis}</p> : null}
              </li>
            );
          })}
        </ul>
      ) : null}
    </section>
  );
}

import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { useActiveAudit } from '@/lib/useActiveAudit';
import { TrafficPanel } from './TrafficPanel';
import { useAnalysesList, type AnalysisSummary } from './api';

/**
 * Did the fixes work? Each completed audit schedules checks at 30, 60 and 90 days. A check compares
 * the audit's evidence with a later audit of the same site, finding by finding.
 */

interface OutcomeJob {
  job_id: string;
  analysis_id: string;
  horizon_days: number;
  due_at: number | string;
  status: string;
  run_id?: string | null;
  run_at?: number | null;
}
interface OutcomeRecord {
  record_id: string;
  job_id?: string | null;
  finding_id: string;
  finding_type: string;
  predicted_impact: string;
  remediated: boolean;
  evidence_condition_resolved: boolean;
  condition_detail?: string | null;
  external_metric_delta: Record<string, number | null>;
  attribution_confidence: string;
  confounds: string[];
  observed_outcome: string;
  horizon_days: number;
}
interface BenchmarkRow {
  finding_type: string;
  predicted_impact: string;
  sample_size: number;
  resolved_rate: number;
  metric_improved_rate: number;
  high_attribution_rate: number;
}

/** Store keeps epoch seconds; the schedule response uses ISO strings. */
export function dueDate(v: number | string): Date {
  return typeof v === 'number' ? new Date(v * 1000) : new Date(v);
}
const pct = (v: number) => `${Math.round(v * 100)}%`;
const words = (s: string) => s.replace(/_/g, ' ').toLowerCase();
const sameHost = (a: string, b: string) => a.toLowerCase().replace(/^www\./, '') === b.toLowerCase().replace(/^www\./, '');

export function OutcomesPage() {
  const { audit, isLoading: listLoading, error: listError } = useActiveAudit(null, 50);
  const aid = audit?.analysis_id;
  const qc = useQueryClient();
  const key = ['outcomes', aid];
  const outcomes = useQuery({
    queryKey: key,
    queryFn: () => api.get<{ jobs: OutcomeJob[]; records: OutcomeRecord[] }>(`/outcomes/${aid}`),
    enabled: Boolean(aid),
    retry: false,
  });
  const due = useQuery({ queryKey: ['outcomes', 'due'], queryFn: () => api.get<{ jobs: OutcomeJob[] }>('/outcomes/due'), retry: false });
  const bench = useQuery({ queryKey: ['outcomes', 'benchmark'], queryFn: () => api.get<{ rows: BenchmarkRow[] }>('/outcomes/benchmark/table'), retry: false });
  const all = useAnalysesList(50);
  const later = useMemo<AnalysisSummary[]>(() => {
    if (!audit) return [];
    const start = audit.completed_at ?? audit.started_at ?? '';
    return (all.data ?? []).filter(
      (a) =>
        a.analysis_id !== audit.analysis_id &&
        sameHost(a.domain, audit.domain) &&
        String(a.status).toLowerCase() === 'completed' &&
        String(a.completed_at ?? a.started_at ?? '') > start,
    );
  }, [all.data, audit]);

  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['outcomes'] });
  };
  const schedule = useMutation({ mutationFn: () => api.post('/outcomes/schedule', undefined, { analysis_id: aid }), onSuccess: refresh });

  if (listLoading) return <LoadingSkeleton rows={4} />;
  if (listError) return <ErrorState error={listError} />;
  if (!audit) return <EmptyState title="No audit selected" description="Pick an audit to see whether its fixes worked." />;

  const jobs = outcomes.data?.jobs ?? [];
  const records = outcomes.data?.records ?? [];
  const dueElsewhere = (due.data?.jobs ?? []).filter((j) => j.analysis_id !== aid);

  return (
    <div className="space-y-5">
      <PageHeader
        title="Measured outcomes"
        description={`Did the fixes from the ${audit.domain} audit work? Each check compares that audit's evidence with a later audit of the same site.`}
      />

      <TrafficPanel domain={audit.domain} analysisId={audit.analysis_id} />

      <section className="rounded-card border border-line-subtle bg-surface p-5" aria-label="Scheduled checks">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-[14px] font-semibold text-ink-primary">Checks for this audit</h2>
          {jobs.length === 0 && !outcomes.isLoading ? (
            <button
              type="button"
              disabled={schedule.isPending}
              onClick={() => schedule.mutate()}
              className="rounded-control bg-accent px-3 py-1.5 text-[13px] font-medium text-white hover:bg-accent-hover disabled:opacity-50"
            >
              {schedule.isPending ? 'Scheduling…' : 'Schedule 30, 60 and 90-day checks'}
            </button>
          ) : null}
        </div>
        {outcomes.isLoading ? <LoadingSkeleton rows={2} /> : null}
        {outcomes.error ? <ErrorState error={outcomes.error} onRetry={() => void outcomes.refetch()} /> : null}
        {schedule.error ? <ErrorState error={schedule.error} /> : null}
        {jobs.length === 0 && outcomes.data ? <p className="mt-2 text-[13px] text-ink-secondary">No checks scheduled yet.</p> : null}
        {jobs.length ? (
          <ul className="mt-3 divide-y divide-line-subtle text-[13px]">
            {jobs.map((j) => (
              <JobRow key={j.job_id} job={j} later={later} onDone={refresh} />
            ))}
          </ul>
        ) : null}
        {later.length === 0 && jobs.some((j) => j.status === 'scheduled') ? (
          <p className="mt-3 text-[12px] text-ink-muted">To run a check you need a later completed audit of {audit.domain}. Re-audit the site after the fixes ship.</p>
        ) : null}
      </section>

      {records.length ? <Records records={records} /> : null}

      {dueElsewhere.length ? (
        <section className="rounded-card border border-line-subtle bg-surface p-5" aria-label="Checks due on other audits">
          <h2 className="text-[14px] font-semibold text-ink-primary">Due on other audits ({dueElsewhere.length})</h2>
          <ul className="mt-2 space-y-1 text-[13px] text-ink-secondary">
            {dueElsewhere.slice(0, 10).map((j) => (
              <li key={j.job_id}>
                {j.horizon_days}-day check for audit <span className="font-mono text-[12px]">{j.analysis_id}</span>, due {dueDate(j.due_at).toLocaleDateString()}
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      <Benchmark rows={bench.data?.rows ?? []} loading={bench.isLoading} error={bench.error} />
    </div>
  );
}

function JobRow({ job, later, onDone }: { job: OutcomeJob; later: AnalysisSummary[]; onDone: () => void }) {
  const [against, setAgainst] = useState(later[0]?.analysis_id ?? '');
  const selected = against || later[0]?.analysis_id || '';
  const run = useMutation({
    mutationFn: () =>
      api.post('/outcomes/run', {
        analysis_id: job.analysis_id,
        job_id: job.job_id,
        horizon_days: job.horizon_days,
        current_analysis_id: selected,
      }),
    onSuccess: onDone,
  });
  const dueAt = dueDate(job.due_at);
  const isDue = dueAt.getTime() <= Date.now();
  const done = job.status !== 'scheduled';
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-2 py-2">
      <span className="w-28 font-medium text-ink-primary">{job.horizon_days}-day check</span>
      <span className={done ? 'text-status-ok' : isDue ? 'text-status-degraded' : 'text-ink-secondary'}>
        {done ? `Done${job.run_at ? ` ${new Date(job.run_at * 1000).toLocaleDateString()}` : ''}` : isDue ? `Due since ${dueAt.toLocaleDateString()}` : `Due ${dueAt.toLocaleDateString()}`}
      </span>
      {!done && later.length ? (
        <span className="ml-auto flex items-center gap-2">
          <label className="sr-only" htmlFor={`against-${job.job_id}`}>Compare with</label>
          <select
            id={`against-${job.job_id}`}
            className="rounded-control border border-line-subtle bg-surface px-2 py-1 text-[13px]"
            value={selected}
            onChange={(e) => setAgainst(e.target.value)}
          >
            {later.map((a) => (
              <option key={a.analysis_id} value={a.analysis_id}>
                Audit of {new Date(a.completed_at ?? a.started_at ?? '').toLocaleDateString()}
              </option>
            ))}
          </select>
          <button
            type="button"
            disabled={!selected || run.isPending}
            onClick={() => run.mutate()}
            className="rounded-control border border-line-subtle px-3 py-1 text-[13px] hover:bg-elevated disabled:opacity-50"
          >
            {run.isPending ? 'Checking…' : isDue ? 'Run check' : 'Run early'}
          </button>
        </span>
      ) : null}
      {run.error ? <div className="w-full"><ErrorState error={run.error} /></div> : null}
    </li>
  );
}

function Records({ records }: { records: OutcomeRecord[] }) {
  const resolved = records.filter((r) => r.evidence_condition_resolved).length;
  return (
    <section className="rounded-card border border-line-subtle bg-surface p-5" aria-label="Results">
      <h2 className="text-[14px] font-semibold text-ink-primary">Results</h2>
      <p className="mt-1 text-[13px] text-ink-secondary">
        {resolved} of {records.length} problems are gone in the later audit. Attribution says how confident we are that the fix, not something else, moved any metric.
      </p>
      <div className="mt-3 overflow-x-auto">
        <table className="w-full text-[13px]">
          <thead className="text-left text-[12px] text-ink-muted">
            <tr>
              <th className="py-1.5 pr-3 font-medium">Problem</th>
              <th className="py-1.5 pr-3 font-medium">After</th>
              <th className="py-1.5 pr-3 font-medium">Outcome</th>
              <th className="py-1.5 pr-3 font-medium">Attribution</th>
              <th className="py-1.5 font-medium">Window</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line-subtle">
            {records.map((r) => (
              <tr key={r.record_id}>
                <td className="py-1.5 pr-3 align-top">
                  <div className="text-ink-primary">{words(r.finding_type)}</div>
                  {r.condition_detail ? <div className="text-[12px] text-ink-muted">{r.condition_detail}</div> : null}
                </td>
                <td className={`py-1.5 pr-3 align-top ${r.evidence_condition_resolved ? 'text-status-ok' : 'text-status-failed'}`}>
                  {r.evidence_condition_resolved ? 'Fixed' : 'Still present'}
                </td>
                <td className="py-1.5 pr-3 align-top text-ink-secondary">
                  {words(r.observed_outcome)}
                  {r.confounds.length ? <div className="text-[12px] text-ink-muted">Other factors: {r.confounds.join(', ')}</div> : null}
                </td>
                <td className="py-1.5 pr-3 align-top text-ink-secondary">{words(r.attribution_confidence)}</td>
                <td className="py-1.5 align-top tabular-nums text-ink-secondary">{r.horizon_days} days</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function Benchmark({ rows, loading, error }: { rows: BenchmarkRow[]; loading: boolean; error: unknown }) {
  return (
    <section className="rounded-card border border-line-subtle bg-surface p-5" aria-label="Track record">
      <h2 className="text-[14px] font-semibold text-ink-primary">Track record across all audits</h2>
      <p className="mt-1 text-[12px] text-ink-secondary">How often each kind of fix actually resolved the problem and moved a metric, across every check your team has run.</p>
      {loading ? <LoadingSkeleton rows={2} /> : null}
      {error ? <ErrorState error={error} /> : null}
      {!loading && !error && rows.length === 0 ? <p className="mt-2 text-[13px] text-ink-secondary">No checks have run yet.</p> : null}
      {rows.length ? (
        <div className="mt-3 overflow-x-auto">
          <table className="w-full text-[13px]">
            <thead className="text-left text-[12px] text-ink-muted">
              <tr>
                <th className="py-1.5 pr-3 font-medium">Kind of problem</th>
                <th className="py-1.5 pr-3 font-medium">Predicted impact</th>
                <th className="py-1.5 pr-3 text-right font-medium">Checks</th>
                <th className="py-1.5 pr-3 text-right font-medium">Fixed</th>
                <th className="py-1.5 pr-3 text-right font-medium">Metric improved</th>
                <th className="py-1.5 text-right font-medium">Clearly due to fix</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line-subtle tabular-nums">
              {rows.map((r) => (
                <tr key={`${r.finding_type}-${r.predicted_impact}`}>
                  <td className="py-1.5 pr-3 text-ink-primary">{words(r.finding_type)}</td>
                  <td className="py-1.5 pr-3 text-ink-secondary">{words(r.predicted_impact)}</td>
                  <td className="py-1.5 pr-3 text-right">{r.sample_size}</td>
                  <td className="py-1.5 pr-3 text-right">{pct(r.resolved_rate)}</td>
                  <td className="py-1.5 pr-3 text-right">{pct(r.metric_improved_rate)}</td>
                  <td className="py-1.5 text-right">{pct(r.high_attribution_rate)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </section>
  );
}

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertCircle,
  CheckCircle2,
  Clock,
  Link2,
  Play,
  ShieldCheck,
  TrendingUp,
} from 'lucide-react';
import { Link } from '@/lib/projectRouting';
import { api } from '@/api/client';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';

interface OutcomeMilestone {
  job_id: string;
  deployment_id: string;
  patch_id: string;
  target_url?: string | null;
  milestone: string;
  tier: string;
  due_at: string;
  status: string;
  executed_at?: string | null;
  result?: {
    verified?: boolean;
    observed?: boolean;
    missing_connectors?: string[];
    message?: string;
    details?: string;
    reason?: string;
    waiting?: string;
    overall_verdict?: string;
    page_url?: string;
    search?: {
      state?: string;
      clicks?: { pre: number; post: number; net_lift: number; net_lift_pct: number | null; significant: boolean };
      average_position?: { pre: number | null; post: number | null; change: number | null };
      reason?: string;
    };
    ai_citations?: { state?: string; citation_rate_change_pct_points?: number; verdict?: string; reason?: string };
    conversions?: { state?: string; key_events?: { net_lift: number; significant: boolean }; reason?: string };
    value?: { state?: string; incremental_revenue?: number; basis?: string; reason?: string };
  };
}

interface MeasuredImpact {
  deployments_measured: number;
  verdicts: Record<string, number>;
  significant_net_click_lift: number;
  significant_net_impression_lift: number;
  significant_net_key_event_lift: number;
  incremental_revenue: number | null;
  incremental_revenue_basis: string[];
  per_fix: Array<{
    deployment_id: string;
    patch_id: string;
    page_url?: string | null;
    milestone: string;
    verdict: string;
    clicks_net_lift?: number | null;
    position_change?: number | null;
    ai_citation_rate_change_pct_points?: number | null;
    incremental_revenue?: number | null;
    confounded_by: string[];
  }>;
  method: string;
}

interface GrowthBoardResponse {
  analysis_id: string;
  kpis: {
    sprints_total: number;
    sprints_deployed: number;
    fixes_deployed: number;
    fixes_rolled_back: number;
    technical_certified_count: number;
    technical_pending_count: number;
    verified_outcome_observations: number;
    connector_blocked_milestones: number;
    execution_credits_invested: number;
  };
  telemetry_readiness: {
    google_search_console: boolean;
    google_analytics_4: boolean;
    live_ai_search: boolean;
  };
  milestones: OutcomeMilestone[];
  measured_impact?: MeasuredImpact;
}

const VERDICT_LABEL: Record<string, string> = {
  IMPROVED: 'Improved',
  DECLINED: 'Declined',
  MIXED: 'Mixed',
  NO_SIGNIFICANT_CHANGE: 'No significant change',
  INSUFFICIENT_DATA: 'Not enough data',
  NOT_MEASURED: 'Not measured',
  NOT_MEASURABLE: 'No page to measure',
  AWAITING_RECRAWL: 'Google has not recrawled yet',
};

function verdictClasses(verdict: string): string {
  switch (verdict) {
    case 'IMPROVED':
      return 'border-[var(--status-ok)]/40 bg-[var(--status-ok)]/15 text-[var(--status-ok)]';
    case 'DECLINED':
      return 'border-[var(--sev-critical)]/40 bg-[var(--sev-critical-bg)] text-[var(--sev-critical)]';
    case 'MIXED':
      return 'border-[var(--status-degraded)]/40 bg-[var(--status-degraded)]/15 text-[var(--status-degraded)]';
    default:
      return 'border-line-subtle bg-canvas text-ink-muted';
  }
}

function signed(n: number | null | undefined, digits = 0): string {
  if (n === null || n === undefined) return '—';
  const v = n.toFixed(digits);
  return n > 0 ? `+${v}` : v;
}

function milestoneSummary(m: OutcomeMilestone): string {
  const r = m.result;
  if (!r) return m.target_url ? `Target: ${m.target_url}` : `Due: ${new Date(m.due_at).toLocaleDateString()}`;
  if (r.overall_verdict) {
    const parts: string[] = [VERDICT_LABEL[r.overall_verdict] ?? r.overall_verdict];
    const c = r.search?.clicks;
    if (c) parts.push(`clicks ${c.pre}→${c.post} (net ${signed(c.net_lift)}${c.significant ? '' : ', not significant'})`);
    const pos = r.search?.average_position?.change;
    if (pos !== null && pos !== undefined) parts.push(`position ${signed(pos, 1)}`);
    const ai = r.ai_citations?.citation_rate_change_pct_points;
    if (ai !== undefined) parts.push(`AI citation rate ${signed(ai, 1)} pts`);
    if (r.value?.incremental_revenue !== undefined) parts.push(`revenue ${signed(r.value.incremental_revenue, 0)}`);
    return parts.join(' · ');
  }
  return r.message || r.details || r.waiting || r.reason || (m.target_url ? `Target: ${m.target_url}` : '');
}

function statusBadgeClasses(status: string): string {
  switch (status.toUpperCase()) {
    case 'COMPLETED':
      return 'border-[var(--status-ok)]/40 bg-[var(--status-ok)]/15 text-[var(--status-ok)]';
    case 'CONNECTOR_REQUIRED':
      return 'border-[var(--status-degraded)]/40 bg-[var(--status-degraded)]/15 text-[var(--status-degraded)]';
    case 'FAILED':
      return 'border-[var(--sev-critical)]/40 bg-[var(--sev-critical-bg)] text-[var(--sev-critical)]';
    case 'AWAITING_GO_LIVE':
    case 'INCONCLUSIVE':
      return 'border-[var(--status-degraded)]/40 bg-[var(--status-degraded)]/15 text-[var(--status-degraded)]';
    default:
      return 'border-line-subtle bg-canvas text-ink-muted';
  }
}

export function MonthlyGrowthBoard({ auditId }: { auditId: string | null }) {
  const queryClient = useQueryClient();

  const boardQuery = useQuery({
    queryKey: ['remediation', 'growth-board', auditId],
    queryFn: () => api.get<GrowthBoardResponse>(`/remediation/growth-board/${auditId}`),
    enabled: Boolean(auditId),
  });

  const runJobMutation = useMutation({
    mutationFn: (jobId: string) => api.post(`/remediation/outcomes/${jobId}/run`),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['remediation', 'growth-board', auditId] });
    },
  });

  if (!auditId) {
    return (
      <EmptyState
        title="Select an audit to view Monthly Growth & ROI"
        description="Deployed fixes automatically schedule T+1d technical certification and T+14d/30d/60d GSC, GA4, and AI citation attribution checks."
      />
    );
  }
  if (boardQuery.isLoading) return <LoadingSkeleton rows={5} />;
  if (boardQuery.error) {
    return <ErrorState error={boardQuery.error} onRetry={() => void boardQuery.refetch()} />;
  }

  const data = boardQuery.data;
  if (!data) return null;

  const { kpis, telemetry_readiness: tel, milestones, measured_impact: impact } = data;

  return (
    <div className="space-y-4">
      {/* KPI Strip */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <div className="rounded-card border border-line-subtle bg-surface p-3.5">
          <p className="font-mono text-[10.5px] uppercase text-ink-muted">Fixes Deployed</p>
          <p className="mt-1 text-[22px] font-semibold tabular-nums text-ink-primary">
            {kpis.fixes_deployed}
          </p>
          <p className="mt-0.5 text-[11px] text-ink-muted">
            {kpis.sprints_deployed}/{kpis.sprints_total} sprints · {kpis.fixes_rolled_back} rolled back
          </p>
        </div>

        <div className="rounded-card border border-line-subtle bg-surface p-3.5">
          <p className="font-mono text-[10.5px] uppercase text-ink-muted">T+1d Certified</p>
          <p className="mt-1 text-[22px] font-semibold tabular-nums text-[var(--status-ok)]">
            {kpis.technical_certified_count}
          </p>
          <p className="mt-0.5 text-[11px] text-ink-muted">
            {kpis.technical_pending_count} scheduled technical recrawls
          </p>
        </div>

        <div className="rounded-card border border-line-subtle bg-surface p-3.5">
          <p className="font-mono text-[10.5px] uppercase text-ink-muted">Verified Outcomes</p>
          <p className="mt-1 text-[22px] font-semibold tabular-nums text-accent">
            {kpis.verified_outcome_observations}
          </p>
          <p className="mt-0.5 text-[11px] text-ink-muted">
            {kpis.connector_blocked_milestones} awaiting GSC/GA4 telemetry
          </p>
        </div>

        <div className="rounded-card border border-line-subtle bg-surface p-3.5">
          <p className="font-mono text-[10.5px] uppercase text-ink-muted">Execution Invested</p>
          <p className="mt-1 text-[22px] font-semibold tabular-nums text-ink-primary">
            {kpis.execution_credits_invested} cr
          </p>
          <p className="mt-0.5 text-[11px] text-ink-muted">Outcomes measured per page vs rest of site</p>
        </div>
      </div>

      {/* Telemetry Readiness Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-card border border-line-subtle bg-surface px-4 py-3">
        <div className="flex flex-wrap items-center gap-3 text-[12px]">
          <span className="inline-flex items-center gap-1.5 font-semibold text-ink-primary">
            <TrendingUp className="h-4 w-4 text-accent" />
            Closed-Loop Telemetry Readiness:
          </span>
          {(
            [
              ['Google Search Console', tel.google_search_console],
              ['Google Analytics 4', tel.google_analytics_4],
              ['Live AI Citations', tel.live_ai_search],
            ] as const
          ).map(([label, ok]) => (
            <span
              key={label}
              className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 font-mono text-[10.5px] ${
                ok
                  ? 'border-[var(--status-ok)]/40 bg-[var(--status-ok)]/10 text-[var(--status-ok)]'
                  : 'border-[var(--status-degraded)]/40 bg-[var(--status-degraded)]/10 text-[var(--status-degraded)]'
              }`}
            >
              {ok ? <CheckCircle2 className="h-3 w-3" /> : <AlertCircle className="h-3 w-3" />}
              {label}
            </span>
          ))}
        </div>

        {!tel.google_search_console || !tel.google_analytics_4 ? (
          <Link
            to="/integrations"
            className="inline-flex items-center gap-1.5 rounded-control border border-accent/50 bg-accent-soft px-3 py-1 text-[11.5px] font-medium text-accent hover:bg-elevated"
          >
            <Link2 className="h-3.5 w-3.5" />
            Connect GSC / GA4 for Verified Lift
          </Link>
        ) : null}
      </div>

      {runJobMutation.error ? <ErrorState error={runJobMutation.error} /> : null}

      {/* Measured impact: what the deployed fixes actually changed on the site */}
      <div className="rounded-card border border-line-subtle bg-surface p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <TrendingUp className="h-4 w-4 text-accent" />
            <h2 className="text-[14px] font-semibold text-ink-primary">Measured impact of deployed fixes</h2>
          </div>
          <span className="font-mono text-[10.5px] text-ink-muted">
            {impact?.deployments_measured ?? 0} fixes measured
          </span>
        </div>
        {!impact || impact.deployments_measured === 0 ? (
          <p className="text-[12px] text-ink-muted">
            No fix has a measured outcome yet. Each deployed fix is compared with its own page before go-live, against
            the rest of the site as a control, at 14, 30 and 60 days.
          </p>
        ) : (
          <>
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              <div>
                <p className="font-mono text-[10.5px] uppercase text-ink-muted">Net search clicks gained</p>
                <p className="mt-1 text-[20px] font-semibold tabular-nums text-ink-primary">
                  {signed(impact.significant_net_click_lift)}
                </p>
              </div>
              <div>
                <p className="font-mono text-[10.5px] uppercase text-ink-muted">Net conversions gained</p>
                <p className="mt-1 text-[20px] font-semibold tabular-nums text-ink-primary">
                  {signed(impact.significant_net_key_event_lift)}
                </p>
              </div>
              <div>
                <p className="font-mono text-[10.5px] uppercase text-ink-muted">Incremental revenue</p>
                <p className="mt-1 text-[20px] font-semibold tabular-nums text-ink-primary">
                  {impact.incremental_revenue === null ? '—' : signed(impact.incremental_revenue)}
                </p>
                <p className="text-[10.5px] text-ink-muted">
                  {impact.incremental_revenue === null
                    ? 'Needs GA4 revenue and a significant change'
                    : impact.incremental_revenue_basis.join('; ')}
                </p>
              </div>
              <div>
                <p className="font-mono text-[10.5px] uppercase text-ink-muted">Verdicts</p>
                <div className="mt-1 flex flex-wrap gap-1">
                  {Object.entries(impact.verdicts).map(([v, n]) => (
                    <span key={v} className={`rounded border px-1.5 py-0.5 font-mono text-[10px] ${verdictClasses(v)}`}>
                      {VERDICT_LABEL[v] ?? v}: {n}
                    </span>
                  ))}
                </div>
              </div>
            </div>
            <table className="mt-3 w-full text-left text-[11.5px]">
              <thead className="font-mono text-[10px] uppercase text-ink-muted">
                <tr>
                  <th className="py-1 pr-2">Page</th>
                  <th className="py-1 pr-2">Verdict</th>
                  <th className="py-1 pr-2 text-right">Clicks (net)</th>
                  <th className="py-1 pr-2 text-right">Position</th>
                  <th className="py-1 pr-2 text-right">AI citation rate</th>
                  <th className="py-1 text-right">Revenue</th>
                </tr>
              </thead>
              <tbody>
                {impact.per_fix.map((f) => (
                  <tr key={f.deployment_id} className="border-t border-line-subtle">
                    <td className="max-w-[260px] truncate py-1.5 pr-2 text-ink-secondary" title={f.page_url ?? ''}>
                      {f.page_url ?? f.patch_id}
                      {f.confounded_by.length ? (
                        <span className="ml-1 text-[10px] text-[var(--status-degraded)]">
                          (shared with {f.confounded_by.length} other fix{f.confounded_by.length > 1 ? 'es' : ''})
                        </span>
                      ) : null}
                    </td>
                    <td className="py-1.5 pr-2">
                      <span className={`rounded border px-1.5 py-0.5 font-mono text-[10px] ${verdictClasses(f.verdict)}`}>
                        {VERDICT_LABEL[f.verdict] ?? f.verdict}
                      </span>
                    </td>
                    <td className="py-1.5 pr-2 text-right tabular-nums">{signed(f.clicks_net_lift)}</td>
                    <td className="py-1.5 pr-2 text-right tabular-nums">{signed(f.position_change, 1)}</td>
                    <td className="py-1.5 pr-2 text-right tabular-nums">
                      {f.ai_citation_rate_change_pct_points === null || f.ai_citation_rate_change_pct_points === undefined
                        ? '—'
                        : `${signed(f.ai_citation_rate_change_pct_points, 1)} pts`}
                    </td>
                    <td className="py-1.5 text-right tabular-nums">{signed(f.incremental_revenue)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="mt-2 text-[10.5px] text-ink-muted">{impact.method}</p>
          </>
        )}
      </div>

      {/* Attribution Milestones Timeline */}
      <div className="rounded-card border border-line-subtle bg-surface p-4">
        <div className="mb-3 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <ShieldCheck className="h-4 w-4 text-accent" />
            <h2 className="text-[14px] font-semibold text-ink-primary">
              Post-Deploy Verification & Attribution Milestones (T+1d / T+14d / T+30d / T+60d)
            </h2>
          </div>
          <span className="font-mono text-[11px] text-ink-muted">{milestones.length} jobs</span>
        </div>

        {milestones.length === 0 ? (
          <p className="text-[12px] text-ink-muted">
            No post-deployment verification milestones yet. Deploy a patch or Fix Sprint to automatically queue T+1d technical certification and T+14d/30d/60d ranking, AI citation, and conversion attribution checks.
          </p>
        ) : (
          <ul className="space-y-2">
            {milestones.map((m) => (
              <li
                key={m.job_id}
                className="flex flex-wrap items-center justify-between gap-3 rounded-control border border-line-subtle bg-canvas/60 px-3 py-2.5 text-[12px]"
              >
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="rounded bg-elevated px-1.5 py-0.5 font-mono text-[10.5px] font-semibold text-accent">
                      {m.milestone}
                    </span>
                    <span className="font-mono text-[11px] font-medium text-ink-primary">
                      {m.tier}
                    </span>
                    <span className="font-mono text-[10.5px] text-ink-muted">
                      patch: {m.patch_id}
                    </span>
                    <span
                      className={`rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold ${statusBadgeClasses(m.status)}`}
                    >
                      {m.status}
                    </span>
                  </div>
                  <p className="mt-1 truncate text-[11px] text-ink-secondary" title={milestoneSummary(m)}>
                    {milestoneSummary(m)}
                  </p>
                </div>

                <div className="flex items-center gap-2">
                  <span className="inline-flex items-center gap-1 font-mono text-[10.5px] text-ink-muted">
                    <Clock className="h-3 w-3" />
                    {new Date(m.due_at).toLocaleDateString()}
                  </span>
                  <button
                    type="button"
                    disabled={runJobMutation.isPending}
                    onClick={() => runJobMutation.mutate(m.job_id)}
                    className="inline-flex items-center gap-1 rounded-control border border-line-subtle bg-surface px-2.5 py-1 text-[11px] font-medium text-ink-primary hover:bg-elevated disabled:opacity-50"
                  >
                    <Play className="h-3 w-3 text-accent" />
                    Evaluate
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

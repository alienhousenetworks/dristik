import { useQuery } from '@tanstack/react-query';
import { Link } from '@/lib/projectRouting';
import { api } from '@/api/client';

interface PatchLite {
  patch_id: string;
  title: string;
  metadata_payload?: { learning_note?: string } | null;
}

interface PatchPriority {
  patch_id: string;
  rank: number;
  why_first: string;
  blocked: boolean;
}

interface PatchesResponse {
  patches?: PatchLite[];
  priority?: PatchPriority[];
  ranking_basis?: string | null;
}

interface MeasuredImpact {
  deployments_measured: number;
  verdicts: Record<string, number>;
  significant_net_click_lift: number;
  significant_net_key_event_lift: number;
  incremental_revenue: number | null;
}

interface GrowthBoardLite {
  measured_impact?: MeasuredImpact;
}

const fmt = (n: number) => (n > 0 ? `+${Math.round(n).toLocaleString()}` : Math.round(n).toLocaleString());

/** Home-page view of the value loop: what to fix first (by traffic at stake) and what fixes have measurably done. */
export function ValueLoopPanel({ analysisId }: { analysisId: string }) {
  const patches = useQuery({
    queryKey: ['remediation', 'patches', analysisId],
    queryFn: () => api.get<PatchesResponse | PatchLite[]>(`/remediation/patches/${analysisId}`),
    staleTime: 60_000,
  });
  const board = useQuery({
    queryKey: ['remediation', 'growth-board', analysisId],
    queryFn: () => api.get<GrowthBoardLite>(`/remediation/growth-board/${analysisId}`),
    staleTime: 60_000,
  });

  const data = patches.data && !Array.isArray(patches.data) ? patches.data : null;
  const titles = new Map((data?.patches ?? []).map((p) => [p.patch_id, p]));
  const next = (data?.priority ?? []).filter((p) => !p.blocked).slice(0, 5);
  const impact = board.data?.measured_impact;

  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
      <section aria-label="Fix first" className="rounded-card border border-line-subtle bg-surface p-5 lg:col-span-7">
        <div className="flex items-center justify-between">
          <h2 className="text-[15px] font-semibold text-ink-primary">Fix first</h2>
          <Link to="/remediation" className="text-[12px] font-medium text-accent hover:underline">
            Open fix queue
          </Link>
        </div>
        {patches.isLoading ? (
          <p className="mt-3 text-[13px] text-ink-muted">Ranking fixes…</p>
        ) : next.length === 0 ? (
          <p className="mt-3 text-[13px] text-ink-muted">No ready-to-apply fixes for this audit.</p>
        ) : (
          <ol className="mt-3 divide-y divide-line-subtle">
            {next.map((p) => (
              <li key={p.patch_id} className="py-2.5">
                <div className="text-[13px] font-medium text-ink-primary">
                  <span className="mr-1.5 font-mono text-ink-muted">#{p.rank}</span>
                  {titles.get(p.patch_id)?.title ?? p.patch_id}
                </div>
                <p className="mt-0.5 text-[11.5px] text-ink-muted">Why: {p.why_first}</p>
                {titles.get(p.patch_id)?.metadata_payload?.learning_note ? (
                  <p className="mt-0.5 text-[11.5px] text-ink-secondary">{titles.get(p.patch_id)?.metadata_payload?.learning_note}</p>
                ) : null}
              </li>
            ))}
          </ol>
        )}
        {data?.ranking_basis ? <p className="mt-2 text-[11px] text-ink-muted">Ranked by {data.ranking_basis}.</p> : null}
      </section>

      <section aria-label="Measured impact" className="rounded-card border border-line-subtle bg-surface p-5 lg:col-span-5">
        <div className="flex items-center justify-between">
          <h2 className="text-[15px] font-semibold text-ink-primary">Measured impact of fixes</h2>
          <Link to="/remediation" className="text-[12px] font-medium text-accent hover:underline">
            Growth board
          </Link>
        </div>
        {!impact || impact.deployments_measured === 0 ? (
          <p className="mt-3 text-[13px] text-ink-muted">
            No fix has been measured yet. Each deployed fix is compared before and after against the rest of the site once enough
            days of Search Console / GA4 data exist.
          </p>
        ) : (
          <dl className="mt-3 grid grid-cols-2 gap-3 text-[13px]">
            <div>
              <dt className="text-[11px] text-ink-muted">Fixes measured</dt>
              <dd className="font-semibold tabular-nums">{impact.deployments_measured}</dd>
            </div>
            <div>
              <dt className="text-[11px] text-ink-muted">Improved / declined</dt>
              <dd className="font-semibold tabular-nums">
                {impact.verdicts.IMPROVED ?? 0} / {(impact.verdicts.DECLINED ?? 0) + (impact.verdicts.MIXED ?? 0)}
              </dd>
            </div>
            <div>
              <dt className="text-[11px] text-ink-muted">Extra clicks (significant only)</dt>
              <dd className="font-semibold tabular-nums">{fmt(impact.significant_net_click_lift)}</dd>
            </div>
            <div>
              <dt className="text-[11px] text-ink-muted">Extra conversions</dt>
              <dd className="font-semibold tabular-nums">{fmt(impact.significant_net_key_event_lift)}</dd>
            </div>
            {impact.incremental_revenue != null ? (
              <div className="col-span-2">
                <dt className="text-[11px] text-ink-muted">Incremental revenue</dt>
                <dd className="font-semibold tabular-nums">{fmt(impact.incremental_revenue)}</dd>
              </div>
            ) : null}
          </dl>
        )}
      </section>
    </div>
  );
}

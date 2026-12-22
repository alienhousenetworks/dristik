import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Calculator } from 'lucide-react';
import { api } from '@/api/client';
import { ErrorState } from '@/components/states/DataStates';

interface RoiEstimate {
  is_available: boolean;
  status: string;
  message?: string | null;
  monthly_visitors?: number | null;
  avg_deal_size_inr?: number | null;
  current_monthly_leads?: number | null;
  current_annual_revenue_inr?: number | null;
  projected_annual_revenue_inr?: number | null;
  annual_upside_inr?: number | null;
  roi_multiple?: number | null;
  high_impact_opportunities: string[];
  methodology?: string;
}

const inputCls =
  'w-full rounded-control border border-line-subtle bg-elevated px-2.5 py-1.5 font-mono text-[12px] text-ink-primary';

function formatInr(n: number | null | undefined): string {
  if (typeof n !== 'number' || !Number.isFinite(n)) return '—';
  return `₹${Math.round(n).toLocaleString('en-IN')}`;
}

export function RoiEstimatorCard() {
  const [visitors, setVisitors] = useState('');
  const [dealSize, setDealSize] = useState('');
  const [convRatePct, setConvRatePct] = useState('1');
  const [trafficLiftPct, setTrafficLiftPct] = useState('25');
  const [croLiftPct, setCroLiftPct] = useState('20');

  const estimateMut = useMutation({
    mutationFn: () =>
      api.post<RoiEstimate>('/remediation/roi-estimate', {
        monthly_visitors: Number(visitors),
        avg_deal_size_inr: Number(dealSize),
        current_conversion_rate: Number(convRatePct) / 100,
        expected_traffic_lift_pct: Number(trafficLiftPct) / 100,
        expected_cro_lift_pct: Number(croLiftPct) / 100,
      }),
  });

  const canSubmit = Number(visitors) > 0 && Number(dealSize) > 0 && !estimateMut.isPending;
  const r = estimateMut.data;

  return (
    <section
      className="space-y-4 rounded-card border border-line-subtle bg-surface p-5"
      aria-label="ROI Estimator"
    >
      <div>
        <h2 className="flex items-center gap-2 text-[14px] font-semibold text-ink-primary">
          <Calculator className="h-4 w-4 text-accent" />
          Remediation ROI Estimator
        </h2>
        <p className="mt-0.5 text-[12px] text-ink-secondary">
          Enter your site&apos;s real traffic and deal size to estimate potential annual revenue upside from fixing audit issues.
        </p>
      </div>

      <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
        <label className="space-y-1 text-[11px] text-ink-secondary">
          Monthly visitors
          <input
            type="number"
            min={1}
            placeholder="e.g. 15000"
            value={visitors}
            onChange={(e) => setVisitors(e.target.value)}
            className={inputCls}
          />
        </label>
        <label className="space-y-1 text-[11px] text-ink-secondary">
          Avg. deal size (₹)
          <input
            type="number"
            min={1}
            placeholder="e.g. 25000"
            value={dealSize}
            onChange={(e) => setDealSize(e.target.value)}
            className={inputCls}
          />
        </label>
        <label className="space-y-1 text-[11px] text-ink-secondary">
          Conv. rate (%)
          <input
            type="number"
            step="0.1"
            min={0.01}
            value={convRatePct}
            onChange={(e) => setConvRatePct(e.target.value)}
            className={inputCls}
          />
        </label>
        <label className="space-y-1 text-[11px] text-ink-secondary">
          Traffic lift (%)
          <input
            type="number"
            min={0}
            value={trafficLiftPct}
            onChange={(e) => setTrafficLiftPct(e.target.value)}
            className={inputCls}
          />
        </label>
        <label className="space-y-1 text-[11px] text-ink-secondary">
          CRO lift (%)
          <input
            type="number"
            min={0}
            value={croLiftPct}
            onChange={(e) => setCroLiftPct(e.target.value)}
            className={inputCls}
          />
        </label>
      </div>

      <button
        type="button"
        disabled={!canSubmit}
        onClick={() => estimateMut.mutate()}
        className="rounded-control bg-accent px-4 py-1.5 text-[12px] font-medium text-white hover:bg-accent-hover disabled:opacity-50"
      >
        {estimateMut.isPending ? 'Calculating…' : 'Estimate ROI'}
      </button>

      {estimateMut.error ? <ErrorState error={estimateMut.error} /> : null}

      {r ? (
        <div className="space-y-3 rounded-control border border-line-subtle bg-elevated/60 p-4">
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <div>
              <div className="text-[11px] text-ink-muted">Current annual revenue</div>
              <div className="font-mono text-[15px] font-semibold tabular-nums text-ink-primary">
                {formatInr(r.current_annual_revenue_inr)}
              </div>
            </div>
            <div>
              <div className="text-[11px] text-ink-muted">Projected annual revenue</div>
              <div className="font-mono text-[15px] font-semibold tabular-nums text-ink-primary">
                {formatInr(r.projected_annual_revenue_inr)}
              </div>
            </div>
            <div>
              <div className="text-[11px] text-ink-muted">Estimated annual upside</div>
              <div className="font-mono text-[15px] font-semibold tabular-nums text-[var(--status-ok)]">
                {formatInr(r.annual_upside_inr)}
              </div>
            </div>
            <div>
              <div className="text-[11px] text-ink-muted">Estimated ROI multiple</div>
              <div className="font-mono text-[15px] font-semibold tabular-nums text-accent">
                {typeof r.roi_multiple === 'number' ? `${r.roi_multiple}×` : '—'}
              </div>
            </div>
          </div>
          {r.high_impact_opportunities?.length ? (
            <ul className="list-disc space-y-1 pl-4 text-[12px] text-ink-secondary">
              {r.high_impact_opportunities.map((op, i) => (
                <li key={i}>{op}</li>
              ))}
            </ul>
          ) : null}
          {r.methodology ? (
            <div className="text-[11px] text-ink-muted">Methodology: {r.methodology}</div>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}

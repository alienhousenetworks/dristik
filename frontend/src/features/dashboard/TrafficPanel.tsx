import { useQuery } from '@tanstack/react-query';
import { api } from '@/api/client';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';

/**
 * The traffic side of outcomes: what Google Search sends, what AI assistants send, and how those
 * visits convert. Each block says plainly when its source is not connected.
 */

interface SearchConsole {
  is_connected: boolean;
  status: string;
  connection_status_message?: string | null;
  total_monthly_clicks: number;
  total_monthly_impressions: number;
  average_ctr: number;
  average_position: number;
  top_ranking_keywords: { query: string; current_position: number; monthly_clicks: number; monthly_impressions: number }[];
}
interface AiReferrals {
  status: string;
  ai_referred_sessions: number;
  ai_attributed_conversions: number;
  ai_assisted_conversions: number;
  ai_attributed_revenue: number;
  base_currency: string;
  by_source: { ai_platform: string; sessions: number; conversions: number; revenue: number }[];
  top_landing_pages: { page?: string; url?: string; sessions?: number }[];
  disclosure: string;
}
interface Conversions {
  eligible_visitors: number;
  conversions: number;
  conversion_rate_pct: number | null;
  checkout_completion_rate_pct: number | null;
  cart_abandonment_rate_pct: number | null;
  reconciled_net_revenue: number;
  base_currency: string;
  disclosure: string;
}

const money = (v: number, c: string) => new Intl.NumberFormat(undefined, { style: 'currency', currency: c || 'INR', maximumFractionDigits: 0 }).format(v);
const pct = (v: number | null | undefined) => (v == null ? '—' : `${v.toFixed(1)}%`);

function Stat({ label, value }: { label: string; value: string | number }) {
  return (
    <div>
      <div className="text-[12px] text-ink-muted">{label}</div>
      <div className="text-[18px] font-semibold tabular-nums text-ink-primary">{typeof value === 'number' ? value.toLocaleString() : value}</div>
    </div>
  );
}

export function TrafficPanel({ domain, analysisId }: { domain: string; analysisId: string }) {
  const host = domain.replace(/^https?:\/\//, '').replace(/^www\./, '').split('/')[0] ?? domain;
  const gsc = useQuery({ queryKey: ['traffic', 'gsc', analysisId], queryFn: () => api.get<SearchConsole>('/intelligence/search-console', { analysis_id: analysisId, domain: host }), retry: false });
  const ai = useQuery({ queryKey: ['traffic', 'ai', host], queryFn: () => api.get<AiReferrals>(`/enterprise/ai-referrals/${encodeURIComponent(host)}`), retry: false });
  const conv = useQuery({ queryKey: ['traffic', 'conv', host], queryFn: () => api.get<Conversions>(`/enterprise/attribution/${encodeURIComponent(host)}`), retry: false });
  return (
    <section className="rounded-card border border-line-subtle bg-surface p-5" aria-label="Traffic and conversions">
      <h2 className="text-[14px] font-semibold text-ink-primary">Traffic and conversions for {host}</h2>
      <div className="mt-3 grid grid-cols-1 gap-6 lg:grid-cols-3">
        <div>
          <h3 className="text-[13px] font-medium text-ink-primary">Google Search, last 28 days</h3>
          {gsc.isLoading ? <LoadingSkeleton rows={2} /> : null}
          {gsc.error ? <ErrorState error={gsc.error} /> : null}
          {gsc.data && !gsc.data.is_connected ? <p className="mt-1 text-[13px] text-ink-secondary">{gsc.data.connection_status_message || 'Search Console is not connected.'} <a className="text-accent hover:underline" href="/integrations">Connect</a></p> : null}
          {gsc.data?.is_connected ? (
            <>
              <div className="mt-2 grid grid-cols-2 gap-3">
                <Stat label="Clicks" value={gsc.data.total_monthly_clicks} />
                <Stat label="Impressions" value={gsc.data.total_monthly_impressions} />
                <Stat label="Click rate" value={pct(gsc.data.average_ctr)} />
                <Stat label="Average position" value={gsc.data.average_position.toFixed(1)} />
              </div>
              <ul className="mt-2 text-[12px]">
                {gsc.data.top_ranking_keywords.slice(0, 5).map((k) => (
                  <li key={k.query} className="flex gap-2"><span className="flex-1 truncate text-ink-secondary">{k.query}</span><span className="tabular-nums text-ink-muted">{k.monthly_clicks} clicks · pos {k.current_position.toFixed(1)}</span></li>
                ))}
              </ul>
            </>
          ) : null}
        </div>
        <div>
          <h3 className="text-[13px] font-medium text-ink-primary">Visits from AI assistants</h3>
          {ai.isLoading ? <LoadingSkeleton rows={2} /> : null}
          {ai.error ? <ErrorState error={ai.error} /> : null}
          {ai.data && ai.data.status !== 'MEASURED' ? <p className="mt-1 text-[13px] text-ink-secondary">No AI-referred visits recorded. Install the tracking snippet to measure them.</p> : null}
          {ai.data?.status === 'MEASURED' ? (
            <>
              <div className="mt-2 grid grid-cols-2 gap-3">
                <Stat label="Visits" value={ai.data.ai_referred_sessions} />
                <Stat label="Conversions" value={ai.data.ai_attributed_conversions} />
                <Stat label="Helped convert" value={ai.data.ai_assisted_conversions} />
                <Stat label="Revenue" value={money(ai.data.ai_attributed_revenue, ai.data.base_currency)} />
              </div>
              <ul className="mt-2 text-[12px]">
                {ai.data.by_source.map((s) => (
                  <li key={s.ai_platform} className="flex gap-2"><span className="flex-1 text-ink-secondary">{s.ai_platform}</span><span className="tabular-nums text-ink-muted">{s.sessions} visits · {s.conversions} conv.</span></li>
                ))}
              </ul>
            </>
          ) : null}
          {ai.data ? <p className="mt-2 text-[11px] text-ink-muted">{ai.data.disclosure}</p> : null}
        </div>
        <div>
          <h3 className="text-[13px] font-medium text-ink-primary">Conversions</h3>
          {conv.isLoading ? <LoadingSkeleton rows={2} /> : null}
          {conv.error ? <ErrorState error={conv.error} /> : null}
          {conv.data && conv.data.eligible_visitors === 0 ? <p className="mt-1 text-[13px] text-ink-secondary">No visits recorded by the tracking snippet yet.</p> : null}
          {conv.data && conv.data.eligible_visitors > 0 ? (
            <div className="mt-2 grid grid-cols-2 gap-3">
              <Stat label="Visitors" value={conv.data.eligible_visitors} />
              <Stat label="Conversion rate" value={pct(conv.data.conversion_rate_pct)} />
              <Stat label="Checkout completed" value={pct(conv.data.checkout_completion_rate_pct)} />
              <Stat label="Net revenue" value={money(conv.data.reconciled_net_revenue, conv.data.base_currency)} />
            </div>
          ) : null}
          {conv.data ? <p className="mt-2 text-[11px] text-ink-muted">{conv.data.disclosure}</p> : null}
        </div>
      </div>
    </section>
  );
}

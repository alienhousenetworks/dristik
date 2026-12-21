import { useState, type FormEvent } from 'react';
import { useMutation } from '@tanstack/react-query';
import { api } from '@/api/client';
import { Link } from '@/lib/projectRouting';
import { ErrorState } from '@/components/states/DataStates';

/**
 * Keyword tools in the SEO workspace. Rank tracking itself lives in one place, Position Tracking
 * (per project and market, budgets, rank-drop alerts and the ranking update email); the older
 * organisation-level tracker was merged into it. This panel links there and keeps the competitor
 * keyword-gap finder.
 */

interface Gap {
  total_missing_keywords: number;
  total_weak_keywords: number;
  total_opportunity_traffic: number;
  summary: string;
  opportunities: { keyword: string; search_volume: number; competitor_domain: string; competitor_rank: number; target_rank: number | null; gap_type: string; recommended_action: string; estimated_monthly_visits_opportunity: number }[];
}

const input = 'rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 text-[13px]';
const list = (s: string) => s.split(',').map((x) => x.trim()).filter(Boolean);

export function RankTrackingPanel({ domain }: { domain: string | null }) {
  return (
    <section aria-label="Rank tracking" className="rounded-card border border-line-subtle bg-surface p-4 text-[13px]">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="font-semibold text-ink-primary">Rank tracking</h3>
          <p className="text-[12px] text-ink-secondary">Add keywords, run checks, see history, competitors, alerts and the daily update email in Position Tracking.</p>
        </div>
        <Link to="/seo/position-tracking" className="rounded-control bg-accent px-3 py-1.5 font-medium text-white hover:bg-accent-hover">Open Position Tracking</Link>
      </div>
      {domain ? <KeywordGap domain={domain} /> : null}
    </section>
  );
}

function KeywordGap({ domain }: { domain: string }) {
  const [rivals, setRivals] = useState('');
  const gap = useMutation({ mutationFn: () => api.post<Gap>('/intelligence/keywords/gap', { target_domain: domain, competitor_domains: list(rivals) }) });
  return (
    <details className="mt-4 rounded-control border border-line-subtle p-3 text-[13px]">
      <summary className="cursor-pointer font-medium text-ink-primary">Keywords competitors rank for and you don't</summary>
      <form
        className="mt-2 flex flex-wrap gap-2"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          gap.mutate();
        }}
      >
        <input className={`${input} min-w-[240px] flex-1`} aria-label="Competitors to compare" placeholder="Competitors, comma separated" required value={rivals} onChange={(e) => setRivals(e.target.value)} />
        <button type="submit" className="rounded-control border border-line-subtle px-3 py-1.5 text-[13px] hover:bg-elevated disabled:opacity-50" disabled={gap.isPending}>{gap.isPending ? 'Comparing…' : 'Find gaps'}</button>
      </form>
      {gap.error ? <ErrorState error={gap.error} /> : null}
      {gap.data ? (
        <div className="mt-2 space-y-2">
          <p className="text-[12px] text-ink-secondary">
            {gap.data.total_missing_keywords} missing, {gap.data.total_weak_keywords} on page 2. {gap.data.summary}
          </p>
          <ul className="max-h-72 divide-y divide-line-subtle overflow-y-auto">
            {gap.data.opportunities.slice(0, 50).map((o) => (
              <li key={`${o.keyword}-${o.competitor_domain}`} className="py-1">
                <div className="flex flex-wrap gap-x-3">
                  <span className="text-ink-primary">{o.keyword}</span>
                  <span className="text-[12px] text-ink-muted">{o.search_volume.toLocaleString()} searches/mo · {o.competitor_domain} at {o.competitor_rank} · you at {o.target_rank ?? 'none'}</span>
                </div>
                <p className="text-[12px] text-ink-secondary">{o.recommended_action}</p>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </details>
  );
}

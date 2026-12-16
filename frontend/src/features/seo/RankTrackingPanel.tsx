import { useState, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';
import { cn } from '@/lib/cn';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';

/**
 * Rank tracking for the organisation: add keywords, fetch today's positions, open one keyword's
 * history and who outranks it, and find keywords competitors rank for that this site does not.
 */

interface Keyword {
  keyword_id: string;
  domain: string;
  keyword: string;
  current_position: number | null;
  best_position: number | null;
  position_delta: number;
  has_ai_overview: boolean;
  search_volume: number;
}
interface Snapshot {
  snapshot_date: string;
  position: number | null;
  ranking_url: string | null;
  has_ai_overview: boolean;
  has_featured_snippet: boolean;
}
interface CompRank {
  competitor_domain: string;
  position: number | null;
  ranking_url: string | null;
  snapshot_date: string;
}
interface SyncResult {
  status?: string;
  synced_count: number;
  failed_count?: number;
  message?: string;
}
interface Gap {
  total_missing_keywords: number;
  total_weak_keywords: number;
  total_opportunity_traffic: number;
  summary: string;
  opportunities: { keyword: string; search_volume: number; competitor_domain: string; competitor_rank: number; target_rank: number | null; gap_type: string; recommended_action: string; estimated_monthly_visits_opportunity: number }[];
}

const KEY = ['seo', 'tracked-keywords'];
const input = 'rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 text-[13px]';
const list = (s: string) => s.split(',').map((x) => x.trim()).filter(Boolean);

export function RankTrackingPanel({ domain }: { domain: string | null }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: [...KEY, 'all'], queryFn: () => api.get<Keyword[]>('/intelligence/keywords') });
  const [open, setOpen] = useState<string | null>(null);
  const [kw, setKw] = useState('');
  const [rivals, setRivals] = useState('');
  const refresh = () => void qc.invalidateQueries({ queryKey: ['seo'] });
  const add = useMutation({
    mutationFn: () => api.post('/intelligence/keywords', { project_id: '', domain, keyword: kw.trim() }),
    onSuccess: () => {
      setKw('');
      refresh();
    },
  });
  const remove = useMutation({ mutationFn: (id: string) => api.delete(`/intelligence/keywords/${encodeURIComponent(id)}`), onSuccess: refresh });
  const sync = useMutation({
    mutationFn: () => api.post<SyncResult>('/intelligence/keywords/sync', { project_id: '', domain, competitor_domains: list(rivals) }),
    onSuccess: refresh,
  });
  const rows = (q.data ?? []).filter((k) => !domain || k.domain.replace(/^www\./, '') === domain.replace(/^www\./, ''));

  return (
    <section className="rounded-card border border-line-subtle bg-surface p-5" aria-label="Rank tracking">
      <h2 className="text-[14px] font-semibold text-ink-primary">Rank tracking{domain ? ` for ${domain}` : ''}</h2>
      <p className="text-[12px] text-ink-secondary">Positions come from your connected rank data provider. A lookup that fails keeps the last known position.</p>
      {domain ? (
        <form
          className="mt-3 flex flex-wrap items-end gap-2"
          onSubmit={(e: FormEvent) => {
            e.preventDefault();
            add.mutate();
          }}
        >
          <input className={`${input} min-w-[220px] flex-1`} aria-label="Keyword to track" placeholder="Keyword to track" required value={kw} onChange={(e) => setKw(e.target.value)} />
          <button type="submit" className="rounded-control border border-line-subtle px-3 py-1.5 text-[13px] hover:bg-elevated disabled:opacity-50" disabled={add.isPending}>Track</button>
        </form>
      ) : (
        <p className="mt-2 text-[12px] text-ink-muted">Select an audit to add keywords for its site.</p>
      )}
      {add.error ? <ErrorState error={add.error} /> : null}
      {domain && rows.length ? (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <input className={`${input} min-w-[220px] flex-1`} aria-label="Competitors to record" placeholder="Competitors to record, comma separated (optional)" value={rivals} onChange={(e) => setRivals(e.target.value)} />
          <button type="button" className="rounded-control bg-accent px-3 py-1.5 text-[13px] font-medium text-white hover:bg-accent-hover disabled:opacity-50" disabled={sync.isPending} onClick={() => sync.mutate()}>
            {sync.isPending ? 'Fetching positions…' : 'Fetch positions now'}
          </button>
        </div>
      ) : null}
      {sync.data ? (
        <p className={cn('mt-2 text-[12px]', sync.data.status === 'NOT_CONFIGURED' || sync.data.status === 'FAILED' ? 'text-status-degraded' : 'text-status-ok')}>
          {sync.data.status === 'NOT_CONFIGURED'
            ? sync.data.message
            : `${sync.data.synced_count} updated${sync.data.failed_count ? `, ${sync.data.failed_count} could not be fetched and kept their last position` : ''}.`}
        </p>
      ) : null}
      {sync.error || remove.error ? <ErrorState error={sync.error ?? remove.error} /> : null}
      {q.isLoading ? <LoadingSkeleton rows={3} /> : null}
      {q.error ? <ErrorState error={q.error} /> : null}
      {rows.length ? (
        <table className="mt-3 w-full text-[13px]">
          <thead>
            <tr className="text-left text-[12px] text-ink-muted">
              <th className="py-1 font-normal">Keyword</th>
              <th className="py-1 text-right font-normal">Position</th>
              <th className="py-1 text-right font-normal">Change</th>
              <th className="py-1 text-right font-normal">Best</th>
              <th className="py-1" />
            </tr>
          </thead>
          <tbody className="divide-y divide-line-subtle">
            {rows.map((k) => (
              <KeywordRow key={k.keyword_id} k={k} open={open === k.keyword_id} onToggle={() => setOpen(open === k.keyword_id ? null : k.keyword_id)} onRemove={() => remove.mutate(k.keyword_id)} />
            ))}
          </tbody>
        </table>
      ) : null}
      {domain ? <KeywordGap domain={domain} /> : null}
    </section>
  );
}

function KeywordRow({ k, open, onToggle, onRemove }: { k: Keyword; open: boolean; onToggle: () => void; onRemove: () => void }) {
  return (
    <>
      <tr>
        <td className="py-1.5">
          <button type="button" className="text-left text-ink-primary hover:underline" aria-expanded={open} onClick={onToggle}>{k.keyword}</button>
          {k.has_ai_overview ? <span className="ml-2 text-[11px] text-ink-muted">AI overview shown</span> : null}
        </td>
        <td className="py-1.5 text-right tabular-nums">{k.current_position ?? 'Not in top 100'}</td>
        <td className={cn('py-1.5 text-right tabular-nums', k.position_delta > 0 ? 'text-status-ok' : k.position_delta < 0 ? 'text-status-failed' : 'text-ink-muted')}>
          {k.position_delta > 0 ? `+${k.position_delta}` : k.position_delta || '—'}
        </td>
        <td className="py-1.5 text-right tabular-nums text-ink-secondary">{k.best_position ?? '—'}</td>
        <td className="py-1.5 text-right">
          <button type="button" className="text-[12px] text-ink-secondary hover:text-status-failed hover:underline" onClick={onRemove}>Stop tracking</button>
        </td>
      </tr>
      {open ? (
        <tr>
          <td colSpan={5} className="bg-elevated/40 px-3 py-2">
            <KeywordDetail keywordId={k.keyword_id} />
          </td>
        </tr>
      ) : null}
    </>
  );
}

function KeywordDetail({ keywordId }: { keywordId: string }) {
  const h = useQuery({ queryKey: [...KEY, keywordId, 'history'], queryFn: () => api.get<Snapshot[]>(`/intelligence/keywords/${encodeURIComponent(keywordId)}/history`, { days: 90 }) });
  const c = useQuery({ queryKey: [...KEY, keywordId, 'competitors'], queryFn: () => api.get<CompRank[]>(`/intelligence/keywords/${encodeURIComponent(keywordId)}/competitors`) });
  return (
    <div className="grid grid-cols-1 gap-4 text-[12px] md:grid-cols-2">
      <div>
        <h3 className="mb-1 font-medium text-ink-primary">Last 90 days</h3>
        {h.isLoading ? <LoadingSkeleton rows={2} /> : null}
        {h.error ? <ErrorState error={h.error} /> : null}
        {h.data && h.data.length === 0 ? <p className="text-ink-muted">No positions recorded yet.</p> : null}
        <ul className="max-h-48 overflow-y-auto">
          {(h.data ?? []).map((s) => (
            <li key={s.snapshot_date} className="flex gap-3">
              <span className="w-24 text-ink-muted">{s.snapshot_date}</span>
              <span className="w-10 text-right tabular-nums text-ink-primary">{s.position ?? '—'}</span>
              <span className="truncate text-ink-muted">{s.ranking_url ?? ''}</span>
            </li>
          ))}
        </ul>
      </div>
      <div>
        <h3 className="mb-1 font-medium text-ink-primary">Competitors on this search</h3>
        {c.error ? <ErrorState error={c.error} /> : null}
        {c.data && c.data.length === 0 ? <p className="text-ink-muted">No competitor positions recorded. Add competitors before fetching positions.</p> : null}
        <ul>
          {(c.data ?? []).map((r) => (
            <li key={`${r.competitor_domain}-${r.snapshot_date}`} className="flex gap-3">
              <span className="flex-1 text-ink-primary">{r.competitor_domain}</span>
              <span className="tabular-nums">{r.position ?? 'Not in top 100'}</span>
            </li>
          ))}
        </ul>
      </div>
    </div>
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

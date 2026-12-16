import { useQuery } from '@tanstack/react-query';
import { api } from '@/api/client';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';

/** For one buyer question: which pages AI answers actually cited, yours and others'. */
interface Cited {
  runs: number;
  engines: string[];
  competitor_pages: { url: string; times: number; engines: string[] }[];
  own_pages: Record<string, number>;
  own_cited_runs: number;
}

export function CitedPages({ pid, promptId, promptText }: { pid: string; promptId: string | null; promptText: string }) {
  const q = useQuery({
    queryKey: ['readiness', pid, 'cited', promptId ?? promptText],
    queryFn: () => api.get<Cited>(`/projects/${pid}/readiness/citation/cited`, promptId ? { prompt_id: promptId } : { prompt_text: promptText }),
  });
  if (q.isLoading) return <LoadingSkeleton rows={2} />;
  if (q.error) return <ErrorState error={q.error} />;
  const d = q.data;
  if (!d) return null;
  if (!d.runs) return <p className="text-[12px] text-ink-muted">No observed AI answers for this question yet.</p>;
  const own = Object.entries(d.own_pages ?? {}).sort((a, b) => b[1] - a[1]);
  return (
    <div className="grid grid-cols-1 gap-4 text-[12px] md:grid-cols-2">
      <div>
        <h4 className="font-medium text-ink-primary">Your pages ({d.own_cited_runs} of {d.runs} answers)</h4>
        {own.length === 0 ? <p className="text-ink-muted">None of your pages were cited.</p> : null}
        <ul>{own.map(([u, n]) => <li key={u} className="flex gap-2"><span className="flex-1 truncate text-ink-secondary">{u}</span><span className="tabular-nums">{n}×</span></li>)}</ul>
      </div>
      <div>
        <h4 className="font-medium text-ink-primary">Other pages cited instead</h4>
        <ul>
          {(d.competitor_pages ?? []).map((p) => (
            <li key={p.url} className="flex gap-2">
              <a className="flex-1 truncate text-accent hover:underline" href={p.url} target="_blank" rel="noreferrer">{p.url}</a>
              <span className="tabular-nums text-ink-muted">{p.times}× · {p.engines.join(', ')}</span>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

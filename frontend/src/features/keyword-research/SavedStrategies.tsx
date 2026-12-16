import { useState, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';
import { ErrorState } from '@/components/states/DataStates';
import type { StrategyPayload } from '@/features/projects/api';

/** Keep a built keyword strategy under a name and open it again later without paying for a rebuild. */

interface SavedStrategy { strategy_id: string; name: string; created_at: string; cluster_count: number; keyword_count: number; plan: StrategyPayload }

export function SavedStrategies({ projectId, current, onOpen }: { projectId: string; current: StrategyPayload | undefined; onOpen: (plan: StrategyPayload) => void }) {
  const qc = useQueryClient();
  const key = ['projects', projectId, 'keyword-strategies'];
  const list = useQuery({ queryKey: key, queryFn: () => api.get<{ strategies: SavedStrategy[] }>(`/projects/${projectId}/keywords/strategies`) });
  const [name, setName] = useState('');
  const save = useMutation({
    mutationFn: () => api.post(`/projects/${projectId}/keywords/strategies`, { name: name.trim(), plan: current }),
    onSuccess: () => {
      setName('');
      void qc.invalidateQueries({ queryKey: key });
    },
  });
  const rows = list.data?.strategies ?? [];
  return (
    <div className="flex flex-wrap items-center gap-2 text-[12px]">
      {rows.length ? (
        <select
          className="rounded-control border border-line-subtle bg-surface px-2 py-1.5"
          aria-label="Open a saved strategy"
          value=""
          onChange={(e) => {
            const s = rows.find((r) => r.strategy_id === e.target.value);
            if (s) onOpen(s.plan);
          }}
        >
          <option value="">Open a saved strategy…</option>
          {rows.map((r) => (
            <option key={r.strategy_id} value={r.strategy_id}>
              {r.name} · {r.keyword_count} keywords · {new Date(r.created_at).toLocaleDateString()}
            </option>
          ))}
        </select>
      ) : null}
      {current && current.status === 'ESTIMATED' ? (
        <form
          className="ml-auto flex gap-2"
          onSubmit={(e: FormEvent) => {
            e.preventDefault();
            save.mutate();
          }}
        >
          <input className="rounded-control border border-line-subtle bg-surface px-2 py-1.5" aria-label="Strategy name" placeholder="Name this strategy" required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />
          <button type="submit" className="rounded-control border border-line-subtle px-3 py-1.5 hover:bg-elevated disabled:opacity-50" disabled={save.isPending}>{save.isSuccess && !name ? 'Saved' : 'Save'}</button>
        </form>
      ) : null}
      {save.error ? <ErrorState error={save.error} /> : null}
    </div>
  );
}

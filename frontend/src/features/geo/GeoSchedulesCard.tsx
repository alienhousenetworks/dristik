import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';
import { ErrorState } from '@/components/states/DataStates';
import type { GeoSchedule } from './geoTypes';

const fmt = (s?: string | null) => (s ? new Date(s).toLocaleString() : null);
const TONE: Record<string, string> = { COMPLETED: 'text-status-ok', PARTIAL: 'text-status-degraded', FAILED: 'text-status-failed', RUNNING: 'text-accent' };

/** Scheduled GEO monitoring: each due schedule runs a monitoring-mode GEO audit on live providers. */
export function GeoSchedulesCard({ domain, schedules }: { domain: string | null | undefined; schedules: GeoSchedule[] }) {
  const qc = useQueryClient();
  const [cadence, setCadence] = useState('weekly');
  const refresh = () => void qc.invalidateQueries({ queryKey: ['geo', 'schedules'] });
  const create = useMutation({ mutationFn: () => api.post('/geo/monitoring/schedules', { domain, cadence }), onSuccess: refresh });
  const update = useMutation({
    mutationFn: ({ id, body }: { id: string; body: Record<string, unknown> }) => api.patch(`/geo/monitoring/schedules/${id}`, body),
    onSuccess: refresh,
  });
  const run = useMutation({ mutationFn: (id: string) => api.post(`/geo/monitoring/schedules/${id}/run`, {}), onSuccess: refresh });
  const remove = useMutation({ mutationFn: (id: string) => api.delete(`/geo/monitoring/schedules/${id}`), onSuccess: refresh });
  const busy = create.isPending || update.isPending || run.isPending || remove.isPending;
  const error = create.error ?? update.error ?? run.error ?? remove.error;

  return (
    <div className="space-y-2 text-[12px]">
      {schedules.length === 0 ? <p className="text-ink-muted">No monitoring schedules for this domain.</p> : (
        <ul className="divide-y divide-line-subtle">
          {schedules.map((s) => (
            <li key={s.schedule_id} className="flex flex-wrap items-center gap-2 py-1.5">
              <select aria-label="Cadence" value={s.cadence ?? 'weekly'} disabled={busy} onChange={(e) => update.mutate({ id: s.schedule_id, body: { cadence: e.target.value } })} className="rounded-control border border-line-subtle bg-surface px-1.5 py-0.5">
                <option value="daily">Daily</option><option value="weekly">Weekly</option><option value="monthly">Monthly</option>
              </select>
              <span className="font-mono text-[11px]">{(s.platforms ?? []).join(', ')}</span>
              <span className="text-ink-muted">
                last run {fmt(s.last_run_at) ?? 'never'}
                {s.last_run_status ? <> · <span className={TONE[s.last_run_status] ?? ''}>{s.last_run_status.toLowerCase()}</span></> : null}
                {s.enabled ? ` · next ${fmt(s.next_run_at) ?? '—'}` : ' · paused'}
              </span>
              {s.last_run_detail ? <span className="text-[11px] text-status-failed" title={s.last_run_detail}>{s.last_run_detail.slice(0, 80)}</span> : null}
              <span className="ml-auto flex gap-1">
                <button type="button" disabled={busy} onClick={() => update.mutate({ id: s.schedule_id, body: { enabled: !s.enabled } })} className="rounded-control border border-line-subtle px-2 py-0.5 hover:border-accent disabled:opacity-50">{s.enabled ? 'Pause' : 'Resume'}</button>
                <button type="button" disabled={busy || s.last_run_status === 'RUNNING'} onClick={() => run.mutate(s.schedule_id)} className="rounded-control border border-line-subtle px-2 py-0.5 hover:border-accent disabled:opacity-50">Run now</button>
                <button type="button" disabled={busy} onClick={() => remove.mutate(s.schedule_id)} className="rounded-control border border-line-subtle px-2 py-0.5 text-status-failed hover:border-status-failed disabled:opacity-50">Delete</button>
              </span>
            </li>
          ))}
        </ul>
      )}
      {domain ? (
        <div className="flex items-center gap-2">
          <select aria-label="New schedule cadence" value={cadence} onChange={(e) => setCadence(e.target.value)} className="rounded-control border border-line-subtle bg-surface px-1.5 py-0.5">
            <option value="daily">Daily</option><option value="weekly">Weekly</option><option value="monthly">Monthly</option>
          </select>
          <button type="button" disabled={busy} onClick={() => create.mutate()} className="rounded-control bg-accent px-2 py-0.5 font-medium text-white hover:bg-accent-hover disabled:opacity-50">Add schedule</button>
        </div>
      ) : null}
      <p className="text-[11px] text-ink-muted">Each run is a monitoring GEO audit on the live providers you have connected, capped by the schedule's AI call limit and your plan's monthly checks. Providers that aren't connected show as failed runs, never as visibility.</p>
      {error ? <ErrorState error={error} /> : null}
    </div>
  );
}

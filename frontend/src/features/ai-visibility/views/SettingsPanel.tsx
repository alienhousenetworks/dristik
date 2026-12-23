import { useEffect, useState } from 'react';
import { X } from 'lucide-react';
import { LoadingSkeleton } from '@/components/states/DataStates';
import { useAivMutation, useEngines, type MonitorSettings } from '../api';

const COLLECTION: Record<string, string> = {
  LIVE_PRODUCT: 'Live product UI', SERP_OBSERVATION: 'Live results page', API_WITH_SEARCH: 'API + web search', API_MODEL_ONLY: 'API (model only)',
};

export function SettingsPanel({ pid, onClose }: { pid: string; onClose: () => void }) {
  const q = useEngines(pid);
  const save = useAivMutation<Partial<MonitorSettings>, MonitorSettings>(pid, 'put', () => '/settings');
  const [s, setS] = useState<MonitorSettings | null>(null);
  useEffect(() => { if (q.data && !s) setS(q.data.settings); }, [q.data, s]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);
  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-black/20" onClick={onClose}>
      <aside role="dialog" aria-modal="true" aria-label="Monitoring settings" className="h-full w-full max-w-[560px] overflow-y-auto bg-surface p-5 shadow-drawer" onClick={(e) => e.stopPropagation()}>
        <div className="mb-4 flex items-center justify-between">
          <h2 className="text-[16px] font-semibold">Monitoring settings</h2>
          <button type="button" onClick={onClose} aria-label="Close" className="rounded-control p-1 hover:bg-elevated"><X className="h-4 w-4" /></button>
        </div>
        {!s || !q.data ? <LoadingSkeleton rows={6} /> : (
          <form className="space-y-4 text-[12px]" onSubmit={(e) => { e.preventDefault(); save.mutate(s, { onSuccess: onClose }); }}>
            <label className="flex items-start gap-2">
              <input type="checkbox" checked={s.enabled} onChange={(e) => setS({ ...s, enabled: e.target.checked })} />
              <span><span className="font-medium">Run prompts on schedule</span><br /><span className="text-ink-muted">Each prompt runs at its own frequency (daily, weekly or monthly). Calls count against provider budgets and credits.</span></span>
            </label>
            <fieldset>
              <legend className="font-medium">Monitored engines</legend>
              <p className="text-ink-muted">Used by prompts that don't pick their own engines. None selected = every engine that is connected.</p>
              <ul className="mt-2 space-y-2">
                {q.data.engines.map((e) => (
                  <li key={e.key} className="flex items-start gap-2">
                    <input type="checkbox" disabled={!e.supported} checked={s.engines.includes(e.key)} aria-label={e.name}
                      onChange={(ev) => setS({ ...s, engines: ev.target.checked ? [...s.engines, e.key] : s.engines.filter((x) => x !== e.key) })} />
                    <div>
                      <div className="font-medium">{e.name} <span className="font-normal text-ink-muted">· {e.vendor}</span></div>
                      {e.active_method ? (
                        <div className="text-ink-secondary">{COLLECTION[e.active_method.collection]} via {e.active_method.label}{e.active_method.model ? ` · ${e.active_method.model}` : ''}{e.active_method.geo === 'country' ? ' · country targeting' : ' · no location control'}</div>
                      ) : <div className="text-ink-muted">{e.supported ? `Not connected. Options: ${e.methods.map((m) => m.label).join('; ')}` : e.note}</div>}
                    </div>
                  </li>
                ))}
              </ul>
            </fieldset>
            <label className="flex items-start gap-2">
              <input type="checkbox" checked={s.localize_api_prompts} onChange={(e) => setS({ ...s, localize_api_prompts: e.target.checked })} />
              <span><span className="font-medium">State the location in the prompt for engines without location control</span><br />
                <span className="text-ink-muted">Adds “(Answer for someone located in …)” for model APIs. These observations are labelled “prompt hint only”, never as verified location.</span></span>
            </label>
            <label className="block font-medium">Maximum observations per run
              <input type="number" min={1} max={2000} value={s.max_observations_per_run} onChange={(e) => setS({ ...s, max_observations_per_run: Number(e.target.value) })}
                className="mt-1 block w-32 rounded-control border border-line-subtle bg-surface px-2 py-1" />
            </label>
            {save.error ? <p className="text-status-failed" role="alert">{(save.error as { detail?: string }).detail ?? String(save.error)}</p> : null}
            <button type="submit" disabled={save.isPending} className="rounded-control bg-accent px-3 py-1.5 font-medium text-white hover:bg-accent-hover disabled:opacity-50">Save</button>
          </form>
        )}
      </aside>
    </div>
  );
}

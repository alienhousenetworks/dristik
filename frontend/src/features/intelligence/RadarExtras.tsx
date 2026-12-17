import { useState, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';
import { cn } from '@/lib/cn';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';

/** Start watching a site with Signal Radar, and read what changed in its latest check. */

interface RadarDiff {
  timestamp: string;
  score_deltas: Record<string, number>;
  dom_changes: { url?: string; field?: string; status?: string; impact?: string; change?: string; description?: string }[];
  regression_alerts: { prompt?: string; reason?: string; title?: string; message?: string; severity?: string }[];
  drift_findings?: { rule_name?: string; severity?: string; impact?: string }[];
  executive_delta_digest: string;
  alert_severity: string;
}

export function AddRadarSubscription() {
  const qc = useQueryClient();
  const [url, setUrl] = useState('');
  const [prompts, setPrompts] = useState('');
  const add = useMutation({
    mutationFn: () => api.post('/radar/subscriptions', { target_url: url.trim(), saved_prompts: prompts.split('\n').map((p) => p.trim()).filter(Boolean) }),
    onSuccess: () => {
      setUrl('');
      setPrompts('');
      void qc.invalidateQueries({ queryKey: ['intelligence', 'radar-subscriptions'] });
    },
  });
  return (
    <details className="rounded-card border border-line-subtle bg-surface p-4 text-[13px]">
      <summary className="cursor-pointer font-medium text-ink-primary">Watch a site</summary>
      <form
        className="mt-2 space-y-2"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          add.mutate();
        }}
      >
        <input className="w-full rounded-control border border-line-subtle bg-surface px-2.5 py-1.5" type="url" aria-label="Site address" placeholder="https://example.com" required value={url} onChange={(e) => setUrl(e.target.value)} />
        <textarea className="h-20 w-full rounded-control border border-line-subtle bg-surface px-2.5 py-1.5" aria-label="Buyer questions to watch" placeholder="Buyer questions to check in AI answers each month, one per line (optional)" value={prompts} onChange={(e) => setPrompts(e.target.value)} />
        <button type="submit" className="rounded-control bg-accent px-3 py-1.5 font-medium text-white hover:bg-accent-hover disabled:opacity-50" disabled={add.isPending}>{add.isPending ? 'Adding…' : 'Start watching'}</button>
      </form>
      {add.error ? <ErrorState error={add.error} /> : null}
    </details>
  );
}

export function RadarLatestChanges({ subscriptionId }: { subscriptionId: string }) {
  const q = useQuery({ queryKey: ['intelligence', 'radar-diff', subscriptionId], queryFn: () => api.get<RadarDiff>(`/radar/subscriptions/${encodeURIComponent(subscriptionId)}/latest-diff`), retry: false });
  if (q.isLoading) return <LoadingSkeleton rows={2} />;
  if (q.error) return <ErrorState error={q.error} />;
  const d = q.data;
  if (!d) return null;
  const deltas = Object.entries(d.score_deltas).filter(([, v]) => v !== 0);
  return (
    <div className="space-y-2 text-[12px]">
      <p className="text-ink-secondary">
        <span className={cn('mr-2 font-medium', d.alert_severity === 'CRITICAL' ? 'text-status-failed' : d.alert_severity === 'NONE' ? 'text-status-ok' : 'text-status-degraded')}>
          {d.alert_severity === 'NONE' ? 'No alerts' : `${d.alert_severity.toLowerCase()} alert`}
        </span>
        {new Date(d.timestamp).toLocaleString()}
      </p>
      {d.executive_delta_digest ? <p className="text-ink-primary">{d.executive_delta_digest}</p> : null}
      {deltas.length ? (
        <p className="tabular-nums text-ink-secondary">
          {deltas.map(([k, v]) => `${k.replace(/_/g, ' ')} ${v > 0 ? '+' : ''}${v}`).join(' · ')}
        </p>
      ) : null}
      {d.regression_alerts.map((a, i) => (
        <p key={i} className="text-status-failed">
          {a.severity ? `[${a.severity}] ` : ''}
          {a.prompt ?? a.title ?? ''}
          {a.reason ?? a.message ? `: ${a.reason ?? a.message}` : ''}
        </p>
      ))}
      {(d.drift_findings ?? []).map((f, i) => (
        <p key={i} className="text-status-degraded">
          {f.severity ? `[${f.severity}] ` : ''}
          {f.rule_name ?? 'Drift finding'}
          {f.impact ? ` — ${f.impact}` : ''}
        </p>
      ))}
      {d.dom_changes.slice(0, 8).map((c, i) => (
        <p key={i} className="text-ink-muted">
          {c.url ? `${c.url}: ` : ''}
          {c.field ? `${c.field}` : ''}
          {c.status ? ` (${c.status})` : ''}
          {c.impact ? ` — ${c.impact}` : ''}
          {!c.field && !c.status && !c.impact ? (c.description ?? c.change) : ''}
        </p>
      ))}
    </div>
  );
}

/** Monthly crawl profile: pause or resume the schedule, and open a run's result. */
export function ProfileScheduleToggle({ profileId, enabled }: { profileId: string; enabled: boolean }) {
  const qc = useQueryClient();
  const toggle = useMutation({
    mutationFn: () => api.patch(`/continuous-intelligence/profiles/${encodeURIComponent(profileId)}/schedule`, { enabled: !enabled }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['intelligence', 'continuous-profiles'] }),
  });
  return (
    <span className="inline-flex items-center gap-2">
      <button type="button" className="text-[12px] text-accent hover:underline disabled:opacity-50" disabled={toggle.isPending} onClick={() => toggle.mutate()}>
        {enabled ? 'Pause monthly runs' : 'Resume monthly runs'}
      </button>
      {toggle.error ? <span className="text-[12px] text-status-failed">{toggle.error instanceof Error ? toggle.error.message : 'Could not change the schedule.'}</span> : null}
    </span>
  );
}

/** Set up a site to be deep-crawled every month. */
export function AddCrawlProfile({ defaultUrl, onDone }: { defaultUrl?: string; onDone: () => void }) {
  const [url, setUrl] = useState(defaultUrl ?? '');
  const [niche, setNiche] = useState('');
  const [competitors, setCompetitors] = useState('');
  const [pages, setPages] = useState(25);
  const add = useMutation({
    mutationFn: () =>
      api.post('/continuous-intelligence/profiles', {
        website_url: url.trim(),
        niche: niche.trim(),
        competitors: competitors.split(',').map((s) => s.trim()).filter(Boolean).slice(0, 30),
        max_pages: pages,
        schedule_enabled: true,
      }),
    onSuccess: () => {
      setUrl('');
      setNiche('');
      setCompetitors('');
      onDone();
    },
  });
  return (
    <details className="rounded-card border border-line-subtle bg-surface p-3 text-[13px]">
      <summary className="cursor-pointer font-medium text-ink-primary">Add a monthly crawl</summary>
      <form
        className="mt-2 flex flex-wrap gap-2"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          add.mutate();
        }}
      >
        <input className="min-w-[200px] flex-1 rounded-control border border-line-subtle bg-surface px-2.5 py-1.5" aria-label="Website" type="url" placeholder="https://example.com" required value={url} onChange={(e) => setUrl(e.target.value)} />
        <input className="min-w-[160px] flex-1 rounded-control border border-line-subtle bg-surface px-2.5 py-1.5" aria-label="What the business does" placeholder="What the business does (optional)" maxLength={300} value={niche} onChange={(e) => setNiche(e.target.value)} />
        <input className="min-w-[160px] flex-1 rounded-control border border-line-subtle bg-surface px-2.5 py-1.5" aria-label="Competitors" placeholder="Competitors, comma separated (optional)" value={competitors} onChange={(e) => setCompetitors(e.target.value)} />
        <label className="flex items-center gap-1 text-[12px] text-ink-secondary">
          Up to
          <input className="w-20 rounded-control border border-line-subtle bg-surface px-2 py-1.5" aria-label="Pages per crawl" type="number" min={1} max={500} value={pages} onChange={(e) => setPages(Number(e.target.value))} />
          pages
        </label>
        <button type="submit" className="rounded-control bg-accent px-3 py-1.5 font-medium text-white hover:bg-accent-hover disabled:opacity-50" disabled={add.isPending}>Add</button>
      </form>
      {add.error ? <ErrorState error={add.error} /> : null}
    </details>
  );
}

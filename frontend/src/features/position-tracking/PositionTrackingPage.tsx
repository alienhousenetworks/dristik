import { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate } from '@/lib/projectRouting';
import { ArrowDown, ArrowUp, Mail, RefreshCw, Quote } from 'lucide-react';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { MeasurementBadge } from '@/components/measurement/MetricCard';
import { relativeTime, type MeasurementStatus } from '@/components/measurement/types';
import { cn } from '@/lib/cn';
import { useActiveProject } from '@/stores/projectStore';
import { useRankCheckNow, useRankDigest, useRankings, useSaveRankDigest, useSaveRankSettings, useSendRankDigest, type RankRow } from '@/features/projects/api';

const DAYS = [7, 30, 90] as const;

function Change({ value }: { value: number | null }) {
  if (value === null) return <span className="text-ink-muted">—</span>;
  if (value === 0) return <span className="text-ink-muted">0</span>;
  const up = value > 0;
  return (
    <span className={cn('inline-flex items-center gap-0.5', up ? 'text-status-ok' : 'text-status-failed')}>
      {up ? <ArrowUp className="h-3 w-3" /> : <ArrowDown className="h-3 w-3" />}
      {Math.abs(value) > 90 ? (up ? 'new' : 'lost') : Math.abs(value)}
    </span>
  );
}

function Spark({ history }: { history: RankRow['history'] }) {
  if (history.length < 2) return null;
  const w = 60;
  const h = 18;
  const pts = history.map((p, i) => {
    const y = p.position === null ? h : ((Math.min(p.position, 100) - 1) / 99) * h;
    return `${(i / (history.length - 1)) * w},${y.toFixed(1)}`;
  });
  return (
    <svg width={w} height={h} aria-hidden className="text-accent">
      <polyline points={pts.join(' ')} fill="none" stroke="currentColor" strokeWidth={1.5} />
    </svg>
  );
}

function DigestCard({ projectId, frequency }: { projectId: string; frequency: string }) {
  const q = useRankDigest(projectId);
  const save = useSaveRankDigest(projectId);
  const send = useSendRankDigest(projectId);
  const [recipients, setRecipients] = useState('');
  const cfg = q.data?.settings;
  useEffect(() => {
    if (cfg) setRecipients(cfg.recipients.join(', '));
  }, [cfg]);
  if (!cfg) return null;
  const list = recipients.split(/[\s,;]+/).map((r) => r.trim()).filter(Boolean);
  const c = q.data?.preview.counts;
  return (
    <section aria-label="Ranking update email" className="space-y-2 rounded-card border border-line-subtle bg-surface p-3 text-[12px]">
      <div className="flex flex-wrap items-center gap-3">
        <span className="inline-flex items-center gap-1 font-medium text-ink-primary"><Mail className="h-3.5 w-3.5" /> Ranking update email</span>
        <label className="flex items-center gap-1">
          <input type="checkbox" checked={cfg.enabled} disabled={save.isPending} onChange={(e) => save.mutate({ enabled: e.target.checked, recipients: list })} />
          Email after each {frequency === 'daily' ? 'daily' : 'weekly'} check
        </label>
        <input aria-label="Recipients" value={recipients} onChange={(e) => setRecipients(e.target.value)} placeholder="you@company.com, team@company.com" className="min-w-[260px] flex-1 rounded-control border border-line-subtle bg-surface px-2 py-1" />
        <button type="button" disabled={save.isPending} onClick={() => save.mutate({ enabled: cfg.enabled, recipients: list })} className="rounded-control border border-line-subtle px-2 py-1 hover:border-accent disabled:opacity-50">Save</button>
        <button type="button" disabled={send.isPending || !list.length} onClick={() => send.mutate({ recipients: list })} className="rounded-control border border-line-subtle px-2 py-1 hover:border-accent disabled:opacity-50">Send now</button>
      </div>
      {c && c.compared ? (
        <p className="text-ink-secondary">
          Next email: <span className="text-status-ok">{c.up} up</span> · <span className="text-status-failed">{c.down} down</span> · {c.entered_top10} entered / {c.left_top10} left the top 10
          {q.data?.preview.ideas.length ? ` · ${q.data.preview.ideas.length} keyword ideas` : ''}
        </p>
      ) : <p className="text-ink-muted">Movement appears after each keyword has been checked twice.</p>}
      <p className="text-ink-muted">
        {cfg.last_sent_at ? `Last sent ${relativeTime(cfg.last_sent_at)} (${cfg.last_status}). ` : ''}
        Sent once per tracking window, only when new checks ran. Drops of 5+ positions and keywords leaving the top 10 also raise <Link to="/dashboard/alerts" className="underline">alerts</Link>.
      </p>
      {send.data ? <p className="text-status-ok">Sent “{send.data.subject}” to {send.data.recipients} recipient(s).</p> : null}
      {save.error ? <ErrorState error={save.error} /> : null}
      {send.error ? <ErrorState error={send.error} /> : null}
    </section>
  );
}

export function PositionTrackingPage() {
  const navigate = useNavigate();
  const { project, isLoading } = useActiveProject();
  const [days, setDays] = useState<number>(30);
  const [filter, setFilter] = useState<'all' | 'top10' | 'improved' | 'declined' | 'ai'>('all');
  const pid = project?.project_id ?? '';
  const q = useRankings(project?.project_id, days);
  const check = useRankCheckNow(pid);
  const settings = useSaveRankSettings(pid);

  const rows = useMemo(() => {
    const all = q.data?.rows ?? [];
    switch (filter) {
      case 'top10': return all.filter((r) => r.position !== null && r.position <= 10);
      case 'improved': return all.filter((r) => (r.change ?? 0) > 0);
      case 'declined': return all.filter((r) => (r.change ?? 0) < 0);
      case 'ai': return all.filter((r) => r.ai_overview_present);
      default: return all;
    }
  }, [q.data, filter]);

  if (isLoading) return <LoadingSkeleton rows={5} />;
  if (!project) return <EmptyState title="No project yet" description="Create a project to track rankings." actionLabel="Create project" onAction={() => navigate('/projects?new=1')} />;
  if (q.isLoading) return <LoadingSkeleton rows={6} />;
  if (q.error) return <ErrorState error={q.error} />;
  const d = q.data!;
  const s = d.summary;

  return (
    <div className="space-y-4">
      <PageHeader
        title="Position Tracking"
        description={`Live Google SERP checks for tracked keywords · ${d.evidence.scope} · ${d.settings.frequency}`}
        actions={
          <div className="flex items-center gap-2 text-[12px]">
            <select aria-label="Period" value={days} onChange={(e) => setDays(Number(e.target.value))} className="rounded-control border border-line-subtle bg-surface px-2 py-1">
              {DAYS.map((n) => <option key={n} value={n}>Last {n} days</option>)}
            </select>
            <button type="button" disabled={check.isPending || !s.tracked} onClick={() => check.mutate()} className="inline-flex items-center gap-1 rounded-control bg-accent px-3 py-1.5 font-medium text-white hover:bg-accent-hover disabled:opacity-50">
              <RefreshCw className={cn('h-3 w-3', check.isPending && 'animate-spin')} /> Check now
            </button>
          </div>
        }
      />
      {check.data ? <p className="text-[12px] text-ink-secondary">Checking {check.data.queued} keywords in the background. Results appear here as they arrive.</p> : null}
      {check.error ? <ErrorState error={check.error} /> : null}

      {d.status === 'NOT_CONFIGURED' ? (
        <EmptyState title="No tracked keywords" description={d.reason ?? ''} actionLabel="Open Keyword Research" onAction={() => navigate('/seo/keyword-research?tab=saved')} />
      ) : null}
      {d.status === 'NOT_MEASURED' ? (
        <div className="border-dashed bg-elevated rounded-card border border-line-subtle p-4 text-[13px] text-ink-secondary">
          <MeasurementBadge status="NOT_MEASURED" /> <span className="ml-1">{d.reason}</span>
        </div>
      ) : null}

      {d.status === 'OBSERVED' ? (
        <>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
            <div className="rounded-card border border-line-subtle bg-surface p-3" title={s.visibility.method}>
              <div className="flex items-center justify-between text-[11px] text-ink-muted">Visibility <MeasurementBadge status={s.visibility.status as MeasurementStatus} /></div>
              <div className="mt-0.5 text-[20px] font-semibold text-ink-primary">{s.visibility.value === null ? '—' : `${s.visibility.value}%`}</div>
            </div>
            <div className="rounded-card border border-line-subtle bg-surface p-3">
              <div className="text-[11px] text-ink-muted">Average position</div>
              <div className="mt-0.5 text-[20px] font-semibold text-ink-primary">{s.average_position ?? '—'}</div>
            </div>
            <div className="rounded-card border border-line-subtle bg-surface p-3">
              <div className="text-[11px] text-ink-muted">Improved / declined</div>
              <div className="mt-0.5 text-[20px] font-semibold"><span className="text-status-ok">{s.improved}</span> / <span className="text-status-failed">{s.declined}</span></div>
            </div>
            <div className="rounded-card border border-line-subtle bg-surface p-3">
              <div className="text-[11px] text-ink-muted">Top 3 · Top 10 · Not ranking</div>
              <div className="mt-0.5 text-[20px] font-semibold text-ink-primary">{s.distribution.top3} · {s.distribution.top10} · {s.distribution.not_ranking}</div>
            </div>
            <div className="rounded-card border border-line-subtle bg-surface p-3">
              <div className="flex items-center gap-1 text-[11px] text-ink-muted"><Quote className="h-3 w-3" /> AI Overviews cited</div>
              <div className="mt-0.5 text-[20px] font-semibold text-ink-primary">{s.ai_overviews.cited} / {s.ai_overviews.present}</div>
              <div className="text-[11px] text-ink-muted">AI Overview shown on {s.ai_overviews.present} of {s.ai_overviews.of_checked} SERPs</div>
            </div>
          </div>

          {d.competitors.length ? (
            <div className="rounded-card border border-line-subtle bg-surface p-3 text-[12px]">
              <h3 className="mb-1 font-semibold text-ink-primary">Visibility vs competitors (same SERPs)</h3>
              <ul className="flex flex-wrap gap-4">
                <li><span className="font-medium">{project.primary_domain}</span> {s.visibility.value ?? '—'}%</li>
                {d.competitors.map((c) => <li key={c}><span className="font-medium">{c}</span> {s.competitor_visibility[c] ?? '—'}%</li>)}
              </ul>
            </div>
          ) : null}

          <div className="flex flex-wrap gap-1 text-[12px]" role="tablist">
            {([['all', 'All'], ['top10', 'Top 10'], ['improved', 'Improved'], ['declined', 'Declined'], ['ai', 'AI Overview SERPs']] as const).map(([id, label]) => (
              <button key={id} type="button" role="tab" aria-selected={filter === id} onClick={() => setFilter(id)} className={cn('rounded-control border px-2 py-1', filter === id ? 'border-accent bg-accent/10' : 'border-line-subtle text-ink-muted')}>{label}</button>
            ))}
          </div>

          <div className="overflow-x-auto rounded-card border border-line-subtle bg-surface">
            <table className="w-full text-[12px]">
              <thead className="text-left text-[12px] text-ink-muted">
                <tr>
                  <th className="px-3 py-2 font-medium">Keyword</th>
                  <th className="px-3 py-2 text-right font-medium">Position</th>
                  <th className="px-3 py-2 text-right font-medium">Change</th>
                  <th className="px-3 py-2 font-medium">Trend</th>
                  <th className="px-3 py-2 font-medium">SERP features</th>
                  {d.competitors.map((c) => <th key={c} className="px-3 py-2 text-right font-medium normal-case">{c}</th>)}
                  <th className="px-3 py-2 font-medium">Checked</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={`${r.keyword}-${r.country}`} className="border-t border-line-subtle">
                    <td className="px-3 py-1.5">
                      <div className="text-ink-primary">{r.keyword} <span className="text-ink-muted">· {r.country}</span></div>
                      {r.url ? <a href={r.url} target="_blank" rel="noreferrer noopener" className="text-[11px] text-ink-muted hover:text-accent">{r.url.replace(/^https?:\/\//, '')}</a> : null}
                    </td>
                    <td className="px-3 py-1.5 text-right font-medium">{!r.checked ? <span className="text-ink-muted">pending</span> : r.position ?? <span className="text-ink-muted" title="Not in the top 100">&gt;100</span>}</td>
                    <td className="px-3 py-1.5 text-right"><Change value={r.change} /></td>
                    <td className="px-3 py-1.5"><Spark history={r.history} /></td>
                    <td className="px-3 py-1.5">
                      <div className="flex flex-wrap gap-1">
                        {r.features.map((f) => (
                          <span key={f} className={cn('rounded px-1 text-[10px]', r.owned_features.includes(f) ? 'bg-status-ok/15 text-status-ok' : 'bg-elevated text-ink-muted')} title={r.owned_features.includes(f) ? 'You appear in this feature' : undefined}>
                            {f.replace(/_/g, ' ')}
                          </span>
                        ))}
                      </div>
                    </td>
                    {d.competitors.map((c) => <td key={c} className="px-3 py-1.5 text-right">{r.checked ? r.competitors[c] ?? '>100' : '—'}</td>)}
                    <td className="px-3 py-1.5 text-ink-muted">{r.checked_at ? relativeTime(r.checked_at) : '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!rows.length ? <p className="p-3 text-[12px] text-ink-muted">No keywords match this filter.</p> : null}
          </div>
        </>
      ) : null}

      <div className="flex flex-wrap items-center gap-3 rounded-card border border-line-subtle bg-surface p-3 text-[12px]">
        <span className="font-medium text-ink-primary">Tracking settings</span>
        <label className="flex items-center gap-1">Frequency
          <select aria-label="Frequency" value={d.settings.frequency} onChange={(e) => settings.mutate({ frequency: e.target.value, device: d.settings.device })} className="rounded-control border border-line-subtle bg-surface px-2 py-1">
            <option value="weekly">Weekly</option><option value="daily">Daily</option>
          </select>
        </label>
        <label className="flex items-center gap-1">Device
          <select aria-label="Device" value={d.settings.device} onChange={(e) => settings.mutate({ frequency: d.settings.frequency, device: e.target.value })} className="rounded-control border border-line-subtle bg-surface px-2 py-1">
            <option value="desktop">Desktop</option><option value="mobile">Mobile</option>
          </select>
        </label>
        <span className="text-ink-muted">
          {s.tracked} tracked · each check is one SERP request against your <Link to="/integrations" className="underline">provider budget</Link>
          {d.settings.last_run_at ? ` · last run ${relativeTime(d.settings.last_run_at)}: ${d.settings.last_run_detail ?? d.settings.last_run_status}` : ''}
        </span>
        {settings.error ? <ErrorState error={settings.error} /> : null}
      </div>
      <DigestCard projectId={pid} frequency={d.settings.frequency} />
      <p className="text-[11px] text-ink-muted">Positions are observed from {d.evidence.source}. {s.visibility.method}</p>
    </div>
  );
}

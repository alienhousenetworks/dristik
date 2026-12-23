import { Fragment, useState } from 'react';
import { Link, useNavigate } from '@/lib/projectRouting';
import { Check } from 'lucide-react';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { MeasurementBadge } from '@/components/measurement/MetricCard';
import { relativeTime, type MeasurementStatus } from '@/components/measurement/types';
import { cn } from '@/lib/cn';
import { useActiveProject } from '@/stores/projectStore';
import { useAiModeCheck, useAiSearch, type AiCitedDomain, type AiSource } from '@/features/projects/api';

const pct = (v: number | null) => (v === null ? '—' : `${v}%`);

function Tile({ label, value, hint }: { label: string; value: string | number; hint?: string }) {
  return (
    <div className="rounded-card border border-line-subtle bg-surface p-3">
      <div className="text-[11px] text-ink-muted">{label}</div>
      <div className="mt-0.5 text-[20px] font-semibold text-ink-primary">{value}</div>
      {hint ? <div className="text-[11px] text-ink-muted">{hint}</div> : null}
    </div>
  );
}

function CitedDomains({ rows, title }: { rows: AiCitedDomain[]; title: string }) {
  if (!rows.length) return null;
  const max = Math.max(...rows.map((r) => r.answers));
  return (
    <div className="rounded-card border border-line-subtle bg-surface p-3">
      <h3 className="mb-2 text-[13px] font-semibold text-ink-primary">{title}</h3>
      <ul className="space-y-1 text-[12px]">
        {rows.slice(0, 12).map((d) => (
          <li key={d.domain} className="flex items-center gap-2">
            <span className={cn('w-40 truncate', d.is_you ? 'font-semibold text-status-ok' : d.competitor ? 'font-medium text-status-degraded' : 'text-ink-secondary')}>
              {d.domain}{d.is_you ? ' (you)' : d.competitor ? ' (competitor)' : ''}
            </span>
            <span className="h-2 rounded bg-accent/70" style={{ width: `${(d.answers / max) * 60}%` }} />
            <span className="text-ink-muted">{d.answers}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function Sources({ sources }: { sources?: AiSource[] }) {
  if (!sources?.length) return <span className="text-ink-muted">—</span>;
  return (
    <span className="text-[11px] text-ink-muted">
      {sources.slice(0, 4).map((s) => s.domain).join(', ')}{sources.length > 4 ? ` +${sources.length - 4}` : ''}
    </span>
  );
}

export function AiSearchPage() {
  const navigate = useNavigate();
  const { project, isLoading } = useActiveProject();
  const [tab, setTab] = useState<'aio' | 'mode'>('aio');
  const [open, setOpen] = useState<string | null>(null);
  const q = useAiSearch(project?.project_id);
  const check = useAiModeCheck(project?.project_id ?? '');

  if (isLoading) return <LoadingSkeleton rows={5} />;
  if (!project) return <EmptyState title="No project yet" description="Create a project to track AI search visibility." actionLabel="Create project" onAction={() => navigate('/projects?new=1')} />;
  if (q.isLoading) return <LoadingSkeleton rows={6} />;
  if (q.error) return <ErrorState error={q.error} />;
  const d = q.data!;
  const aio = d.ai_overviews;
  const mode = d.ai_mode;

  return (
    <div className="space-y-4">
      <PageHeader title="AI Overviews & AI Mode" description="Whether Google's AI answers show up for your tracked keywords, and whether they cite you or your competitors." />
      {d.status === 'NOT_CONFIGURED' ? <EmptyState title="No tracked keywords" description={d.reason ?? ''} actionLabel="Open Keyword Research" onAction={() => navigate('/seo/keyword-research?tab=saved')} /> : null}
      {d.status === 'NOT_MEASURED' ? (
        <div className="border-dashed bg-elevated rounded-card border border-line-subtle p-4 text-[13px] text-ink-secondary">
          <MeasurementBadge status="NOT_MEASURED" /> <span className="ml-1">{d.reason}</span>{' '}
          <Link to="/seo/position-tracking" className="text-accent">Open Position Tracking →</Link>
        </div>
      ) : null}

      <div role="tablist" className="flex gap-1 border-b border-line-subtle text-[13px]">
        {([['aio', 'AI Overviews'], ['mode', 'AI Mode']] as const).map(([id, label]) => (
          <button key={id} type="button" role="tab" aria-selected={tab === id} onClick={() => setTab(id)} className={cn('-mb-px border-b-2 px-3 py-1.5', tab === id ? 'border-accent text-ink-primary' : 'border-transparent text-ink-muted')}>{label}</button>
        ))}
      </div>

      {tab === 'aio' ? (
        <>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Tile label="Keywords with an AI Overview" value={`${aio.summary.with_ai_overview} / ${aio.summary.checked}`} hint={`${pct(aio.summary.presence_rate)} of checked SERPs`} />
            <Tile label="AI Overviews citing you" value={aio.summary.cited} hint={`${pct(aio.summary.citation_rate)} citation rate`} />
            <Tile label="AI Overviews naming your brand" value={aio.summary.mentioned} />
            <Tile label="Not yet checked" value={aio.summary.tracked - aio.summary.checked} hint="Run Position Tracking to check" />
          </div>
          {aio.opportunities.length ? (
            <div className="rounded-card border border-status-degraded/40 bg-status-degraded/5 p-3 text-[12px]">
              <h3 className="mb-1 font-semibold text-ink-primary">Citation opportunities ({aio.opportunities.length})</h3>
              <ul className="space-y-0.5">
                {aio.opportunities.slice(0, 10).map((o) => (
                  <li key={`${o.keyword}-${o.country}`}><span className="font-medium">{o.keyword}</span> <span className="text-ink-muted">· organic #{o.organic_position ?? '>100'} · {o.why}{o.competitors_cited.length ? ` Cited: ${o.competitors_cited.join(', ')}.` : ''}</span></li>
                ))}
              </ul>
            </div>
          ) : null}
          <div className="grid gap-4 lg:grid-cols-[1fr_320px]">
            <div className="overflow-x-auto rounded-card border border-line-subtle bg-surface">
              <table className="w-full text-[12px]">
                <thead className="text-left text-[12px] text-ink-muted">
                  <tr><th className="px-3 py-2 font-medium">Keyword</th><th className="px-3 py-2 font-medium">AI Overview</th><th className="px-3 py-2 font-medium">You</th><th className="px-3 py-2 text-right font-medium">Organic</th><th className="px-3 py-2 font-medium">Sources cited</th><th className="px-3 py-2 font-medium">Checked</th></tr>
                </thead>
                <tbody>
                  {aio.rows.map((r) => {
                    const key = `${r.keyword}-${r.country}`;
                    return (
                      <Fragment key={key}>
                        <tr className={cn('border-t border-line-subtle', r.excerpt && 'cursor-pointer hover:bg-elevated')} onClick={() => r.excerpt && setOpen(open === key ? null : key)}>
                          <td className="px-3 py-1.5 text-ink-primary">{r.excerpt ? <button type="button" aria-expanded={open === key} className="text-left hover:text-accent">{r.keyword}</button> : r.keyword} <span className="text-ink-muted">· {r.country}</span></td>
                          <td className="px-3 py-1.5">{!r.checked ? <span className="text-ink-muted">not checked</span> : r.present ? <span className="inline-flex items-center gap-1"><Check className="h-3 w-3 text-accent" /> shown</span> : <span className="text-ink-muted">none</span>}</td>
                          <td className="px-3 py-1.5">{r.present ? (r.cited ? <span className="font-medium text-status-ok">cited</span> : r.mentioned ? <span className="text-status-degraded">named, not cited</span> : <span className="text-status-failed">not cited</span>) : '—'}</td>
                          <td className="px-3 py-1.5 text-right">{r.checked ? r.organic_position ?? '>100' : '—'}</td>
                          <td className="px-3 py-1.5"><Sources sources={r.sources} /></td>
                          <td className="px-3 py-1.5 text-ink-muted">{r.checked_at ? relativeTime(r.checked_at) : '—'}</td>
                        </tr>
                        {open === key ? (
                          <tr className="bg-elevated/50"><td colSpan={6} className="px-3 py-2 text-[12px]">
                            <p className="whitespace-pre-line text-ink-secondary">“{r.excerpt}”</p>
                            <ul className="mt-1 text-[11px]">{(r.sources ?? []).map((s) => <li key={`${s.domain}-${s.url}`}>{s.url ? <a href={s.url} target="_blank" rel="noreferrer noopener" className="text-accent">{s.title || s.url}</a> : s.domain}</li>)}</ul>
                          </td></tr>
                        ) : null}
                      </Fragment>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <CitedDomains rows={aio.top_cited_domains} title="Most-cited sources in AI Overviews" />
          </div>
          <p className="text-[11px] text-ink-muted">{aio.source}. {d.evidence.note}</p>
        </>
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-3">
            <div className="grid flex-1 gap-3 sm:grid-cols-3">
              <Tile label="Keywords checked in AI Mode" value={mode.summary.checked} />
              <Tile label="AI Mode answers citing you" value={mode.summary.cited} hint={`${pct(mode.summary.citation_rate)} of answers`} />
              <Tile label="Answers naming your brand" value={mode.summary.mentioned} />
            </div>
            <button type="button" disabled={check.isPending} onClick={() => check.mutate([])} className="rounded-control bg-accent px-4 py-2 text-[12px] font-medium text-white hover:bg-accent-hover disabled:opacity-50">
              {check.isPending ? 'Checking…' : `Check tracked keywords (up to ${mode.max_per_check})`}
            </button>
          </div>
          {check.data?.blocked ? <div className="border-dashed bg-elevated rounded-card border border-line-subtle p-3 text-[12px]"><MeasurementBadge status={check.data.blocked.status as MeasurementStatus} /> {check.data.blocked.reason}</div> : null}
          {check.error ? <ErrorState error={check.error} /> : null}
          <div className="grid gap-4 lg:grid-cols-[1fr_320px]">
            <div className="overflow-x-auto rounded-card border border-line-subtle bg-surface">
              <table className="w-full text-[12px]">
                <thead className="text-left text-[12px] text-ink-muted"><tr><th className="px-3 py-2 font-medium">Keyword</th><th className="px-3 py-2 font-medium">You</th><th className="px-3 py-2 font-medium">Competitors cited</th><th className="px-3 py-2 font-medium">Sources</th><th className="px-3 py-2 font-medium">Checked</th></tr></thead>
                <tbody>
                  {mode.rows.map((r) => (
                    <tr key={`${r.keyword}-${r.country}`} className="border-t border-line-subtle align-top" title={r.excerpt ?? undefined}>
                      <td className="px-3 py-1.5 text-ink-primary">{r.keyword} <span className="text-ink-muted">· {r.country}</span></td>
                      <td className="px-3 py-1.5">{!r.present ? <span className="text-ink-muted">no answer</span> : r.cited ? <span className="font-medium text-status-ok">cited</span> : r.mentioned ? <span className="text-status-degraded">named, not cited</span> : <span className="text-status-failed">absent</span>}</td>
                      <td className="px-3 py-1.5">{r.competitors_cited.join(', ') || '—'}</td>
                      <td className="px-3 py-1.5"><Sources sources={r.sources} /></td>
                      <td className="px-3 py-1.5 text-ink-muted">{relativeTime(r.checked_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {!mode.rows.length ? <p className="p-3 text-[12px] text-ink-muted">No AI Mode checks yet. Each keyword checked is one provider request against your budget.</p> : null}
            </div>
            <CitedDomains rows={mode.top_cited_domains} title="Most-cited sources in AI Mode" />
          </div>
          <p className="text-[11px] text-ink-muted">{mode.source}. {d.evidence.note}</p>
        </>
      )}
    </div>
  );
}

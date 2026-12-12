import { useState } from 'react';
import { Link, useNavigate } from '@/lib/projectRouting';
import { Newspaper } from 'lucide-react';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { relativeTime } from '@/components/measurement/types';
import { cn } from '@/lib/cn';
import { useActiveProject } from '@/stores/projectStore';
import { useMediaCheck, useMediaReport } from '@/features/projects/api';

const SENT_TONE = { positive: 'text-status-ok', neutral: 'text-ink-muted', negative: 'text-status-failed' } as const;
const TYPE_LABEL: Record<string, string> = { news: 'News', blogs: 'Blogs', 'message-boards': 'Forums', organization: 'Organisations', ecommerce: 'Shops', other: 'Other' };

export function MediaMonitoringPage() {
  const navigate = useNavigate();
  const { project, isLoading } = useActiveProject();
  const [days, setDays] = useState(30);
  const [pageType, setPageType] = useState('');
  const [sentiment, setSentiment] = useState('');
  const [terms, setTerms] = useState('');
  const q = useMediaReport(project?.project_id, { days, page_type: pageType || undefined, sentiment: sentiment || undefined });
  const check = useMediaCheck(project?.project_id ?? '');

  if (isLoading) return <LoadingSkeleton rows={4} />;
  if (!project) return <EmptyState title="No project yet" description="Create a project to monitor brand mentions." actionLabel="Create project" onAction={() => navigate('/projects?new=1')} />;
  const d = q.data;
  const s = d?.summary;
  const run = () => check.mutate(terms.split(',').map((t) => t.trim()).filter(Boolean).slice(0, 3));
  const maxWeek = Math.max(1, ...(s?.weekly ?? []).map((w) => w.mentions));

  return (
    <div className="space-y-4">
      <PageHeader title="Media monitoring" description="Where your brand is mentioned across news, blogs, forums and other sites, from a third-party web index." />
      <div className="flex flex-wrap items-end gap-2 rounded-card border border-line-subtle bg-surface p-3 text-[12px]">
        <label className="flex flex-col text-ink-secondary">Brand terms (up to 3, comma-separated)
          <input value={terms} onChange={(e) => setTerms(e.target.value)} placeholder={d?.terms.join(', ') ?? ''} className="mt-1 w-72 rounded-control border border-line-subtle bg-surface px-2 py-1" />
        </label>
        <button type="button" disabled={check.isPending} onClick={run} className="inline-flex items-center gap-1 rounded-control bg-accent px-3 py-1.5 font-medium text-white disabled:opacity-50">
          <Newspaper className="h-3 w-3" /> {check.isPending ? 'Searching…' : 'Check mentions now'}
        </button>
        <span className="text-ink-muted">One provider call per term. Brand terms default to the project brand and aliases (<Link to="/projects" className="text-accent">edit</Link>).</span>
      </div>
      {check.error ? <ErrorState error={check.error} /> : null}
      {check.data ? <p className="text-[12px] text-ink-secondary">{check.data.status === 'COMPLETED' || check.data.status === 'PARTIAL' ? `Found ${check.data.found} mentions, ${check.data.new} new.` : check.data.reason}</p> : null}

      {q.isLoading ? <LoadingSkeleton rows={5} /> : q.error ? <ErrorState error={q.error} /> : !s ? (
        <div className="surface-hatched rounded-card border border-line-subtle p-4 text-[13px] text-ink-secondary">
          {d?.reason}{d?.action?.type === 'connect' ? <> <Link to="/integrations" className="text-accent">Connect DataForSEO →</Link></> : null}
        </div>
      ) : (
        <>
          <div className="flex flex-wrap gap-2 text-[12px]">
            <select aria-label="Period" value={days} onChange={(e) => setDays(Number(e.target.value))} className="rounded-control border border-line-subtle bg-surface px-2 py-1">
              <option value={7}>Last 7 days</option><option value={30}>Last 30 days</option><option value={90}>Last 90 days</option><option value={365}>Last 12 months</option>
            </select>
            <select aria-label="Source type" value={pageType} onChange={(e) => setPageType(e.target.value)} className="rounded-control border border-line-subtle bg-surface px-2 py-1">
              <option value="">All source types</option>{Object.keys(s.by_page_type).map((t) => <option key={t} value={t}>{TYPE_LABEL[t] ?? t}</option>)}
            </select>
            <select aria-label="Sentiment" value={sentiment} onChange={(e) => setSentiment(e.target.value)} className="rounded-control border border-line-subtle bg-surface px-2 py-1">
              <option value="">Any sentiment</option><option value="positive">Positive</option><option value="neutral">Neutral</option><option value="negative">Negative</option>
            </select>
          </div>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <div className="rounded-card border border-line-subtle bg-surface p-3"><div className="text-[11px] text-ink-muted">Mentions in period</div><div className="text-[20px] font-semibold">{s.mentions_in_period}</div></div>
            <div className="rounded-card border border-line-subtle bg-surface p-3"><div className="text-[11px] text-ink-muted">New (first seen)</div><div className="text-[20px] font-semibold">{s.new_in_period}</div></div>
            <div className="rounded-card border border-line-subtle bg-surface p-3"><div className="text-[11px] text-ink-muted">Sentiment (provider estimate)</div>
              <div className="text-[13px] font-semibold"><span className="text-status-ok">{s.sentiment.positive}</span> / <span className="text-ink-muted">{s.sentiment.neutral}</span> / <span className="text-status-failed">{s.sentiment.negative}</span></div>
              <div className="text-[10px] text-ink-muted">{s.sentiment.without_estimate} without an estimate</div></div>
            <div className="rounded-card border border-line-subtle bg-surface p-3"><div className="text-[11px] text-ink-muted">Source types</div>
              <div className="text-[11px]">{Object.entries(s.by_page_type).map(([t, n]) => `${TYPE_LABEL[t] ?? t} ${n}`).join(' · ') || '—'}</div></div>
          </div>
          {s.weekly.length ? (
            <div className="rounded-card border border-line-subtle bg-surface p-3" aria-label="Mentions per week">
              <div className="mb-2 text-[12px] font-medium text-ink-primary">Mentions per week</div>
              <div className="flex h-24 items-end gap-1">
                {s.weekly.map((w) => (
                  <div key={w.week} className="flex flex-1 flex-col items-center gap-1" title={`Week of ${w.week}: ${w.mentions}`}>
                    <div className="w-full rounded-t bg-accent" style={{ height: `${(w.mentions / maxWeek) * 100}%` }} />
                    <span className="text-[9px] text-ink-muted">{w.week.slice(5)}</span>
                  </div>
                ))}
              </div>
            </div>
          ) : null}
          <div className="grid gap-4 lg:grid-cols-3">
            <div className="overflow-x-auto rounded-card border border-line-subtle bg-surface lg:col-span-2">
              <table className="w-full text-[12px]">
                <thead className="text-left text-[11px] uppercase text-ink-muted"><tr><th className="px-2 py-2 font-medium">Mention</th><th className="px-2 py-2 font-medium">Type</th><th className="px-2 py-2 font-medium">Sentiment</th><th className="px-2 py-2 font-medium">Published</th></tr></thead>
                <tbody>
                  {d.mentions.map((m) => (
                    <tr key={m.url} className="border-t border-line-subtle align-top">
                      <td className="px-2 py-1.5">
                        <a href={m.url} target="_blank" rel="noreferrer noopener" className="font-medium text-ink-primary hover:text-accent">{m.title ?? m.url}</a>
                        <div className="text-ink-muted">{m.domain}{m.domain_rank ? ` · rank ${m.domain_rank}` : ''}</div>
                        {m.snippet ? <div className="line-clamp-2 text-ink-secondary">{m.snippet}</div> : null}
                      </td>
                      <td className="px-2 py-1.5 text-ink-secondary">{m.page_types.map((t) => TYPE_LABEL[t] ?? t).join(', ') || '—'}</td>
                      <td className={cn('px-2 py-1.5 capitalize', m.sentiment ? SENT_TONE[m.sentiment] : 'text-ink-muted')}>{m.sentiment ?? '—'}</td>
                      <td className="px-2 py-1.5 text-ink-secondary">{m.published_at ? m.published_at.slice(0, 10) : `seen ${relativeTime(m.first_seen_at)}`}</td>
                    </tr>
                  ))}
                  {!d.mentions.length ? <tr><td colSpan={4} className="px-2 py-4 text-center text-ink-muted">No mentions match these filters.</td></tr> : null}
                </tbody>
              </table>
            </div>
            <div className="rounded-card border border-line-subtle bg-surface p-3 text-[12px]">
              <div className="mb-2 font-medium text-ink-primary">Top sources</div>
              <ul className="space-y-1">{s.top_sources.map((t) => <li key={t.domain} className="flex justify-between"><span>{t.domain}</span><span className="tabular-nums text-ink-muted">{t.mentions}</span></li>)}</ul>
            </div>
          </div>
          <p className="text-[11px] text-ink-muted">{d.evidence?.note} Last check {d.checks[0] ? relativeTime(d.checks[0].checked_at) : '—'}.</p>
        </>
      )}
    </div>
  );
}

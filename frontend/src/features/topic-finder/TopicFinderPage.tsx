import { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Link, useNavigate } from '@/lib/projectRouting';
import { CheckCircle2, Search } from 'lucide-react';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { MeasurementBadge, actionLink } from '@/components/measurement/MetricCard';
import type { MeasurementStatus } from '@/components/measurement/types';
import { cn } from '@/lib/cn';
import { useActiveProject } from '@/stores/projectStore';
import { useTopicFinder } from '@/features/projects/api';

const num = (v: number | null | undefined) => (v === null || v === undefined ? '—' : v.toLocaleString());

export function TopicFinderPage() {
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const { project, isLoading, marketCountry } = useActiveProject();
  const seed = params.get('q') ?? '';
  const [draft, setDraft] = useState(seed);
  useEffect(() => setDraft(seed), [seed]);
  const [onlyGaps, setOnlyGaps] = useState(false);
  const q = useTopicFinder(project?.project_id, seed, params.get('market') ?? marketCountry ?? null);

  if (isLoading) return <LoadingSkeleton rows={5} />;
  if (!project) return <EmptyState title="No project yet" description="Create a project to research topics." actionLabel="Create project" onAction={() => navigate('/projects?new=1')} />;
  const d = q.data;
  const blocked = d && d.status !== 'ESTIMATED';
  const link = blocked ? actionLink(d.action ?? null) : null;
  const subtopics = (d?.subtopics ?? []).filter((s) => !onlyGaps || !s.covered_by);

  return (
    <div className="space-y-4">
      <PageHeader title="Topic Finder" description="Subtopics, questions and what currently ranks for a topic, with what your site already covers." />
      <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); setParams({ ...Object.fromEntries(params), q: draft.trim() }); }}>
        <div className="relative flex-1">
          <Search className="absolute left-2.5 top-2.5 h-4 w-4 text-ink-muted" />
          <input value={draft} onChange={(e) => setDraft(e.target.value)} placeholder="Enter a topic, e.g. composting" aria-label="Topic" className="w-full rounded-control border border-line-subtle bg-surface py-2 pl-8 pr-3 text-[13px]" />
        </div>
        <button type="submit" className="rounded-control bg-accent px-4 text-[13px] font-medium text-white hover:bg-accent-hover">Find topics</button>
      </form>
      {!seed ? <p className="text-[13px] text-ink-secondary">Enter a topic to see its subtopics, questions and the headlines ranking today.</p> : null}
      {q.isLoading ? <LoadingSkeleton rows={6} /> : null}
      {q.error ? <ErrorState error={q.error} /> : null}
      {blocked ? (
        <div className="border-dashed bg-elevated rounded-card border border-line-subtle p-4">
          <MeasurementBadge status={d.status as MeasurementStatus} />
          <p className="mt-1 text-[13px] text-ink-secondary">{d.reason}</p>
          {link ? <Link to={link.to} className="text-[12px] text-accent">{link.label} →</Link> : null}
        </div>
      ) : null}
      {d && !blocked ? (
        <>
          <div className="flex flex-wrap items-center gap-3 text-[12px] text-ink-secondary">
            <span>{num(d.counts?.keywords)} keywords · {num(d.counts?.subtopics)} subtopics · {num(d.counts?.questions)} questions</span>
            <span>{d.crawl_audit ? `${d.counts?.covered ?? 0} subtopics already covered by your pages` : 'Run a site audit to see which subtopics you already cover'}</span>
            <label className="ml-auto flex items-center gap-1"><input type="checkbox" checked={onlyGaps} onChange={(e) => setOnlyGaps(e.target.checked)} /> Only uncovered</label>
          </div>
          <div className="grid gap-4 lg:grid-cols-[1fr_320px]">
            <div className="grid gap-3 md:grid-cols-2">
              {subtopics.map((s) => (
                <article key={s.name} className="rounded-card border border-line-subtle bg-surface p-3 text-[12px]">
                  <div className="flex items-start justify-between gap-2">
                    <h3 className="text-[13px] font-semibold text-ink-primary">{s.name}</h3>
                    {s.covered_by ? <span className="inline-flex items-center gap-1 text-status-ok" title={s.covered_by.url}><CheckCircle2 className="h-3 w-3" /> covered</span> : <span className="text-status-degraded">gap</span>}
                  </div>
                  <p className="text-ink-muted">{num(s.total_volume)} searches · KD {s.avg_difficulty ?? '—'} · {s.intent ?? 'mixed intent'} · {s.keyword_count} keywords</p>
                  <p className="mt-1 text-ink-secondary">{s.keywords.slice(0, 6).join(' · ')}</p>
                  {s.questions.length ? <ul className="mt-1 list-disc pl-4 text-ink-secondary">{s.questions.slice(0, 3).map((x) => <li key={x}>{x}</li>)}</ul> : null}
                  <div className="mt-2 flex gap-3">
                    {s.covered_by ? <a href={s.covered_by.url} target="_blank" rel="noreferrer noopener" className="text-accent">Your page →</a> : null}
                    <Link to={`/content/studio?keyword=${encodeURIComponent(s.name)}`} className="text-accent">Write about this →</Link>
                  </div>
                </article>
              ))}
              {!subtopics.length ? <p className="text-[12px] text-ink-muted">No subtopics in this view.</p> : null}
            </div>
            <aside className="space-y-4 text-[12px]">
              {d.serp ? (
                <section className="rounded-card border border-line-subtle bg-surface p-3">
                  <h3 className="mb-1 font-semibold text-ink-primary">Ranking now for “{d.seed}”</h3>
                  {d.serp.status !== 'OBSERVED' ? <p className="text-ink-muted">{d.serp.reason}</p> : (
                    <ol className="space-y-1">{d.serp.headlines.map((h) => <li key={h.url ?? h.title}><a href={h.url ?? '#'} target="_blank" rel="noreferrer noopener" className="text-ink-primary hover:text-accent">{h.position}. {h.title}</a> <span className="text-ink-muted">{h.domain}</span></li>)}</ol>
                  )}
                </section>
              ) : null}
              {d.serp?.people_also_ask.length ? (
                <section className="rounded-card border border-line-subtle bg-surface p-3">
                  <h3 className="mb-1 font-semibold text-ink-primary">People also ask</h3>
                  <ul className="list-disc pl-4 text-ink-secondary">{d.serp.people_also_ask.map((x) => <li key={x}>{x}</li>)}</ul>
                </section>
              ) : null}
              <section className="rounded-card border border-line-subtle bg-surface p-3">
                <h3 className="mb-1 font-semibold text-ink-primary">Questions by type</h3>
                {Object.entries(d.questions).map(([word, qs]) => (
                  <details key={word} className="mb-1">
                    <summary className={cn('cursor-pointer capitalize text-ink-secondary')}>{word} ({qs.length})</summary>
                    <ul className="pl-3 text-ink-muted">{qs.map((x) => <li key={x.question}>{x.question} <span className="text-ink-muted">· {num(x.search_volume)}</span></li>)}</ul>
                  </details>
                ))}
                {!Object.keys(d.questions).length ? <p className="text-ink-muted">No question keywords returned.</p> : null}
              </section>
            </aside>
          </div>
          <p className="text-[11px] text-ink-muted">{d.method}</p>
        </>
      ) : null}
    </div>
  );
}

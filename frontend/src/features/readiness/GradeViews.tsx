import { useState } from 'react';
import { Card, Empty, Loading, MutationError, Td, Th, Tile, btn, input, link, primary, sel } from '@/features/brand-vault/ui';
import {
  DIM_LABEL, DIM_ORDER, fmt, useBatch, useBatches, useGrade, useMeta, useOverview, usePages, useRMutation,
  type Batch, type DraftResult, type Grade, type Reproduce,
} from './api';
import type { RViewProps } from './ReadinessPage';
import { Bar, CheckText, Concepts, Note, Score, shortUrl } from './ui';

// ------------------------------------------------------------------------------ AI Readiness Overview
export function OverviewView({ pid, goTo }: RViewProps) {
  const q = useOverview(pid);
  if (!q.data) return <Loading q={q} />;
  const o = q.data;
  const open = (o.queue.by_status.open ?? 0) + (o.queue.by_status.in_progress ?? 0);
  return (
    <div className="space-y-4">
      <Concepts concepts={o.concepts} />
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Tile label="Average readiness" value={<Score value={o.average} />} sub={`${o.pages_graded} page(s) graded · ${o.scoring_version}`} />
        <Tile label="Actual citations (30 days)" value={o.actual_citations.rate === null ? '—' : `${Math.round(o.actual_citations.rate * 100)}%`}
          sub={`${o.actual_citations.runs_citing_you} of ${o.actual_citations.runs_30d} observed AI answers cited your site`} />
        <Tile label="Citation likelihood model" value={o.model.status === 'validated' ? 'In use' : o.model.status === 'none' ? 'Not trained' : 'Not in use'}
          sub={o.model.reason ?? 'Train it once enough citations have been observed.'} />
        <Tile label="Improvement queue" value={open} sub={`open · ${o.queue.open_by_priority.P1 ?? 0} P1 · ${o.queue.by_status.verified ?? 0} verified`} />
      </div>
      {o.pages_graded === 0 ? (
        <Card title="Start">
          <p className="text-[12px] text-ink-secondary">No pages graded yet. Grade one URL, or grade the whole site from the latest audit crawl.</p>
          <div className="mt-2 flex gap-2">
            <button type="button" className={primary} onClick={() => goTo('url')}>Grade a URL</button>
            <button type="button" className={btn} onClick={() => goTo('bulk')}>Grade the site</button>
          </div>
        </Card>
      ) : (
        <div className="grid gap-4 lg:grid-cols-2">
          <Card title="By dimension (average of latest grades)">
            <ul className="space-y-2">
              {o.dimensions.map((d) => (
                <li key={d.key}>
                  <div className="flex justify-between text-[12px]"><span>{d.label}</span><span className="text-ink-muted">weight {d.weight}%</span></div>
                  <Bar value={d.average} label={d.label} />
                </li>
              ))}
            </ul>
          </Card>
          <Card title="Lowest-scoring pages" actions={<button type="button" className={btn} onClick={() => goTo('bulk')}>All pages</button>}>
            <table className="w-full text-[12px]">
              <thead><tr><Th>Page</Th><Th>Type</Th><Th>Readiness</Th></tr></thead>
              <tbody>
                {o.lowest.map((p) => (
                  <tr key={p.grade_id} className="border-t border-line-subtle">
                    <Td><button type="button" className={link} onClick={() => goTo('breakdown', p.grade_id)}>{shortUrl(p.url)}</button></Td>
                    <Td>{p.page_type}</Td><Td><Score value={p.overall} band={p.band} /></Td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
        </div>
      )}
    </div>
  );
}

// ------------------------------------------------------------------------------ URL Grader
export function UrlGraderView({ pid, domain, goTo }: RViewProps) {
  const [url, setUrl] = useState('');
  const m = useRMutation<{ url: string }, Grade>(pid, 'post', () => '/grade');
  return (
    <div className="space-y-4">
      <Card title="Grade a URL">
        <form className="flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); m.mutate({ url }, { onSuccess: (g) => goTo('breakdown', g.grade_id) }); }}>
          <label className="sr-only" htmlFor="rd-url">URL to grade</label>
          <input id="rd-url" className={`${input} min-w-[280px] flex-1`} placeholder={`https://${domain}/page`} value={url} onChange={(e) => setUrl(e.target.value)} />
          <button type="submit" className={primary} disabled={!url.trim() || m.isPending}>{m.isPending ? 'Fetching and grading…' : 'Grade'}</button>
        </form>
        <Note>The page is fetched now, together with robots.txt and the sitemap, and graded on six dimensions. Pages on other domains are graded as competitor pages and create no queue items.</Note>
        <MutationError error={m.error} />
      </Card>
      <RecentGrades pid={pid} goTo={goTo} />
    </div>
  );
}

function RecentGrades({ pid, goTo }: Pick<RViewProps, 'pid' | 'goTo'>) {
  const q = usePages(pid);
  if (!q.data) return <Loading q={q} />;
  if (!q.data.length) return null;
  return (
    <Card title="Graded pages (latest grade each)">
      <div className="overflow-x-auto">
        <table className="w-full text-[12px]">
          <thead><tr><Th>Page</Th><Th>Readiness</Th>{DIM_ORDER.map((d) => <Th key={d}>{DIM_LABEL[d]}</Th>)}<Th>Graded</Th></tr></thead>
          <tbody>
            {q.data.map((g) => (
              <tr key={g.grade_id} className="border-t border-line-subtle">
                <Td><button type="button" className={link} onClick={() => goTo('breakdown', g.grade_id)}>{shortUrl(g.url)}</button>
                  <div className="text-[11px] text-ink-muted">{g.page_type} · {g.source}</div></Td>
                <Td><Score value={g.overall} band={g.band} /></Td>
                {DIM_ORDER.map((d) => <Td key={d} className="tabular-nums">{g.dimensions[d] === null || g.dimensions[d] === undefined ? '—' : Math.round(g.dimensions[d]!)}</Td>)}
                <Td>{fmt(g.created_at)}</Td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

// ------------------------------------------------------------------------------ Bulk Site Grader
export function BulkView({ pid, focus, goTo }: RViewProps) {
  const meta = useMeta(pid);
  const [source, setSource] = useState<'crawl' | 'live' | 'regrade'>('crawl');
  const [urls, setUrls] = useState('');
  const [limit, setLimit] = useState(200);
  const batches = useBatches(pid);
  const running = (batches.data ?? []).find((b) => b.status === 'running');
  const pollList = useBatches(pid, Boolean(running));
  const list = pollList.data ?? batches.data ?? [];
  const current = focus ?? running?.batch_id ?? list[0]?.batch_id ?? null;
  const start = useRMutation<{ source: string; urls?: string[]; limit: number }, Batch>(pid, 'post', () => '/bulk');
  const submit = () => {
    const list2 = urls.split(/\s+/).map((u) => u.trim()).filter(Boolean);
    start.mutate({ source: list2.length ? 'live' : source, urls: list2.length ? list2 : undefined, limit },
      { onSuccess: (b) => goTo('bulk', b.batch_id) });
  };
  return (
    <div className="space-y-4">
      <Card title="Grade many pages">
        <div className="grid gap-3 md:grid-cols-3">
          <fieldset className="space-y-1 text-[12px]">
            <legend className="mb-1 font-medium">Pages</legend>
            {([['crawl', 'From the latest audit crawl (no fetching)'], ['live', 'Fetch the crawl’s pages live now'], ['regrade', 'Re-grade every page graded before']] as const).map(([v, t]) => (
              <label key={v} className="flex items-center gap-2"><input type="radio" name="rd-source" checked={source === v} onChange={() => setSource(v)} />{t}</label>
            ))}
          </fieldset>
          <label className="text-[12px] md:col-span-2">
            <span className="font-medium">Or list URLs (one per line, fetched live)</span>
            <textarea className={`${input} mt-1 h-20 font-mono`} value={urls} onChange={(e) => setUrls(e.target.value)} aria-label="URLs to grade" />
          </label>
        </div>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <label className="text-[12px]">At most <input type="number" min={1} max={meta.data?.max_bulk ?? 500} className={`${sel} w-20`} value={limit}
            onChange={(e) => setLimit(Number(e.target.value))} aria-label="Maximum pages" /> pages</label>
          <button type="button" className={primary} disabled={start.isPending || Boolean(running)} onClick={submit}>{running ? 'A run is in progress' : 'Start grading'}</button>
        </div>
        <MutationError error={start.error} />
      </Card>
      {current && <BatchDetail pid={pid} id={current} goTo={goTo} />}
      {list.length > 0 && (
        <Card title="Runs">
          <table className="w-full text-[12px]">
            <thead><tr><Th>Started</Th><Th>Source</Th><Th>Status</Th><Th>Pages</Th><Th>Average</Th></tr></thead>
            <tbody>
              {list.map((b) => (
                <tr key={b.batch_id} className="border-t border-line-subtle">
                  <Td><button type="button" className={link} onClick={() => goTo('bulk', b.batch_id)}>{fmt(b.created_at)}</button></Td>
                  <Td>{b.source}{b.trigger === 'scheduled' ? ' (scheduled)' : ''}</Td><Td>{b.status}</Td>
                  <Td>{b.done}/{b.total}{b.failed ? `, ${b.failed} failed` : ''}</Td><Td><Score value={b.summary?.average} /></Td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
    </div>
  );
}

function BatchDetail({ pid, id, goTo }: { pid: string; id: string; goTo: RViewProps['goTo'] }) {
  const first = useBatch(pid, id);
  const q = useBatch(pid, id, first.data?.status === 'running');
  const b = q.data ?? first.data;
  if (!b) return <Loading q={first} />;
  return (
    <Card title={`Run of ${fmt(b.created_at)}`}>
      <p className="text-[12px] text-ink-secondary" aria-live="polite">
        {b.status === 'running' ? `Grading… ${b.done + b.failed} of ${b.total}` : `${b.status}: ${b.done} graded, ${b.failed} failed.`}
        {b.summary?.average !== undefined && b.summary?.average !== null && <> Average readiness <strong>{b.summary.average}</strong>.</>}
      </p>
      {b.summary?.dimensions && (
        <div className="mt-2 grid gap-2 md:grid-cols-3">
          {DIM_ORDER.map((d) => <div key={d} className="text-[12px]">{DIM_LABEL[d]}<Bar value={b.summary!.dimensions[d]} label={DIM_LABEL[d]!} /></div>)}
        </div>
      )}
      {(b.grades ?? []).length > 0 && (
        <div className="mt-3 max-h-[420px] overflow-auto">
          <table className="w-full text-[12px]">
            <thead><tr><Th>Page</Th><Th>Type</Th><Th>Readiness</Th>{DIM_ORDER.map((d) => <Th key={d}>{DIM_LABEL[d]}</Th>)}</tr></thead>
            <tbody>
              {[...(b.grades ?? [])].sort((x, y) => (x.overall ?? 101) - (y.overall ?? 101)).map((g) => (
                <tr key={g.grade_id} className="border-t border-line-subtle">
                  <Td><button type="button" className={link} onClick={() => goTo('breakdown', g.grade_id)}>{shortUrl(g.url)}</button></Td>
                  <Td>{g.page_type}</Td><Td><Score value={g.overall} band={g.band} /></Td>
                  {DIM_ORDER.map((d) => <Td key={d} className="tabular-nums">{g.dimensions[d] === null || g.dimensions[d] === undefined ? '—' : Math.round(g.dimensions[d]!)}</Td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {b.errors.length > 0 && (
        <details className="mt-2 text-[12px]"><summary>{b.errors.length} page(s) could not be graded</summary>
          <ul className="mt-1 list-disc pl-5">{b.errors.map((e) => <li key={e.url}>{shortUrl(e.url)}: {e.error}</li>)}</ul>
        </details>
      )}
    </Card>
  );
}

// ------------------------------------------------------------------------------ Score Breakdown
export function BreakdownView({ pid, focus, goTo }: RViewProps) {
  const pages = usePages(pid);
  const id = focus ?? pages.data?.[0]?.grade_id ?? null;
  const q = useGrade(pid, id);
  const rep = useRMutation<void, Reproduce>(pid, 'post', () => `/grades/${id}/reproduce`, () => ({}));
  if (!id) return pages.isLoading ? <Loading q={pages} /> : <Empty>No grades yet. Grade a URL first.</Empty>;
  if (!q.data) return <Loading q={q} />;
  const g = q.data;
  const r = g.result;
  return (
    <div className="space-y-4">
      <Card title={<span>{g.title || shortUrl(g.url)}</span>}
        actions={<div className="flex gap-2">
          <button type="button" className={btn} onClick={() => goTo('evidence', g.grade_id)}>Evidence</button>
          <button type="button" className={btn} onClick={() => goTo('trends', g.url)}>History</button>
          <button type="button" className={btn} disabled={rep.isPending} onClick={() => rep.mutate()}>Reproduce score</button>
        </div>}>
        <div className="flex flex-wrap items-center gap-4 text-[12px] text-ink-secondary">
          <span>Readiness <Score value={r.overall} band={r.band} /></span>
          <span><a className={link} href={g.url.startsWith('http') ? g.url : undefined} target="_blank" rel="noreferrer">{g.url}</a></span>
          <span>{r.page_type} page · {g.source} · {g.owner === 'competitor' ? 'competitor page · ' : ''}HTTP {g.status_code ?? '—'}</span>
          <span>{fmt(g.created_at)} · {r.scoring_version}</span>
        </div>
        <Note>{r.note}</Note>
        {rep.data && (
          <p role="status" className="mt-2 text-[12px]">
            {rep.data.identical === true && `Reproduced: re-running ${rep.data.scoring_version} on the stored HTML and context gives the identical score (${rep.data.overall?.recomputed}).`}
            {rep.data.identical === false && `Not identical: ${rep.data.differences?.length} check(s) differ.`}
            {rep.data.identical === null && rep.data.reason}
          </p>
        )}
        <MutationError error={rep.error} />
      </Card>
      <div className="grid gap-4 lg:grid-cols-2">
        {DIM_ORDER.map((k) => {
          const d = r.dimensions[k];
          if (!d) return null;
          return (
            <Card key={k} title={<span>{d.label} <span className="font-normal text-ink-muted">· weight {d.weight}%</span></span>}
              actions={<Score value={d.score} band={d.band} />}>
              <p className="mb-2 text-[11px] text-ink-muted">{d.about}</p>
              <ul className="space-y-2">
                {d.checks.map((c) => (
                  <li key={c.id} className="border-t border-line-subtle pt-2 text-[12px]">
                    <div className="flex items-center justify-between gap-2"><span className="font-medium">{c.label}</span><CheckText status={c.status} /></div>
                    <p className="text-ink-secondary">{c.detail}</p>
                  </li>
                ))}
              </ul>
            </Card>
          );
        })}
      </div>
      {r.quotable_passages.length > 0 && (
        <Card title="Most quotable passages">
          <ol className="space-y-2 text-[12px]">
            {r.quotable_passages.slice(0, 5).map((p) => (
              <li key={p.index} className="border-t border-line-subtle pt-2">
                <div className="text-[11px] text-ink-muted">Under “{p.heading}” · {p.words} words</div>
                <blockquote className="text-ink-primary">{p.text}</blockquote>
                <div className="text-[11px] text-ink-secondary">{p.strengths.join(' · ')}{p.weaknesses.length ? ` — ${p.weaknesses.join(' · ')}` : ''}</div>
              </li>
            ))}
          </ol>
        </Card>
      )}
    </div>
  );
}

// ------------------------------------------------------------------------------ Draft Evaluation
export function DraftView({ pid, domain, goTo }: RViewProps) {
  const [fmtKind, setFmt] = useState<'text' | 'html'>('text');
  const [body, setBody] = useState('');
  const [title, setTitle] = useState('');
  const [target, setTarget] = useState('');
  const [prompts, setPrompts] = useState('');
  const m = useRMutation<Record<string, unknown>, DraftResult>(pid, 'post', () => '/drafts');
  const d = m.data;
  return (
    <div className="space-y-4">
      <Card title="Evaluate a draft before publishing">
        <div className="grid gap-3 md:grid-cols-2">
          <label className="text-[12px]">Title<input className={input} value={title} onChange={(e) => setTitle(e.target.value)} /></label>
          <label className="text-[12px]">Replaces (optional)<input className={input} placeholder={`https://${domain}/page`} value={target} onChange={(e) => setTarget(e.target.value)} /></label>
        </div>
        <div className="mt-2 flex gap-3 text-[12px]" role="radiogroup" aria-label="Draft format">
          <label className="flex items-center gap-1"><input type="radio" checked={fmtKind === 'text'} onChange={() => setFmt('text')} />Markdown or plain text</label>
          <label className="flex items-center gap-1"><input type="radio" checked={fmtKind === 'html'} onChange={() => setFmt('html')} />HTML</label>
        </div>
        <textarea aria-label="Draft content" className={`${input} mt-2 h-48 font-mono`} value={body} onChange={(e) => setBody(e.target.value)} />
        <label className="mt-2 block text-[12px]">Prompts it should answer (one per line, up to 5)
          <textarea className={`${input} h-16`} value={prompts} onChange={(e) => setPrompts(e.target.value)} aria-label="Prompts" />
        </label>
        <button type="button" className={`${primary} mt-2`} disabled={!body.trim() || m.isPending}
          onClick={() => m.mutate({ [fmtKind]: body, title, target_url: target || undefined, prompts: prompts.split('\n').map((p) => p.trim()).filter(Boolean) })}>
          {m.isPending ? 'Evaluating…' : 'Evaluate draft'}
        </button>
        <Note>Drafts are graded on parseability, structured data, trust and quotability. Crawlability and token efficiency are measured once the page is live. Drafts never create queue items.</Note>
        <MutationError error={m.error} />
      </Card>
      {d && (
        <>
          <Card title="Draft readiness" actions={<button type="button" className={btn} onClick={() => goTo('breakdown', d.grade.grade_id)}>Full breakdown</button>}>
            <table className="w-full text-[12px]">
              <thead><tr><Th>Dimension</Th><Th>Draft</Th>{d.live && <><Th>Live page</Th><Th>Change</Th></>}</tr></thead>
              <tbody>
                <tr className="border-t border-line-subtle"><Td className="font-medium">Overall</Td><Td><Score value={d.grade.overall} band={d.grade.band} /></Td>
                  {d.live && <><Td><Score value={d.live.overall} /></Td><Td>{d.live.overall !== null && d.grade.overall !== null ? signed(d.grade.overall - d.live.overall) : '—'}</Td></>}</tr>
                {DIM_ORDER.map((k) => (
                  <tr key={k} className="border-t border-line-subtle">
                    <Td>{DIM_LABEL[k]}</Td><Td>{fmtNum(d.grade.dimensions[k])}</Td>
                    {d.live && <><Td>{fmtNum(d.live.dimensions[k])}</Td><Td>{d.live.delta[k] === null || d.live.delta[k] === undefined ? '—' : signed(d.live.delta[k]!)}</Td></>}
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
          {d.prompts.map((p) => (
            <Card key={p.prompt} title={`Citation readiness for “${p.prompt}”`} actions={<Score value={p.score} band={p.band} kind="citation" />}>
              <ul className="grid gap-1 md:grid-cols-2">
                {p.factors.map((f) => <li key={f.key} className="text-[12px]">{f.label}<Bar value={f.score} label={f.label} /></li>)}
              </ul>
              <Note>{p.note}</Note>
            </Card>
          ))}
        </>
      )}
    </div>
  );
}

const fmtNum = (v: number | null | undefined) => (v === null || v === undefined ? '—' : Math.round(v));
const signed = (v: number) => `${v > 0 ? '+' : ''}${v.toFixed(1)}`;

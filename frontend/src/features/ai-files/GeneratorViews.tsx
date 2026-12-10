import { useEffect, useMemo, useState } from 'react';
import { relativeTime } from '@/components/measurement/types';
import { Card, Empty, Loading, MutationError, Td, Th, Tile, btn, input, link, primary, sel } from '@/features/brand-vault/ui';
import { cn } from '@/lib/cn';
import {
  FILE_NAMES, download, useFMutation, useMeta, useRelease, useReleases, useSettings,
  type FileKey, type Override, type Release, type SelRow, type Settings,
} from './api';
import type { FViewProps } from './AiFilesPage';
import { CodeBlock, IssueList, ReleaseBadge, shortUrl } from './ui';

function useFocusedRelease(pid: string, focus: string | null) {
  const rs = useReleases(pid);
  const id = focus ?? rs.data?.releases[0]?.release_id ?? null;
  return { rs, id, rel: useRelease(pid, id) };
}

function ScoreCell({ r }: { r: SelRow }) {
  const s = r.score;
  const title = [`Business importance ${s.importance}`, `Content quality ${s.quality}`, `Relevance ${s.relevance ?? 'not measured'}`,
    `Freshness ${s.freshness ?? 'not measured'}${s.lastmod ? ` (lastmod ${s.lastmod})` : ''}`, `AI citations ${s.citations}`].join('\n');
  return <span title={title} className="tabular-nums">{s.total}</span>;
}

// ------------------------------------------------------------------------------ generator and page selection review
export function GeneratorView({ pid, focus, goTo }: FViewProps) {
  const meta = useMeta(pid);
  const st = useSettings(pid);
  const { rs, rel } = useFocusedRelease(pid, focus);
  const [ov, setOv] = useState<Record<string, Override>>({});
  const [extra, setExtra] = useState('');
  const [filter, setFilter] = useState<'all' | 'included' | 'excluded'>('all');
  const [opts, setOpts] = useState<Partial<Settings>>({});
  useEffect(() => {
    if (st.data) { setOv(st.data.overrides); setExtra(st.data.extra_urls.join('\n')); }
  }, [st.data]);
  const save = useFMutation<Partial<Settings>>(pid, 'put', () => '/settings');
  const generate = useFMutation<{ note?: string }, Release>(pid, 'post', () => '/releases');
  const rows = useMemo(() => (rel.data?.selection.rows ?? []).filter((r) => (filter === 'all' ? true : filter === 'included' ? r.included : !r.included)), [rel.data, filter]);
  if (!st.data || !meta.data || !rs.data) return <Loading q={!st.data ? st : !meta.data ? meta : rs} />;
  const s = { ...st.data, ...opts };
  const dirty = JSON.stringify(ov) !== JSON.stringify(st.data.overrides) || extra.trim() !== st.data.extra_urls.join('\n').trim() || Object.keys(opts).length > 0;
  const setRow = (key: string, patch: Override) => setOv((o) => {
    const next = { ...(o[key] ?? {}), ...patch };
    (Object.keys(next) as (keyof Override)[]).forEach((k) => (next[k] === undefined || next[k] === '') && delete next[k]);
    const out = { ...o, [key]: next };
    if (!Object.keys(next).length) delete out[key];
    return out;
  });
  const run = () => save.mutate({ ...opts, overrides: ov, extra_urls: extra.split(/\n/).map((x) => x.trim()).filter(Boolean) }, {
    onSuccess: () => { setOpts({}); generate.mutate({ note: 'Regenerated after page review' }, { onSuccess: (r) => goTo('generator', r.release_id) }); },
  });
  const r = rel.data;
  return (
    <div className="space-y-4">
      <Card title="What to manage">
        <div className="flex flex-wrap items-end gap-4 text-[12px]">
          {(['manage_llms', 'manage_llms_full', 'manage_robots'] as const).map((k) => (
            <label key={k} className="flex items-center gap-1.5">
              <input type="checkbox" checked={s[k]} onChange={(e) => setOpts({ ...opts, [k]: e.target.checked })} />
              {{ manage_llms: '/llms.txt', manage_llms_full: '/llms-full.txt', manage_robots: '/robots.txt (AI crawler policy)' }[k]}
            </label>
          ))}
          <label>Links in llms.txt <input type="number" min={5} max={300} className={cn(input, 'w-20')} value={s.max_links} onChange={(e) => setOpts({ ...opts, max_links: Number(e.target.value) })} /></label>
          <label>Pages in llms-full.txt <input type="number" min={1} max={200} className={cn(input, 'w-20')} value={s.max_full_pages} onChange={(e) => setOpts({ ...opts, max_full_pages: Number(e.target.value) })} /></label>
        </div>
        <label className="mt-3 block text-[12px]">Pages to add that the crawl did not find (one URL per line, on this project's domains)
          <textarea className={cn(input, 'mt-1 h-16 font-mono')} value={extra} onChange={(e) => setExtra(e.target.value)} />
        </label>
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <button type="button" className={primary} disabled={save.isPending || generate.isPending} onClick={run}>
            {generate.isPending ? 'Generating…' : r ? (dirty ? 'Save review and generate a new release' : 'Generate a new release') : 'Generate first release'}
          </button>
          {dirty && <span className="text-[11px] text-severity-medium">Unsaved review changes.</span>}
          <MutationError error={save.error ?? generate.error} />
        </div>
      </Card>
      {!r ? (rel.isLoading ? <Loading q={rel} /> : <Card><Empty>No release yet. Generate one to see which pages Dristik selects and why.</Empty></Card>) : (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <Tile label="Release" value={`v${r.version_no}`} sub={<ReleaseBadge status={r.status} />} />
            <Tile label="Selected pages" value={r.selection.included} />
            <Tile label="Left out" value={r.selection.excluded} />
            <Tile label="Crawled pages used" value={r.source.crawled_pages} sub={r.source.analysis_id ? 'from the latest audit' : 'no audit yet'} />
          </div>
          <Card title="Review the page selection" actions={
            <div className="flex items-center gap-2">
              <select className={sel} value={filter} onChange={(e) => setFilter(e.target.value as typeof filter)} aria-label="Filter pages">
                <option value="all">All pages</option><option value="included">Selected</option><option value="excluded">Left out</option>
              </select>
              <button type="button" className={btn} onClick={() => goTo('rollback', r.release_id)}>Approve this release</button>
            </div>}>
            <p className="mb-2 text-[11px] text-ink-muted">
              Ranked by business importance, content quality, relevance to your approved products and services, freshness (sitemap lastmod) and how often AI answers cite the page.
              Hover a score for its parts. Your choices here apply to the next release you generate. Signals: {Object.entries(r.source.signals).map(([k, v]) => `${k} ${v}`).join('; ')}.
            </p>
            {!rows.length ? <Empty>No pages match this filter.</Empty> : (
              <div className="overflow-x-auto">
                <table className="w-full">
                  <thead><tr><Th>Include</Th><Th>Page</Th><Th>Type</Th><Th>Score</Th><Th>Section</Th><Th>Optional</Th><Th>Why</Th></tr></thead>
                  <tbody>{rows.map((row) => {
                    const o = ov[row.url_key] ?? {};
                    const inc = o.include;
                    return (
                      <tr key={row.url_key + row.url} className={cn('border-t border-line-subtle align-top text-[12px]', !row.included && 'text-ink-muted')}>
                        <Td>
                          <select aria-label={`Include ${shortUrl(row.url)}`} className={sel} value={inc === undefined ? 'auto' : inc ? 'yes' : 'no'}
                            onChange={(e) => setRow(row.url_key, { include: e.target.value === 'auto' ? undefined : e.target.value === 'yes' })}>
                            <option value="auto">Auto ({row.included ? 'in' : 'out'})</option><option value="yes">Always</option><option value="no">Never</option>
                          </select>
                        </Td>
                        <Td className="max-w-[26rem]">
                          <a className={link} href={row.url} target="_blank" rel="noreferrer">{shortUrl(row.url)}</a>
                          <input aria-label={`Title for ${shortUrl(row.url)}`} className={cn(input, 'mt-1')} placeholder={row.title} value={o.title ?? ''} onChange={(e) => setRow(row.url_key, { title: e.target.value })} />
                          <input aria-label={`Description for ${shortUrl(row.url)}`} className={cn(input, 'mt-1')} placeholder={row.description || 'Description'} value={o.description ?? ''} onChange={(e) => setRow(row.url_key, { description: e.target.value })} />
                        </Td>
                        <Td className="capitalize">{row.type.replace('_', ' ')}{row.manual && <span className="block text-[10px]">added by you</span>}</Td>
                        <Td><ScoreCell r={row} />{row.score.citations > 0 && <span className="block text-[10px]">{row.score.citations} AI citation(s)</span>}</Td>
                        <Td>
                          <select aria-label={`Section for ${shortUrl(row.url)}`} className={sel} value={o.section ?? row.section} onChange={(e) => setRow(row.url_key, { section: e.target.value === row.section ? undefined : e.target.value })}>
                            {Array.from(new Set([...meta.data!.sections, row.section])).map((x) => <option key={x} value={x}>{x}</option>)}
                          </select>
                        </Td>
                        <Td><input type="checkbox" aria-label={`Optional ${shortUrl(row.url)}`} checked={o.optional ?? row.optional} onChange={(e) => setRow(row.url_key, { optional: e.target.checked })} /></Td>
                        <Td className="max-w-[18rem]">{row.reason_text.length ? row.reason_text.join(' ') : <span className="text-status-ok">Selected</span>}</Td>
                      </tr>
                    );
                  })}</tbody>
                </table>
              </div>
            )}
          </Card>
        </>
      )}
    </div>
  );
}

// ------------------------------------------------------------------------------ preview
export function PreviewView({ pid, focus, goTo }: FViewProps) {
  const { rs, id, rel } = useFocusedRelease(pid, focus);
  const [file, setFile] = useState<FileKey>('llms_txt');
  if (!rs.data) return <Loading q={rs} />;
  if (!rs.data.releases.length) return <Card><Empty>No release yet. <button type="button" className={link} onClick={() => goTo('generator')}>Generate one</button>.</Empty></Card>;
  const r = rel.data;
  const text = r ? r[file] : null;
  const check = r ? (file === 'llms_txt' ? r.checks.llms : file === 'llms_full_txt' ? r.checks.llms_full : r.checks.robots) : null;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <select className={sel} value={id ?? ''} onChange={(e) => goTo('preview', e.target.value)} aria-label="Release">
          {rs.data.releases.map((x) => <option key={x.release_id} value={x.release_id}>v{x.version_no} ({x.status}){x.release_id === rs.data!.published_release_id ? ' · live' : ''}</option>)}
        </select>
        {(Object.keys(FILE_NAMES) as FileKey[]).map((k) => (
          <button key={k} type="button" onClick={() => setFile(k)} aria-pressed={file === k}
            className={cn('rounded-control px-3 py-1 text-[12px]', file === k ? 'bg-accent text-white' : 'border border-line-subtle hover:bg-elevated')}>
            {FILE_NAMES[k]}
          </button>
        ))}
      </div>
      {!r ? <Loading q={rel} /> : text === null ? <Card><Empty>{FILE_NAMES[file]} is not managed in this release.</Empty></Card> : (
        <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_20rem]">
          <Card title={`${FILE_NAMES[file]} · ${(new Blob([text]).size / 1024).toFixed(1)} KiB`} actions={<button type="button" className={btn} onClick={() => download(FILE_NAMES[file], text)}>Download</button>}>
            <CodeBlock label={`${FILE_NAMES[file]} content`} className="max-h-[40rem]">{text}</CodeBlock>
          </Card>
          <div className="space-y-4">
            <Card title="Checks"><IssueList items={(check?.issues ?? []) as { severity: string; message: string }[]} /></Card>
            {file === 'llms_full_txt' && r.checks.llms_full_stats && (
              <Card title="Content">
                <p className="text-[12px]">{r.checks.llms_full_stats.pages} page(s), {Math.round(r.checks.llms_full_stats.chars / 1000)}k characters.</p>
                {r.checks.llms_full_stats.skipped_no_text.length > 0 && <p className="mt-1 text-[11px] text-ink-muted">{r.checks.llms_full_stats.skipped_no_text.length} selected page(s) had no extracted text in the crawl and were skipped.</p>}
                {r.checks.llms_full_stats.truncated.length > 0 && <p className="mt-1 text-[11px] text-ink-muted">{r.checks.llms_full_stats.truncated.length} long page(s) were shortened.</p>}
              </Card>
            )}
            <Card title="Release">
              <p className="text-[12px]">v{r.version_no} · <ReleaseBadge status={r.status} /></p>
              <p className="mt-1 text-[11px] text-ink-muted">Generated {relativeTime(r.created_at)} by {r.created_by}.</p>
              <button type="button" className={cn(btn, 'mt-2')} onClick={() => goTo('rollback', r.release_id)}>Review and publish</button>
            </Card>
          </div>
        </div>
      )}
    </div>
  );
}

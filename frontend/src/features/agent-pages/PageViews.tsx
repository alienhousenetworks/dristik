import { useState } from 'react';
import { AlertTriangle, CheckCircle2, CircleSlash, Clock, PauseCircle, Radio, XCircle } from 'lucide-react';
import { relativeTime } from '@/components/measurement/types';
import { cn } from '@/lib/cn';
import { Card, Empty, Loading, MutationError, Td, Th, Tile, btn, input, link, primary } from '@/features/brand-vault/ui';
import {
  useAMutation, useCandidates, useDiff, useMeta, useOverview, usePage, usePages, usePerformance, useReview, useVersion,
  type Check, type Deployment, type PageRow, type PerfRate, type ServingState, type Version, type VersionLight,
} from './api';
import type { AViewProps } from './AgentPagesPage';

// ------------------------------------------------------------------------------ shared
const STATE: Record<ServingState, { text: string; Icon: typeof CheckCircle2; cls: string }> = {
  serving: { text: 'Serving', Icon: Radio, cls: 'text-status-ok' },
  delivery_off: { text: 'Delivery off', Icon: CircleSlash, cls: 'text-ink-secondary' },
  not_published: { text: 'Not published', Icon: CircleSlash, cls: 'text-ink-muted' },
  parity_drift: { text: 'Page changed: not served', Icon: AlertTriangle, cls: 'text-severity-high' },
  stale: { text: 'Not re-checked: not served', Icon: Clock, cls: 'text-severity-high' },
  paused: { text: 'Paused', Icon: PauseCircle, cls: 'text-ink-secondary' },
};
export function StateBadge({ s }: { s: ServingState }) {
  const { text, Icon, cls } = STATE[s] ?? STATE.not_published;
  return <span className={cn('inline-flex items-center gap-1 whitespace-nowrap text-[11px]', cls)}><Icon className="h-3 w-3" aria-hidden />{text}</span>;
}
const CHECK: Record<Check['status'], { Icon: typeof CheckCircle2; cls: string; text: string }> = {
  pass: { Icon: CheckCircle2, cls: 'text-status-ok', text: 'Pass' },
  fail: { Icon: XCircle, cls: 'text-severity-critical', text: 'Fail' },
  warn: { Icon: AlertTriangle, cls: 'text-severity-high', text: 'Warning' },
  review: { Icon: AlertTriangle, cls: 'text-severity-high', text: 'Needs review' },
};
export function CheckRow({ c }: { c: Check }) {
  const { Icon, cls, text } = CHECK[c.status];
  return (
    <li className="flex gap-2 text-[12px]">
      <span className={cn('inline-flex w-24 shrink-0 items-center gap-1', cls)}><Icon className="h-3 w-3" aria-hidden />{text}</span>
      <span><span className="font-medium">{c.label}.</span> <span className="text-ink-secondary">{c.detail}</span></span>
    </li>
  );
}
export function VersionStatus({ s }: { s: string }) {
  const cls = s === 'published' ? 'text-status-ok' : s === 'failed_validation' || s === 'rejected' ? 'text-severity-critical' : s === 'pending_review' || s === 'approved' ? 'text-severity-high' : 'text-ink-muted';
  return <span className={cn('text-[11px] font-medium', cls)}>{s.replace(/_/g, ' ')}</span>;
}
export const shortUrl = (u: string) => u.replace(/^https?:\/\/(www\.)?/, '');
export const num = (n: number | null | undefined) => (n === null || n === undefined ? '—' : n.toLocaleString());

export function PagePicker({ pid, value, onChange }: { pid: string; value: string | null; onChange: (id: string) => void }) {
  const pages = usePages(pid);
  const rows = pages.data?.pages ?? [];
  return (
    <label className="flex items-center gap-2 text-[12px]">
      <span className="text-ink-secondary">Page</span>
      <select className="max-w-md rounded-control border border-line-subtle bg-surface px-2 py-1 text-[12px]" value={value ?? ''} onChange={(e) => onChange(e.target.value)} aria-label="Agent Page">
        <option value="" disabled>{rows.length ? 'Choose a page' : 'No pages yet'}</option>
        {rows.map((p) => <option key={p.page_id} value={p.page_id}>{shortUrl(p.url)}</option>)}
      </select>
    </label>
  );
}

// ------------------------------------------------------------------------------ 1. overview
export function OverviewView({ pid, goTo }: AViewProps) {
  const ov = useOverview(pid);
  const review = useReview(pid);
  const [urls, setUrls] = useState('');
  const [showCand, setShowCand] = useState(false);
  const cand = useCandidates(pid, showCand);
  const add = useAMutation<{ urls: string[] }, { added: PageRow[]; skipped: { url: string; reason: string }[] }>(pid, 'post', () => '/pages');
  const compileAll = useAMutation<{ options: string[] }>(pid, 'post', () => '/compile');
  if (!ov.data) return <Loading q={ov} />;
  const o = ov.data;
  const submit = (list: string[]) => add.mutate({ urls: list }, { onSuccess: () => setUrls('') });
  return (
    <div className="space-y-4">
      <div className={cn('rounded-card border p-3 text-[12px]', o.settings.enabled ? 'border-status-ok/40 bg-status-ok/5' : 'border-line-subtle bg-elevated')}>
        {o.settings.enabled
          ? <>Delivery is <b>on</b>{o.settings.platform ? ` through ${o.settings.platform}` : ''}. Verified AI crawlers get the published Agent Page; people and unverified crawlers always get your normal page.</>
          : <>Delivery is <b>off</b>. Nothing is served to crawlers until you install the edge script and turn delivery on in <button type="button" className={link} onClick={() => goTo('edge')}>Edge Deployment</button>. You can compile, review and publish versions now.</>}
      </div>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-8">
        <Tile label="Agent Pages" value={o.pages} />
        <Tile label="Published" value={o.published} />
        <Tile label="Serving now" value={o.serving} />
        <Tile label="Waiting for review" value={o.pending_review} />
        <Tile label="Failed a safety check" value={o.failed_validation} />
        <Tile label="Changed, not served" value={o.drift} sub="live page differs" />
        <Tile label="Not re-checked" value={o.stale} />
        <Tile label="Avg token reduction" value={o.avg_token_reduction_pct === null ? 'n/a' : `${o.avg_token_reduction_pct}%`} />
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Crawler requests, last 30 days">
          <p className="text-[12px]"><b>{num(o.requests_30d.served)}</b> served an Agent Page · <b>{num(o.requests_30d.fell_back)}</b> got the normal page</p>
          {Object.keys(o.requests_30d.by_bot).length > 0 && (
            <p className="mt-1 text-[11px] text-ink-secondary">Served: {Object.entries(o.requests_30d.by_bot).map(([b, n]) => `${b} ${n}`).join(' · ')}</p>
          )}
          {Object.keys(o.requests_30d.fallback_reasons).length > 0 && (
            <p className="mt-1 text-[11px] text-ink-secondary">Normal page because: {Object.entries(o.requests_30d.fallback_reasons).map(([r, n]) => `${r.replace(/_/g, ' ')} ${n}`).join(' · ')}</p>
          )}
          {o.requests_30d.served + o.requests_30d.fell_back === 0 && <p className="mt-1 text-[11px] text-ink-muted">No crawler requests have reached the edge script yet.</p>}
        </Card>
        <Card title="Waiting for a decision">
          {(review.data?.versions ?? []).length === 0 ? <Empty>No versions waiting.</Empty> : (
            <ul className="space-y-1 text-[12px]">
              {(review.data?.versions ?? []).slice(0, 8).map((v) => (
                <li key={v.version_id} className="flex items-center justify-between gap-2">
                  <span className="truncate">{shortUrl(v.url)} · v{v.version_no} · <VersionStatus s={v.status} /></span>
                  <button type="button" className={btn} onClick={() => goTo('compiler', v.page_id)}>Review</button>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
      <Card title="Add pages" actions={<button type="button" className={btn} onClick={() => setShowCand((x) => !x)}>{showCand ? 'Hide crawled pages' : 'Pick from the latest crawl'}</button>}>
        <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); submit(urls.split(/\s+/).filter(Boolean)); }}>
          <textarea className={cn(input, 'h-16')} placeholder="One URL per line, on this project's domains" value={urls} onChange={(e) => setUrls(e.target.value)} aria-label="Page URLs" />
          <button type="submit" className={primary} disabled={!urls.trim() || add.isPending}>Add</button>
        </form>
        <MutationError error={add.error} />
        {add.data && add.data.skipped.length > 0 && (
          <ul className="mt-2 text-[11px] text-severity-high">{add.data.skipped.map((s) => <li key={s.url}>{s.url}: {s.reason}</li>)}</ul>
        )}
        {showCand && (cand.isLoading ? <Loading q={cand} /> : (cand.data?.candidates ?? []).length === 0
          ? <p className="mt-2 text-[12px] text-ink-muted">No crawled pages to pick from. Run an audit, or add URLs above.</p>
          : (
            <>
            <p className="mt-2 text-[11px] text-ink-muted">Weakest pages first, ranked by the open issues the latest audit found on each page.</p>
            <ul className="mt-1 max-h-72 space-y-0.5 overflow-auto text-[12px]">
              {(cand.data?.candidates ?? []).map((c) => (
                <li key={c.url} className="flex items-center justify-between gap-2 border-b border-line-subtle py-1">
                  <span className="min-w-0">
                    <span className="block truncate">{shortUrl(c.url)} <span className="text-ink-muted">{c.title}</span></span>
                    {c.findings > 0
                      ? <span className="block truncate text-[11px] text-severity-high">{c.findings} audit issue{c.findings === 1 ? '' : 's'}: {c.top_issues.join(' · ')}</span>
                      : <span className="block text-[11px] text-ink-muted">No open audit issues</span>}
                  </span>
                  <button type="button" className={btn} onClick={() => submit([c.url])} aria-label={`Add ${shortUrl(c.url)}`}>Add</button>
                </li>
              ))}
            </ul>
            </>
          ))}
      </Card>
      <Card title="Pages" actions={o.rows.some((r) => !r.latest_version_id)
        ? <button type="button" className={btn} disabled={compileAll.isPending} onClick={() => compileAll.mutate({ options: [] })}>{compileAll.isSuccess ? 'Compiling…' : 'Compile all new pages'}</button> : undefined}>
        {o.rows.length === 0 ? <Empty>No Agent Pages yet. Add a page above.</Empty> : (
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead><tr><Th>Page</Th><Th>Delivery</Th><Th>Live</Th><Th>Latest</Th><Th>Tokens saved</Th><Th>Issues</Th><Th>Checked</Th><Th /></tr></thead>
              <tbody>
                {o.rows.map((r) => (
                  <tr key={r.page_id} className="border-t border-line-subtle">
                    <Td><div className="max-w-xs truncate" title={r.url}>{r.title || shortUrl(r.url)}</div><div className="text-[10px] text-ink-muted">{shortUrl(r.url)}</div></Td>
                    <Td><StateBadge s={r.serving_state} /></Td>
                    <Td>{r.deployed_version_no ? `v${r.deployed_version_no}` : '—'}</Td>
                    <Td>{r.latest_version_no ? <>v{r.latest_version_no} <VersionStatus s={r.latest_status ?? ''} /></> : <span className="text-ink-muted">not compiled</span>}</Td>
                    <Td>{r.tokens?.token_reduction_pct === null || r.tokens?.token_reduction_pct === undefined ? '—' : `${r.tokens.token_reduction_pct}%`}</Td>
                    <Td>{r.issues || '—'}</Td>
                    <Td>{r.last_checked_at ? relativeTime(r.last_checked_at) : '—'}</Td>
                    <Td><button type="button" className={btn} onClick={() => goTo('compiler', r.page_id)}>Open</button></Td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------ 2. page compiler (issues → proposal → review → approve → publish)
export function CompilerView({ pid, focus, goTo }: AViewProps) {
  const meta = useMeta(pid);
  const page = usePage(pid, focus);
  const latestId = page.data?.latest_version_id ?? null;
  const ver = useVersion(pid, latestId);
  const [opts, setOpts] = useState<string[] | null>(null);
  const [note, setNote] = useState('');
  const compile = useAMutation<{ options: string[] }, Version>(pid, 'post', () => `/pages/${focus}/compile`);
  const approve = useAMutation<{ id: string; note: string }>(pid, 'post', (b) => `/versions/${b.id}/approve`, (b) => ({ note: b.note || null }));
  const reject = useAMutation<{ id: string; note: string }>(pid, 'post', (b) => `/versions/${b.id}/reject`, (b) => ({ note: b.note || null }));
  const publish = useAMutation<{ id: string }>(pid, 'post', (b) => `/versions/${b.id}/publish`, () => ({}));
  const del = useAMutation<{ id: string }>(pid, 'delete', (b) => `/pages/${b.id}`);
  const pick = (id: string) => goTo('compiler', id);
  if (!focus) return <Card><PagePicker pid={pid} value={null} onChange={pick} /><p className="mt-2 text-[12px] text-ink-muted">Choose a page to compile and review.</p></Card>;
  const v = ver.data;
  const chosen = opts ?? v?.proposal?.options ?? [];
  const toggle = (k: string) => setOpts(chosen.includes(k) ? chosen.filter((x) => x !== k) : [...chosen, k]);
  const err = compile.error ?? approve.error ?? reject.error ?? publish.error ?? del.error;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <PagePicker pid={pid} value={focus} onChange={pick} />
        {page.data && <span className="text-[12px]"><StateBadge s={page.data.serving_state} /> <a className={link} href={page.data.url} target="_blank" rel="noreferrer">Open live page</a></span>}
      </div>
      <MutationError error={err} />
      <Card title="1 · Issues on this page">
        {(page.data?.audit?.findings.length ?? 0) > 0 && (
          <div className="mb-3">
            <p className="text-[12px] font-medium">From the latest audit ({page.data?.audit?.findings.length})</p>
            <ul className="mt-1 space-y-1 text-[12px]">
              {(page.data?.audit?.findings ?? []).map((f, i) => (
                <li key={i}><span className={cn('mr-1 font-medium', ['critical', 'high'].includes(f.severity) ? 'text-severity-critical' : f.severity === 'medium' ? 'text-severity-high' : 'text-ink-secondary')}>{f.severity}</span>
                  {f.title}{f.recommendation && <span className="block text-[11px] text-ink-muted">{f.recommendation}</span>}</li>
              ))}
            </ul>
            <p className="mt-1 text-[11px] text-ink-muted">Fix these on your live page. The Agent Page can only restructure what is already there.</p>
          </div>
        )}
        {v && (page.data?.audit?.findings.length ?? 0) > 0 && <p className="text-[12px] font-medium">How AI systems would read it</p>}
        {!v ? <p className="text-[12px] text-ink-muted">Compile the page to see how AI systems would read it.</p> : v.issues.length === 0 ? <Empty>No issues found.</Empty> : (
          <ul className="space-y-1 text-[12px]">
            {v.issues.map((i) => <li key={i.code}><span className={cn('mr-1 font-medium', i.severity === 'high' ? 'text-severity-critical' : i.severity === 'medium' ? 'text-severity-high' : 'text-ink-secondary')}>{i.severity}</span>{i.message}</li>)}
          </ul>
        )}
      </Card>
      <Card title="2 · Proposed improvements (Agent Page only, your live page is not changed)">
        <ul className="space-y-1 text-[12px]">
          {Object.entries(meta.data?.options ?? {}).map(([k, label]) => {
            const rec = v?.recommendations.find((r) => r.option === k);
            return (
              <li key={k}>
                <label className="flex items-start gap-2">
                  <input type="checkbox" checked={chosen.includes(k)} onChange={() => toggle(k)} className="mt-0.5" />
                  <span>{label}{rec && <span className="ml-1 text-severity-high">· fixes: {rec.message}</span>}</span>
                </label>
              </li>
            );
          })}
        </ul>
        <p className="mt-2 text-[11px] text-ink-muted">None of these write new text. They restructure what is on the page, or add structured data from it (or from the approved Brand Knowledge Vault).</p>
        <button type="button" className={cn(primary, 'mt-2')} disabled={compile.isPending} onClick={() => compile.mutate({ options: chosen }, { onSuccess: () => setOpts(null) })}>
          {compile.isPending ? 'Fetching and compiling…' : v ? 'Recompile with these options' : 'Compile'}
        </button>
      </Card>
      {v && (
        <>
          <Card title={<>3 · Review v{v.version_no} <VersionStatus s={v.status} /></>} actions={<button type="button" className={btn} onClick={() => goTo('compare', v.version_id)}>Compare original and optimised</button>}>
            <ul className="space-y-1">{v.validation.checks.map((c) => <CheckRow key={c.code} c={c} />)}</ul>
            {v.validation.fact_issues.length > 0 && (
              <div className="mt-3 rounded-card border border-severity-high/40 p-2 text-[12px]">
                <p className="font-medium">Factual accuracy: statements that conflict with the Brand Knowledge Vault</p>
                <ul className="mt-1 space-y-1">{v.validation.fact_issues.map((f, i) => <li key={i}><b>{f.status}</b>: “{f.statement}” <span className="text-ink-secondary">{f.explanation}</span></li>)}</ul>
                <p className="mt-1 text-[11px] text-ink-secondary">These come from your live page. Fix the page, or approve with a note explaining why.</p>
              </div>
            )}
            <div className="mt-3 grid gap-3 text-[12px] md:grid-cols-3">
              <div><p className="text-ink-secondary">Title</p><p>{v.extraction.title || '—'}</p><p className="mt-1 text-ink-secondary">Canonical</p><p className="break-all">{v.extraction.canonical}{!v.extraction.canonical_declared && <span className="text-ink-muted"> (not declared; page URL used)</span>}</p></div>
              <div><p className="text-ink-secondary">Author · published · modified</p><p>{v.extraction.author || '—'} · {v.extraction.published || '—'} · {v.extraction.modified || '—'}</p><p className="mt-1 text-ink-secondary">Structured data</p><p>{v.extraction.structured_data_types.join(', ') || 'none'}</p></div>
              <div><p className="text-ink-secondary">Content</p><p>{v.extraction.word_count} words · {v.extraction.headings.length} headings · {v.extraction.tables.length} tables · {v.extraction.faqs.length} FAQs · {v.extraction.internal_links.length} internal / {v.extraction.external_references.length} external links</p>
                {v.extraction.prices.length > 0 && <p className="mt-1">Prices: {v.extraction.prices.join(', ')}</p>}
                {v.extraction.entities.length > 0 && <p className="mt-1 text-ink-secondary">Entities: {v.extraction.entities.slice(0, 8).map((e) => e.name).join(', ')}</p>}</div>
            </div>
            {v.status === 'pending_review' && (
              <div className="mt-3 flex flex-wrap items-center gap-2">
                <input className={cn(input, 'max-w-md')} placeholder="Review note (required if there are fact conflicts)" value={note} onChange={(e) => setNote(e.target.value)} aria-label="Review note" />
                <button type="button" className={primary} disabled={approve.isPending} onClick={() => approve.mutate({ id: v.version_id, note })}>Approve</button>
                <button type="button" className={btn} disabled={reject.isPending} onClick={() => reject.mutate({ id: v.version_id, note })}>Reject</button>
              </div>
            )}
            {v.status === 'failed_validation' && <p className="mt-3 text-[12px] text-severity-critical">This version failed a safety check and cannot be approved. Fix the live page (or the thresholds in Cache Health settings) and recompile.</p>}
            {v.status === 'approved' && (
              <div className="mt-3 flex items-center gap-2">
                <span className="text-[12px]">Approved by {v.approved_by}{v.review_note ? ` (“${v.review_note}”)` : ''}.</span>
                <button type="button" className={primary} disabled={publish.isPending} onClick={() => publish.mutate({ id: v.version_id })}>4 · Publish</button>
              </div>
            )}
            {v.status === 'published' && (
              <p className="mt-3 text-[12px]">Published {v.published_at ? relativeTime(v.published_at) : ''}. <button type="button" className={link} onClick={() => goTo('edge', focus)}>5 · Verify delivery</button> · <a className={link} href="#ap-performance">6 · Monitor performance</a> · <button type="button" className={link} onClick={() => goTo('rollback', focus)}>Roll back</button></p>
            )}
          </Card>
        </>
      )}
      {page.data?.deployed_version_id && <PerformanceCard pid={pid} pageId={focus} />}
      {page.data && !page.data.deployed_version_id && (
        <button type="button" className={cn(btn, 'text-severity-critical')} onClick={() => { if (window.confirm('Remove this page and its versions?')) del.mutate({ id: focus }, { onSuccess: () => goTo('overview') }); }}>Remove page</button>
      )}
    </div>
  );
}

// ------------------------------------------------------------------------------ 3. original vs optimised
export function CompareView({ pid, focus, goTo }: AViewProps) {
  const pages = usePages(pid);
  const [pageId, setPageId] = useState<string | null>(null);
  const page = usePage(pid, pageId);
  const vid = focus ?? page.data?.latest_version_id ?? null;
  const v = useVersion(pid, vid);
  const [tab, setTab] = useState<'markdown' | 'html' | 'jsonld'>('markdown');
  if (!vid) {
    return <Card><PagePicker pid={pid} value={pageId} onChange={setPageId} />{(pages.data?.pages ?? []).length > 0 && <p className="mt-2 text-[12px] text-ink-muted">Choose a compiled page.</p>}</Card>;
  }
  if (!v.data) return <Loading q={v} />;
  const d = v.data;
  const pres = d.report.preserved;
  const removedTokens = d.report.removed.reduce((s, r) => s + r.tokens, 0);
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2 text-[12px]">
        <span><b>{shortUrl(d.url)}</b> · v{d.version_no} <VersionStatus s={d.status} /></span>
        <span className="flex gap-2"><a className={link} href={d.url} target="_blank" rel="noreferrer">Original page</a><button type="button" className={link} onClick={() => goTo('compiler', d.page_id)}>Back to review</button></span>
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title={`Removed (${num(removedTokens)} tokens)`}>
          {d.report.removed.length === 0 ? <Empty>Nothing was removed.</Empty> : (
            <table className="w-full">
              <thead><tr><Th>What</Th><Th>Count</Th><Th>Tokens</Th><Th>Examples</Th></tr></thead>
              <tbody>{d.report.removed.map((r) => (
                <tr key={r.category} className="border-t border-line-subtle align-top">
                  <Td>{r.label}</Td><Td>{r.count}</Td><Td>{num(r.tokens)}</Td>
                  <Td><ul className="text-[11px] text-ink-secondary">{r.samples.map((s, i) => <li key={i} className="max-w-xs truncate" title={s}>{s}</li>)}</ul></Td>
                </tr>
              ))}</tbody>
            </table>
          )}
        </Card>
        <Card title={`Preserved (${d.tokens.content_preservation_pct}% of the page's text)`}>
          <ul className="grid grid-cols-2 gap-x-4 gap-y-1 text-[12px]">
            {(['headings', 'paragraphs', 'lists', 'tables', 'faqs', 'internal_links', 'external_references', 'images_with_alt', 'structured_data_blocks'] as const).map((k) => (
              <li key={k} className="flex justify-between"><span className="text-ink-secondary">{k.replace(/_/g, ' ')}</span><span>{String(pres[k] ?? 0)}</span></li>
            ))}
          </ul>
          <p className="mt-2 text-[12px]">Prices kept: {pres.prices.length ? pres.prices.join(', ') : 'none on the page'}</p>
          {pres.prices_missing.length > 0 && <p className="text-[12px] text-severity-critical">Prices missing: {pres.prices_missing.join(', ')}</p>}
          {pres.numbers_missing.length > 0 && <p className="text-[12px] text-severity-high">Figures not in the Agent Page: {pres.numbers_missing.join(', ')}</p>}
          <p className="mt-1 text-[12px]">Author: {String(pres.author ?? '—')} · Published: {String(pres.published ?? '—')} · Modified: {String(pres.modified ?? '—')}</p>
          <p className="mt-2 text-[12px] font-medium">Added</p>
          <p className="text-[12px] text-ink-secondary">
            {String(d.report.added.words_not_in_source)} words not on the source page · structured data generated: {(d.report.added.generated_structured_data as string[] | undefined)?.join(', ') || 'none'}
            {Number(d.report.added.key_facts) > 0 && ` · ${String(d.report.added.key_facts)} key facts repeated verbatim at the top`}
            {Number(d.report.added.heading_levels_changed) > 0 && ` · ${String(d.report.added.heading_levels_changed)} heading levels changed`}
          </p>
          <details className="mt-2 text-[11px]"><summary className="cursor-pointer text-ink-secondary">Hashes and provenance</summary>
            <ul className="mt-1 break-all font-mono">{Object.entries(d.report.hashes).map(([k, h]) => <li key={k}>{k}: {h}</li>)}</ul>
          </details>
        </Card>
      </div>
      <Card title="Agent Page" actions={
        <div className="flex gap-1" role="tablist">
          {(['markdown', 'html', 'jsonld'] as const).map((t) => (
            <button key={t} type="button" role="tab" aria-selected={tab === t} className={cn(btn, tab === t && 'bg-elevated font-medium')} onClick={() => setTab(t)}>{t === 'html' ? 'Clean HTML' : t === 'jsonld' ? 'JSON-LD' : 'Markdown'}</button>
          ))}
        </div>}>
        <pre className="max-h-[32rem] overflow-auto whitespace-pre-wrap rounded-control bg-elevated p-3 text-[11px]">
          {tab === 'markdown' ? d.markdown : tab === 'html' ? d.clean_html : JSON.stringify(d.jsonld, null, 2)}
        </pre>
      </Card>
      {d.base_version_id && <DiffCard pid={pid} a={d.base_version_id} b={d.version_id} />}
    </div>
  );
}

export function DiffCard({ pid, a, b }: { pid: string; a: string; b: string }) {
  const diff = useDiff(pid, a, b);
  if (!diff.data) return <Loading q={diff} />;
  const d = diff.data;
  return (
    <Card title={`Changes from v${d.from.version_no} to v${d.to.version_no} (+${d.lines_added} / −${d.lines_removed} lines)`}>
      {d.diff ? (
        <pre className="max-h-96 overflow-auto rounded-control bg-elevated p-3 text-[11px]">
          {d.diff.split('\n').map((l, i) => (
            <div key={i} className={cn(l.startsWith('+') && !l.startsWith('+++') && 'text-status-ok', l.startsWith('-') && !l.startsWith('---') && 'text-severity-critical')}>
              {l.startsWith('+') && !l.startsWith('+++') ? <span className="sr-only">added: </span> : l.startsWith('-') && !l.startsWith('---') ? <span className="sr-only">removed: </span> : null}{l}
            </div>
          ))}
        </pre>
      ) : <Empty>The two versions have the same Markdown.</Empty>}
    </Card>
  );
}

// ------------------------------------------------------------------------------ 8. version history
const EVENT_TEXT: Record<string, string> = {
  compiled: 'Compiled', source_changed: 'Live page changed', source_unreachable: 'Live page could not be fetched', source_gone: 'Live page returned 404/410',
  source_error: 'Live page returned an error', source_restored: 'Live page is back', redirected: 'Live page now redirects', held_for_review: 'New version waiting for review',
  auto_published: 'Published automatically', approved: 'Approved', rejected: 'Rejected', published: 'Published', rolled_back: 'Rolled back',
  withdrawn: 'Withdrawn', page_paused: 'Paused', page_active: 'Resumed', invalidated: 'Cache invalidated', parity_leak: 'A person received an Agent Page',
};
export const eventText = (k: string) => EVENT_TEXT[k] ?? k.replace(/_/g, ' ');

export function VersionHistoryView({ pid, focus, goTo }: AViewProps) {
  const page = usePage(pid, focus);
  const [sel, setSel] = useState<string[]>([]);
  if (!focus) return <Card><PagePicker pid={pid} value={null} onChange={(id) => goTo('versions', id)} /></Card>;
  if (!page.data) return <Loading q={page} />;
  const p = page.data;
  const toggle = (id: string) => setSel((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s, id].slice(-2)));
  const [a, b] = [...sel].sort((x, y) => (p.versions.find((v) => v.version_id === x)?.version_no ?? 0) - (p.versions.find((v) => v.version_id === y)?.version_no ?? 0));
  return (
    <div className="space-y-4">
      <PagePicker pid={pid} value={focus} onChange={(id) => { setSel([]); goTo('versions', id); }} />
      <Card title="Versions" actions={<span className="text-[11px] text-ink-muted">Tick two versions to compare them.</span>}>
        {p.versions.length === 0 ? <Empty>Not compiled yet.</Empty> : (
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead><tr><Th /><Th>Version</Th><Th>Status</Th><Th>Origin</Th><Th>Safety checks</Th><Th>Tokens</Th><Th>Compiled</Th><Th>Approved</Th><Th>Published</Th><Th /></tr></thead>
              <tbody>{p.versions.map((v: VersionLight) => (
                <tr key={v.version_id} className="border-t border-line-subtle">
                  <Td><input type="checkbox" checked={sel.includes(v.version_id)} onChange={() => toggle(v.version_id)} aria-label={`Compare v${v.version_no}`} /></Td>
                  <Td>v{v.version_no}{p.deployed_version_id === v.version_id && <span className="ml-1 text-[10px] text-status-ok">live</span>}</Td>
                  <Td><VersionStatus s={v.status} /></Td>
                  <Td>{v.origin}</Td>
                  <Td>{v.validation.status.replace('_', ' ')}</Td>
                  <Td>{num(v.tokens.markdown)} <span className="text-ink-muted">/ {num(v.tokens.original_html)}</span></Td>
                  <Td>{relativeTime(v.created_at)} <span className="text-[10px] text-ink-muted">{v.created_by}</span></Td>
                  <Td>{v.approved_at ? <>{relativeTime(v.approved_at)} <span className="text-[10px] text-ink-muted">{v.approved_by}</span></> : '—'}</Td>
                  <Td>{v.published_at ? relativeTime(v.published_at) : '—'}</Td>
                  <Td><button type="button" className={btn} onClick={() => goTo('compare', v.version_id)}>Inspect</button></Td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        )}
      </Card>
      {a && b && <DiffCard pid={pid} a={a} b={b} />}
      <Card title="What happened">
        {p.events.length === 0 ? <Empty>No events.</Empty> : (
          <ul className="space-y-1 text-[12px]">
            {p.events.map((e) => (
              <li key={e.event_id}><span className="text-ink-muted">{new Date(e.created_at).toLocaleString()}</span> · <b>{eventText(e.kind)}</b>
                {e.detail.version_id ? <span className="text-ink-secondary"> · {String(e.detail.version_no ? `v${String(e.detail.version_no)}` : String(e.detail.version_id).slice(0, 12))}</span> : null}
                {e.detail.by ? <span className="text-ink-secondary"> · {String(e.detail.by)}</span> : null}
                {e.detail.similarity !== undefined ? <span className="text-ink-secondary"> · {Math.round(Number(e.detail.similarity) * 100)}% similar to before</span> : null}
                {e.detail.http_status ? <span className="text-ink-secondary"> · HTTP {String(e.detail.http_status)}</span> : null}
                {e.detail.error ? <span className="text-ink-secondary"> · {String(e.detail.error)}</span> : null}
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------ 9. rollback manager
export function DeploymentLog({ rows }: { rows: Deployment[] }) {
  if (rows.length === 0) return <Empty>No deployments yet.</Empty>;
  return (
    <table className="w-full">
      <thead><tr><Th>When</Th><Th>Action</Th><Th>Version</Th><Th>Result</Th><Th>By</Th><Th>Detail</Th></tr></thead>
      <tbody>{rows.map((d) => (
        <tr key={d.deploy_id} className="border-t border-line-subtle align-top">
          <Td>{new Date(d.created_at).toLocaleString()}</Td>
          <Td>{d.action}</Td>
          <Td>{d.version_id ? String(d.detail.version_no ? `v${String(d.detail.version_no)}` : d.version_id.slice(0, 12)) : '—'}</Td>
          <Td className={d.status === 'fail' ? 'text-severity-critical' : ''}>{d.status}</Td>
          <Td>{d.actor}</Td>
          <Td className="text-[11px] text-ink-secondary">
            {typeof d.detail.warning === 'string' && <div className="text-severity-high">{d.detail.warning}</div>}
            {typeof d.detail.reason === 'string' && <div>{d.detail.reason}</div>}
            {Array.isArray(d.detail.results) && (d.detail.results as { check: string; status: string }[]).map((r) => <div key={r.check}>{r.status === 'pass' ? '✓' : '✗'} {r.check}</div>)}
          </Td>
        </tr>
      ))}</tbody>
    </table>
  );
}

export function RollbackView({ pid, focus, goTo }: AViewProps) {
  const page = usePage(pid, focus);
  const [reason, setReason] = useState('');
  const rollback = useAMutation<{ version_id: string }>(pid, 'post', () => `/pages/${focus}/rollback`);
  const withdraw = useAMutation<{ note: string }>(pid, 'post', () => `/pages/${focus}/withdraw`);
  const status = useAMutation<{ status: string }>(pid, 'patch', () => `/pages/${focus}`);
  if (!focus) return <Card><PagePicker pid={pid} value={null} onChange={(id) => goTo('rollback', id)} /></Card>;
  if (!page.data) return <Loading q={page} />;
  const p = page.data;
  const live = p.versions.find((v) => v.version_id === p.deployed_version_id);
  const earlier = p.versions.filter((v) => v.published_at && v.version_id !== p.deployed_version_id && v.status !== 'failed_validation');
  return (
    <div className="space-y-4">
      <PagePicker pid={pid} value={focus} onChange={(id) => goTo('rollback', id)} />
      <MutationError error={rollback.error ?? withdraw.error ?? status.error} />
      <Card title="Live now">
        <p className="text-[12px]">{live ? <>v{live.version_no}, published {live.published_at ? relativeTime(live.published_at) : ''} · <StateBadge s={p.serving_state} /></> : 'Nothing is published; crawlers get the normal page.'}</p>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          {live && (
            <>
              <input className={cn(input, 'max-w-xs')} placeholder="Reason (optional)" value={reason} onChange={(e) => setReason(e.target.value)} aria-label="Withdraw reason" />
              <button type="button" className={cn(btn, 'text-severity-critical')} disabled={withdraw.isPending} onClick={() => withdraw.mutate({ note: reason })}>Withdraw (serve the normal page)</button>
            </>
          )}
          <button type="button" className={btn} disabled={status.isPending} onClick={() => status.mutate({ status: p.status === 'active' ? 'paused' : 'active' })}>{p.status === 'active' ? 'Pause this page' : 'Resume this page'}</button>
        </div>
        <p className="mt-2 text-[11px] text-ink-muted">Every change applies to the next crawler request: the edge asks which version to serve each time and never caches that answer.</p>
      </Card>
      <Card title="Earlier published versions">
        {earlier.length === 0 ? <Empty>No earlier published version to roll back to.</Empty> : (
          <table className="w-full">
            <thead><tr><Th>Version</Th><Th>Status</Th><Th>Published</Th><Th>Matches the live page</Th><Th /></tr></thead>
            <tbody>{earlier.map((v) => {
              const matches = v.content_hash === p.source_hash;
              return (
                <tr key={v.version_id} className="border-t border-line-subtle">
                  <Td>v{v.version_no}</Td><Td><VersionStatus s={v.status} /></Td><Td>{v.published_at ? relativeTime(v.published_at) : '—'}</Td>
                  <Td>{matches ? 'Yes' : <span className="text-severity-high">No: it will not be served until the page matches it again</span>}</Td>
                  <Td><button type="button" className={btn} disabled={rollback.isPending} onClick={() => { if (window.confirm(`Roll back to v${v.version_no}?`)) rollback.mutate({ version_id: v.version_id }); }}>Roll back</button></Td>
                </tr>
              );
            })}</tbody>
          </table>
        )}
      </Card>
      <Card title="Deployment log"><DeploymentLog rows={p.deployments} /></Card>
    </div>
  );
}

// ------------------------------------------------------------------------------ per-page performance
function RateText({ r }: { r: PerfRate | null }) {
  if (!r || r.status !== 'MEASURED' || r.value == null) return <span className="text-ink-muted">Not measured</span>;
  return <span><b>{r.value}%</b> <span className="text-ink-muted">({r.numerator}/{r.denominator} answers)</span></span>;
}

export function PerformanceCard({ pid, pageId }: { pid: string; pageId: string }) {
  const q = usePerformance(pid, pageId);
  if (!q.data) return <Card title="Performance"><Loading q={q} /></Card>;
  const p = q.data;
  const ac = p.ai_citations;
  const bots = Object.entries(p.delivery.by_bot).sort((a, b) => b[1].served - a[1].served);
  return (
    <section id="ap-performance">
      <Card title={`Performance · last ${p.days} days`}>
        <div className="grid gap-3 md:grid-cols-4">
          <Tile label="Served to verified AI crawlers" value={String(p.delivery.served)} sub={p.first_published_at ? `since ${relativeTime(p.first_published_at)}` : 'not published yet'} />
          <Tile label="Sent to your normal page" value={String(p.delivery.fell_back)} sub="unverified, drifted or delivery off" />
          <Tile label="Tokens saved per crawl" value={p.tokens_saved_per_request == null ? '—' : p.tokens_saved_per_request.toLocaleString()} sub="original HTML − Agent Page" />
          <Tile label="AI answers citing this page" value={ac.status === 'MEASURED' ? String(ac.citations) : '—'} sub={ac.status === 'MEASURED' ? Object.entries(ac.engines).map(([k, n]) => `${k} ${n}`).join(' · ') || 'no citations' : 'not measured'} />
        </div>
        {ac.status === 'MEASURED' ? (
          <div className="mt-3 text-[12px]">
            <p>Before the Agent Page was published: <RateText r={ac.before} /> · After: <RateText r={ac.after} /></p>
            <p className="mt-1 text-[11px] text-ink-muted">{ac.basis} A change after publishing is an observation, not proof that the Agent Page caused it.</p>
          </div>
        ) : <p className="mt-3 text-[12px] text-ink-muted">{ac.reason} Track prompts in AI Visibility Monitoring to see whether AI answers cite this page.</p>}
        {bots.length > 0 && (
          <table className="mt-3 w-full">
            <thead><tr><Th>AI crawler</Th><Th>Served Agent Page</Th><Th>Sent to normal page</Th></tr></thead>
            <tbody>{bots.map(([b, n]) => <tr key={b} className="border-t border-line-subtle"><Td>{b}</Td><Td>{n.served}</Td><Td>{n.fell_back}</Td></tr>)}</tbody>
          </table>
        )}
        {Object.keys(p.delivery.fallback_reasons).length > 0 && (
          <p className="mt-2 text-[11px] text-ink-secondary">Why crawlers got the normal page: {Object.entries(p.delivery.fallback_reasons).map(([r, n]) => `${r.replace(/_/g, ' ')} (${n})`).join(', ')}</p>
        )}
      </Card>
    </section>
  );
}

import { useState, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';
import { cn } from '@/lib/cn';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';

/**
 * Whole-site crawls: start one, watch progress, stop it, then read the site-wide problems
 * (ranked by search traffic at stake when Search Console is connected) and what changed since a date.
 */

export interface DeepCrawl {
  job_id: string;
  status: string;
  origin_url: string;
  max_pages: number;
  max_depth: number;
  discovered: number;
  crawled: number;
  failed: number;
  excluded: number;
  remaining: number;
  completion_percent: number;
  partial: boolean;
  cancel_requested: boolean;
  created_at?: string;
  updated_at: string;
}
interface SiteFinding {
  key: string;
  title: string;
  severity: string;
  affected: number;
  clicks_at_stake: number | null;
  examples: string[];
  fix: string;
}
interface FindingsResponse {
  pages_crawled: number;
  pages_rendered: number;
  pages_render_failed: number;
  indexable_pages: number;
  sitemap_urls: number;
  ranking_basis: string;
  findings: SiteFinding[];
}

const KEY = ['deep-crawls'];
const ACTIVE = new Set(['QUEUED', 'RUNNING', 'CANCEL_REQUESTED']);
const input = 'w-full rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 text-[13px] text-ink-primary';
const SEV_TONE: Record<string, string> = { critical: 'text-status-failed', high: 'text-status-failed', medium: 'text-status-degraded' };
const label = (s: string) => s.charAt(0) + s.slice(1).toLowerCase().replace(/_/g, ' ');

export function DeepCrawlsPanel() {
  const qc = useQueryClient();
  const list = useQuery({
    queryKey: KEY,
    queryFn: () => api.get<{ crawls: DeepCrawl[] }>('/deep-crawls'),
    refetchInterval: (q) => ((q.state.data?.crawls ?? []).some((c) => ACTIVE.has(c.status)) ? 4000 : false),
    retry: false,
  });
  const [open, setOpen] = useState<string | null>(null);
  const crawls = list.data?.crawls ?? [];
  const selected = crawls.find((c) => c.job_id === open) ?? null;

  return (
    <div className="space-y-4">
      <StartForm onStarted={(id) => { setOpen(id); void qc.invalidateQueries({ queryKey: KEY }); }} />
      <section className="rounded-card border border-line-subtle bg-surface" aria-label="Crawls">
        <h2 className="border-b border-line-subtle px-5 py-3 text-[14px] font-semibold text-ink-primary">Crawls</h2>
        {list.isLoading ? <div className="p-5"><LoadingSkeleton rows={3} /></div> : null}
        {list.error ? <div className="p-5"><ErrorState error={list.error} onRetry={() => void list.refetch()} /></div> : null}
        {list.data && crawls.length === 0 ? <p className="px-5 py-4 text-[13px] text-ink-secondary">No deep crawls yet.</p> : null}
        <ul className="divide-y divide-line-subtle">
          {crawls.map((c) => (
            <CrawlRow key={c.job_id} crawl={c} open={open === c.job_id} onToggle={() => setOpen(open === c.job_id ? null : c.job_id)} />
          ))}
        </ul>
      </section>
      {selected && !ACTIVE.has(selected.status) ? <CrawlResults crawl={selected} previous={crawls.find((c) => c.origin_url === selected.origin_url && c.job_id !== selected.job_id && (c.created_at ?? '') < (selected.created_at ?? ''))} /> : null}
    </div>
  );
}

function StartForm({ onStarted }: { onStarted: (id: string) => void }) {
  const [url, setUrl] = useState('');
  const [maxPages, setMaxPages] = useState('1000');
  const [depth, setDepth] = useState('8');
  const start = useMutation({
    mutationFn: () => api.post<DeepCrawl>('/deep-crawls', { website_url: url.trim(), max_pages: Number(maxPages), max_depth: Number(depth) }),
    onSuccess: (c) => {
      setUrl('');
      onStarted(c.job_id);
    },
  });
  return (
    <section className="rounded-card border border-line-subtle bg-surface p-5" aria-label="Start a deep crawl">
      <h2 className="text-[14px] font-semibold text-ink-primary">Crawl a whole site</h2>
      <p className="text-[12px] text-ink-secondary">Follows the sitemap and internal links, respects robots.txt, and renders JavaScript-only pages. Re-crawls skip pages that have not changed.</p>
      <form
        className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-[1fr_120px_120px_auto]"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          start.mutate();
        }}
      >
        <label className="flex flex-col gap-1 text-[12px] text-ink-secondary">
          Website
          <input className={input} type="url" required value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://example.com" />
        </label>
        <label className="flex flex-col gap-1 text-[12px] text-ink-secondary">
          Page limit
          <input className={input} type="number" min={1} max={100000} value={maxPages} onChange={(e) => setMaxPages(e.target.value)} />
        </label>
        <label className="flex flex-col gap-1 text-[12px] text-ink-secondary">
          Link depth
          <input className={input} type="number" min={0} max={100} value={depth} onChange={(e) => setDepth(e.target.value)} />
        </label>
        <div className="flex items-end">
          <button type="submit" disabled={start.isPending || url.trim().length < 8} className="rounded-control bg-accent px-3 py-1.5 text-[13px] font-medium text-white hover:bg-accent-hover disabled:opacity-50">
            {start.isPending ? 'Starting…' : 'Start crawl'}
          </button>
        </div>
      </form>
      {start.error ? <div className="mt-3"><ErrorState error={start.error} /></div> : null}
    </section>
  );
}

function CrawlRow({ crawl: c, open, onToggle }: { crawl: DeepCrawl; open: boolean; onToggle: () => void }) {
  const qc = useQueryClient();
  const cancel = useMutation({
    mutationFn: () => api.post(`/deep-crawls/${encodeURIComponent(c.job_id)}/cancel`),
    onSuccess: () => void qc.invalidateQueries({ queryKey: KEY }),
  });
  const active = ACTIVE.has(c.status);
  return (
    <li className="px-5 py-3">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
        <span className="min-w-0 flex-1 truncate font-medium text-ink-primary">{c.origin_url}</span>
        <span className={cn('text-[12px]', c.status === 'COMPLETED' ? 'text-status-ok' : c.status === 'FAILED' ? 'text-status-failed' : 'text-ink-secondary')}>
          {c.cancel_requested && active ? 'Stopping…' : label(c.status)}
        </span>
        <span className="text-[12px] tabular-nums text-ink-secondary">
          {c.crawled.toLocaleString()} crawled · {c.failed} failed · {c.excluded} skipped
        </span>
        {active && !c.cancel_requested ? (
          <button type="button" className="text-[12px] text-ink-secondary hover:text-status-failed hover:underline" disabled={cancel.isPending} onClick={() => cancel.mutate()}>
            Stop
          </button>
        ) : null}
        {!active ? (
          <button type="button" className="text-[12px] font-medium text-accent hover:underline" aria-expanded={open} onClick={onToggle}>
            {open ? 'Hide results' : 'Results'}
          </button>
        ) : null}
      </div>
      {active ? (
        <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-elevated" role="progressbar" aria-valuenow={c.completion_percent} aria-valuemin={0} aria-valuemax={100}>
          <div className="h-full bg-accent transition-[width] duration-page" style={{ width: `${c.completion_percent}%` }} />
        </div>
      ) : null}
      <div className="mt-1 text-[12px] text-ink-muted">
        {c.created_at ? `Started ${new Date(c.created_at).toLocaleString()}` : null}
        {c.partial && !active ? ' · Partial: some pages failed or the crawl stopped early' : ''}
      </div>
      {cancel.error ? <ErrorState error={cancel.error} /> : null}
    </li>
  );
}

function CrawlResults({ crawl, previous }: { crawl: DeepCrawl; previous?: DeepCrawl }) {
  const findings = useQuery({
    queryKey: [...KEY, 'findings', crawl.job_id],
    queryFn: () => api.get<FindingsResponse>(`/deep-crawls/${encodeURIComponent(crawl.job_id)}/findings`),
    retry: false,
  });
  const defaultSince = (previous?.created_at ?? crawl.created_at ?? new Date(Date.now() - 30 * 864e5).toISOString()).slice(0, 10);
  const [since, setSince] = useState(defaultSince);
  const changes = useQuery({
    queryKey: [...KEY, 'changes', crawl.job_id, since],
    queryFn: () => api.get<{ new: string[]; changed: string[] }>(`/deep-crawls/${encodeURIComponent(crawl.job_id)}/changes`, { since }),
    enabled: Boolean(since),
    retry: false,
  });
  const f = findings.data;

  return (
    <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
      <section className="rounded-card border border-line-subtle bg-surface p-5 xl:col-span-2" aria-label="Site-wide problems">
        <h2 className="text-[14px] font-semibold text-ink-primary">Site-wide problems on {crawl.origin_url}</h2>
        {findings.isLoading ? <LoadingSkeleton rows={4} /> : null}
        {findings.error ? <ErrorState error={findings.error} /> : null}
        {f ? (
          <>
            <p className="mt-1 text-[12px] text-ink-secondary">
              {f.pages_crawled.toLocaleString()} pages crawled ({f.indexable_pages.toLocaleString()} indexable, {f.pages_rendered} rendered with a browser
              {f.pages_render_failed ? `, ${f.pages_render_failed} could not be rendered` : ''}). Ranked by {f.ranking_basis}.
            </p>
            {f.findings.length === 0 ? <p className="mt-3 text-[13px] text-status-ok">No site-wide problems found.</p> : null}
            <ul className="mt-3 divide-y divide-line-subtle">
              {f.findings.map((x) => (
                <li key={x.key} className="py-2.5">
                  <div className="flex flex-wrap items-baseline gap-x-3">
                    <span className={cn('text-[12px] font-medium', SEV_TONE[x.severity.toLowerCase()] ?? 'text-ink-secondary')}>{label(x.severity)}</span>
                    <span className="flex-1 text-[13px] font-medium text-ink-primary">{x.title}</span>
                    <span className="text-[12px] tabular-nums text-ink-secondary">
                      {x.affected.toLocaleString()} pages{x.clicks_at_stake != null ? ` · ${x.clicks_at_stake.toLocaleString()} clicks at stake` : ''}
                    </span>
                  </div>
                  <p className="mt-0.5 text-[12px] text-ink-secondary">{x.fix}</p>
                  {x.examples.length ? (
                    <details className="mt-1 text-[12px]">
                      <summary className="cursor-pointer text-ink-muted">Example pages</summary>
                      <ul className="mt-1 space-y-0.5 font-mono text-ink-muted">
                        {x.examples.map((u) => <li key={u} className="truncate">{u}</li>)}
                      </ul>
                    </details>
                  ) : null}
                </li>
              ))}
            </ul>
          </>
        ) : null}
      </section>
      <section className="rounded-card border border-line-subtle bg-surface p-5" aria-label="New and changed pages">
        <h2 className="text-[14px] font-semibold text-ink-primary">New and changed pages</h2>
        <label className="mt-2 flex items-center gap-2 text-[12px] text-ink-secondary">
          Since
          <input type="date" className="rounded-control border border-line-subtle bg-surface px-2 py-1 text-[13px]" value={since} onChange={(e) => setSince(e.target.value)} />
        </label>
        {changes.isLoading ? <LoadingSkeleton rows={3} /> : null}
        {changes.error ? <ErrorState error={changes.error} /> : null}
        {changes.data ? (
          <div className="mt-3 space-y-3 text-[12px]">
            <PageList title={`New (${changes.data.new.length})`} urls={changes.data.new} />
            <PageList title={`Changed (${changes.data.changed.length})`} urls={changes.data.changed} />
          </div>
        ) : null}
      </section>
    </div>
  );
}

function PageList({ title, urls }: { title: string; urls: string[] }) {
  return (
    <div>
      <h3 className="font-medium text-ink-primary">{title}</h3>
      {urls.length === 0 ? <p className="text-ink-muted">None</p> : (
        <ul className="mt-1 max-h-48 space-y-0.5 overflow-y-auto font-mono text-ink-muted">
          {urls.slice(0, 200).map((u) => <li key={u} className="truncate">{u}</li>)}
        </ul>
      )}
    </div>
  );
}

import { useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Link, useNavigate } from '@/lib/projectRouting';
import { Bookmark, Search } from 'lucide-react';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { MeasurementBadge, actionLink } from '@/components/measurement/MetricCard';
import { relativeTime, type MeasurementStatus } from '@/components/measurement/types';
import { cn } from '@/lib/cn';
import { useActiveProject } from '@/stores/projectStore';
import { SavedStrategies } from './SavedStrategies';
import { WarehouseTab } from './WarehouseTab';
import {
  useKeywordMagic,
  useKeywordOverview,
  useSaveKeywords,
  useSavedKeywords,
  useUpdateKeywords,
  useKeywordGap,
  useKeywordStrategy,
  type StrategyPayload,
  type GapBucket,
  type KeywordMagicInput,
  type KeywordRow,
  type ResearchMeta,
} from '@/features/projects/api';

type Tab = 'overview' | 'magic' | 'gap' | 'strategy' | 'saved' | 'warehouse';
const TAB_LABEL: Record<Tab, string> = { overview: 'Overview', magic: 'Keyword ideas', gap: 'Keyword Gap', strategy: 'Strategy Builder', saved: 'Saved', warehouse: 'Warehouse' };
const BUCKETS: { id: GapBucket; label: string; hint: string }[] = [
  { id: 'missing', label: 'Missing', hint: 'Every competitor ranks, you do not' },
  { id: 'weak', label: 'Weak', hint: 'You rank below every competitor' },
  { id: 'untapped', label: 'Untapped', hint: 'Some competitors rank, you do not' },
  { id: 'strong', label: 'Strong', hint: 'You outrank every competitor' },
  { id: 'shared', label: 'Shared', hint: 'Everyone ranks' },
  { id: 'unique', label: 'Unique', hint: 'Only you rank' },
];
const num = (v: number | null | undefined) => (v === null || v === undefined ? '—' : v.toLocaleString());
const kdTone = (kd: number | null) => (kd === null ? 'text-ink-muted' : kd >= 70 ? 'text-status-failed' : kd >= 40 ? 'text-status-degraded' : 'text-status-ok');

function ProviderNote({ meta }: { meta: ResearchMeta }) {
  if (meta.status !== 'ESTIMATED') {
    const link = actionLink(meta.action ?? null);
    return (
      <div className="border-dashed bg-elevated rounded-card border border-line-subtle p-4">
        <MeasurementBadge status={meta.status as MeasurementStatus} />
        <p className="mt-1 text-[13px] text-ink-secondary">{meta.reason}</p>
        {link ? <Link to={link.to} className="text-[12px] text-accent">{link.label} →</Link> : null}
      </div>
    );
  }
  return (
    <p className="text-[11px] text-ink-muted">
      Third-party estimate · {meta.method} · {meta.market.country} · {meta.cached ? `cached, fetched ${relativeTime(meta.fetched_at)}` : 'fetched now'}
      {meta.cost_usd !== null && !meta.cached ? ` · provider cost $${meta.cost_usd.toFixed(4)}` : ''}
    </p>
  );
}

function KeywordTable({ rows, selected, onToggle }: { rows: KeywordRow[]; selected?: Set<string>; onToggle?: (kw: string) => void }) {
  return (
    <table className="w-full text-[12px]">
      <thead className="text-left text-[12px] text-ink-muted">
        <tr>
          {onToggle ? <th className="w-6 px-2 py-2" /> : null}
          <th className="px-2 py-2 font-medium">Keyword</th>
          <th className="px-2 py-2 font-medium">Intent</th>
          <th className="px-2 py-2 text-right font-medium">Volume</th>
          <th className="px-2 py-2 text-right font-medium">KD</th>
          <th className="px-2 py-2 text-right font-medium">CPC</th>
          <th className="px-2 py-2 font-medium">SERP features</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.keyword} className="border-t border-line-subtle">
            {onToggle ? (
              <td className="px-2 py-1.5">
                <input type="checkbox" aria-label={`Select ${r.keyword}`} checked={selected?.has(r.keyword) ?? false} onChange={() => onToggle(r.keyword)} />
              </td>
            ) : null}
            <td className="px-2 py-1.5 text-ink-primary">
              <Link to={`?tab=overview&q=${encodeURIComponent(r.keyword)}`} className="hover:text-accent">{r.keyword}</Link>
            </td>
            <td className="px-2 py-1.5 capitalize text-ink-muted">{r.intent ?? '—'}</td>
            <td className="px-2 py-1.5 text-right">{num(r.search_volume)}</td>
            <td className={cn('px-2 py-1.5 text-right font-medium', kdTone(r.keyword_difficulty))}>{r.keyword_difficulty ?? '—'}</td>
            <td className="px-2 py-1.5 text-right">{r.cpc_usd === null ? '—' : `$${r.cpc_usd.toFixed(2)}`}</td>
            <td className="px-2 py-1.5 text-[11px] text-ink-muted">{r.serp_features.filter((f) => f !== 'organic').slice(0, 3).join(', ').replace(/_/g, ' ') || '—'}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Trend({ points }: { points: KeywordRow['trend'] }) {
  const ordered = [...points].reverse();
  const max = Math.max(1, ...ordered.map((p) => p.search_volume ?? 0));
  return (
    <div className="flex h-16 items-end gap-[2px]" role="img" aria-label="Monthly search volume">
      {ordered.map((p) => (
        <div key={`${p.year}-${p.month}`} className="flex-1 bg-accent" style={{ height: `${((p.search_volume ?? 0) / max) * 100}%` }} title={`${p.year}-${p.month}: ${num(p.search_volume)}`} />
      ))}
    </div>
  );
}

function OverviewTab({ projectId, keyword, country, onSave }: { projectId: string; keyword: string; country: string | null; onSave: (kws: string[]) => void }) {
  const q = useKeywordOverview(projectId, keyword, country);
  if (!keyword) return <p className="text-[13px] text-ink-secondary">Enter a keyword to see its volume, difficulty, intent and trend.</p>;
  if (q.isLoading) return <LoadingSkeleton rows={4} />;
  if (q.error) return <ErrorState error={q.error} />;
  const d = q.data!;
  if (!d.metrics) return <ProviderNote meta={d} />;
  const m = d.metrics;
  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
        {[
          ['Volume', num(m.search_volume)],
          ['Keyword difficulty', m.keyword_difficulty ?? '—'],
          ['CPC', m.cpc_usd === null ? '—' : `$${m.cpc_usd.toFixed(2)}`],
          ['Intent', m.intent ?? '—'],
          ['Results', num(m.results_count)],
        ].map(([label, value]) => (
          <div key={String(label)} className="rounded-card border border-line-subtle bg-surface p-3">
            <div className="text-[11px] text-ink-muted">{label}</div>
            <div className="mt-0.5 text-[18px] font-semibold capitalize text-ink-primary">{value}</div>
          </div>
        ))}
      </div>
      <div className="rounded-card border border-line-subtle bg-surface p-4">
        <div className="mb-2 flex items-center justify-between">
          <h3 className="text-[13px] font-semibold text-ink-primary">Trend (last {m.trend.length} months)</h3>
          <button type="button" onClick={() => onSave([d.keyword])} className="inline-flex items-center gap-1 rounded-control border border-line-subtle px-2 py-1 text-[12px] hover:bg-elevated">
            <Bookmark className="h-3 w-3" /> Save
          </button>
        </div>
        <Trend points={m.trend} />
        <p className="mt-2 text-[11px] text-ink-muted">SERP features: {m.serp_features.join(', ').replace(/_/g, ' ') || '—'}</p>
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="rounded-card border border-line-subtle bg-surface p-3">
          <h3 className="mb-1 text-[13px] font-semibold text-ink-primary">Variations</h3>
          {d.variations.length ? <KeywordTable rows={d.variations} /> : <p className="text-[12px] text-ink-muted">None returned.</p>}
        </div>
        <div className="rounded-card border border-line-subtle bg-surface p-3">
          <h3 className="mb-1 text-[13px] font-semibold text-ink-primary">Questions</h3>
          {d.questions.length ? <KeywordTable rows={d.questions} /> : <p className="text-[12px] text-ink-muted">None returned.</p>}
        </div>
      </div>
      <ProviderNote meta={d} />
      <p className="text-[11px] text-ink-muted">{d.note}</p>
    </div>
  );
}

function MagicTab({ projectId, seed, country, onSave }: { projectId: string; seed: string; country: string | null; onSave: (kws: string[]) => void }) {
  const [match, setMatch] = useState<KeywordMagicInput['match']>('broad');
  const [minVol, setMinVol] = useState('');
  const [maxKd, setMaxKd] = useState('');
  const [intent, setIntent] = useState('');
  const [exclude, setExclude] = useState('');
  const [questions, setQuestions] = useState(false);
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const input = useMemo<KeywordMagicInput | null>(
    () =>
      seed
        ? {
            seed, match, country: country ?? undefined, offset, limit: 100, questions_only: questions,
            min_volume: minVol ? Number(minVol) : null, max_kd: maxKd ? Number(maxKd) : null, intent: intent || null,
            exclude: exclude.split(',').map((w) => w.trim()).filter(Boolean).slice(0, 5),
          }
        : null,
    [seed, match, country, offset, questions, minVol, maxKd, intent, exclude],
  );
  const q = useKeywordMagic(projectId, input);
  if (!seed) return <p className="text-[13px] text-ink-secondary">Enter a seed keyword to find thousands of related ideas.</p>;
  const toggle = (kw: string) => setSelected((s) => { const n = new Set(s); if (n.has(kw)) n.delete(kw); else n.add(kw); return n; });

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-end gap-2 text-[12px]">
        <label className="flex flex-col">Match<select value={match} onChange={(e) => { setMatch(e.target.value as KeywordMagicInput['match']); setOffset(0); }} className="rounded-control border border-line-subtle bg-surface px-2 py-1"><option value="broad">Broad ideas</option><option value="phrase">Contains seed</option><option value="related">Related topics</option></select></label>
        <label className="flex flex-col">Min volume<input type="number" min={0} value={minVol} onChange={(e) => setMinVol(e.target.value)} className="w-24 rounded-control border border-line-subtle bg-surface px-2 py-1" /></label>
        <label className="flex flex-col">Max KD<input type="number" min={0} max={100} value={maxKd} onChange={(e) => setMaxKd(e.target.value)} className="w-20 rounded-control border border-line-subtle bg-surface px-2 py-1" /></label>
        <label className="flex flex-col">Intent<select value={intent} onChange={(e) => setIntent(e.target.value)} className="rounded-control border border-line-subtle bg-surface px-2 py-1"><option value="">Any</option><option value="informational">Informational</option><option value="commercial">Commercial</option><option value="transactional">Transactional</option><option value="navigational">Navigational</option></select></label>
        <label className="flex flex-col">Exclude words<input value={exclude} onChange={(e) => setExclude(e.target.value)} placeholder="free, jobs" className="w-36 rounded-control border border-line-subtle bg-surface px-2 py-1" /></label>
        <label className="flex items-center gap-1 pb-1"><input type="checkbox" checked={questions} onChange={(e) => setQuestions(e.target.checked)} /> Questions only</label>
        <button type="button" disabled={!selected.size} onClick={() => { onSave([...selected]); setSelected(new Set()); }} className="ml-auto inline-flex items-center gap-1 rounded-control bg-accent px-3 py-1.5 font-medium text-white hover:bg-accent-hover disabled:opacity-50">
          <Bookmark className="h-3 w-3" /> Save {selected.size || ''}
        </button>
      </div>
      {q.isLoading ? <LoadingSkeleton rows={5} /> : null}
      {q.error ? <ErrorState error={q.error} /> : null}
      {q.data && q.data.status !== 'ESTIMATED' ? <ProviderNote meta={q.data} /> : null}
      {q.data && q.data.status === 'ESTIMATED' ? (
        <div className="grid gap-4 lg:grid-cols-[200px_1fr]">
          <aside className="text-[12px]">
            <h3 className="mb-1 font-semibold text-ink-primary">Groups</h3>
            <ul className="space-y-0.5 text-ink-secondary">
              {q.data.groups.map((g) => <li key={g.word} className="flex justify-between"><span>{g.word}</span><span className="text-ink-muted">{g.count}</span></li>)}
            </ul>
          </aside>
          <div className="rounded-card border border-line-subtle bg-surface p-2">
            <p className="px-2 pb-1 text-[12px] text-ink-muted">{num(q.data.total_count)} keywords{questions ? ' (questions filtered from this page)' : ''}</p>
            <KeywordTable rows={q.data.rows} selected={selected} onToggle={toggle} />
            <div className="flex justify-between px-2 pt-2 text-[12px]">
              <button type="button" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 100))} className="disabled:opacity-40">← Previous</button>
              <button type="button" disabled={q.data.total_count !== null && offset + 100 >= q.data.total_count} onClick={() => setOffset(offset + 100)} className="disabled:opacity-40">Next →</button>
            </div>
          </div>
        </div>
      ) : null}
      {q.data ? <ProviderNote meta={q.data} /> : null}
    </div>
  );
}

function Blocked({ status, reason, action }: { status: string; reason: string | null; action?: ResearchMeta['action'] }) {
  const link = actionLink(action ?? null);
  return (
    <div className="border-dashed bg-elevated rounded-card border border-line-subtle p-4">
      <MeasurementBadge status={status as MeasurementStatus} />
      <p className="mt-1 text-[13px] text-ink-secondary">{reason}</p>
      {link ? <Link to={link.to} className="text-[12px] text-accent">{link.label} →</Link> : null}
    </div>
  );
}

function GapTab({ projectId, defaults, country, onSave }: { projectId: string; defaults: string[]; country: string | null; onSave: (kws: string[]) => void }) {
  const [rivals, setRivals] = useState(defaults.join(', '));
  const [bucket, setBucket] = useState<GapBucket>('missing');
  const gap = useKeywordGap(projectId);
  const run = () => gap.mutate({ competitors: rivals.split(',').map((r) => r.trim()).filter(Boolean).slice(0, 4), country: country ?? undefined });
  const d = gap.data;
  const rows = d?.buckets?.[bucket] ?? [];
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-end gap-2 text-[12px]">
        <label className="flex flex-1 flex-col">Competitors (up to 4, comma separated)
          <input value={rivals} onChange={(e) => setRivals(e.target.value)} placeholder="rival.com, other.com" className="rounded-control border border-line-subtle bg-surface px-2 py-1.5" />
        </label>
        <button type="button" onClick={run} disabled={gap.isPending || !rivals.trim()} className="rounded-control bg-accent px-4 py-1.5 font-medium text-white hover:bg-accent-hover disabled:opacity-50">
          {gap.isPending ? 'Comparing…' : 'Compare'}
        </button>
      </div>
      {gap.error ? <ErrorState error={gap.error} /> : null}
      {d && d.status !== 'ESTIMATED' ? <Blocked status={d.status} reason={d.reason} action={d.action} /> : null}
      {d && d.status === 'ESTIMATED' ? (
        <>
          <div role="tablist" className="flex flex-wrap gap-1 text-[12px]">
            {BUCKETS.map((b) => (
              <button key={b.id} type="button" role="tab" aria-selected={bucket === b.id} title={b.hint} onClick={() => setBucket(b.id)} className={cn('rounded-control border px-2 py-1', bucket === b.id ? 'border-accent bg-accent/10 text-ink-primary' : 'border-line-subtle text-ink-muted')}>
                {b.label} {d.counts[b.id] ?? 0}
              </button>
            ))}
            <button type="button" disabled={!rows.length} onClick={() => onSave(rows.slice(0, 100).map((r) => r.keyword))} className="ml-auto inline-flex items-center gap-1 rounded-control border border-line-subtle px-2 py-1 disabled:opacity-40">
              <Bookmark className="h-3 w-3" /> Save top {Math.min(rows.length, 100)}
            </button>
          </div>
          <div className="overflow-x-auto rounded-card border border-line-subtle bg-surface p-2">
            <table className="w-full text-[12px]">
              <thead className="text-left text-[12px] text-ink-muted">
                <tr>
                  <th className="px-2 py-2 font-medium">Keyword</th>
                  <th className="px-2 py-2 text-right font-medium">Volume</th>
                  <th className="px-2 py-2 text-right font-medium">KD</th>
                  {d.domains.map((dom) => <th key={dom} className="px-2 py-2 text-right font-medium normal-case">{dom}</th>)}
                </tr>
              </thead>
              <tbody>
                {rows.slice(0, 200).map((r) => (
                  <tr key={r.keyword} className="border-t border-line-subtle">
                    <td className="px-2 py-1.5 text-ink-primary">{r.keyword}</td>
                    <td className="px-2 py-1.5 text-right">{num(r.search_volume)}</td>
                    <td className={cn('px-2 py-1.5 text-right', kdTone(r.keyword_difficulty))}>{r.keyword_difficulty ?? '—'}</td>
                    {d.domains.map((dom) => (
                      <td key={dom} className="px-2 py-1.5 text-right">
                        {r.positions[dom] === undefined ? <span className="text-ink-muted" title="Not compared">n/a</span> : r.positions[dom] === null ? <span className="text-ink-muted">—</span> : r.urls[dom] ? <a href={r.urls[dom]!} target="_blank" rel="noreferrer noopener" className="hover:text-accent">{r.positions[dom]}</a> : r.positions[dom]}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
            {!rows.length ? <p className="p-3 text-[12px] text-ink-muted">No keywords in this bucket.</p> : null}
          </div>
          {Object.entries(d.skipped_competitors ?? {}).map(([dom, why]) => <p key={dom} className="text-[11px] text-status-degraded">{dom} skipped: {why}</p>)}
          {(d.notes ?? []).map((n) => <p key={n} className="text-[11px] text-ink-muted">{n}</p>)}
          <p className="text-[11px] text-ink-muted">Third-party estimate · {d.method}</p>
        </>
      ) : null}
    </div>
  );
}

function StrategyTab({ projectId, seed, country }: { projectId: string; seed: string; country: string | null }) {
  const [seeds, setSeeds] = useState(seed);
  const [useSaved, setUseSaved] = useState(false);
  const build = useKeywordStrategy(projectId);
  const [opened, setOpened] = useState<StrategyPayload | null>(null);
  const run = (save: boolean) => {
    setOpened(null);
    build.mutate({ seeds: seeds.split(',').map((s) => s.trim()).filter(Boolean).slice(0, 5), use_saved: useSaved, country: country ?? undefined, save_as_tags: save });
  };
  const d = opened ?? build.data;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-end gap-2 text-[12px]">
        <label className="flex flex-1 flex-col">Seed keywords (up to 5, comma separated)
          <input value={seeds} onChange={(e) => setSeeds(e.target.value)} className="rounded-control border border-line-subtle bg-surface px-2 py-1.5" />
        </label>
        <label className="flex items-center gap-1 pb-1.5"><input type="checkbox" checked={useSaved} onChange={(e) => setUseSaved(e.target.checked)} /> Include saved keywords</label>
        <button type="button" onClick={() => run(false)} disabled={build.isPending || (!seeds.trim() && !useSaved)} className="rounded-control bg-accent px-4 py-1.5 font-medium text-white hover:bg-accent-hover disabled:opacity-50">
          {build.isPending ? 'Building…' : 'Build strategy'}
        </button>
      </div>
      <SavedStrategies projectId={projectId} current={d} onOpen={setOpened} />
      {build.error ? <ErrorState error={build.error} /> : null}
      {d && d.status !== 'ESTIMATED' ? <Blocked status={d.status} reason={d.reason} action={d.action} /> : null}
      {d && d.status === 'ESTIMATED' ? (
        <>
          <div className="flex items-center justify-between text-[12px] text-ink-muted">
            <span>{d.pillars.length} pillars · {d.cluster_count} clusters · {d.keyword_count} keywords · {d.pages_considered} crawled pages{d.crawl_audit ? '' : ' (run an audit to map clusters to pages)'}</span>
            <button type="button" onClick={() => run(true)} className="inline-flex items-center gap-1 rounded-control border border-line-subtle px-2 py-1 text-ink-primary hover:bg-elevated">
              <Bookmark className="h-3 w-3" /> Save with pillar tags
            </button>
          </div>
          {d.pillars.map((p) => (
            <section key={p.pillar} className="rounded-card border border-line-subtle bg-surface p-3">
              <h3 className="text-[13px] font-semibold capitalize text-ink-primary">{p.pillar} <span className="font-normal text-ink-muted">· {num(p.total_volume)} searches · {p.keyword_count} keywords</span></h3>
              <ul className="mt-2 space-y-2">
                {p.clusters.map((c) => (
                  <li key={c.name} className="rounded-control border border-line-subtle p-2 text-[12px]">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-medium text-ink-primary">{c.name}</span>
                      <span className="text-ink-muted">{num(c.total_volume)} vol · KD {c.avg_difficulty ?? '—'} · {c.intent ?? 'intent unknown'}</span>
                    </div>
                    <p className="mt-0.5 text-ink-muted">{c.keywords.slice(0, 8).map((k) => k.keyword).join(' · ')}{c.keyword_count > 8 ? ` +${c.keyword_count - 8}` : ''}</p>
                    <p className={cn('mt-1', c.page ? 'text-status-ok' : 'text-status-degraded')}>
                      {c.page ? <>Optimise <a href={c.page.url} target="_blank" rel="noreferrer noopener" className="underline">{c.page.title || c.page.url}</a> ({Math.round(c.page.match * 100)}% match)</> : 'Create a new page'}
                    </p>
                  </li>
                ))}
              </ul>
            </section>
          ))}
          <p className="text-[11px] text-ink-muted">{d.method}</p>
        </>
      ) : null}
    </div>
  );
}

function SavedTab({ projectId }: { projectId: string }) {
  const q = useSavedKeywords(projectId);
  const update = useUpdateKeywords(projectId);
  if (q.isLoading) return <LoadingSkeleton rows={4} />;
  if (q.error) return <ErrorState error={q.error} />;
  const rows = q.data?.keywords ?? [];
  if (!rows.length) return <p className="text-[13px] text-ink-secondary">No saved keywords yet. Save keywords from Overview or Keyword ideas.</p>;
  return (
    <div className="rounded-card border border-line-subtle bg-surface">
      <table className="w-full text-[12px]">
        <thead className="text-left text-[12px] text-ink-muted">
          <tr><th className="px-3 py-2 font-medium">Keyword</th><th className="px-3 py-2 font-medium">Market</th><th className="px-3 py-2 font-medium">Tags</th><th className="px-3 py-2 font-medium">Rank tracking</th><th className="px-3 py-2" /></tr>
        </thead>
        <tbody>
          {rows.map((k) => (
            <tr key={`${k.keyword}-${k.country}`} className="border-t border-line-subtle">
              <td className="px-3 py-1.5 text-ink-primary">{k.keyword}</td>
              <td className="px-3 py-1.5">{k.country}</td>
              <td className="px-3 py-1.5 text-ink-muted">{k.tags.join(', ') || '—'}</td>
              <td className="px-3 py-1.5">
                <label className="flex items-center gap-1">
                  <input type="checkbox" checked={k.tracked} onChange={(e) => update.mutate({ keywords: [{ keyword: k.keyword, country: k.country }], tracked: e.target.checked })} /> {k.tracked ? 'Tracked' : 'Off'}
                </label>
              </td>
              <td className="px-3 py-1.5 text-right">
                <button type="button" onClick={() => update.mutate({ keywords: [{ keyword: k.keyword, country: k.country }], remove: true })} className="text-ink-muted hover:text-status-failed">Remove</button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {update.error ? <ErrorState error={update.error} /> : null}
    </div>
  );
}

export function KeywordResearchPage() {
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const { project, isLoading, marketCountry } = useActiveProject();
  const tab = (params.get('tab') as Tab) || 'overview';
  const query = params.get('q') ?? '';
  const [draft, setDraft] = useState(query);
  const save = useSaveKeywords(project?.project_id ?? '');
  const country = params.get('market') ?? marketCountry ?? null;

  if (isLoading) return <LoadingSkeleton rows={5} />;
  if (!project) return <EmptyState title="No project yet" description="Create a project to research keywords." actionLabel="Create project" onAction={() => navigate('/projects?new=1')} />;
  const saveKws = (kws: string[]) => save.mutate({ keywords: kws, country: country ?? project.markets.find((m) => m.is_default)?.country ?? 'US', source: tab });
  const set = (next: Record<string, string>) => setParams({ ...Object.fromEntries(params), ...next });

  return (
    <div className="space-y-4">
      <PageHeader title="Keyword Research" description="Volume, difficulty, intent and ideas from DataForSEO — third-party estimates, cached per organization." />
      <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); set({ q: draft.trim() }); }}>
        <div className="relative flex-1">
          <Search className="absolute left-2.5 top-2.5 h-4 w-4 text-ink-muted" />
          <input value={draft} onChange={(e) => setDraft(e.target.value)} placeholder="Enter a keyword" aria-label="Keyword" className="w-full rounded-control border border-line-subtle bg-surface py-2 pl-8 pr-3 text-[13px]" />
        </div>
        <button type="submit" className="rounded-control bg-accent px-4 text-[13px] font-medium text-white hover:bg-accent-hover">Search</button>
      </form>
      <div role="tablist" className="flex gap-1 border-b border-line-subtle text-[13px]">
        {(Object.keys(TAB_LABEL) as Tab[]).map((t) => (
          <button key={t} role="tab" aria-selected={tab === t} type="button" onClick={() => set({ tab: t })} className={cn('-mb-px border-b-2 px-3 py-1.5', tab === t ? 'border-accent text-ink-primary' : 'border-transparent text-ink-muted')}>
            {TAB_LABEL[t]}
          </button>
        ))}
      </div>
      {save.error ? <ErrorState error={save.error} /> : null}
      {save.isSuccess ? <p className="text-[12px] text-status-ok">Saved to {project.name}.</p> : null}
      {tab === 'overview' ? <OverviewTab projectId={project.project_id} keyword={query} country={country} onSave={saveKws} /> : null}
      {tab === 'magic' ? <MagicTab projectId={project.project_id} seed={query} country={country} onSave={saveKws} /> : null}
      {tab === 'gap' ? <GapTab projectId={project.project_id} defaults={project.competitors.map((c) => c.hostname).slice(0, 4)} country={country} onSave={saveKws} /> : null}
      {tab === 'strategy' ? <StrategyTab projectId={project.project_id} seed={query} country={country} /> : null}
      {tab === 'saved' ? <SavedTab projectId={project.project_id} /> : null}
      {tab === 'warehouse' ? <WarehouseTab projectId={project.project_id} country={country} /> : null}
    </div>
  );
}

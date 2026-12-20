import { useState, type ReactNode } from 'react';
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Sankey, Tooltip, XAxis, YAxis } from 'recharts';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { relativeTime } from '@/components/measurement/types';
import { cn } from '@/lib/cn';
import type { ViewProps } from '../AiVisibilityPage';
import {
  SOURCE_CATEGORIES, useAivMutation, useCitationFlow, useCitationHistory, useCitationTimeline, useCompetitorSources, useDomainDetail,
  useOpportunities, useOwnership, useRetrieval, useReviewQueue, useSourceDomains, useSourceOverview,
  type HistoryItem, type HistoryKind, type Opportunity, type RetrievalState, type SourceCategory, type SourceState, type Timeline,
} from '../api';
import { BRAND_COLOR, Card, MetricTile, PercentLines, RateText, colorFor, locationLabel } from '../components';

// ------------------------------------------------------------------------------ shared
/** Fixed colour per category (identity), always shown with its name. */
export const CATEGORY_META: Record<SourceCategory, { label: string; color: string; help: string }> = {
  OWNED: { label: 'Owned', color: 'var(--series-1)', help: 'Your own domains' },
  COMPETITOR: { label: 'Competitor', color: 'var(--series-2)', help: 'Registered competitor domains' },
  EDITORIAL: { label: 'Editorial', color: 'var(--series-3)', help: 'News, magazines, publishers' },
  UGC: { label: 'User-generated', color: 'var(--series-4)', help: 'Forums, social, reviews, Q&A' },
  REFERENCE: { label: 'Reference', color: 'var(--series-7)', help: 'Encyclopedias, docs, standards, government, academic' },
  OTHER: { label: 'Other', color: 'var(--sev-info)', help: 'Read, and fits no source class (often vendor sites)' },
  UNKNOWN: { label: 'Unknown', color: 'var(--border-strong, var(--sev-info))', help: 'Not classified yet' },
};

const STATE_LABEL: Record<SourceState, string> = {
  cited_inline: 'Cited inline',
  cited_footnote: 'Cited in source list',
  cited_legacy: 'Cited (legacy record)',
  retrieved_only: 'Retrieved, not cited',
};
const RETRIEVAL_LABEL: Record<RetrievalState, string> = {
  observed: 'Retrieval observed',
  not_observed: 'Not in retrieval telemetry',
  unknown: 'Retrieval not exposed',
};
const METHOD_LABEL: Record<string, string> = {
  manual: 'Manual', owned_registry: 'Your domains', competitor_registry: 'Competitor registry',
  known_domain_list: 'Known source list', domain_pattern: 'Domain pattern', page_metadata: 'Site metadata',
  page_content: 'Site content', ai: 'AI (review)', fallback_other: 'Fallback', none: 'Not decided',
};

function Loading({ q }: { q: { isLoading: boolean; error: unknown } }) {
  if (q.isLoading) return <LoadingSkeleton rows={5} />;
  if (q.error) return <ErrorState error={q.error} />;
  return null;
}

function Th({ children, className }: { children?: ReactNode; className?: string }) {
  return <th className={cn('py-2 pr-3 text-left text-[12px] font-medium text-ink-muted', className)}>{children}</th>;
}

function Td({ children, className }: { children?: ReactNode; className?: string }) {
  return <td className={cn('py-1.5 pr-3 align-top', className)}>{children}</td>;
}

export function CategoryBadge({ category }: { category: SourceCategory | string }) {
  const m = CATEGORY_META[category as SourceCategory] ?? CATEGORY_META.UNKNOWN;
  return (
    <span className="inline-flex items-center gap-1 whitespace-nowrap text-[12px]" title={m.help}>
      <span aria-hidden className="inline-block h-2 w-2 rounded-full" style={{ background: m.color }} />
      {m.label}
    </span>
  );
}

export function SourceStateText({ state, retrieval }: { state?: SourceState; retrieval?: RetrievalState }) {
  if (!state) return null;
  return (
    <span className="text-[11px] text-ink-secondary">
      {STATE_LABEL[state]}{retrieval ? <span className="text-ink-muted"> · {RETRIEVAL_LABEL[retrieval]}</span> : null}
    </span>
  );
}

function EvidenceLinks({ ids, open, max = 3 }: { ids: string[]; open: (id: string) => void; max?: number }) {
  if (!ids.length) return <span className="text-ink-muted">—</span>;
  return (
    <span className="inline-flex flex-wrap gap-1">
      {ids.slice(0, max).map((id, i) => (
        <button key={id} type="button" className="text-accent hover:underline" onClick={() => open(id)}>
          {ids.length === 1 ? 'Evidence' : `#${i + 1}`}
        </button>
      ))}
      {ids.length > max && <span className="text-ink-muted">+{ids.length - max}</span>}
    </span>
  );
}

function Ext({ href, children }: { href: string; children?: ReactNode }) {
  return <a href={href} target="_blank" rel="noreferrer noopener" className="break-all text-accent hover:underline">{children ?? href}</a>;
}

function Empty({ children }: { children: ReactNode }) {
  return <p className="text-[12px] text-ink-muted">{children}</p>;
}

function CategorySelect({ value, onChange, label = 'Category' }: { value: string; onChange: (v: SourceCategory) => void; label?: string }) {
  return (
    <select aria-label={label} value={value} onChange={(e) => onChange(e.target.value as SourceCategory)}
      className="rounded-control border border-line-subtle bg-surface px-2 py-1 text-[12px]">
      {SOURCE_CATEGORIES.map((c) => <option key={c} value={c}>{CATEGORY_META[c].label}</option>)}
    </select>
  );
}

const btn = 'rounded-control border border-line-subtle bg-surface px-2.5 py-1 text-[12px] font-medium hover:bg-elevated disabled:opacity-50';
const btnPrimary = 'rounded-control bg-accent px-2.5 py-1 text-[12px] font-medium text-white hover:bg-accent-hover disabled:opacity-50';

// ------------------------------------------------------------------------------ 1. citation history
const HISTORY_SECTIONS: [HistoryKind, string, string][] = [
  ['acquired', 'Citations acquired', 'Your URL is now cited for this prompt and engine; it was not before.'],
  ['lost', 'Citations lost', 'Your URL was cited before and is not now.'],
  ['improved', 'Positions improved', 'Your URL moved up the cited-source order.'],
  ['declined', 'Positions declined', 'Your URL moved down the cited-source order.'],
  ['competitor_gains', 'Competitor citation gains', 'A competitor domain is now cited where it was not.'],
  ['competitor_losses', 'Competitor citation losses', 'A competitor domain is no longer cited.'],
  ['url_changes', 'Cited URL changes', 'A different page of yours is cited for the same prompt.'],
  ['domain_changes', 'Top source changes', 'The first-cited domain changed.'],
];

function historyDetail(kind: HistoryKind, i: HistoryItem): ReactNode {
  switch (kind) {
    case 'acquired': return <><Ext href={i.url!} /> <span className="text-ink-muted">at #{i.position ?? '—'}</span></>;
    case 'lost': return <><Ext href={i.url!} /> <span className="text-ink-muted">was #{i.previous_position ?? '—'}</span></>;
    case 'improved':
    case 'declined': return <><Ext href={i.url!} /> <span className="text-ink-muted">#{i.previous_position} → #{i.position}</span></>;
    case 'competitor_gains':
    case 'competitor_losses': return <span>{i.name}</span>;
    case 'url_changes': return <span>{i.from_urls?.join(', ')} → {i.to_urls?.join(', ')}</span>;
    case 'domain_changes': return <span>{i.from_domain} → {i.to_domain}</span>;
  }
}

export function CitationHistoryView({ pid, filters, openEvidence }: ViewProps) {
  const q = useCitationHistory(pid, filters);
  if (!q.data) return <Loading q={q} />;
  const h = q.data;
  return (
    <div className="space-y-4">
      <p className="text-[12px] text-ink-muted">
        {h.basis} {h.matched_slots} prompt × engine × location slots were observed in both windows
        {h.current_only || h.previous_only ? `; ${h.current_only} only in the current and ${h.previous_only} only in the previous window are not compared` : ''}.
      </p>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {HISTORY_SECTIONS.slice(0, 4).map(([k, label]) => <MetricTile key={k} label={label}>{h.counts[k]}</MetricTile>)}
      </div>
      {HISTORY_SECTIONS.map(([kind, label, help]) => (
        <Card key={kind} title={`${label} (${h.counts[kind]})`}>
          <p className="mb-2 text-[11px] text-ink-muted">{help}</p>
          {h[kind].length ? (
            <table className="w-full text-[12px]">
              <thead><tr className="border-b border-line-subtle"><Th>Prompt</Th><Th>Engine</Th><Th>Location</Th><Th>Change</Th><Th>When</Th><Th>Evidence</Th></tr></thead>
              <tbody>{h[kind].map((i, n) => (
                <tr key={`${i.prompt_id}-${i.engine_key}-${i.location_key}-${n}`} className="border-b border-line-subtle">
                  <Td className="max-w-[260px]">{i.prompt_text}</Td><Td>{i.engine_key}</Td><Td>{locationLabel(i.location_key)}</Td>
                  <Td>{historyDetail(kind, i)}</Td><Td>{relativeTime(i.current_at)}</Td>
                  <Td>
                    <button type="button" className="text-accent hover:underline" onClick={() => openEvidence(i.previous_observation_id)}>before</button>{' · '}
                    <button type="button" className="text-accent hover:underline" onClick={() => openEvidence(i.current_observation_id)}>after</button>
                  </Td>
                </tr>
              ))}</tbody>
            </table>
          ) : <Empty>No changes of this kind in the selected period.</Empty>}
        </Card>
      ))}
    </div>
  );
}

// ------------------------------------------------------------------------------ 2. position timeline
const AXIS_TICK = { fill: 'var(--text-muted)', fontSize: 11 };
const TOOLTIP_STYLE = { backgroundColor: 'var(--bg-surface)', borderColor: 'var(--border-subtle)', borderRadius: 8, fontSize: 12, color: 'var(--text-primary)' };

function PositionChart({ t, engineOrder }: { t: Timeline; engineOrder: string[] }) {
  const [table, setTable] = useState(false);
  const engines = Array.from(new Set(t.points.flatMap((p) => Object.keys(p.by_engine)))).sort((a, b) => engineOrder.indexOf(a) - engineOrder.indexOf(b));
  const data = t.points.map((p) => ({ bucket: p.bucket, ...Object.fromEntries(engines.map((e) => [e, p.by_engine[e] ?? null])) }));
  if (!t.points.some((p) => p.avg_position !== null)) return <Empty>No cited position in this period.</Empty>;
  const max = Math.max(...t.points.map((p) => p.avg_position ?? 1), 3);
  return (
    <div>
      <div className="mb-1 flex justify-end">
        <button type="button" onClick={() => setTable((v) => !v)} className="text-[11px] text-accent hover:underline">{table ? 'Show chart' : 'Show table'}</button>
      </div>
      {table ? (
        <table className="w-full text-[12px]">
          <thead><tr className="border-b border-line-subtle"><Th>Period</Th>{engines.map((e) => <Th key={e}>{e}</Th>)}</tr></thead>
          <tbody>{data.map((row) => (
            <tr key={row.bucket} className="border-b border-line-subtle"><Td>{row.bucket}</Td>
              {engines.map((e) => { const v = (row as Record<string, unknown>)[e]; return <Td key={e}>{v == null ? '—' : `#${String(v)}`}</Td>; })}</tr>
          ))}</tbody>
        </table>
      ) : (
        <div style={{ width: '100%', height: 240 }}>
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={data} margin={{ top: 8, right: 16, left: -16, bottom: 4 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--border-subtle)" vertical={false} />
              <XAxis dataKey="bucket" tick={AXIS_TICK} stroke="var(--border-subtle)" />
              {/* Position 1 is best, so the axis runs top-down. */}
              <YAxis reversed allowDecimals={false} domain={[1, Math.ceil(max)]} tick={AXIS_TICK} stroke="var(--border-subtle)" tickFormatter={(v) => `#${v}`} />
              <Tooltip contentStyle={TOOLTIP_STYLE} formatter={(v) => (v == null ? 'not cited' : `#${v}`)} />
              {engines.map((e) => (
                <Line key={e} type="monotone" dataKey={e} name={e} stroke={engines.length === 1 ? BRAND_COLOR : colorFor(e, engineOrder)} strokeWidth={2}
                  dot={{ r: 4, strokeWidth: 2, stroke: 'var(--bg-surface)' }} connectNulls={false} isAnimationActive={false} />
              ))}
            </LineChart>
          </ResponsiveContainer>
        </div>
      )}
      {engines.length > 1 && !table && (
        <ul className="mt-1 flex flex-wrap gap-3 text-[11px] text-ink-secondary" aria-label="Legend">
          {engines.map((e) => <li key={e} className="inline-flex items-center gap-1"><span aria-hidden className="inline-block h-0.5 w-3" style={{ background: colorFor(e, engineOrder) }} />{e}</li>)}
        </ul>
      )}
    </div>
  );
}

export function PositionTimelineView({ pid, filters, engineOrder, competitorOrder, openEvidence }: ViewProps) {
  const [target, setTarget] = useState('brand');
  const [value, setValue] = useState('');
  const [draft, setDraft] = useState('');
  const [granularity, setGranularity] = useState('day');
  const q = useCitationTimeline(pid, filters, target, value, granularity);
  const sel = 'rounded-control border border-line-subtle bg-surface px-2 py-1 text-[12px]';
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Timeline target">
        <select aria-label="Track" className={sel} value={target} onChange={(e) => { setTarget(e.target.value); setValue(''); setDraft(''); }}>
          <option value="brand">Your sources</option><option value="competitor">A competitor</option>
          <option value="domain">A domain</option><option value="url">A URL</option>
        </select>
        {target === 'competitor' && (
          <select aria-label="Competitor" className={sel} value={value} onChange={(e) => setValue(e.target.value)}>
            <option value="">Choose…</option>{competitorOrder.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
        )}
        {(target === 'domain' || target === 'url') && (
          <form className="flex gap-1" onSubmit={(e) => { e.preventDefault(); setValue(draft.trim()); }}>
            <input aria-label={target === 'url' ? 'URL' : 'Domain'} value={draft} onChange={(e) => setDraft(e.target.value)}
              placeholder={target === 'url' ? 'https://…' : 'example.com'} className={cn(sel, 'w-72')} />
            <button type="submit" className={btn}>Show</button>
          </form>
        )}
        <select aria-label="Granularity" className={sel} value={granularity} onChange={(e) => setGranularity(e.target.value)}>
          <option value="day">Daily</option><option value="week">Weekly</option><option value="month">Monthly</option>
        </select>
      </div>
      {target !== 'brand' && !value ? <Empty>Choose what to track.</Empty> : !q.data ? <Loading q={q} /> : (
        <>
          <Card title="Average citation position by engine"><PositionChart t={q.data} engineOrder={engineOrder} /></Card>
          <Card title="Share of answers that cite it">
            <PercentLines series={[{ key: 'rate', label: 'Citation rate', color: BRAND_COLOR, values: Object.fromEntries(q.data.points.map((p) => [p.bucket, p.citation_rate.value])) }]} />
          </Card>
          <Card title="Per period">
            <table className="w-full text-[12px]">
              <thead><tr className="border-b border-line-subtle"><Th>Period</Th><Th>Answers</Th><Th>Citing</Th><Th>Rate</Th><Th>Avg. pos.</Th><Th>Best</Th><Th>Evidence</Th></tr></thead>
              <tbody>{q.data.points.map((p) => (
                <tr key={p.bucket} className="border-b border-line-subtle">
                  <Td>{p.bucket}</Td><Td>{p.answers}</Td><Td>{p.answers_citing}</Td><Td><RateText rate={p.citation_rate} compact /></Td>
                  <Td>{p.avg_position ?? '—'}</Td><Td>{p.best_position ? `#${p.best_position}` : '—'}</Td>
                  <Td><EvidenceLinks ids={p.observation_ids} open={openEvidence} /></Td>
                </tr>
              ))}</tbody>
            </table>
            <p className="mt-2 text-[11px] text-ink-muted">{q.data.note}</p>
          </Card>
        </>
      )}
    </div>
  );
}

// ------------------------------------------------------------------------------ 3. retrieved vs cited
export function RetrievalView({ pid, filters, openEvidence }: ViewProps) {
  const q = useRetrieval(pid, filters);
  if (!q.data) return <Loading q={q} />;
  const r = q.data;
  const cited = (r.states.cited_inline ?? 0) + (r.states.cited_footnote ?? 0) + (r.states.cited_legacy ?? 0);
  return (
    <div className="space-y-4">
      <p className="rounded-control bg-elevated px-3 py-2 text-[12px] text-ink-secondary">{r.note}</p>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <MetricTile label="Cited sources" sub={`${r.states.cited_inline ?? 0} inline · ${r.states.cited_footnote ?? 0} in source lists`}>{cited}</MetricTile>
        <MetricTile label="Retrieved, not cited" sub="Engine retrieved it; the answer does not show it">{r.states.retrieved_only ?? 0}</MetricTile>
        <MetricTile label="Cited, retrieval not observed" sub="Engine exposes retrieval; this source is not in it">{r.retrieval_states.not_observed ?? 0}</MetricTile>
        <MetricTile label="Retrieval not exposed" sub="Provider gives no retrieval telemetry">{r.retrieval_states.unknown ?? 0}</MetricTile>
      </div>
      <Card title="You vs competitors: retrieved → cited">
        <table className="w-full text-[12px]">
          <thead><tr className="border-b border-line-subtle"><Th>Entity</Th><Th>Answers retrieving</Th><Th>Answers citing</Th><Th>Retrieved → cited</Th><Th>Retrieved, not cited</Th></tr></thead>
          <tbody>{r.brand_vs_competitors.map((b) => (
            <tr key={b.entity} className="border-b border-line-subtle">
              <Td className="font-medium">{b.name}</Td><Td>{b.answers_retrieved}</Td><Td>{b.answers_cited}</Td>
              <Td><RateText rate={b.citation_conversion} /></Td><Td>{b.retrieved_not_cited}</Td>
            </tr>
          ))}</tbody>
        </table>
        <p className="mt-2 text-[11px] text-ink-muted">Conversion counts only answers whose engine exposes retrieval.</p>
      </Card>
      <Card title="Your pages retrieved but not cited">
        {r.owned_retrieved_not_cited.length ? (
          <table className="w-full text-[12px]">
            <thead><tr className="border-b border-line-subtle"><Th>Page</Th><Th>Times</Th><Th>Prompts</Th><Th>Engines</Th><Th>Cited elsewhere</Th><Th>Evidence</Th></tr></thead>
            <tbody>{r.owned_retrieved_not_cited.map((o) => (
              <tr key={o.canonical_url} className="border-b border-line-subtle">
                <Td className="max-w-[340px]"><Ext href={o.canonical_url}>{o.title || o.canonical_url}</Ext></Td>
                <Td>{o.times_retrieved_not_cited}</Td><Td>{o.prompts}</Td><Td>{o.engines.join(', ')}</Td>
                <Td>{o.cited_in_other_answers ? 'Yes' : 'No'}</Td><Td><EvidenceLinks ids={o.observation_ids} open={openEvidence} /></Td>
              </tr>
            ))}</tbody>
          </table>
        ) : <Empty>None in this selection (or no engine exposed retrieval).</Empty>}
      </Card>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Cited without observed retrieval">
          {r.cited_without_observed_retrieval.length ? (
            <table className="w-full text-[12px]">
              <thead><tr className="border-b border-line-subtle"><Th>Domain</Th><Th>Category</Th><Th>Citations</Th><Th>Evidence</Th></tr></thead>
              <tbody>{r.cited_without_observed_retrieval.map((d) => (
                <tr key={d.domain} className="border-b border-line-subtle"><Td>{d.domain}</Td><Td><CategoryBadge category={d.category} /></Td><Td>{d.citations}</Td><Td><EvidenceLinks ids={d.observation_ids} open={openEvidence} /></Td></tr>
              ))}</tbody>
            </table>
          ) : <Empty>None.</Empty>}
        </Card>
        <Card title="By engine">
          <table className="w-full text-[12px]">
            <thead><tr className="border-b border-line-subtle"><Th>Engine</Th><Th>Inline</Th><Th>Listed</Th><Th>Retrieved only</Th><Th>Telemetry</Th></tr></thead>
            <tbody>{r.engines.map((e) => (
              <tr key={e.engine_key} className="border-b border-line-subtle">
                <Td>{e.engine_key}</Td><Td>{e.states.cited_inline ?? 0}</Td><Td>{(e.states.cited_footnote ?? 0) + (e.states.cited_legacy ?? 0)}</Td>
                <Td>{e.states.retrieved_only ?? 0}</Td><Td><RateText rate={e.telemetry_coverage} compact /></Td>
              </tr>
            ))}</tbody>
          </table>
        </Card>
      </div>
      <Card title="Domains: retrieved → cited">
        {r.retrieval_to_citation.length ? (
          <table className="w-full text-[12px]">
            <thead><tr className="border-b border-line-subtle"><Th>Domain</Th><Th>Category</Th><Th>Answers retrieving</Th><Th>Answers citing</Th><Th>Conversion</Th></tr></thead>
            <tbody>{r.retrieval_to_citation.map((d) => (
              <tr key={d.domain} className="border-b border-line-subtle"><Td>{d.domain}</Td><Td><CategoryBadge category={d.category} /></Td><Td>{d.answers_retrieved}</Td><Td>{d.answers_cited}</Td><Td><RateText rate={d.citation_conversion} /></Td></tr>
            ))}</tbody>
          </table>
        ) : <Empty>No engine in this selection exposed retrieval.</Empty>}
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------ 4. source dashboard
export function SourceDashboardView({ pid, filters, openEvidence, goTo }: ViewProps) {
  const q = useSourceOverview(pid, filters);
  if (!q.data) return <Loading q={q} />;
  const o = q.data;
  const s = (c: SourceCategory) => o.category_distribution.find((d) => d.category === c)?.share;
  const maxCites = Math.max(1, ...o.category_distribution.map((d) => d.citations));
  return (
    <div className="space-y-4">
      {o.review_pending > 0 && (
        <p className="rounded-control bg-accent-soft px-3 py-2 text-[12px]" role="status">
          {o.review_pending} source domain(s) need a classification check.{' '}
          <button type="button" className="font-medium text-accent hover:underline" onClick={() => goTo('src-review')}>Review now</button>
        </p>
      )}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        <MetricTile label="Owned share" sub="Of all citations"><RateText rate={s('OWNED')} /></MetricTile>
        <MetricTile label="Competitor share"><RateText rate={s('COMPETITOR')} /></MetricTile>
        <MetricTile label="Editorial share"><RateText rate={s('EDITORIAL')} /></MetricTile>
        <MetricTile label="User-generated share"><RateText rate={s('UGC')} /></MetricTile>
        <MetricTile label="Reference share"><RateText rate={s('REFERENCE')} /></MetricTile>
      </div>
      <p className="text-[12px] text-ink-muted">
        {o.totals.citations} citations of {o.totals.domains} domains in {o.totals.answers_with_citations} of {o.totals.valid_answers} valid answers;
        {' '}{o.totals.retrieved_only} more sources were retrieved without being cited. Retrieval telemetry: <RateText rate={o.retrieval_telemetry_coverage} compact /> of answers.
        {o.totals.legacy_rows > 0 && ` ${o.totals.legacy_rows} records predate per-source tracking (style and retrieval unknown).`}
      </p>
      <Card title="Source category distribution">
        <table className="w-full text-[12px]">
          <thead><tr className="border-b border-line-subtle"><Th>Category</Th><Th className="w-1/2">Citations</Th><Th>Share</Th><Th>Retrieved only</Th></tr></thead>
          <tbody>{o.category_distribution.map((d) => (
            <tr key={d.category} className="border-b border-line-subtle">
              <Td><CategoryBadge category={d.category} /></Td>
              <Td>
                <div className="flex items-center gap-2">
                  <div className="h-2 rounded-r" style={{ width: `${(d.citations / maxCites) * 100}%`, minWidth: d.citations ? 4 : 0, background: CATEGORY_META[d.category].color }} />
                  <span>{d.citations}</span>
                </div>
              </Td>
              <Td><RateText rate={d.share} compact /></Td><Td>{d.retrieved_only}</Td>
            </tr>
          ))}</tbody>
        </table>
      </Card>
      <div className="grid gap-4 xl:grid-cols-2">
        <Card title="Most influential domains">
          <table className="w-full text-[12px]">
            <thead><tr className="border-b border-line-subtle"><Th>Domain</Th><Th>Category</Th><Th>Influence</Th><Th>Citations</Th><Th>Prompts</Th><Th>Avg. pos.</Th></tr></thead>
            <tbody>{o.influential_domains.slice(0, 20).map((d) => (
              <tr key={d.domain} className="border-b border-line-subtle">
                <Td className="font-medium">{d.domain}</Td>
                <Td><CategoryBadge category={d.category} /></Td><Td>{d.influence_score}</Td><Td>{d.cited}</Td><Td>{d.prompts}</Td><Td>{d.avg_position ?? '—'}</Td>
              </tr>
            ))}</tbody>
          </table>
          {!o.influential_domains.length && <Empty>No citations in this selection.</Empty>}
          <p className="mt-2 text-[11px] text-ink-muted">Influence: {o.influence_formula}</p>
        </Card>
        <Card title="Most cited URLs">
          <table className="w-full text-[12px]">
            <thead><tr className="border-b border-line-subtle"><Th>URL</Th><Th>Category</Th><Th>Citations</Th><Th>Avg. pos.</Th><Th /></tr></thead>
            <tbody>{o.top_urls.slice(0, 20).map((u) => (
              <tr key={u.canonical_url} className="border-b border-line-subtle">
                <Td className="max-w-[320px]"><Ext href={u.url}>{u.title || u.canonical_url}</Ext></Td><Td><CategoryBadge category={u.category} /></Td>
                <Td>{u.citations}</Td><Td>{u.avg_position ?? '—'}</Td>
                <Td><button type="button" className="text-accent hover:underline" onClick={() => openEvidence(u.last_observation_id)}>Evidence</button></Td>
              </tr>
            ))}</tbody>
          </table>
          {!o.top_urls.length && <Empty>No citations in this selection.</Empty>}
        </Card>
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title={`New sources (${o.new_sources.domains.length})`}>
          {o.new_sources.domains.length ? <ul className="space-y-0.5 text-[12px]">{o.new_sources.domains.map((d) => <li key={d}>{d}</li>)}</ul> : <Empty>No domain cited now that was not cited in the previous period.</Empty>}
        </Card>
        <Card title={`Lost sources (${o.lost_sources.domains.length})`}>
          {o.lost_sources.domains.length ? <ul className="space-y-0.5 text-[12px]">{o.lost_sources.domains.map((d) => <li key={d}>{d}</li>)}</ul> : <Empty>No domain cited in the previous period has dropped out.</Empty>}
        </Card>
      </div>
      <Card title="Editorial & third-party opportunities" actions={<span className="text-[11px] text-ink-muted">Sources cited in answers where you are absent</span>}>
        <EditorialTable items={o.editorial_opportunities} openEvidence={openEvidence} />
      </Card>
      <Card title="Competitor-exclusive sources">
        <ExclusiveTables blocks={o.competitor_exclusive} openEvidence={openEvidence} />
      </Card>
    </div>
  );
}

function EditorialTable({ items, openEvidence }: { items: import('../api').EditorialItem[]; openEvidence: (id: string) => void }) {
  if (!items.length) return <Empty>No third-party source is cited in answers without you in this selection.</Empty>;
  return (
    <table className="w-full text-[12px]">
      <thead><tr className="border-b border-line-subtle"><Th>Domain</Th><Th>Category</Th><Th>Answers without you</Th><Th>Competitors present</Th><Th>Top URLs</Th><Th>Evidence</Th></tr></thead>
      <tbody>{items.map((e) => (
        <tr key={e.domain} className="border-b border-line-subtle">
          <Td className="font-medium">{e.domain}</Td><Td><CategoryBadge category={e.category} /></Td><Td>{e.answers_without_brand}</Td>
          <Td>{e.competitors.join(', ') || '—'}</Td>
          <Td className="max-w-[280px]">{e.top_urls.slice(0, 2).map((u) => <div key={u}><Ext href={u} /></div>)}</Td>
          <Td><EvidenceLinks ids={e.observation_ids} open={openEvidence} /></Td>
        </tr>
      ))}</tbody>
    </table>
  );
}

function ExclusiveTables({ blocks, openEvidence }: { blocks: import('../api').ExclusiveBlock[]; openEvidence: (id: string) => void }) {
  if (!blocks.length) return <Empty>Add competitors to the project to see their exclusive sources.</Empty>;
  return (
    <div className="space-y-3">
      {blocks.map((b) => (
        <div key={b.competitor}>
          <h3 className="mb-1 text-[12px] font-semibold">{b.name}</h3>
          {b.sources.length ? (
            <table className="w-full text-[12px]">
              <thead><tr className="border-b border-line-subtle"><Th>Source</Th><Th>Category</Th><Th>Answers</Th><Th>Prompts</Th><Th>Evidence</Th></tr></thead>
              <tbody>{b.sources.map((s) => (
                <tr key={s.domain} className="border-b border-line-subtle"><Td>{s.domain}</Td><Td><CategoryBadge category={s.category} /></Td><Td>{s.answers}</Td><Td>{s.prompts}</Td><Td><EvidenceLinks ids={s.observation_ids} open={openEvidence} /></Td></tr>
              ))}</tbody>
            </table>
          ) : <Empty>No source is cited only alongside {b.name}.</Empty>}
        </div>
      ))}
      <p className="text-[11px] text-ink-muted">Third-party sources cited in answers where the competitor appears and you do not, and never in an answer where you appear.</p>
    </div>
  );
}

// ------------------------------------------------------------------------------ 5. domain explorer
function ClassificationEditor({ pid, domain, current }: { pid: string; domain: string; current: SourceCategory }) {
  const [cat, setCat] = useState<SourceCategory>(current);
  const [note, setNote] = useState('');
  const save = useAivMutation<{ category: string; note: string }>(pid, 'put', () => `/sources/domains/${encodeURIComponent(domain)}/classification`);
  const clear = useAivMutation<void>(pid, 'delete', () => `/sources/domains/${encodeURIComponent(domain)}/classification`);
  return (
    <form className="flex flex-wrap items-center gap-2" onSubmit={(e) => { e.preventDefault(); save.mutate({ category: cat, note }); }}>
      <CategorySelect value={cat} onChange={setCat} label={`Category for ${domain}`} />
      <input aria-label="Note" value={note} onChange={(e) => setNote(e.target.value)} placeholder="Reason (optional)"
        className="w-56 rounded-control border border-line-subtle bg-surface px-2 py-1 text-[12px]" />
      <button type="submit" className={btnPrimary} disabled={save.isPending}>Save correction</button>
      <button type="button" className={btn} disabled={clear.isPending} onClick={() => clear.mutate()}>Remove manual class</button>
      {save.error && <span className="text-[11px] text-status-failed">{String((save.error as Error).message)}</span>}
      {clear.error && <span className="text-[11px] text-ink-muted">{String((clear.error as Error).message)}</span>}
    </form>
  );
}

function DomainDetailPanel({ pid, domain, filters, openEvidence, engineOrder }: { pid: string; domain: string; filters: ViewProps['filters']; openEvidence: (id: string) => void; engineOrder: string[] }) {
  const q = useDomainDetail(pid, domain, filters);
  if (!q.data) return <Loading q={q} />;
  const d = q.data;
  const c = d.classification;
  return (
    <div className="space-y-4">
      <Card title={d.domain} actions={c && <CategoryBadge category={c.category} />}>
        {c ? (
          <dl className="grid gap-x-4 gap-y-1 text-[12px] md:grid-cols-2">
            <div><dt className="inline text-ink-muted">Method: </dt><dd className="inline">{METHOD_LABEL[c.method] ?? c.method}</dd></div>
            <div><dt className="inline text-ink-muted">Confidence: </dt><dd className="inline">{Math.round(c.confidence * 100)}%</dd></div>
            <div className="md:col-span-2"><dt className="inline text-ink-muted">Reason: </dt><dd className="inline">{c.reason || '—'}</dd></div>
            {c.suggestion === 'possible_competitor' && <div className="md:col-span-2 text-status-degraded">Looks like a vendor site: check whether it is a competitor.</div>}
            <div><dt className="inline text-ink-muted">Review: </dt><dd className="inline">{c.needs_review ? 'Needs review' : c.reviewed_by ? `Confirmed ${relativeTime(c.reviewed_at!)}` : 'Not needed'}</dd></div>
          </dl>
        ) : <Empty>Not classified yet.</Empty>}
        <div className="mt-3"><ClassificationEditor key={c?.category} pid={pid} domain={d.domain} current={(c?.category ?? 'UNKNOWN') as SourceCategory} /></div>
        {d.profile && (
          <p className="mt-3 text-[11px] text-ink-muted">
            Site read {relativeTime(d.profile.fetched_at)}: {d.profile.status === 'ok'
              ? [d.profile.site_name || d.profile.title, d.profile.og_type && `og:type ${d.profile.og_type}`, d.profile.generator && `generator ${d.profile.generator}`, d.profile.schema_types.length ? `schema ${d.profile.schema_types.slice(0, 5).join(', ')}` : ''].filter(Boolean).join(' · ')
              : d.profile.error}
          </p>
        )}
      </Card>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <MetricTile label="Citations">{d.stats.cited ?? 0}</MetricTile>
        <MetricTile label="Retrieved, not cited">{d.stats.retrieved_only ?? 0}</MetricTile>
        <MetricTile label="Prompts">{d.stats.prompts ?? 0}</MetricTile>
        <MetricTile label="Avg. position">{d.stats.avg_position ?? '—'}</MetricTile>
      </div>
      <Card title="Citation position over time"><PositionChart t={d.timeline} engineOrder={engineOrder} /></Card>
      <div className="grid gap-4 xl:grid-cols-2">
        <Card title="Cited URLs">
          {d.urls.length ? (
            <table className="w-full text-[12px]">
              <thead><tr className="border-b border-line-subtle"><Th>URL</Th><Th>Citations</Th><Th>Avg. pos.</Th><Th /></tr></thead>
              <tbody>{d.urls.map((u) => (
                <tr key={u.canonical_url} className="border-b border-line-subtle"><Td className="max-w-[300px]"><Ext href={u.url}>{u.title || u.canonical_url}</Ext></Td><Td>{u.citations}</Td><Td>{u.avg_position ?? '—'}</Td>
                  <Td><button type="button" className="text-accent hover:underline" onClick={() => openEvidence(u.last_observation_id)}>Evidence</button></Td></tr>
              ))}</tbody>
            </table>
          ) : <Empty>No visible citation in this selection.</Empty>}
        </Card>
        <Card title="Answer passages that cite it">
          {d.answer_segments.length ? (
            <ul className="space-y-2 text-[12px]">{d.answer_segments.map((s, i) => (
              <li key={i}><blockquote className="border-l-2 border-line-subtle pl-2">{s.segment}</blockquote>
                <span className="text-[11px] text-ink-muted">{s.engine_key} · <button type="button" className="text-accent hover:underline" onClick={() => openEvidence(s.observation_id)}>Evidence</button></span></li>
            ))}</ul>
          ) : <Empty>No engine mapped a passage to this domain (only some providers expose this).</Empty>}
          {Object.keys(d.co_cited_with_competitors).length > 0 && (
            <p className="mt-3 text-[11px] text-ink-muted">Appears with: {Object.entries(d.co_cited_with_competitors).map(([k, n]) => `${k} (${n})`).join(', ')}</p>
          )}
        </Card>
      </div>
      <Card title="Recent observations">
        <table className="w-full text-[12px]">
          <thead><tr className="border-b border-line-subtle"><Th>When</Th><Th>Engine</Th><Th>Role</Th><Th>Position</Th><Th>URL</Th><Th /></tr></thead>
          <tbody>{d.recent.map((r, i) => (
            <tr key={`${r.observation_id}-${i}`} className="border-b border-line-subtle">
              <Td>{relativeTime(r.observed_at)}</Td><Td>{r.engine_key}</Td><Td><SourceStateText state={r.state} retrieval={r.retrieval_state} /></Td>
              <Td>{r.position ? `#${r.position}` : '—'}</Td><Td className="max-w-[260px] truncate">{r.canonical_url}</Td>
              <Td><button type="button" className="text-accent hover:underline" onClick={() => openEvidence(r.observation_id)}>Evidence</button></Td>
            </tr>
          ))}</tbody>
        </table>
      </Card>
      <Card title="Classification history">
        {d.classification_history.length ? (
          <ul className="space-y-1 text-[12px]">{d.classification_history.map((e, i) => (
            <li key={i}>{relativeTime(e.at)}: {e.from_category ? `${e.from_category} → ` : ''}<strong>{e.to_category}</strong> <span className="text-ink-muted">({METHOD_LABEL[e.method] ?? e.method}{e.actor ? `, ${e.actor}` : ''}{e.note ? `: ${e.note}` : ''})</span></li>
          ))}</ul>
        ) : <Empty>No changes.</Empty>}
      </Card>
    </div>
  );
}

export function DomainExplorerView({ pid, filters, openEvidence, engineOrder }: ViewProps) {
  const [search, setSearch] = useState('');
  const [selected, setSelected] = useState<string | null>(null);
  const q = useSourceDomains(pid, filters, search);
  return (
    <div className="grid gap-4 xl:grid-cols-[minmax(320px,2fr)_3fr]">
      <Card title="Source domains">
        <input aria-label="Search domains" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search domains…"
          className="mb-2 w-full rounded-control border border-line-subtle bg-surface px-2 py-1 text-[12px]" />
        {!q.data ? <Loading q={q} /> : q.data.domains.length ? (
          <table className="w-full text-[12px]">
            <thead><tr className="border-b border-line-subtle"><Th>Domain</Th><Th>Category</Th><Th>Cited</Th><Th>Retr. only</Th></tr></thead>
            <tbody>{q.data.domains.map((d) => (
              <tr key={d.domain} className={cn('border-b border-line-subtle', selected === d.domain && 'bg-elevated')}>
                <Td><button type="button" className="text-left text-accent hover:underline" onClick={() => setSelected(d.domain)}>{d.domain}</button>
                  {d.needs_review && <span className="ml-1 text-[10px] text-status-degraded">review</span>}</Td>
                <Td><CategoryBadge category={d.category} /></Td><Td>{d.cited}</Td><Td>{d.retrieved_only}</Td>
              </tr>
            ))}</tbody>
          </table>
        ) : <Empty>No source domains in this selection.</Empty>}
      </Card>
      <div>{selected ? <DomainDetailPanel pid={pid} domain={selected} filters={filters} openEvidence={openEvidence} engineOrder={engineOrder} />
        : <Card><Empty>Select a domain to see its classification, citations, positions and evidence.</Empty></Card>}</div>
    </div>
  );
}

// ------------------------------------------------------------------------------ 6. ownership manager
export function OwnershipView({ pid }: ViewProps) {
  const q = useOwnership(pid);
  const [domain, setDomain] = useState('');
  const [kind, setKind] = useState<'OWNED' | 'COMPETITOR'>('OWNED');
  const [name, setName] = useState('');
  const add = useAivMutation<{ domain: string; category: string; competitor_name: string }>(pid, 'post', () => '/sources/ownership');
  const remove = useAivMutation<string>(pid, 'delete', (d) => `/sources/ownership/${encodeURIComponent(d)}`);
  if (!q.data) return <Loading q={q} />;
  const o = q.data;
  return (
    <div className="space-y-4">
      <Card title="Add a domain">
        <form className="flex flex-wrap items-center gap-2" onSubmit={(e) => {
          e.preventDefault();
          if (!domain.trim()) return;
          add.mutate({ domain: domain.trim(), category: kind, competitor_name: kind === 'COMPETITOR' ? name.trim() : '' }, { onSuccess: () => { setDomain(''); setName(''); } });
        }}>
          <input aria-label="Domain" value={domain} onChange={(e) => setDomain(e.target.value)} placeholder="docs.example.com"
            className="w-64 rounded-control border border-line-subtle bg-surface px-2 py-1 text-[12px]" />
          <select aria-label="Ownership" value={kind} onChange={(e) => setKind(e.target.value as 'OWNED' | 'COMPETITOR')}
            className="rounded-control border border-line-subtle bg-surface px-2 py-1 text-[12px]">
            <option value="OWNED">Yours (owned)</option><option value="COMPETITOR">Competitor</option>
          </select>
          {kind === 'COMPETITOR' && (
            <input aria-label="Competitor name" value={name} onChange={(e) => setName(e.target.value)} placeholder="Competitor name"
              className="w-48 rounded-control border border-line-subtle bg-surface px-2 py-1 text-[12px]" />
          )}
          <button type="submit" className={btnPrimary} disabled={add.isPending}>Add</button>
          {add.error && <span className="text-[11px] text-status-failed">{String((add.error as Error).message)}</span>}
        </form>
        <p className="mt-2 text-[11px] text-ink-muted">Applies to all stored citations and future runs. Subdomains are included.</p>
      </Card>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Your domains">
          <ul className="space-y-1 text-[12px]">
            {o.project_domains.map((d) => <li key={d}>{d} <span className="text-ink-muted">(project settings)</span></li>)}
            {o.owned.map((d) => (
              <li key={d.domain} className="flex items-center justify-between gap-2">
                <span>{d.domain} <span className="text-ink-muted">added by {d.created_by} {relativeTime(d.updated_at)}</span></span>
                <button type="button" className="text-[11px] text-accent hover:underline" onClick={() => remove.mutate(d.domain)}>Remove</button>
              </li>
            ))}
          </ul>
        </Card>
        <Card title="Competitor domains">
          <ul className="space-y-1 text-[12px]">
            {o.project_competitors.map((c) => <li key={c.hostname}>{c.hostname} <span className="text-ink-muted">{c.name} (project settings)</span></li>)}
            {o.competitors.map((d) => (
              <li key={d.domain} className="flex items-center justify-between gap-2">
                <span>{d.domain} <span className="text-ink-muted">{d.competitor_name || ''} · added by {d.created_by}</span></span>
                <button type="button" className="text-[11px] text-accent hover:underline" onClick={() => remove.mutate(d.domain)}>Remove</button>
              </li>
            ))}
          </ul>
          {!o.project_competitors.length && !o.competitors.length && <Empty>No competitor domains yet.</Empty>}
        </Card>
      </div>
      {o.other_overrides.length > 0 && (
        <Card title="Other manual classifications">
          <ul className="space-y-1 text-[12px]">{o.other_overrides.map((d) => <li key={d.domain}>{d.domain}: <CategoryBadge category={d.category} /></li>)}</ul>
        </Card>
      )}
    </div>
  );
}

// ------------------------------------------------------------------------------ 7. citation opportunities
function OpportunityCard({ pid, o, rank, openEvidence }: { pid: string; o: Opportunity; rank: number; openEvidence: (id: string) => void }) {
  const send = useAivMutation<void, { content_item: { item_id: string } }>(pid, 'post', () => `/opportunities/${o.opportunity_id}/send-to-studio`, () => ({}));
  const status = useAivMutation<{ status: string; reason?: string }>(pid, 'post', () => `/opportunities/${o.opportunity_id}/status`);
  const a = o.analysis;
  return (
    <Card title={<span><span className="mr-1 text-ink-muted">#{rank}</span>“{o.prompt_text}” <span className="font-normal text-ink-muted">on {o.engine_key}</span>
      {o.value_score != null && <span className="ml-2 rounded-control bg-elevated px-1.5 py-0.5 text-[11px] font-normal">value {o.value_score}</span>}</span>}
      actions={<span className="text-[11px] text-ink-muted">{o.status === 'sent' ? 'Sent to Content Studio' : o.status === 'dismissed' ? 'Dismissed' : `Seen ${relativeTime(o.last_seen)}`}</span>}>
      <p className="text-[12px]">
        Cited instead of you: <Ext href={o.competitor_url} /> {o.best_position ? <span className="text-ink-muted">(best #{o.best_position})</span> : null}
        {' '}in {o.answers} answer(s) · <EvidenceLinks ids={o.observation_ids} open={openEvidence} />
      </p>
      {o.value_reason && <p className="mt-1 text-[11px] text-ink-muted">Why this rank: {o.value_reason}.</p>}
      {o.answer_segments.length > 0 && <blockquote className="mt-2 border-l-2 border-line-subtle pl-2 text-[12px] text-ink-secondary">{o.answer_segments[0]}</blockquote>}
      {o.analysis_status === 'pending' && <p className="mt-2 text-[12px] text-ink-muted">Analysis pending: refresh to read the competitor page.</p>}
      {o.analysis_status === 'failed' && <p className="mt-2 text-[12px] text-status-failed">Could not read the competitor page: {o.analysis_error}</p>}
      {a && (
        <div className="mt-3 space-y-3 text-[12px]">
          <p>
            Your closest page: {a.customer_page ? <Ext href={a.customer_page.url}>{a.customer_page.title || a.customer_page.url}</Ext> : <strong>none found</strong>}
            <span className="text-ink-muted"> (match {a.match.score} of threshold {a.match.threshold}; {a.match.basis})</span>
          </p>
          <div className="grid gap-2 md:grid-cols-3">
            <div className="rounded-control bg-elevated p-2"><div className="text-[11px] text-ink-muted">Words</div>{a.comparison.coverage.competitor_words} vs {a.comparison.coverage.customer_words ?? '—'}</div>
            <div className="rounded-control bg-elevated p-2"><div className="text-[11px] text-ink-muted">Specific facts</div>{a.comparison.factual_evidence.competitor_fact_sentences} vs {a.comparison.factual_evidence.customer_fact_sentences}</div>
            <div className="rounded-control bg-elevated p-2"><div className="text-[11px] text-ink-muted">Topics you miss</div>{a.comparison.coverage.missing_topics.length}</div>
          </div>
          <h3 className="font-semibold">Recommendations</h3>
          <ol className="list-decimal space-y-1 pl-5">
            {a.recommendations.map((r, i) => <li key={i}><span className="text-[12px] capitalize text-ink-muted">{r.priority}</span> {r.text}</li>)}
          </ol>
        </div>
      )}
      {o.status !== 'sent' && o.status !== 'dismissed' && (
        <div className="mt-3 flex flex-wrap gap-2">
          <button type="button" className={btnPrimary} disabled={o.analysis_status !== 'analyzed' || send.isPending} onClick={() => send.mutate()}>Send to GEO Content Studio</button>
          <button type="button" className={btn} disabled={status.isPending} onClick={() => status.mutate({ status: 'dismissed' })}>Dismiss</button>
        </div>
      )}
      {o.status === 'dismissed' && <button type="button" className={cn(btn, 'mt-3')} onClick={() => status.mutate({ status: 'open' })}>Reopen</button>}
      {send.error && <p className="mt-2 text-[11px] text-status-failed">{String((send.error as Error).message)}</p>}
    </Card>
  );
}

export function OpportunitiesView({ pid, filters, openEvidence }: ViewProps) {
  const [status, setStatus] = useState('open');
  const q = useOpportunities(pid, { status: status === 'active' ? undefined : status, engine: filters.engines?.[0], competitor: filters.competitor });
  const refresh = useAivMutation<void, { candidates: number }>(pid, 'post', () => `/opportunities/refresh?days=${filters.days}`, () => ({}));
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <select aria-label="Opportunity status" value={status} onChange={(e) => setStatus(e.target.value)} className="rounded-control border border-line-subtle bg-surface px-2 py-1 text-[12px]">
          <option value="new">New (not analysed)</option><option value="open">Open</option><option value="sent">Sent to studio</option><option value="dismissed">Dismissed</option>
        </select>
        <button type="button" className={btn} disabled={refresh.isPending} onClick={() => refresh.mutate()}>Find & analyse opportunities</button>
        {refresh.data && <span className="text-[12px] text-ink-muted" role="status">{refresh.data.candidates} found; analysis runs in the background.</span>}
        {q.data && <span className="ml-auto text-[11px] text-ink-muted">{Object.entries(q.data.counts).map(([k, n]) => `${k} ${n}`).join(' · ')}</span>}
      </div>
      <p className="text-[12px] text-ink-muted">
        An opportunity is a tracked prompt where an engine cites a competitor page and none of yours. Dristik reads that page, finds your closest page from the latest audit crawl and compares them.
        Recommendations ask for your own verifiable facts; competitor content is evidence, never material to copy.
      </p>
      {q.data?.ranking_basis && <p className="text-[11px] text-ink-muted">Highest value first. {q.data.ranking_basis}</p>}
      {!q.data ? <Loading q={q} /> : q.data.items.length ? q.data.items.map((o, i) => <OpportunityCard key={o.opportunity_id} pid={pid} o={o} rank={i + 1} openEvidence={openEvidence} />)
        : <Card><Empty>No opportunities with this status. Run monitoring, then “Find & analyse opportunities”.</Empty></Card>}
    </div>
  );
}

// ------------------------------------------------------------------------------ 8. competitor source analysis
export function CompetitorSourcesView({ pid, filters, openEvidence, competitorOrder }: ViewProps) {
  const q = useCompetitorSources(pid, filters);
  if (!q.data) return <Loading q={q} />;
  const d = q.data;
  const entities = [{ key: 'you', name: 'Answers with you', p: d.brand }, ...d.competitors.map((c) => ({ key: c.competitor, name: `Answers with ${c.name}`, p: c.answers_present }))];
  return (
    <div className="space-y-4">
      <Card title="Source mix of the answers each brand appears in">
        <div className="overflow-x-auto">
          <table className="w-full text-[12px]">
            <thead><tr className="border-b border-line-subtle"><Th>Category</Th>{entities.map((e) => <Th key={e.key}>{e.name} ({e.p.answers})</Th>)}</tr></thead>
            <tbody>{SOURCE_CATEGORIES.map((c) => (
              <tr key={c} className="border-b border-line-subtle"><Td><CategoryBadge category={c} /></Td>{entities.map((e) => <Td key={e.key}><RateText rate={e.p.category_mix[c]} compact /></Td>)}</tr>
            ))}</tbody>
          </table>
        </div>
      </Card>
      {d.competitors.map((c) => (
        <Card key={c.competitor} title={<span className="inline-flex items-center gap-2"><span aria-hidden className="inline-block h-2 w-2 rounded-full" style={{ background: colorFor(c.competitor, competitorOrder) }} />{c.name}</span>}>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <MetricTile label="Own-site citations">{c.own_site.citations}</MetricTile>
            <MetricTile label="Retrieved, not cited">{c.own_site.retrieved_only}</MetricTile>
            <MetricTile label="Answers citing them">{c.own_site.answers}</MetricTile>
            <MetricTile label="Avg. position">{c.own_site.avg_position ?? '—'}</MetricTile>
          </div>
          <div className="mt-3 grid gap-4 lg:grid-cols-2">
            <div>
              <h3 className="mb-1 text-[12px] font-semibold">Their most cited pages</h3>
              {c.own_site.top_urls.length ? (
                <ul className="space-y-1 text-[12px]">{c.own_site.top_urls.map((u) => (
                  <li key={u.canonical_url}><Ext href={u.url}>{u.title || u.canonical_url}</Ext> <span className="text-ink-muted">×{u.citations}</span>{' '}
                    <button type="button" className="text-accent hover:underline" onClick={() => openEvidence(u.last_observation_id)}>Evidence</button></li>
                ))}</ul>
              ) : <Empty>Not cited in this selection.</Empty>}
            </div>
            <div>
              <h3 className="mb-1 text-[12px] font-semibold">Sources in their answers, not in yours</h3>
              {c.sources_brand_lacks.length ? <p className="text-[12px]">{c.sources_brand_lacks.join(', ')}</p> : <Empty>None.</Empty>}
              <h3 className="mb-1 mt-3 text-[12px] font-semibold">Shared sources</h3>
              {c.shared_sources_with_brand.length ? <p className="text-[12px]">{c.shared_sources_with_brand.join(', ')}</p> : <Empty>None.</Empty>}
            </div>
          </div>
        </Card>
      ))}
      <Card title="Competitor-exclusive sources"><ExclusiveTables blocks={d.exclusive} openEvidence={openEvidence} /></Card>
    </div>
  );
}

// ------------------------------------------------------------------------------ 9. classification review
function ReviewRow({ pid, item }: { pid: string; item: import('../api').ReviewItem }) {
  const [cat, setCat] = useState<SourceCategory>(item.category);
  const save = useAivMutation<{ category: string }>(pid, 'put', () => `/sources/domains/${encodeURIComponent(item.domain)}/classification`);
  const confirm = useAivMutation<void>(pid, 'post', () => `/sources/domains/${encodeURIComponent(item.domain)}/confirm`, () => ({}));
  return (
    <tr className="border-b border-line-subtle">
      <Td className="font-medium">{item.domain}
        {item.profile?.status === 'ok' && <div className="text-[11px] font-normal text-ink-muted">{item.profile.site_name || item.profile.title}</div>}</Td>
      <Td>{item.citations}</Td>
      <Td><CategoryBadge category={item.category} /><div className="text-[11px] text-ink-muted">{METHOD_LABEL[item.method] ?? item.method} · {Math.round(item.confidence * 100)}%</div></Td>
      <Td className="max-w-[300px] text-[11px]">{item.reason}{item.suggestion === 'possible_competitor' && <div className="text-status-degraded">Possible competitor</div>}</Td>
      <Td>
        <div className="flex flex-wrap items-center gap-1">
          <button type="button" className={btn} disabled={confirm.isPending || item.category === 'UNKNOWN'} onClick={() => confirm.mutate()}>Confirm</button>
          <CategorySelect value={cat} onChange={setCat} label={`Correct category for ${item.domain}`} />
          <button type="button" className={btnPrimary} disabled={save.isPending || cat === item.category} onClick={() => save.mutate({ category: cat })}>Save</button>
        </div>
      </Td>
    </tr>
  );
}

export function ClassificationReviewView({ pid }: ViewProps) {
  const q = useReviewQueue(pid);
  const classify = useAivMutation<void, { domains: number }>(pid, 'post', () => '/sources/classify', () => ({}));
  if (!q.data) return <Loading q={q} />;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" className={btn} disabled={classify.isPending} onClick={() => classify.mutate()}>Re-classify all sources</button>
        {classify.data && <span className="text-[12px] text-ink-muted" role="status">{classify.data.domains} domains re-checked; unknown sites are read in the background.</span>}
      </div>
      <Card title={`Needs review (${q.data.items.length})`}>
        <p className="mb-2 text-[11px] text-ink-muted">
          Domains classified below {Math.round(q.data.threshold * 100)}% confidence, by AI, or not at all, ordered by how often they are cited. Corrections are kept for this project and override every automatic step.
        </p>
        {q.data.items.length ? (
          <table className="w-full text-[12px]">
            <thead><tr className="border-b border-line-subtle"><Th>Domain</Th><Th>Citations</Th><Th>Current</Th><Th>Reason</Th><Th>Action</Th></tr></thead>
            <tbody>{q.data.items.map((i) => <ReviewRow key={`${i.domain}-${i.category}`} pid={pid} item={i} />)}</tbody>
          </table>
        ) : <Empty>Nothing to review.</Empty>}
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------ 10. citation flow (Sankey)
const STAGE_COLOR: Record<string, string> = {
  engine: 'var(--series-1)',
  category: 'var(--series-3)',
  domain: 'var(--series-4)',
  outcome: 'var(--series-2)',
};

export function CitationFlowView({ pid, filters }: ViewProps) {
  const [topDomains, setTopDomains] = useState(10);
  const q = useCitationFlow(pid, filters, topDomains);
  if (!q.data) return <Loading q={q} />;
  const data = q.data;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-[12px] text-ink-secondary">
          Traces how AI engines draw from source categories and top cited domains into answers mentioning your brand versus competitors ({data.total_citations} citations).
        </p>
        <select
          aria-label="Top domains"
          className="rounded-control border border-line-subtle bg-surface px-2 py-1 text-[12px]"
          value={topDomains}
          onChange={(e) => setTopDomains(Number(e.target.value))}
        >
          {[6, 10, 15, 20].map((n) => (
            <option key={n} value={n}>Top {n} domains</option>
          ))}
        </select>
      </div>
      <Card title="Citation flow (Engine → Category → Domain → Brand Outcome)">
        {!data.links.length ? (
          <Empty>No citations observed in this period yet.</Empty>
        ) : (
          <div className="h-[420px] w-full">
            <ResponsiveContainer width="100%" height="100%">
              <Sankey
                data={{ nodes: data.nodes, links: data.links }}
                nodePadding={18}
                nodeWidth={12}
                margin={{ top: 16, right: 150, bottom: 16, left: 16 }}
                link={{ stroke: 'var(--border-strong, #94a3b8)', strokeOpacity: 0.35 }}
                node={(props: { x?: number; y?: number; width?: number; height?: number; payload?: { name?: string; stage?: string; value?: number } }) => {
                  const { x = 0, y = 0, width = 10, height = 10, payload } = props;
                  const fill = STAGE_COLOR[payload?.stage ?? 'domain'] ?? 'var(--series-1)';
                  return (
                    <g>
                      <rect x={x} y={y} width={width} height={Math.max(height, 2)} fill={fill} rx={2} />
                      <text x={x + width + 6} y={y + height / 2} dy="0.35em" fontSize={11} fill="currentColor">
                        {payload?.name ?? ''} ({payload?.value ?? 0})
                      </text>
                    </g>
                  );
                }}
              >
                <Tooltip />
              </Sankey>
            </ResponsiveContainer>
          </div>
        )}
      </Card>
    </div>
  );
}

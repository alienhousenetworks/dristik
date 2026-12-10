import { useMemo, useState } from 'react';
import { relativeTime } from '@/components/measurement/types';
import { Card, Empty, Loading, MutationError, Td, Th, Tile, btn, link, primary, sel } from '@/features/brand-vault/ui';
import {
  DEMAND_LABEL, SOURCE_CLASSES, useCompetitorFanout, useDemand, useGraph, useJMutation, useMeta, useOpportunities, useParents,
  useTopics, type Child, type Demand, type DemandClass, type Parent, type SourceClass, type Visibility,
} from './api';
import { ClassBadge } from './ConversationViews';
import type { JViewProps } from './JourneysPage';

const CLASS_COLOR: Record<SourceClass, string> = { PROVIDER_REPORTED: 'var(--series-1)', OBSERVED: 'var(--series-2)', MODEL_INFERRED: 'var(--series-3)' };
const fmt = (n: number | null | undefined) => (n === null || n === undefined ? '—' : n.toLocaleString());

export function DemandText({ d }: { d: Demand | null }) {
  if (!d) return <span className="text-ink-muted">—</span>;
  const unit = d.demand_metric === 'impressions_28d' ? 'impressions / 28 days on your site' : d.demand_metric === 'monthly_search_volume' ? 'searches / month (estimate)' : '';
  return (
    <span className="text-[12px]">
      <span className="font-medium">{DEMAND_LABEL[d.demand_class]}</span>
      {d.demand_value !== null && <span className="block tabular-nums">{fmt(d.demand_value)} <span className="text-[11px] text-ink-muted">{unit}</span></span>}
      {d.signals.some((s) => s.class === 'OBSERVED') && <span className="block text-[11px] text-ink-muted">seen in Google search features</span>}
    </span>
  );
}
export function VisText({ v }: { v: Visibility | null }) {
  if (!v || v.status === 'NOT_MEASURED') return <span className="text-[12px] text-ink-muted">not measured</span>;
  return <span className="text-[12px]">{v.brand_rate}% <span className="text-[11px] text-ink-muted">of {v.answers} answers</span></span>;
}

function useParentPicker(pid: string, focus: string | null, goTo: JViewProps['goTo'], view: Parameters<JViewProps['goTo']>[0]) {
  const q = useParents(pid);
  const parents = q.data?.parents ?? [];
  const current = focus ?? parents.find((p) => p.children > 0)?.parent_text ?? parents[0]?.parent_text ?? null;
  const picker = (
    <select aria-label="Parent question" className={`${sel} max-w-md`} value={current ?? ''} onChange={(e) => goTo(view, e.target.value)}>
      {parents.map((p) => <option key={p.parent_key} value={p.parent_text}>{p.parent_text} ({p.children})</option>)}
    </select>
  );
  return { q, parents, current, picker };
}

// ------------------------------------------------------------------------------ graph
export function FanoutGraphView({ pid, focus, goTo }: JViewProps) {
  const { q, current, picker } = useParentPicker(pid, focus, goTo, 'graph');
  const g = useGraph(pid, current);
  const kids = g.data?.children ?? [];
  const row = 26;
  const h = Math.max(120, kids.length * row + 40);
  if (!q.data) return <Loading q={q} />;
  if (!current) return <Card><Empty>No questions yet. Track prompts or create a conversation first.</Empty></Card>;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">{picker}<button type="button" className={link} onClick={() => goTo('explorer', current)}>Open as table</button></div>
      <div className="flex flex-wrap gap-4 text-[11px] text-ink-secondary" aria-label="Legend">
        {SOURCE_CLASSES.map((c) => (
          <span key={c} className="inline-flex items-center gap-1">
            <svg width="28" height="8" aria-hidden><line x1="0" y1="4" x2="28" y2="4" stroke={CLASS_COLOR[c]} strokeWidth="2" strokeDasharray={c === 'MODEL_INFERRED' ? '4 3' : undefined} /></svg>
            <ClassBadge c={c} />
          </span>
        ))}
      </div>
      {!g.data ? <Loading q={g} /> : !kids.length ? <Card><Empty>No fanout for this question yet. Collect search data or run an expansion in the Parent/Child Explorer.</Empty></Card> : (
        <Card>
          <svg role="img" aria-label={`Query fanout of “${current}”: ${kids.length} related queries`} viewBox={`0 0 900 ${h}`} className="w-full" style={{ maxHeight: 900 }}>
            <circle cx="24" cy={h / 2} r="7" fill="var(--text-primary)" />
            <text x="24" y={h / 2 - 14} fontSize="12" fill="var(--text-primary)" fontWeight="600">{current.length > 46 ? `${current.slice(0, 45)}…` : current}</text>
            {kids.map((k: Child, i) => {
              const y = 20 + i * row + row / 2;
              const c = k.primary_class;
              return (
                <g key={k.query_key}>
                  <path d={`M 31 ${h / 2} C 200 ${h / 2}, 200 ${y}, 370 ${y}`} fill="none" stroke={CLASS_COLOR[c]} strokeWidth="2"
                    strokeDasharray={c === 'MODEL_INFERRED' ? '4 3' : undefined} opacity="0.85" />
                  <g>
                    <title>{`${k.query_text}\nSources: ${k.sources.map((s) => `${s.label}${s.engine_key ? ` (${s.engine_key})` : ''}`).join('; ')}\nDemand: ${DEMAND_LABEL[k.demand.demand_class]}${k.demand.demand_value !== null ? ` ${k.demand.demand_value}` : ''}\nYour visibility: ${k.visibility.status === 'MEASURED' ? `${k.visibility.brand_rate}% of ${k.visibility.answers} answers` : 'not measured'}`}</title>
                    <circle cx="376" cy={y} r="5" fill={c === 'MODEL_INFERRED' ? 'var(--bg-surface)' : CLASS_COLOR[c]} stroke={CLASS_COLOR[c]} strokeWidth="2" />
                    <text x="388" y={y + 4} fontSize="12" fill="var(--text-primary)" fontStyle={c === 'MODEL_INFERRED' ? 'italic' : undefined}>{k.query_text.length > 58 ? `${k.query_text.slice(0, 57)}…` : k.query_text}</text>
                    <text x="760" y={y + 4} fontSize="11" fill="var(--text-secondary)">{k.visibility.status === 'MEASURED' ? `you ${k.visibility.brand_rate}%` : 'not measured'}</text>
                  </g>
                </g>
              );
            })}
          </svg>
          <p className="mt-2 text-[11px] text-ink-muted">Each line is coloured and labelled by its strongest source; inferred queries are dashed and italic. An inferred query is not a recorded search. Hover a query for its sources, demand and your visibility.</p>
        </Card>
      )}
    </div>
  );
}

// ------------------------------------------------------------------------------ parent / child explorer
export function ParentChildView({ pid, focus, goTo }: JViewProps) {
  const { q, parents, current } = useParentPicker(pid, focus, goTo, 'explorer');
  const g = useGraph(pid, current);
  const meta = useMeta(pid);
  const collect = useJMutation<{ parent_text: string; sources: string[] }, { results: Record<string, { status: string; reason: string | null; added: number }> }>(pid, 'post', () => '/fanout/collect');
  const track = useJMutation<{ query_text: string }>(pid, 'post', () => '/fanout/track');
  const [cls, setCls] = useState<SourceClass | ''>('');
  if (!q.data) return <Loading q={q} />;
  const parent: Parent | undefined = parents.find((p) => p.parent_text === current);
  const kids = (g.data?.children ?? []).filter((k) => !cls || k.source_classes.includes(cls));
  return (
    <div className="grid gap-4 lg:grid-cols-[300px_1fr]">
      <Card title={`Parent questions (${parents.length})`}>
        <ul className="max-h-[560px] space-y-1 overflow-auto text-[12px]">
          {parents.map((p) => (
            <li key={p.parent_key}>
              <button type="button" onClick={() => goTo('explorer', p.parent_text)} aria-current={p.parent_text === current ? 'true' : undefined}
                className={`w-full rounded-control px-2 py-1 text-left hover:bg-elevated ${p.parent_text === current ? 'bg-elevated font-medium' : ''}`}>
                {p.parent_text}
                <span className="block text-[11px] text-ink-muted">{p.origin.replace(/_/g, ' ')} · {p.children} children{Object.entries(p.by_class).map(([k, v]) => ` · ${v} ${k.toLowerCase().replace('_', ' ')}`).join('')}</span>
              </button>
            </li>
          ))}
        </ul>
        {!parents.length && <Empty>No questions yet.</Empty>}
      </Card>
      <div className="space-y-3">
        {current && (
          <Card title={current} actions={
            <div className="flex flex-wrap gap-1">
              <button type="button" className={btn} disabled={collect.isPending} title="Paid DataForSEO calls (People also ask, related searches, Autocomplete)"
                onClick={() => collect.mutate({ parent_text: current, sources: ['search'] })}>Collect Google data</button>
              <button type="button" className={btn} disabled={collect.isPending} onClick={() => collect.mutate({ parent_text: current, sources: ['search_console'] })}>From Search Console</button>
              <button type="button" className={btn} disabled={collect.isPending} onClick={() => collect.mutate({ parent_text: current, sources: ['expansion'] })}>AI expansion (inferred)</button>
            </div>}>
            {collect.data && <p role="status" className="mb-2 text-[12px]">{Object.entries(collect.data.results).map(([k, r]) => `${k.replace('_', ' ')}: ${r.added} added${r.reason ? ` (${r.reason})` : ''}`).join(' · ')}</p>}
            <MutationError error={collect.error ?? track.error} />
            {parent && Object.keys(parent.collections).length > 0 && (
              <p className="mb-2 text-[11px] text-ink-muted">Collected: {Object.entries(parent.collections).map(([k, c]) => `${k.replace('_', ' ')} ${c.status.toLowerCase()} ${relativeTime(c.collected_at)}`).join(' · ')}</p>
            )}
            <div className="mb-2 flex items-center gap-2">
              <select aria-label="Source class" className={sel} value={cls} onChange={(e) => setCls(e.target.value as SourceClass | '')}>
                <option value="">All sources</option>{SOURCE_CLASSES.map((c) => <option key={c} value={c}>{meta.data?.source_classes[c] ?? c}</option>)}
              </select>
              {g.data && <span className="text-[12px] text-ink-secondary">parent demand: <DemandText d={g.data.parent.demand} /></span>}
            </div>
            {!g.data ? <Loading q={g} /> : !kids.length ? <Empty>No child queries{cls ? ' from this source' : ''}.</Empty> : (
              <table className="w-full text-[12px]">
                <thead><tr><Th>Child query</Th><Th>Sources</Th><Th>Intent</Th><Th>Demand</Th><Th>Your visibility</Th><Th>Your page</Th><Th /></tr></thead>
                <tbody>{kids.map((k) => (
                  <tr key={k.query_key} className="border-t border-line-subtle">
                    <Td className={k.primary_class === 'MODEL_INFERRED' ? 'italic' : ''}>{k.query_text}<span className="block text-[11px] not-italic text-ink-muted">first seen {relativeTime(k.first_seen)}</span></Td>
                    <Td><div className="flex flex-wrap gap-1">{k.source_classes.map((c) => <ClassBadge key={c} c={c} />)}</div>
                      <span className="block text-[11px] text-ink-muted">{k.sources.map((s) => `${s.label}${s.engine_key ? ` · ${s.engine_key.replace(/_/g, ' ')}` : ''}`).join('; ')}</span></Td>
                    <Td>{meta.data?.intents[k.intent] ?? k.intent}{Object.keys(k.facets).length ? <span className="block text-[11px] text-ink-muted">{Object.keys(k.facets).join(', ')}</span> : null}</Td>
                    <Td><DemandText d={k.demand} /></Td><Td><VisText v={k.visibility} /></Td>
                    <Td>{k.owned_page ? <a className={link} href={k.owned_page.url} target="_blank" rel="noreferrer noopener">{k.owned_page.title || k.owned_page.url}</a> : <span className="text-ink-muted">none found</span>}</Td>
                    <Td>{k.visibility.status === 'NOT_MEASURED' && <button type="button" className={btn} disabled={track.isPending} onClick={() => track.mutate({ query_text: k.query_text })}>Track</button>}</Td>
                  </tr>
                ))}</tbody>
              </table>
            )}
          </Card>
        )}
      </div>
    </div>
  );
}

// ------------------------------------------------------------------------------ demand explorer
export function DemandExplorerView({ pid }: JViewProps) {
  const q = useDemand(pid);
  const refresh = useJMutation<Record<string, never>, { status: string; reason: string | null; requested: number; found: number; already_stored: number }>(pid, 'post', () => '/demand/refresh');
  const [cls, setCls] = useState<DemandClass | ''>('');
  const [src, setSrc] = useState<SourceClass | ''>('');
  const rows = useMemo(() => (q.data?.questions ?? [])
    .filter((x) => (!cls || x.demand.demand_class === cls) && (!src || x.source_classes.includes(src)))
    .sort((a, b) => (b.demand.demand_value ?? -1) - (a.demand.demand_value ?? -1)), [q.data, cls, src]);
  if (!q.data) return <Loading q={q} />;
  const d = q.data;
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        {(Object.keys(DEMAND_LABEL) as DemandClass[]).map((c) => <Tile key={c} label={DEMAND_LABEL[c]} value={d.by_class[c] ?? 0} sub={d.classes[c]} />)}
      </div>
      <p className="text-[11px] text-ink-muted">Figures are shown per class and never added together. No figure here is AI conversation volume: no AI provider publishes it.</p>
      <Card title={`Questions (${rows.length})`} actions={
        <div className="flex flex-wrap items-center gap-2">
          <select aria-label="Demand class" className={sel} value={cls} onChange={(e) => setCls(e.target.value as DemandClass | '')}><option value="">All demand classes</option>{(Object.keys(DEMAND_LABEL) as DemandClass[]).map((c) => <option key={c} value={c}>{DEMAND_LABEL[c]}</option>)}</select>
          <select aria-label="Question source" className={sel} value={src} onChange={(e) => setSrc(e.target.value as SourceClass | '')}><option value="">All question sources</option>{SOURCE_CLASSES.map((c) => <option key={c} value={c}>{c.toLowerCase().replace('_', ' ')}</option>)}</select>
          <button type="button" className={primary} disabled={refresh.isPending} title="Paid DataForSEO lookup for questions without a stored estimate"
            onClick={() => { if (window.confirm('Look up search volumes for questions without one? This uses DataForSEO credits.')) refresh.mutate({}); }}>Fetch search volumes</button>
        </div>}>
        {refresh.data && <p role="status" className="mb-2 text-[12px]">{refresh.data.status === 'ESTIMATED' ? `Looked up ${refresh.data.requested} questions; ${refresh.data.found} had data (${refresh.data.already_stored} were already stored).` : refresh.data.reason}</p>}
        <MutationError error={refresh.error} />
        {!rows.length ? <Empty>No questions match.</Empty> : (
          <table className="w-full text-[12px]">
            <thead><tr><Th>Question</Th><Th>Where it came from</Th><Th>Demand</Th><Th>All signals</Th><Th>Your visibility</Th></tr></thead>
            <tbody>{rows.slice(0, 300).map((x) => (
              <tr key={x.query_key} className="border-t border-line-subtle">
                <Td>{x.query_text}{x.demand.note && <span className="block text-[11px] text-ink-muted">{x.demand.note}</span>}</Td>
                <Td>{x.origin === 'fanout' ? <div className="flex flex-wrap gap-1">{x.source_classes.map((c) => <ClassBadge key={c} c={c} />)}</div> : x.origin.replace(/_/g, ' ')}</Td>
                <Td><DemandText d={x.demand} /></Td>
                <Td><ul className="text-[11px] text-ink-secondary">{x.demand.signals.map((s, i) => <li key={i}>{s.source.replace(/_/g, ' ')}: {s.value ?? s.metric}</li>)}</ul></Td>
                <Td><VisText v={x.visibility} /></Td>
              </tr>
            ))}</tbody>
          </table>
        )}
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------ competitor fanout comparison
export function CompetitorFanoutView({ pid, focus, goTo }: JViewProps) {
  const { q, current, picker } = useParentPicker(pid, focus, goTo, 'competitors');
  const c = useCompetitorFanout(pid, current);
  const track = useJMutation<{ query_text: string }>(pid, 'post', () => '/fanout/track');
  if (!q.data) return <Loading q={q} />;
  return (
    <div className="space-y-3">
      {picker}
      {!c.data ? (current ? <Loading q={c} /> : <Card><Empty>No questions yet.</Empty></Card>) : (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <Tile label="You present in" value={c.data.brand.questions_present} sub={`of ${c.data.measured} measured questions`} />
            {c.data.competitors.map((x) => <Tile key={x.hostname} label={x.name} value={x.questions_present} sub={`${x.questions_dominated} dominated`} />)}
          </div>
          <Card title="Parent and sub-questions: who AI engines name">
            <table className="w-full text-[12px]">
              <thead><tr><Th>Question</Th><Th>You</Th>{c.data.competitors.map((x) => <Th key={x.hostname}>{x.name}</Th>)}<Th /></tr></thead>
              <tbody>{c.data.rows.map((r) => (
                <tr key={r.query_key} className="border-t border-line-subtle">
                  <Td className={r.is_parent ? 'font-medium' : ''}>{r.query_text}{r.dominated_by && <span className="block text-[11px] text-severity-high">dominated by {c.data!.competitors.find((x) => x.hostname === r.dominated_by)?.name}</span>}</Td>
                  <Td>{r.visibility_status === 'MEASURED' ? `${r.brand_rate}%` : <span className="text-ink-muted">not measured</span>}</Td>
                  {c.data!.competitors.map((x) => <Td key={x.hostname}>{r.competitor_rates[x.hostname] === null || r.competitor_rates[x.hostname] === undefined ? <span className="text-ink-muted">—</span> : `${r.competitor_rates[x.hostname]}%`}</Td>)}
                  <Td>{r.visibility_status !== 'MEASURED' && <button type="button" className={btn} disabled={track.isPending} onClick={() => track.mutate({ query_text: r.query_text })}>Track</button>}</Td>
                </tr>
              ))}</tbody>
            </table>
            <p className="mt-2 text-[11px] text-ink-muted">Percentages are the share of AI answers to that exact question naming each company. {c.data.unmeasured} questions have not been asked to any engine yet: track them to measure.</p>
            <MutationError error={track.error} />
          </Card>
        </>
      )}
    </div>
  );
}

// ------------------------------------------------------------------------------ topic opportunity map
const OPP_STATUSES = ['open', 'planned', 'done', 'dismissed'];

export function TopicMapView({ pid }: JViewProps) {
  const t = useTopics(pid);
  const o = useOpportunities(pid);
  const setStatus = useJMutation<{ key: string; status: string }>(pid, 'put', () => '/opportunities/status');
  const studio = useJMutation<{ key: string }>(pid, 'post', () => '/opportunities/send-to-studio');
  const [type, setType] = useState('');
  const [show, setShow] = useState<'open' | 'all'>('open');
  if (!t.data || !o.data) return <Loading q={!t.data ? t : o} />;
  const opps = o.data.opportunities.filter((x) => (!type || x.type === type) && (show === 'all' || x.status === 'open'));
  return (
    <div className="space-y-4">
      {t.data.pages.status !== 'MEASURED' && <p className="rounded-control bg-elevated px-3 py-2 text-[12px]">{t.data.pages.reason} Page coverage is not shown until then.</p>}
      <Card title="Topics">
        {!t.data.topics.length ? <Empty>No questions yet.</Empty> : (
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            {t.data.topics.map((x) => (
              <div key={x.topic} className="rounded-card border border-line-subtle p-3 text-[12px]">
                <div className="flex items-baseline justify-between gap-2"><span className="text-[13px] font-semibold">{x.topic}</span><span className="text-ink-muted">{x.questions} questions</span></div>
                <dl className="mt-2 grid grid-cols-2 gap-x-2 gap-y-1">
                  <dt className="text-ink-muted">Demand</dt><dd>{x.demand.MEASURED ? `${fmt(x.demand.MEASURED.total)} measured impr.` : x.demand.ESTIMATED ? `${fmt(x.demand.ESTIMATED.total)} est. searches/mo` : 'not measured'}{x.demand.MEASURED && x.demand.ESTIMATED ? <span className="block">{fmt(x.demand.ESTIMATED.total)} est. searches/mo</span> : null}</dd>
                  <dt className="text-ink-muted">You in AI answers</dt><dd>{x.visibility.brand_rate === null ? 'not measured' : `${x.visibility.brand_rate}% of ${x.visibility.answers}`}</dd>
                  <dt className="text-ink-muted">Your pages cover</dt><dd>{t.data.pages.status === 'MEASURED' ? `${x.owned_coverage}%` : '—'}</dd>
                  <dt className="text-ink-muted">Open opportunities</dt><dd>{x.open_opportunities}</dd>
                </dl>
                <p className="mt-2 text-[11px] text-ink-muted">{x.examples.slice(0, 3).join(' · ')}</p>
              </div>
            ))}
          </div>
        )}
        <p className="mt-2 text-[11px] text-ink-muted">{t.data.note}</p>
      </Card>
      <Card title={`Opportunities (${opps.length})`} actions={
        <div className="flex gap-2">
          <select aria-label="Opportunity type" className={sel} value={type} onChange={(e) => setType(e.target.value)}><option value="">All types</option>{Object.entries(o.data.types).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
          <select aria-label="Show" className={sel} value={show} onChange={(e) => setShow(e.target.value as 'open' | 'all')}><option value="open">Open</option><option value="all">All</option></select>
        </div>}>
        {!opps.length ? <Empty>No opportunities match.</Empty> : (
          <table className="w-full text-[12px]">
            <thead><tr><Th>Opportunity</Th><Th>Evidence</Th><Th>Demand</Th><Th>Next step</Th><Th>Status</Th></tr></thead>
            <tbody>{opps.map((x) => (
              <tr key={x.key} className="border-t border-line-subtle">
                <Td><span className="font-medium">{x.label}</span><span className="block">{x.question ?? x.topic}</span></Td>
                <Td>{x.detail}{x.uncovered && <span className="block text-[11px] text-ink-muted">uncovered: {x.uncovered.slice(0, 4).join('; ')}</span>}</Td>
                <Td><DemandText d={x.demand} /></Td>
                <Td>{x.action}<div className="mt-1">{x.content_item_id ? <span className="text-[11px] text-ink-muted">in Content Studio</span>
                  : <button type="button" className={btn} disabled={studio.isPending} onClick={() => studio.mutate({ key: x.key })}>Send to Content Studio</button>}</div></Td>
                <Td><select aria-label={`Status of ${x.label}`} className={sel} value={x.status} disabled={setStatus.isPending} onChange={(e) => setStatus.mutate({ key: x.key, status: e.target.value })}>{OPP_STATUSES.map((s) => <option key={s} value={s}>{s}</option>)}</select></Td>
              </tr>
            ))}</tbody>
          </table>
        )}
        <MutationError error={studio.error ?? setStatus.error} />
      </Card>
    </div>
  );
}

import { useState, type ReactNode } from 'react';
import { PolarAngleAxis, PolarGrid, PolarRadiusAxis, Radar, RadarChart, ResponsiveContainer, Tooltip, Legend } from 'recharts';
import { X } from 'lucide-react';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { relativeTime } from '@/components/measurement/types';
import { cn } from '@/lib/cn';
import type { ViewProps } from '../AiVisibilityPage';
import {
  useAivMutation, useCompetitorPerception, useEnginePerception, useNarratives, usePerceptionDashboard,
  usePerceptionEvidence, usePerceptionHeatmap, usePerceptionMeta, usePerceptionTrends, useRecurringObjections,
  type Claim, type ClaimEvidence, type EvidenceQuery, type NarrativeAlert, type PerceptionCell, type PerceptionLabel,
  type PerceptionStats,
} from '../api';
import { Card, MetricTile, PercentLines, colorFor, locationLabel } from '../components';

// ------------------------------------------------------------------------------ shared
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
function Empty({ children }: { children: ReactNode }) {
  return <p className="text-[12px] text-ink-muted">{children}</p>;
}
const sel = 'rounded-control border border-line-subtle bg-surface px-2 py-1 text-[12px]';
const btn = 'rounded-control border border-line-subtle bg-surface px-2 py-0.5 text-[11px] hover:bg-elevated disabled:opacity-50';
const link = 'text-accent hover:underline';

const LABEL_TEXT: Record<PerceptionLabel, string> = { positive: 'Positive', negative: 'Negative', neutral: 'Neutral', mixed: 'Mixed', uncertain: 'Uncertain' };
const TAG_TEXT: Record<string, string> = {
  pricing_criticism: 'pricing criticism', support_complaint: 'support complaint', trust_concern: 'trust concern',
  trust_alarm: 'trust alarm', outdated_cue: 'possibly outdated', possible_inaccuracy: 'factual claim to check',
};

/** Diverging fill: blue above 50, orange below, neutral at 50. Text always carries the value. */
export function scoreFill(v: number | null): string | undefined {
  if (v === null) return undefined;
  const d = Math.abs(v - 50) / 50;
  if (d < 0.1) return 'var(--bg-elevated)';
  const hue = v > 50 ? 'var(--series-1)' : 'var(--series-2)';
  return `color-mix(in srgb, ${hue} ${Math.round(12 + d * 38)}%, var(--bg-surface))`;
}

function ScoreText({ s, onOpen }: { s: Pick<PerceptionStats, 'value' | 'band' | 'n' | 'uncertain' | 'low_sample' | 'claim_ids'>; onOpen?: () => void }) {
  const body = s.value === null
    ? <span className="text-ink-muted">{s.uncertain ? `${s.uncertain} uncertain` : 'not measured'}</span>
    : <><span className="font-medium text-ink-primary">{s.value}</span> <span className="text-[11px] text-ink-secondary">{s.band?.label}</span>
      <span className="block text-[11px] text-ink-muted">n={s.n}{s.uncertain ? ` · ${s.uncertain} uncertain` : ''}{s.low_sample ? ' · low sample' : ''}</span></>;
  if (!onOpen || !s.claim_ids.length) return <span>{body}</span>;
  return <button type="button" className="text-left hover:underline" onClick={onOpen} title="Show the passages behind this score">{body}</button>;
}

function Distribution({ d }: { d: Record<PerceptionLabel, number> }) {
  return (
    <span className="text-[11px] text-ink-secondary">
      {(Object.keys(LABEL_TEXT) as PerceptionLabel[]).filter((k) => d[k]).map((k) => `${d[k]} ${k}`).join(' · ') || '—'}
    </span>
  );
}

function PassageLine({ c, onOpenAnswer }: { c: ClaimEvidence; onOpenAnswer?: (id: string) => void }) {
  return (
    <li className="border-b border-line-subtle py-1.5 text-[12px] last:border-0">
      <q className="italic">{c.passage}</q>
      <div className="mt-0.5 text-[11px] text-ink-muted">
        {c.entity_name} · {c.attribute.replace(/_/g, ' ')} · {LABEL_TEXT[c.sentiment]}{c.score !== null ? ` ${c.score}` : ''}
        {c.uncertain_reason ? ` (${c.uncertain_reason})` : ''} · {c.engine_key} · {relativeTime(c.observed_at)}
        {onOpenAnswer && <> · <button type="button" className={link} onClick={() => onOpenAnswer(c.observation_id)}>Full answer</button></>}
      </div>
    </li>
  );
}

// ------------------------------------------------------------------------------ evidence list (viewer, panel, drawer)
function ReviewControl({ pid, c }: { pid: string; c: Claim }) {
  const [open, setOpen] = useState(false);
  const [label, setLabel] = useState<PerceptionLabel>(c.sentiment);
  const [score, setScore] = useState(c.score === null ? '' : String(c.score));
  const [note, setNote] = useState('');
  const save = useAivMutation<{ id: string }, Claim>(pid, 'put', (b) => `/perception/claims/${encodeURIComponent(b.id)}/review`,
    () => ({ sentiment: label, score: label === 'uncertain' || score === '' ? null : Number(score), note }));
  const clear = useAivMutation<{ id: string }, Claim>(pid, 'delete', (b) => `/perception/claims/${encodeURIComponent(b.id)}/review`);
  if (!open) {
    return (
      <span className="text-[11px]">
        <button type="button" className={link} onClick={() => setOpen(true)}>Correct</button>
        {c.review && <> · <button type="button" className={link} onClick={() => clear.mutate({ id: c.claim_id })}>Restore original</button></>}
      </span>
    );
  }
  return (
    <form className="mt-1 flex flex-wrap items-center gap-2 text-[11px]" onSubmit={(e) => { e.preventDefault(); save.mutate({ id: c.claim_id }, { onSuccess: () => setOpen(false) }); }}>
      <select aria-label="Corrected sentiment" className={sel} value={label} onChange={(e) => setLabel(e.target.value as PerceptionLabel)}>
        {(Object.keys(LABEL_TEXT) as PerceptionLabel[]).map((k) => <option key={k} value={k}>{LABEL_TEXT[k]}</option>)}
      </select>
      {label !== 'uncertain' && <input aria-label="Corrected score" type="number" min={0} max={100} placeholder="score" value={score} onChange={(e) => setScore(e.target.value)} className={cn(sel, 'w-20')} />}
      <input aria-label="Reason" placeholder="Reason (optional)" value={note} onChange={(e) => setNote(e.target.value)} className={cn(sel, 'w-48')} />
      <button type="submit" className={btn} disabled={save.isPending}>Save</button>
      <button type="button" className={btn} onClick={() => setOpen(false)}>Cancel</button>
      {save.error && <span className="text-status-failed">{String((save.error as Error).message)}</span>}
    </form>
  );
}

export function ClaimList({ pid, filters, query, openEvidence, emptyText = 'No passages match.' }: {
  pid: string; filters: ViewProps['filters']; query: EvidenceQuery; openEvidence?: (id: string) => void; emptyText?: string;
}) {
  const [offset, setOffset] = useState(0);
  const q = usePerceptionEvidence(pid, filters, { ...query, offset });
  if (!q.data) return <Loading q={q} />;
  const claims = q.data.claims ?? [];
  const { total = 0, limit = 50 } = q.data;
  if (!claims.length) return <Empty>{emptyText}</Empty>;
  return (
    <div>
      <ul>
        {claims.map((c) => (
          <li key={c.claim_id} className="border-b border-line-subtle py-2 text-[12px] last:border-0">
            <div className="flex flex-wrap items-baseline gap-x-2">
              <strong>{c.entity_name}</strong>
              <span>{c.attribute_label}</span>
              <span className={cn('font-medium', c.sentiment === 'uncertain' && 'text-ink-muted')}>{LABEL_TEXT[c.sentiment]}{c.score !== null && ` ${c.score}`}</span>
              {c.band && <span className="text-[11px] text-ink-secondary">{c.band.label}</span>}
              <span className="text-[11px] text-ink-muted">confidence {Math.round(c.confidence * 100)}%</span>
              {c.review && <span className="text-[11px] text-ink-muted">corrected by a reviewer (was {c.original.sentiment}{c.original.score !== null ? ` ${c.original.score}` : ''})</span>}
            </div>
            {c.context ? (
              <p className="mt-1 rounded-control bg-elevated p-2 leading-relaxed">
                <span className="text-ink-muted">{c.context.before.length >= 200 ? '…' : ''}{c.context.before}</span>
                <mark className="rounded-sm bg-[color-mix(in_srgb,var(--series-1)_22%,transparent)] px-0.5 text-ink-primary">{c.context.passage}</mark>
                <span className="text-ink-muted">{c.context.after}{c.context.after.length >= 200 ? '…' : ''}</span>
              </p>
            ) : <p className="mt-1 italic">“{c.passage}” <span className="text-[11px] text-status-failed">(the stored answer no longer matches this passage)</span></p>}
            <div className="mt-1 text-[11px] text-ink-muted">
              {c.uncertain_reason && <span className="mr-2">Uncertain: {c.uncertain_reason}{c.lexical_lean ? ` (word list leaned ${c.lexical_lean})` : ''}.</span>}
              {(c.cues.positive?.length || c.cues.negative?.length) ? <span className="mr-2">Cues: {[...(c.cues.positive ?? []).map((x) => `+${x}`), ...(c.cues.negative ?? []).map((x) => `−${x}`)].join(', ')}.</span> : null}
              {c.inherited && <span className="mr-2">Attributed from the surrounding sentence.</span>}
              {c.reported_by_users && <span className="mr-2">Reported as what users say.</span>}
              {c.tags.length > 0 && <span className="mr-2">Flags: {c.tags.map((t) => TAG_TEXT[t] ?? t).join(', ')}.</span>}
            </div>
            <div className="mt-0.5 text-[11px] text-ink-secondary">
              {c.engine_key} · {locationLabel(c.location_key)} · {new Date(c.observed_at).toLocaleString()}{c.prompt_text && <> · “{c.prompt_text}”</>}
              {openEvidence && <> · <button type="button" className={link} onClick={() => openEvidence(c.observation_id)}>Full answer</button></>}
              {' · '}<ReviewControl pid={pid} c={c} />
            </div>
          </li>
        ))}
      </ul>
      {total > limit && (
        <div className="mt-2 flex items-center gap-2 text-[11px]">
          <button type="button" className={btn} disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - limit))}>Previous</button>
          <span>{offset + 1}–{Math.min(offset + limit, total)} of {total}</span>
          <button type="button" className={btn} disabled={offset + limit >= total} onClick={() => setOffset(offset + limit)}>Next</button>
        </div>
      )}
    </div>
  );
}

interface PanelState { title: string; claim_ids: string[] }
function PassagesPanel({ pid, filters, state, onClose, openEvidence }: { pid: string; filters: ViewProps['filters']; state: PanelState | null; onClose: () => void; openEvidence: (id: string) => void }) {
  if (!state) return null;
  return (
    <div role="dialog" aria-label={`Passages: ${state.title}`} className="fixed inset-y-0 right-0 z-40 w-full max-w-xl overflow-y-auto border-l border-line-subtle bg-surface p-4 shadow-drawer">
      <div className="mb-2 flex items-center justify-between">
        <h2 className="text-[14px] font-semibold">Passages behind: {state.title}</h2>
        <button type="button" aria-label="Close passages" className={btn} onClick={onClose}><X className="h-3.5 w-3.5" /></button>
      </div>
      <ClaimList pid={pid} filters={filters} query={{ claim_ids: state.claim_ids }} openEvidence={openEvidence} />
    </div>
  );
}

function usePanel() {
  const [panel, setPanel] = useState<PanelState | null>(null);
  return { panel, open: (title: string, ids: string[]) => setPanel({ title, claim_ids: ids }), close: () => setPanel(null) };
}

// ------------------------------------------------------------------------------ 1. dashboard
export function PerceptionDashboardView({ pid, filters, openEvidence, goTo }: ViewProps) {
  const q = usePerceptionDashboard(pid, filters);
  const meta = usePerceptionMeta(pid);
  const p = usePanel();
  if (!q.data) return <Loading q={q} />;
  const d = q.data;
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        <MetricTile label="Brand perception" sub="0–100, from answer passages">
          <ScoreText s={d.overall} onOpen={() => p.open('Brand perception', d.overall.claim_ids)} />
        </MetricTile>
        <MetricTile label="Change" sub="vs previous period">{d.delta === null ? <span className="text-ink-muted">not comparable</span> : `${d.delta > 0 ? '+' : ''}${d.delta}`}</MetricTile>
        <MetricTile label="Passages" sub={`${d.coverage.answers_with_brand_passages} of ${d.coverage.valid_answers} answers`}>{d.overall.passages}</MetricTile>
        <MetricTile label="Labels"><Distribution d={d.overall.distribution} /></MetricTile>
        <MetricTile label="Open narrative alerts">
          <button type="button" className={link} onClick={() => goTo('perc-alerts')}>{d.open_alerts}</button>
        </MetricTile>
      </div>
      {meta.data && <p className="text-[11px] text-ink-muted">{meta.data.bands.map((b, i) => `${b.min}–${i === 0 ? 100 : meta.data!.bands[i - 1]!.min - 1} ${b.label.toLowerCase()}`).join(' · ')}. {meta.data.bands_note} {meta.data.uncertain_note}</p>}
      <Card title="How AI describes your brand, by attribute">
        {d.attributes.some((a) => a.passages) ? (
          <div className="overflow-x-auto">
            <table className="w-full text-[12px]">
              <thead><tr className="border-b border-line-subtle"><Th>Attribute</Th><Th>Score</Th><Th>Previous</Th><Th>Labels</Th><Th>Answers</Th></tr></thead>
              <tbody>{d.attributes.filter((a) => a.passages).map((a) => (
                <tr key={a.attribute} className="border-b border-line-subtle">
                  <Td className="font-medium">{a.label}</Td>
                  <Td><ScoreText s={a} onOpen={() => p.open(a.label, a.claim_ids)} /></Td>
                  <Td>{a.previous ?? '—'}</Td><Td><Distribution d={a.distribution} /></Td><Td>{a.answers}</Td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        ) : <Empty>No attribute is described in this period's answers.</Empty>}
      </Card>
      <div className="grid gap-4 xl:grid-cols-3">
        <Card title="Most positive passages">{d.strongest_positive.length ? <ul>{d.strongest_positive.map((c) => <PassageLine key={c.claim_id} c={c} onOpenAnswer={openEvidence} />)}</ul> : <Empty>None.</Empty>}</Card>
        <Card title="Most negative passages">{d.strongest_negative.length ? <ul>{d.strongest_negative.map((c) => <PassageLine key={c.claim_id} c={c} onOpenAnswer={openEvidence} />)}</ul> : <Empty>None.</Empty>}</Card>
        <Card title="Left uncertain">{d.uncertain_examples.length ? <ul>{d.uncertain_examples.map((c) => <PassageLine key={c.claim_id} c={c} onOpenAnswer={openEvidence} />)}</ul> : <Empty>None.</Empty>}</Card>
      </div>
      <PassagesPanel pid={pid} filters={filters} state={p.panel} onClose={p.close} openEvidence={openEvidence} />
    </div>
  );
}

// ------------------------------------------------------------------------------ 2. trends
export function SentimentTrendsView({ pid, filters, openEvidence }: ViewProps) {
  const meta = usePerceptionMeta(pid);
  const [granularity, setGranularity] = useState('day');
  const [by, setBy] = useState('');
  const [entity, setEntity] = useState('brand');
  const [attribute, setAttribute] = useState('overall');
  const q = usePerceptionTrends(pid, filters, { granularity, by, entity, attribute });
  const p = usePanel();
  const order = (q.data?.series ?? []).map((s) => s.key);
  const names = Object.fromEntries((meta.data?.entities ?? []).map((e) => [e.entity, e.name]));
  const label = (k: string, l: string) => (by === 'entity' ? names[k] ?? k : by === 'location' ? locationLabel(k) : l);
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-2">
        <select aria-label="Compare" className={sel} value={by} onChange={(e) => setBy(e.target.value)}>
          <option value="">One line</option><option value="engine">By engine</option><option value="attribute">By attribute</option>
          <option value="location">By region</option><option value="entity">Brand vs competitors</option>
        </select>
        {by !== 'entity' && (
          <select aria-label="Brand" className={sel} value={entity} onChange={(e) => setEntity(e.target.value)}>
            {(meta.data?.entities ?? [{ entity: 'brand', name: 'Your brand' }]).map((e) => <option key={e.entity} value={e.entity}>{e.name}</option>)}
          </select>
        )}
        {by !== 'attribute' && (
          <select aria-label="Attribute" className={sel} value={attribute} onChange={(e) => setAttribute(e.target.value)}>
            {(meta.data?.attributes ?? [{ key: 'overall', label: 'Overall' }]).map((a) => <option key={a.key} value={a.key}>{a.label}</option>)}
          </select>
        )}
        <select aria-label="Granularity" className={sel} value={granularity} onChange={(e) => setGranularity(e.target.value)}>
          <option value="day">Daily</option><option value="week">Weekly</option><option value="month">Monthly</option>
        </select>
      </div>
      {!q.data ? <Loading q={q} /> : (
        <>
          <Card title="Perception score over time (0–100)">
            <PercentLines unit="" emptyText="No scored passages in this period." series={q.data.series.slice(0, 8).map((s) => ({
              key: s.key, label: label(s.key, s.label), color: colorFor(s.key, order),
              values: Object.fromEntries(s.points.map((pt) => [pt.bucket, pt.value])),
            }))} />
            {q.data.series.length > 8 && <p className="text-[11px] text-ink-muted">Showing the 8 series with the most passages.</p>}
          </Card>
          <Card title="Totals for the period">
            <table className="w-full text-[12px]">
              <thead><tr className="border-b border-line-subtle"><Th>Series</Th><Th>Score</Th><Th>Labels</Th><Th>Answers</Th></tr></thead>
              <tbody>{q.data.series.map((s) => (
                <tr key={s.key} className="border-b border-line-subtle">
                  <Td>{label(s.key, s.label)}</Td><Td><ScoreText s={s.total} onOpen={() => p.open(label(s.key, s.label), s.total.claim_ids)} /></Td>
                  <Td><Distribution d={s.total.distribution} /></Td><Td>{s.total.answers}</Td>
                </tr>
              ))}</tbody>
            </table>
          </Card>
        </>
      )}
      <PassagesPanel pid={pid} filters={filters} state={p.panel} onClose={p.close} openEvidence={openEvidence} />
    </div>
  );
}

// ------------------------------------------------------------------------------ 3. heatmap
function HeatCell({ c, onOpen }: { c: PerceptionCell; onOpen: () => void }) {
  return (
    <td className="border border-line-subtle p-0 text-center align-middle">
      {c.passages || c.uncertain ? (
        <button type="button" onClick={onOpen} className="block h-full w-full px-1 py-1.5 hover:outline hover:outline-1 hover:outline-[var(--text-primary)]"
          style={{ background: scoreFill(c.value) }} title={c.band ? `${c.value}: ${c.band.label}, n=${c.n}` : 'Only uncertain passages'}>
          <span className="block text-[12px] font-medium text-ink-primary">{c.value ?? '?'}</span>
          <span className="block text-[10px] text-ink-secondary">n={c.n}{c.uncertain ? ` +${c.uncertain}?` : ''}</span>
        </button>
      ) : <span className="text-[11px] text-ink-muted">—</span>}
    </td>
  );
}

export function AttributeHeatmapView({ pid, filters, openEvidence }: ViewProps) {
  const meta = usePerceptionMeta(pid);
  const [rows, setRows] = useState('entity');
  const [entity, setEntity] = useState('brand');
  const q = usePerceptionHeatmap(pid, filters, rows, entity);
  const p = usePanel();
  const rowLabel = (k: string, l: string) => (rows === 'location' ? locationLabel(k) : l);
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-2">
        <select aria-label="Rows" className={sel} value={rows} onChange={(e) => setRows(e.target.value)}>
          <option value="entity">Brand and competitors</option><option value="engine">Engines</option><option value="location">Regions</option>
        </select>
        {rows !== 'entity' && (
          <select aria-label="Brand" className={sel} value={entity} onChange={(e) => setEntity(e.target.value)}>
            {(meta.data?.entities ?? []).map((e) => <option key={e.entity} value={e.entity}>{e.name}</option>)}
          </select>
        )}
      </div>
      {!q.data ? <Loading q={q} /> : q.data.attributes.length ? (
        <Card title="Attribute heatmap">
          <div className="overflow-x-auto">
            <table className="border-collapse text-[12px]">
              <thead><tr><Th className="min-w-[140px]" />{q.data.attributes.map((a) => <Th key={a.key} className="min-w-[78px] px-1 text-center normal-case">{a.label}</Th>)}</tr></thead>
              <tbody>{q.data.rows.map((r) => (
                <tr key={r.key}>
                  <Td className="pr-2 font-medium">{rowLabel(r.key, r.label)}</Td>
                  {q.data!.attributes.map((a) => <HeatCell key={a.key} c={r.cells[a.key]!} onOpen={() => p.open(`${rowLabel(r.key, r.label)} · ${a.label}`, r.cells[a.key]!.claim_ids)} />)}
                </tr>
              ))}</tbody>
            </table>
          </div>
          <p className="mt-2 text-[11px] text-ink-muted">Each cell: mean score of scored passages (n), plus uncertain passages (?). Blue is above 50, orange below, grey around 50. Select a cell to read its passages.</p>
        </Card>
      ) : <Card><Empty>No attribute is described in this period's answers.</Empty></Card>}
      <PassagesPanel pid={pid} filters={filters} state={p.panel} onClose={p.close} openEvidence={openEvidence} />
    </div>
  );
}

// ------------------------------------------------------------------------------ 4. competitor perception
export function CompetitorPerceptionView({ pid, filters, openEvidence }: ViewProps) {
  const q = useCompetitorPerception(pid, filters);
  const p = usePanel();
  if (!q.data) return <Loading q={q} />;
  const { entities, rows } = q.data;
  const radarData = rows
    .filter((r) => entities.some((e) => r.cells[e.entity]?.value != null))
    .map((r) => {
      const point: Record<string, string | number> = { attribute: r.label };
      for (const e of entities) {
        const val = r.cells[e.entity]?.value;
        if (val != null) point[e.entity] = val;
      }
      return point;
    });
  return (
    <div className="space-y-4">
      {radarData.length >= 3 && (
        <Card title="Brand vs. competitor perception radar (0–100)">
          <div className="h-[320px] w-full">
            <ResponsiveContainer width="100%" height="100%">
              <RadarChart data={radarData}>
                <PolarGrid />
                <PolarAngleAxis dataKey="attribute" tick={{ fontSize: 11 }} />
                <PolarRadiusAxis angle={30} domain={[0, 100]} tick={{ fontSize: 10 }} />
                {entities.slice(0, 5).map((e, i) => (
                  <Radar
                    key={e.entity}
                    name={e.entity === 'brand' ? `${e.name} (you)` : e.name}
                    dataKey={e.entity}
                    stroke={colorFor(e.entity, entities.map((x) => x.entity))}
                    fill={colorFor(e.entity, entities.map((x) => x.entity))}
                    fillOpacity={i === 0 ? 0.25 : 0.1}
                  />
                ))}
                <Legend />
                <Tooltip />
              </RadarChart>
            </ResponsiveContainer>
          </div>
        </Card>
      )}
      <Card title="Your brand and competitors on the same attributes">
        {rows.length ? (
          <div className="overflow-x-auto">
            <table className="w-full text-[12px]">
              <thead><tr className="border-b border-line-subtle"><Th>Attribute</Th>{entities.map((e) => <Th key={e.entity}>{e.entity === 'brand' ? `${e.name} (you)` : e.name}</Th>)}</tr></thead>
              <tbody>{rows.map((r) => (
                <tr key={r.attribute} className="border-b border-line-subtle">
                  <Td className="font-medium">{r.label}</Td>
                  {entities.map((e) => {
                    const c = r.cells[e.entity]!;
                    const gap = r.gap_vs[e.entity];
                    return (
                      <Td key={e.entity}>
                        <ScoreText s={c} onOpen={() => p.open(`${e.name} · ${r.label}`, c.claim_ids)} />
                        {gap !== undefined && <span className="block text-[11px] text-ink-secondary">you {gap >= 0 ? `+${gap}` : gap} vs them</span>}
                      </Td>
                    );
                  })}
                </tr>
              ))}</tbody>
            </table>
          </div>
        ) : <Empty>No passages describe your brand or competitors in this period.</Empty>}
        <p className="mt-2 text-[11px] text-ink-muted">{q.data.note}</p>
      </Card>
      <PassagesPanel pid={pid} filters={filters} state={p.panel} onClose={p.close} openEvidence={openEvidence} />
    </div>
  );
}

// ------------------------------------------------------------------------------ 5. engine comparison
export function PerceptionEnginesView({ pid, filters, openEvidence }: ViewProps) {
  const meta = usePerceptionMeta(pid);
  const [entity, setEntity] = useState('brand');
  const q = useEnginePerception(pid, filters, entity);
  const p = usePanel();
  return (
    <div className="space-y-4">
      <select aria-label="Brand" className={sel} value={entity} onChange={(e) => setEntity(e.target.value)}>
        {(meta.data?.entities ?? [{ entity: 'brand', name: 'Your brand' }]).map((e) => <option key={e.entity} value={e.entity}>{e.name}</option>)}
      </select>
      {!q.data ? <Loading q={q} /> : q.data.engines.length ? (
        <Card title="How each engine describes the brand">
          <div className="overflow-x-auto">
            <table className="w-full text-[12px]">
              <thead><tr className="border-b border-line-subtle"><Th>Engine</Th><Th>Overall</Th><Th>Labels</Th><Th>Best described</Th><Th>Worst described</Th><Th>Answers</Th></tr></thead>
              <tbody>{q.data.engines.map((e) => (
                <tr key={e.engine_key} className="border-b border-line-subtle">
                  <Td className="font-medium">{e.engine_key}</Td>
                  <Td><ScoreText s={e.overall} onOpen={() => p.open(`${e.engine_key} · overall`, e.overall.claim_ids)} /></Td>
                  <Td><Distribution d={e.overall.distribution} /></Td>
                  <Td>{e.best_attributes.map((a) => <button key={a.attribute} type="button" className={cn(link, 'block')} onClick={() => p.open(`${e.engine_key} · ${a.label}`, a.claim_ids)}>{a.label} {a.value} (n={a.n})</button>)}{!e.best_attributes.length && '—'}</Td>
                  <Td>{e.worst_attributes.map((a) => <button key={a.attribute} type="button" className={cn(link, 'block')} onClick={() => p.open(`${e.engine_key} · ${a.label}`, a.claim_ids)}>{a.label} {a.value} (n={a.n})</button>)}{!e.worst_attributes.length && '—'}</Td>
                  <Td>{e.overall.answers} of {e.valid_answers}</Td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        </Card>
      ) : <Card><Empty>No observations yet.</Empty></Card>}
      <PassagesPanel pid={pid} filters={filters} state={p.panel} onClose={p.close} openEvidence={openEvidence} />
    </div>
  );
}

// ------------------------------------------------------------------------------ 6. narrative alerts
const SEVERITY_TEXT: Record<NarrativeAlert['severity'], string> = { critical: 'Critical', high: 'High', medium: 'Medium', info: 'Info' };

function RulesEditor({ pid, rules }: { pid: string; rules: { rule_id: string; kind: string; phrase: string; correct_fact: string }[] }) {
  const [kind, setKind] = useState('incorrect');
  const [phrase, setPhrase] = useState('');
  const [fact, setFact] = useState('');
  const add = useAivMutation<Record<string, string>>(pid, 'post', () => '/perception/rules');
  const del = useAivMutation<{ id: string }>(pid, 'delete', (b) => `/perception/rules/${b.id}`);
  return (
    <Card title="Narratives you want flagged">
      <p className="mb-2 text-[12px] text-ink-secondary">Phrases that are wrong (an old price, a service you don't offer) or outdated (a former name). Answers using them raise an alert.</p>
      <form className="flex flex-wrap items-center gap-2" onSubmit={(e) => { e.preventDefault(); add.mutate({ kind, phrase, correct_fact: fact }, { onSuccess: () => { setPhrase(''); setFact(''); } }); }}>
        <select aria-label="Rule kind" className={sel} value={kind} onChange={(e) => setKind(e.target.value)}><option value="incorrect">Incorrect</option><option value="outdated">Outdated</option></select>
        <input aria-label="Phrase" required minLength={3} maxLength={200} placeholder="Phrase, e.g. Acme Digital Labs" value={phrase} onChange={(e) => setPhrase(e.target.value)} className={cn(sel, 'w-64')} />
        <input aria-label="Correct fact" maxLength={500} placeholder="The correct fact (optional)" value={fact} onChange={(e) => setFact(e.target.value)} className={cn(sel, 'w-64')} />
        <button type="submit" className={btn} disabled={add.isPending}>Add</button>
      </form>
      {add.error && <p className="mt-1 text-[11px] text-status-failed">{String((add.error as Error).message)}</p>}
      {rules.length > 0 && (
        <ul className="mt-2 space-y-1 text-[12px]">{rules.map((r) => (
          <li key={r.rule_id}>{r.kind === 'incorrect' ? 'Incorrect' : 'Outdated'}: “{r.phrase}”{r.correct_fact && <span className="text-ink-muted"> (correct: {r.correct_fact})</span>}{' '}
            <button type="button" className={link} onClick={() => del.mutate({ id: r.rule_id })}>Remove</button></li>
        ))}</ul>
      )}
    </Card>
  );
}

export function NarrativeAlertsView({ pid, filters, openEvidence }: ViewProps) {
  const q = useNarratives(pid, filters);
  const setStatus = useAivMutation<{ key: string; status: string }>(pid, 'put', () => '/perception/narratives/status');
  const [showClosed, setShowClosed] = useState(false);
  const p = usePanel();
  if (!q.data) return <Loading q={q} />;
  const n = q.data;
  const shown = n.alerts.filter((a) => showClosed || a.status === 'open');
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-[12px] text-ink-secondary">{n.open} open alert(s). A description must recur in {n.thresholds.repeated_min_answers}+ answers to count as repeated; a competitor shift is {n.thresholds.competitor_shift_pts}+ points.
          {n.customer_pages_checked === null ? ' Run an audit of your site to check quoted prices against it.' : ` Prices checked against ${n.customer_pages_checked} crawled pages.`}</p>
        <label className="text-[12px]"><input type="checkbox" checked={showClosed} onChange={(e) => setShowClosed(e.target.checked)} /> Show acknowledged and dismissed</label>
      </div>
      {shown.length ? shown.map((a) => (
        <Card key={a.key} title={<span>{a.title} <span className="ml-1 text-[12px] font-normal text-ink-muted">{SEVERITY_TEXT[a.severity]}{a.status !== 'open' ? ` · ${a.status}` : ''}</span></span>}
          actions={<span className="flex gap-1">
            {a.status === 'open' ? <>
              <button type="button" className={btn} onClick={() => setStatus.mutate({ key: a.key, status: 'acknowledged' })}>Acknowledge</button>
              <button type="button" className={btn} onClick={() => setStatus.mutate({ key: a.key, status: 'dismissed' })}>Dismiss</button>
            </> : <button type="button" className={btn} onClick={() => setStatus.mutate({ key: a.key, status: 'open' })}>Reopen</button>}
          </span>}>
          <p className="text-[12px]">{a.detail}</p>
          <p className="mt-1 text-[11px] text-ink-muted">{a.answers} answer(s) · {a.engines.join(', ')} · {a.locations.map(locationLabel).join(', ')}{a.last_seen && ` · last seen ${relativeTime(a.last_seen)}`}{a.verification === 'needs_review' && ' · not verified by Dristik'}</p>
          <ul className="mt-1">{a.evidence.slice(0, 3).map((c) => <PassageLine key={c.claim_id} c={c} onOpenAnswer={openEvidence} />)}</ul>
          {a.claim_ids.length > 3 && <button type="button" className={cn(link, 'text-[12px]')} onClick={() => p.open(a.title, a.claim_ids)}>All {a.claim_ids.length} passages</button>}
        </Card>
      )) : <Card><Empty>No narrative alerts in this period.</Empty></Card>}
      <RulesEditor pid={pid} rules={n.rules} />
      <PassagesPanel pid={pid} filters={filters} state={p.panel} onClose={p.close} openEvidence={openEvidence} />
    </div>
  );
}

// ------------------------------------------------------------------------------ 7. evidence viewer
export function PerceptionEvidenceView({ pid, filters, openEvidence }: ViewProps) {
  const meta = usePerceptionMeta(pid);
  const [entity, setEntity] = useState('');
  const [attribute, setAttribute] = useState('');
  const [sentiment, setSentiment] = useState('');
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-2">
        <select aria-label="Brand" className={sel} value={entity} onChange={(e) => setEntity(e.target.value)}>
          <option value="">All brands</option>{(meta.data?.entities ?? []).map((e) => <option key={e.entity} value={e.entity}>{e.name}</option>)}
        </select>
        <select aria-label="Attribute" className={sel} value={attribute} onChange={(e) => setAttribute(e.target.value)}>
          <option value="">All attributes</option>{(meta.data?.attributes ?? []).map((a) => <option key={a.key} value={a.key}>{a.label}</option>)}
        </select>
        <select aria-label="Sentiment" className={sel} value={sentiment} onChange={(e) => setSentiment(e.target.value)}>
          <option value="">All labels</option>{(Object.keys(LABEL_TEXT) as PerceptionLabel[]).map((k) => <option key={k} value={k}>{LABEL_TEXT[k]}</option>)}
        </select>
      </div>
      {meta.data && <p className="text-[11px] text-ink-muted">{meta.data.method_note} {meta.data.uncertain_note} Reviewer corrections are kept next to the original judgement.</p>}
      <Card title="Supporting passages">
        <ClaimList key={`${entity}|${attribute}|${sentiment}`} pid={pid} filters={filters} query={{ entity, attribute, sentiment }} openEvidence={openEvidence} />
      </Card>
    </div>
  );
}

/** Perception passages of one answer, for the evidence drawer. */
export function ObservationPerception({ pid, filters, observationId }: { pid: string; filters: ViewProps['filters']; observationId: string }) {
  return <ClaimList pid={pid} filters={filters} query={{ observation_id: observationId }} emptyText="No passage names your brand or a tracked competitor." />;
}

// ------------------------------------------------------------------------------ 8. recurring objections
export function ObjectionsView({ pid, filters, openEvidence }: ViewProps) {
  const meta = usePerceptionMeta(pid);
  const [entity, setEntity] = useState('brand');
  const q = useRecurringObjections(pid, filters, entity);
  const seed = useAivMutation<void, { created: number }>(pid, 'post', () => '/perception/objections/seed-prompts', () => ({}));
  const p = usePanel();
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <select aria-label="Brand" className={sel} value={entity} onChange={(e) => setEntity(e.target.value)}>
          {(meta.data?.entities ?? [{ entity: 'brand', name: 'Your brand' }]).map((e) => (
            <option key={e.entity} value={e.entity}>{e.name}</option>
          ))}
        </select>
        <div className="flex items-center gap-2">
          {seed.data && (
            <span className="text-[12px] text-ink-muted" role="status">
              {seed.data.created > 0 ? `Added ${seed.data.created} objection prompts to monitoring.` : 'Objection prompts already exist in this project.'}
            </span>
          )}
          <button
            type="button"
            className="rounded-control bg-accent px-3 py-1.5 text-[12px] font-medium text-white disabled:opacity-50"
            disabled={seed.isPending}
            onClick={() => seed.mutate()}
          >
            {seed.isPending ? 'Seeding…' : 'Seed adversarial objection prompts'}
          </button>
        </div>
      </div>
      {!q.data ? <Loading q={q} /> : !q.data.themes.length ? (
        <Card title="Recurring buyer objections">
          <Empty>No recurring negative or objection-tagged passages found in this period. Seed adversarial objection prompts and run monitoring to surface why AI advises against choosing your brand.</Empty>
        </Card>
      ) : (
        <Card title={`Recurring buyer objections (${q.data.total_objection_claims} passages across ${q.data.themes.length} themes)`}>
          <div className="overflow-x-auto">
            <table className="w-full text-[12px]">
              <thead>
                <tr className="border-b border-line-subtle">
                  <Th>Objection Theme</Th><Th>Passages</Th><Th>Answers</Th><Th>Engines</Th><Th>Negative cues</Th><Th>Last seen</Th><Th>Sample evidence</Th>
                </tr>
              </thead>
              <tbody>
                {q.data.themes.map((t) => (
                  <tr key={t.key} className="border-b border-line-subtle">
                    <Td className="font-medium">{t.theme}</Td>
                    <Td>
                      <button type="button" className={link} onClick={() => p.open(t.theme, t.claim_ids)}>{t.count}</button>
                    </Td>
                    <Td>{t.answers}</Td>
                    <Td className="text-[11px]">{t.engines.join(', ') || '—'}</Td>
                    <Td className="text-[11px] text-ink-secondary">{t.cues.join(', ') || '—'}</Td>
                    <Td className="text-[11px]">{relativeTime(t.last_seen)}</Td>
                    <Td className="max-w-sm text-[11px]">
                      {t.sample_passages[0] ? (
                        <button type="button" className="text-left hover:underline" onClick={() => openEvidence(t.sample_passages[0]!.observation_id)}>
                          “{t.sample_passages[0]!.passage.slice(0, 140)}{t.sample_passages[0]!.passage.length > 140 ? '…' : ''}”
                        </button>
                      ) : '—'}
                    </Td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
      <PassagesPanel pid={pid} filters={filters} state={p.panel} onClose={p.close} openEvidence={openEvidence} />
    </div>
  );
}

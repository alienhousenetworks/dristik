import { useState } from 'react';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { relativeTime } from '@/components/measurement/types';
import { cn } from '@/lib/cn';
import type { ViewProps } from '../AiVisibilityPage';
import {
  useCitations, useCompare, useCompetitors, useEngineComparison, useOverview, useTrends,
  type ChangeItem, type Comparison, type EngineRow,
} from '../api';
import {
  BRAND_COLOR, Card, Delta, Flag, MeanText, MetricSelect, MetricTile, ObsStatus, PercentLines, RateText, colorFor,
  locationLabel, trendSeries, type Metric,
} from '../components';

const COLLECTION_LABEL: Record<string, string> = {
  LIVE_PRODUCT: 'Live product UI',
  SERP_OBSERVATION: 'Live results page',
  API_WITH_SEARCH: 'API + web search',
  API_MODEL_ONLY: 'API (model only)',
};

function Loading({ q }: { q: { isLoading: boolean; error: unknown } }) {
  if (q.isLoading) return <LoadingSkeleton rows={5} />;
  if (q.error) return <ErrorState error={q.error} />;
  return null;
}

function Th({ children, className }: { children?: React.ReactNode; className?: string }) {
  return <th className={cn('py-2 pr-3 text-left text-[11px] font-medium uppercase tracking-wide text-ink-muted', className)}>{children}</th>;
}

function ChangeList({ items, empty, onOpen }: { items: ChangeItem[]; empty: string; onOpen: (id: string) => void }) {
  if (!items.length) return <p className="text-[12px] text-ink-muted">{empty}</p>;
  return (
    <ul className="space-y-1.5">
      {items.slice(0, 8).map((i) => (
        <li key={`${i.prompt_id}${i.engine_key}${i.location_key}`} className="text-[12px]">
          <span className="text-ink-primary">“{i.prompt_text ?? i.prompt_id}”</span>
          <span className="text-ink-muted"> · {i.engine_key} · {locationLabel(i.location_key)} </span>
          {i.previous_observation_id && <button type="button" className="text-accent hover:underline" onClick={() => onOpen(i.previous_observation_id!)}>before</button>}
          {i.previous_observation_id && i.current_observation_id && <span className="text-ink-muted"> / </span>}
          {i.current_observation_id && <button type="button" className="text-accent hover:underline" onClick={() => onOpen(i.current_observation_id!)}>now</button>}
        </li>
      ))}
      {items.length > 8 && <li className="text-[11px] text-ink-muted">+{items.length - 8} more</li>}
    </ul>
  );
}

// ------------------------------------------------------------------------------ overview
export function OverviewView({ pid, filters, engineOrder, openEvidence, goTo }: ViewProps) {
  const q = useOverview(pid, filters);
  if (!q.data) return <Loading q={q} />;
  const { summary: s, week, engines, prompts, settings } = q.data;
  const o = s.observations;
  const d = (k: string) => week.metrics[k]?.change_pts;
  return (
    <div className="space-y-4">
      {!prompts.tracked && (
        <Card><p className="text-[13px]">No prompts are tracked yet. <button type="button" className="text-accent hover:underline" onClick={() => goTo('prompts')}>Add or generate prompts</button> to start monitoring.</p></Card>
      )}
      {prompts.tracked > 0 && !settings.enabled && (
        <p className="rounded-control border border-line-subtle bg-elevated px-3 py-2 text-[12px] text-ink-secondary">
          Scheduled monitoring is off, so prompts only run when you press “Run all prompts now”. Turn it on in Monitoring settings to collect history automatically.
        </p>
      )}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <MetricTile label="Brand mention rate" sub="Valid responses mentioning you" footer={<Delta pts={d('brand_mention_rate')} />}>
          <RateText rate={s.brand_mention_rate} />
        </MetricTile>
        <MetricTile label="Share of voice" sub="Your mentions ÷ you + competitors" footer={<Delta pts={d('share_of_voice')} />}>
          <RateText rate={s.share_of_voice} />
        </MetricTile>
        <MetricTile label="Citation frequency" sub="Responses citing your URLs" footer={<Delta pts={d('citation_frequency')} />}>
          <RateText rate={s.citation_frequency} />
        </MetricTile>
        <MetricTile label="Response coverage" sub={`${o.valid} valid of ${o.scheduled} scheduled`} footer={<Delta pts={d('response_coverage')} />}>
          <RateText rate={s.response_coverage} />
        </MetricTile>
        <MetricTile label="Citation share" sub="Your citations ÷ you + competitors"><RateText rate={s.citation_share} /></MetricTile>
        <MetricTile label="Avg. citation position" sub="Where your first citation appears (1 = first)"><MeanText mean={s.avg_citation_position} prefix="#" /></MetricTile>
        <MetricTile label="Recommendation rate" sub="Responses recommending you"><RateText rate={s.recommendation_rate} /></MetricTile>
        <MetricTile label="Sentiment" sub={s.sentiment.basis}>
          <span className="text-[14px]">
            {(['positive', 'neutral', 'mixed', 'negative'] as const).map((k) => (
              <span key={k} className="mr-2">{s.sentiment.distribution[k]} <span className="text-[11px] text-ink-muted">{k}</span></span>
            ))}
          </span>
        </MetricTile>
      </div>
      {(o.failed > 0 || o.unavailable > 0 || o.empty > 0) && (
        <p className="text-[12px] text-ink-secondary">
          {o.failed} failed, {o.unavailable} unavailable and {o.empty} empty observations are excluded from every rate; they lower coverage instead of counting as zero visibility.{' '}
          <button type="button" className="text-accent hover:underline" onClick={() => goTo('evidence', { status: 'FAILED,UNAVAILABLE,EMPTY' })}>Inspect them</button>
        </p>
      )}
      <div className="grid gap-4 lg:grid-cols-3">
        <Card title="Brand mention rate over time" className="lg:col-span-2">
          <PercentLines series={trendSeries(q.data.trend, 'brand_mention_rate', engineOrder)} />
        </Card>
        <Card title={`${week.windows.current.label} vs ${week.windows.previous.label}`}>
          <p className="mb-2 text-[11px] text-ink-muted">Like-for-like: {week.matched_slots} prompt/engine/location slot(s) observed in both weeks.</p>
          <h3 className="mb-1 text-[12px] font-semibold text-status-ok">Newly visible</h3>
          <ChangeList items={week.gained_visibility} empty="No new mentions." onOpen={openEvidence} />
          <h3 className="mb-1 mt-3 text-[12px] font-semibold text-status-failed">Lost visibility</h3>
          <ChangeList items={week.lost_visibility} empty="No lost mentions." onOpen={openEvidence} />
          {week.notes.map((n) => <p key={n} className="mt-2 text-[11px] text-ink-muted">{n}</p>)}
        </Card>
      </div>
      <Card title="Engines" actions={<button type="button" className="text-[12px] text-accent hover:underline" onClick={() => goTo('engines')}>Compare engines</button>}>
        <EngineTable rows={engines} compact />
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------ engines
function EngineTable({ rows, compact = false }: { rows: EngineRow[]; compact?: boolean }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-[12px]">
        <thead><tr className="border-b border-line-subtle">
          <Th>Engine</Th><Th>Collection</Th><Th>Mention rate</Th><Th>Share of voice</Th><Th>Citation freq.</Th>
          {!compact && <><Th>Avg. citation pos.</Th><Th>Avg. brand pos.</Th><Th>Recommended</Th></>}
          <Th>Coverage</Th><Th>Last observed</Th>
        </tr></thead>
        <tbody>
          {rows.map((e) => (
            <tr key={e.engine_key} className="border-b border-line-subtle align-top">
              <td className="py-2 pr-3">
                <div className="font-medium text-ink-primary">{e.name}</div>
                <div className="text-[11px] text-ink-muted">{e.vendor}</div>
              </td>
              <td className="py-2 pr-3">
                {!e.supported ? <span className="text-ink-muted">Not supported</span>
                  : e.active_method ? (
                    <div>
                      <div>{COLLECTION_LABEL[e.active_method.collection] ?? e.active_method.collection}</div>
                      <div className="text-[11px] text-ink-muted">{e.active_method.label}{e.models_seen.length ? ` · ${e.models_seen.join(', ')}` : ''}</div>
                    </div>
                  ) : <span className="text-ink-muted" title={e.unavailable_reasons.join('\n')}>Not connected</span>}
              </td>
              <td className="py-2 pr-3"><RateText rate={e.brand_mention_rate} compact={compact} /></td>
              <td className="py-2 pr-3"><RateText rate={e.share_of_voice} compact /></td>
              <td className="py-2 pr-3"><RateText rate={e.citation_frequency} compact /></td>
              {!compact && <>
                <td className="py-2 pr-3"><MeanText mean={e.avg_citation_position} prefix="#" /></td>
                <td className="py-2 pr-3"><MeanText mean={e.avg_brand_position} prefix="#" /></td>
                <td className="py-2 pr-3"><RateText rate={e.recommendation_rate} compact /></td>
              </>}
              <td className="py-2 pr-3">
                <RateText rate={e.response_coverage} compact />
                {(e.observations.failed + e.observations.unavailable) > 0 && (
                  <div className="text-[11px] text-ink-muted">{e.observations.failed} failed · {e.observations.unavailable} unavail.</div>
                )}
              </td>
              <td className="py-2 pr-3">
                {e.last_observed_at ? <><div>{relativeTime(e.last_observed_at)}</div>{e.last_status && <ObsStatus status={e.last_status} />}</> : <span className="text-ink-muted">never</span>}
                {!compact && e.last_error && <div className="max-w-[220px] truncate text-[11px] text-ink-muted" title={e.last_error}>{e.last_error}</div>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function EnginesView({ pid, filters, engineOrder }: ViewProps) {
  const q = useEngineComparison(pid, filters);
  const [metric, setMetric] = useState<Metric>('brand_mention_rate');
  if (!q.data) return <Loading q={q} />;
  const unavailable = q.data.engines.filter((e) => !e.available);
  return (
    <div className="space-y-4">
      <Card title="Engine comparison"><EngineTable rows={q.data.engines} /></Card>
      <Card title="By engine over time" actions={<MetricSelect value={metric} onChange={setMetric} />}>
        <PercentLines series={trendSeries(q.data.trend, metric, engineOrder)} />
      </Card>
      {unavailable.length > 0 && (
        <Card title="Engines that cannot run right now">
          <ul className="space-y-2 text-[12px]">
            {unavailable.map((e) => (
              <li key={e.engine_key}>
                <span className="font-medium">{e.name}</span>
                <span className="text-ink-muted"> — {e.note || e.unavailable_reasons.join('; ') || 'No collection method is configured.'}</span>
              </li>
            ))}
          </ul>
          <p className="mt-2 text-[11px] text-ink-muted">Observations scheduled on these engines are recorded as unavailable and excluded from visibility rates.</p>
        </Card>
      )}
    </div>
  );
}

// ------------------------------------------------------------------------------ competitors
export function CompetitorsView({ pid, filters, competitorOrder }: ViewProps) {
  const q = useCompetitors(pid, filters);
  if (!q.data) return <Loading q={q} />;
  const { brand, competitors, trend, by_engine } = q.data;
  const order = ['__brand__', ...competitorOrder];
  const series = [
    { key: '__brand__', label: 'You', color: BRAND_COLOR, values: Object.fromEntries((trend.series[0]?.points ?? []).map((p) => [p.bucket, p.brand_mention_rate])) },
    ...competitors.map((c) => ({
      key: c.hostname, label: c.name, color: colorFor(c.hostname, order),
      values: Object.fromEntries((trend.series[0]?.points ?? []).map((p) => [p.bucket, p.competitors[c.hostname] ?? null])),
    })),
  ];
  return (
    <div className="space-y-4">
      {!competitors.length && <Card><p className="text-[13px]">Add competitors in project settings to compare visibility.</p></Card>}
      <Card title="Brand vs competitors">
        <div className="overflow-x-auto">
          <table className="w-full text-[12px]">
            <thead><tr className="border-b border-line-subtle"><Th>Entity</Th><Th>Mention rate</Th><Th>Share of voice</Th><Th>Avg. position</Th><Th>Recommended</Th><Th>Cited</Th><Th>Citation share</Th></tr></thead>
            <tbody>
              <tr className="border-b border-line-subtle bg-accent-soft">
                <td className="py-2 pr-3 font-medium"><span className="mr-2 inline-block h-2 w-2 rounded-full" style={{ background: BRAND_COLOR }} aria-hidden />You</td>
                <td className="py-2 pr-3"><RateText rate={brand.brand_mention_rate} /></td>
                <td className="py-2 pr-3"><RateText rate={brand.share_of_voice} compact /></td>
                <td className="py-2 pr-3"><MeanText mean={brand.avg_brand_position} prefix="#" /></td>
                <td className="py-2 pr-3"><RateText rate={brand.recommendation_rate} compact /></td>
                <td className="py-2 pr-3"><RateText rate={brand.citation_frequency} compact /></td>
                <td className="py-2 pr-3"><RateText rate={brand.citation_share} compact /></td>
              </tr>
              {competitors.map((c) => (
                <tr key={c.hostname} className="border-b border-line-subtle">
                  <td className="py-2 pr-3"><span className="mr-2 inline-block h-2 w-2 rounded-full" style={{ background: colorFor(c.hostname, order) }} aria-hidden />{c.name} <span className="text-[11px] text-ink-muted">{c.hostname}</span></td>
                  <td className="py-2 pr-3"><RateText rate={c.mention_rate} /></td>
                  <td className="py-2 pr-3"><RateText rate={c.share_of_voice} compact /></td>
                  <td className="py-2 pr-3"><MeanText mean={c.avg_position} prefix="#" /></td>
                  <td className="py-2 pr-3"><RateText rate={c.recommendation_rate} compact /></td>
                  <td className="py-2 pr-3"><RateText rate={c.citation_rate} compact /></td>
                  <td className="py-2 pr-3"><RateText rate={c.citation_share} compact /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="mt-2 text-[11px] text-ink-muted">All entities are measured on the same {q.data.observations.valid} valid responses, so the rates are directly comparable. Position = order of first mention among tracked brands.</p>
      </Card>
      <Card title="Mention rate over time"><PercentLines series={series} /></Card>
      {by_engine.length > 0 && (
        <Card title="Mention rate by engine">
          <div className="overflow-x-auto">
            <table className="w-full text-[12px]">
              <thead><tr className="border-b border-line-subtle"><Th>Engine</Th><Th>You</Th>{competitors.map((c) => <Th key={c.hostname}>{c.name}</Th>)}</tr></thead>
              <tbody>
                {by_engine.map((e) => (
                  <tr key={e.engine_key} className="border-b border-line-subtle">
                    <td className="py-2 pr-3">{e.name}</td>
                    <td className="py-2 pr-3"><RateText rate={e.brand} compact /></td>
                    {competitors.map((c) => <td key={c.hostname} className="py-2 pr-3"><RateText rate={e.competitors.find((x) => x.hostname === c.hostname)?.mention_rate} compact /></td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </div>
  );
}

// ------------------------------------------------------------------------------ trends & comparisons
function ComparisonCard({ c, onOpen }: { c: Comparison; onOpen: (id: string) => void }) {
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-3">
        {Object.entries(c.metrics).map(([k, m]) => (
          <MetricTile key={k} label={k.replace(/_/g, ' ').replace(/^\w/, (x) => x.toUpperCase())}
            sub={`${c.windows.previous.label}: ${m.previous.value ?? '—'}${m.previous.value !== null ? '%' : ''}`} footer={<Delta pts={m.change_pts} />}>
            <RateText rate={m.current} />
          </MetricTile>
        ))}
      </div>
      <p className="text-[11px] text-ink-muted">
        Like-for-like on {c.matched_slots} slot(s) observed in both periods ({c.unmatched.current_only} only in {c.windows.current.label.toLowerCase()}, {c.unmatched.previous_only} only in {c.windows.previous.label.toLowerCase()}). Coverage compares all scheduled observations.
      </p>
      {c.notes.map((n) => <p key={n} className="text-[11px] text-ink-muted">{n}</p>)}
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Newly acquired visibility"><ChangeList items={c.gained_visibility} empty="None." onOpen={onOpen} /></Card>
        <Card title="Lost visibility"><ChangeList items={c.lost_visibility} empty="None." onOpen={onOpen} /></Card>
        <Card title="Citations gained"><ChangeList items={c.citations_gained} empty="None." onOpen={onOpen} /></Card>
        <Card title="Citations lost"><ChangeList items={c.citations_lost} empty="None." onOpen={onOpen} /></Card>
        <Card title="Engines">
          <table className="w-full text-[12px]">
            <thead><tr className="border-b border-line-subtle"><Th>Engine</Th><Th>{c.windows.previous.label}</Th><Th>{c.windows.current.label}</Th><Th>Change</Th></tr></thead>
            <tbody>{c.engines.map((e) => (
              <tr key={e.engine_key} className="border-b border-line-subtle">
                <td className="py-1.5 pr-3">{e.name}{e.declining && <span className="ml-1 text-[11px] font-medium text-status-failed">declining</span>}</td>
                <td className="py-1.5 pr-3"><RateText rate={e.previous} compact /></td>
                <td className="py-1.5 pr-3"><RateText rate={e.current} compact /></td>
                <td className="py-1.5 pr-3"><Delta pts={e.change_pts} /></td>
              </tr>))}
            </tbody>
          </table>
          {!c.engines.length && <p className="text-[12px] text-ink-muted">No engine has matched observations in both periods.</p>}
        </Card>
        <Card title="Competitor growth">
          <table className="w-full text-[12px]">
            <thead><tr className="border-b border-line-subtle"><Th>Competitor</Th><Th>Mention rate</Th><Th>Change</Th><Th>SoV change</Th></tr></thead>
            <tbody>{c.competitor_growth.map((g) => (
              <tr key={g.hostname} className="border-b border-line-subtle">
                <td className="py-1.5 pr-3">{g.name}</td>
                <td className="py-1.5 pr-3"><RateText rate={g.mention_rate.current} compact /></td>
                <td className="py-1.5 pr-3"><Delta pts={g.mention_rate.change_pts} invert /></td>
                <td className="py-1.5 pr-3"><Delta pts={g.share_of_voice.change_pts} invert /></td>
              </tr>))}
            </tbody>
          </table>
          <p className="mt-1 text-[11px] text-ink-muted">Competitor gains are shown in red because they are bad for you.</p>
        </Card>
      </div>
    </div>
  );
}

export function TrendsView({ pid, filters, engineOrder, openEvidence }: ViewProps) {
  const [period, setPeriod] = useState('week');
  const [granularity, setGranularity] = useState('day');
  const [by, setBy] = useState('');
  const [metric, setMetric] = useState<Metric>('brand_mention_rate');
  const t = useTrends(pid, filters, granularity, by);
  const c = useCompare(pid, period, filters);
  const sel = 'rounded-control border border-line-subtle bg-surface px-2 py-1 text-[12px]';
  const order = by === 'engine' ? engineOrder : (t.data?.series ?? []).map((s) => s.key);
  return (
    <div className="space-y-4">
      <Card title="History" actions={
        <div className="flex flex-wrap gap-2">
          <MetricSelect value={metric} onChange={setMetric} />
          <select aria-label="Granularity" className={sel} value={granularity} onChange={(e) => setGranularity(e.target.value)}>
            <option value="day">Daily</option><option value="week">Weekly</option><option value="month">Monthly</option>
          </select>
          <select aria-label="Split by" className={sel} value={by} onChange={(e) => setBy(e.target.value)}>
            <option value="">All combined</option><option value="engine">By engine</option><option value="location">By location</option><option value="prompt">By prompt</option>
          </select>
        </div>}>
        {t.data ? (
          <>
            <PercentLines series={trendSeries(t.data, metric, order).map((s) => (by === 'location' ? { ...s, label: locationLabel(s.key) } : s))} />
            <p className="mt-1 text-[11px] text-ink-muted">{t.data.note}{order.length > 8 ? ' Series beyond the eighth are drawn in grey; use the table view to read them.' : ''}</p>
          </>
        ) : <Loading q={t} />}
      </Card>
      <Card title="Period comparison" actions={
        <div className="flex gap-1">
          {([['day', 'Today vs yesterday'], ['week', 'This week vs last'], ['month', 'This month vs last']] as const).map(([k, l]) => (
            <button key={k} type="button" onClick={() => setPeriod(k)} className={cn('rounded-control px-2 py-1 text-[12px]', period === k ? 'bg-accent text-white' : 'border border-line-subtle')}>{l}</button>
          ))}
        </div>}>
        {c.data ? <ComparisonCard c={c.data} onOpen={openEvidence} /> : <Loading q={c} />}
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------ citations
const OWNER_LABEL: Record<string, string> = { owned: 'Yours', competitor: 'Competitor', third_party: 'Third party' };

export function CitationsView({ pid, filters, openEvidence }: ViewProps) {
  const q = useCitations(pid, filters);
  if (!q.data) return <Loading q={q} />;
  const c = q.data;
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <MetricTile label="Citation frequency" sub="Responses citing your URLs"><RateText rate={c.citation_frequency} /></MetricTile>
        <MetricTile label="Citation share" sub="Your citations ÷ you + competitors"><RateText rate={c.citation_share} /></MetricTile>
        <MetricTile label="Avg. citation position" sub="1 = first source listed"><MeanText mean={c.avg_citation_position} prefix="#" /></MetricTile>
        <MetricTile label="Responses with sources" sub={`${c.total_citations} citations in ${c.valid_responses} valid responses`}>
          {c.responses_with_citations}
        </MetricTile>
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Who gets cited">
          <table className="w-full text-[12px]">
            <thead><tr className="border-b border-line-subtle"><Th>Ownership</Th><Th>Share of all citations</Th></tr></thead>
            <tbody>{(['owned', 'competitor', 'third_party'] as const).map((k) => (
              <tr key={k} className="border-b border-line-subtle"><td className="py-1.5 pr-3">{OWNER_LABEL[k]}</td><td className="py-1.5 pr-3"><RateText rate={c.ownership_share[k]} /></td></tr>
            ))}</tbody>
          </table>
          <h3 className="mb-1 mt-4 text-[12px] font-semibold">Your citation position</h3>
          {Object.keys(c.owned_position_distribution).length ? (
            <table className="w-full text-[12px]"><tbody>{Object.entries(c.owned_position_distribution).map(([pos, n]) => (
              <tr key={pos} className="border-b border-line-subtle"><td className="py-1 pr-3">Position {pos}</td><td className="py-1 pr-3">{n}</td></tr>
            ))}</tbody></table>
          ) : <p className="text-[12px] text-ink-muted">Your URLs have not been cited in this selection.</p>}
        </Card>
        <Card title="By engine">
          <table className="w-full text-[12px]">
            <thead><tr className="border-b border-line-subtle"><Th>Engine</Th><Th>Citation freq.</Th><Th>Avg. position</Th></tr></thead>
            <tbody>{c.by_engine.map((e) => (
              <tr key={e.engine_key} className="border-b border-line-subtle"><td className="py-1.5 pr-3">{e.name}</td><td className="py-1.5 pr-3"><RateText rate={e.citation_frequency} /></td><td className="py-1.5 pr-3"><MeanText mean={e.avg_citation_position} prefix="#" /></td></tr>
            ))}</tbody>
          </table>
        </Card>
      </div>
      <Card title="Your cited pages">
        {c.owned_urls.length ? (
          <table className="w-full text-[12px]">
            <thead><tr className="border-b border-line-subtle"><Th>URL</Th><Th>Citations</Th><Th>Engines</Th><Th>Prompts</Th><Th>Avg. pos.</Th><Th /></tr></thead>
            <tbody>{c.owned_urls.map((u) => (
              <tr key={u.url} className="border-b border-line-subtle">
                <td className="max-w-[360px] truncate py-1.5 pr-3"><a href={u.url} target="_blank" rel="noreferrer noopener" className="text-accent hover:underline">{u.url}</a></td>
                <td className="py-1.5 pr-3">{u.citations}</td><td className="py-1.5 pr-3">{u.engines.join(', ')}</td><td className="py-1.5 pr-3">{u.prompts}</td>
                <td className="py-1.5 pr-3">{u.avg_position ?? '—'}</td>
                <td className="py-1.5 pr-3"><button type="button" className="text-accent hover:underline" onClick={() => openEvidence(u.last_observation_id)}>Evidence</button></td>
              </tr>
            ))}</tbody>
          </table>
        ) : <p className="text-[12px] text-ink-muted">None yet.</p>}
      </Card>
      <Card title="Most cited domains">
        <table className="w-full text-[12px]">
          <thead><tr className="border-b border-line-subtle"><Th>Domain</Th><Th>Owner</Th><Th>Citations</Th><Th>Share</Th><Th>Responses</Th><Th>Engines</Th><Th>Avg. pos.</Th></tr></thead>
          <tbody>{c.top_domains.map((d) => (
            <tr key={d.domain} className="border-b border-line-subtle">
              <td className="py-1.5 pr-3">{d.domain}</td><td className="py-1.5 pr-3"><Flag value={d.ownership === 'owned'} yes="Yours" no={OWNER_LABEL[d.ownership]} /></td>
              <td className="py-1.5 pr-3">{d.citations}</td><td className="py-1.5 pr-3"><RateText rate={d.share} compact /></td>
              <td className="py-1.5 pr-3">{d.responses}</td><td className="py-1.5 pr-3">{d.engines.join(', ')}</td><td className="py-1.5 pr-3">{d.avg_position ?? '—'}</td>
            </tr>
          ))}</tbody>
        </table>
        {!c.top_domains.length && <p className="text-[12px] text-ink-muted">No citations recorded in this selection.</p>}
      </Card>
    </div>
  );
}

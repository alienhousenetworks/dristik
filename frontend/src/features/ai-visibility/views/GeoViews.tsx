import { useMemo, useState, type ReactNode } from 'react';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { relativeTime } from '@/components/measurement/types';
import { cn } from '@/lib/cn';
import type { ViewProps } from '../AiVisibilityPage';
import {
  useAivMutation, useGeoCapabilities, useGeoCitationHistory, useGeoCities, useGeoCountries, useGeoExecution,
  useGeoLocations, useGeoOpportunities, useGeoPrompt, useGeoRankings, usePrompts,
  type GeoLocation, type RankRow, type VerificationSummary,
} from '../api';
import { BRAND_COLOR, Card, Flag, MeanText, MetricTile, PercentLines, RateText, colorFor } from '../components';
import { CategoryBadge } from './SourceViews';

// ------------------------------------------------------------------------------ shared
function Loading({ q }: { q: { isLoading: boolean; error: unknown } }) {
  if (q.isLoading) return <LoadingSkeleton rows={5} />;
  if (q.error) return <ErrorState error={q.error} />;
  return null;
}
function Th({ children, className }: { children?: ReactNode; className?: string }) {
  return <th className={cn('py-2 pr-3 text-left text-[11px] font-medium uppercase tracking-wide text-ink-muted', className)}>{children}</th>;
}
function Td({ children, className }: { children?: ReactNode; className?: string }) {
  return <td className={cn('py-1.5 pr-3 align-top', className)}>{children}</td>;
}
function Empty({ children }: { children: ReactNode }) {
  return <p className="text-[12px] text-ink-muted">{children}</p>;
}
const sel = 'rounded-control border border-line-subtle bg-surface px-2 py-1 text-[12px]';

const LEVEL_LABEL: Record<string, string> = { city: 'City', region: 'Region', country: 'Country', prompt: 'Prompt text only', none: 'Not targeted' };
const STRENGTH_LABEL: Record<string, string> = {
  strong: 'Strong evidence', moderate: 'Some evidence', weak: 'Targeted, unverified', none: 'No location control',
};
const VERDICT_LABEL: Record<string, string> = {
  consistent: 'Consistent', mixed_signals: 'Mixed signals', contradicted: 'Contradicted', no_location_signal: 'No signal',
  provider_reports_other_location: 'Provider reports another location',
};

/** How well the location behind these numbers was established. Text, never colour alone. */
export function LocationEvidence({ v }: { v: VerificationSummary }) {
  const top = Object.entries(v.evidence_strength).sort((a, b) => b[1] - a[1])[0];
  const applied = Object.entries(v.applied_levels).map(([k, n]) => `${LEVEL_LABEL[k] ?? k} ×${n}`).join(', ');
  return (
    <span className="text-[11px] text-ink-secondary" title={`Verdicts: ${Object.entries(v.verdicts).map(([k, n]) => `${VERDICT_LABEL[k] ?? k} ${n}`).join(', ')}`}>
      {top ? STRENGTH_LABEL[top[0]] ?? top[0] : '—'}
      <span className="block text-ink-muted">Targeted as: {applied || '—'}</span>
    </span>
  );
}

function topCompetitor(ranking: RankRow[]): RankRow | undefined {
  return ranking.find((r) => r.entity !== 'brand' && (r.mention_rate.value ?? 0) > 0);
}

function useLocationOrder(locs: { location_key: string }[] | undefined) {
  return useMemo(() => (locs ?? []).map((l) => l.location_key), [locs]);
}

// ------------------------------------------------------------------------------ 1. map
function project(lat: number, lon: number, b: { minLat: number; maxLat: number; minLon: number; maxLon: number }, w: number, h: number) {
  const x = ((lon - b.minLon) / Math.max(1e-6, b.maxLon - b.minLon)) * w;
  const y = ((b.maxLat - lat) / Math.max(1e-6, b.maxLat - b.minLat)) * h;
  return [x, y] as const;
}

function GeoMap({ locs, onSelect, selected }: { locs: GeoLocation[]; onSelect: (k: string) => void; selected: string | null }) {
  const [hover, setHover] = useState<string | null>(null);
  const pts = locs.filter((l) => l.lat !== null && l.lon !== null);
  if (!pts.length) return <Empty>No mappable locations yet.</Empty>;
  const lats = pts.map((p) => p.lat!), lons = pts.map((p) => p.lon!);
  const pad = Math.max(2, (Math.max(...lats) - Math.min(...lats)) * 0.25, (Math.max(...lons) - Math.min(...lons)) * 0.15);
  const b = { minLat: Math.min(...lats) - pad, maxLat: Math.max(...lats) + pad, minLon: Math.min(...lons) - pad, maxLon: Math.max(...lons) + pad };
  const W = 720, H = 360;
  const maxN = Math.max(1, ...pts.map((p) => p.observations.valid));
  const grid = (lo: number, hi: number) => {
    const step = hi - lo > 60 ? 30 : hi - lo > 20 ? 10 : 5;
    const out: number[] = [];
    for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) out.push(v);
    return out;
  };
  const shown = pts.find((p) => p.location_key === (hover ?? selected));
  return (
    <div className="relative">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Map of monitored locations; circle size is valid answers, fill strength is brand mention rate" className="h-auto w-full rounded-control bg-elevated">
        {grid(b.minLon, b.maxLon).map((lon) => { const [x] = project(0, lon, b, W, H); return <line key={`lo${lon}`} x1={x} x2={x} y1={0} y2={H} stroke="var(--border-subtle)" strokeWidth={1} />; })}
        {grid(b.minLat, b.maxLat).map((lat) => { const [, y] = project(lat, 0, b, W, H); return <line key={`la${lat}`} x1={0} x2={W} y1={y} y2={y} stroke="var(--border-subtle)" strokeWidth={1} />; })}
        {pts.map((p) => {
          const [x, y] = project(p.lat!, p.lon!, b, W, H);
          const r = 8 + 14 * Math.sqrt(p.observations.valid / maxN);
          const v = p.brand_mention_rate.value;
          const active = p.location_key === (hover ?? selected);
          return (
            <g key={p.location_key} onMouseEnter={() => setHover(p.location_key)} onMouseLeave={() => setHover(null)} onClick={() => onSelect(p.location_key)} className="cursor-pointer">
              <circle cx={x} cy={y} r={r + 6} fill="transparent" />
              <circle cx={x} cy={y} r={r} fill={v === null ? 'var(--bg-surface)' : BRAND_COLOR} fillOpacity={v === null ? 1 : 0.2 + 0.8 * (v / 100)}
                stroke={v === null ? 'var(--sev-info)' : 'var(--bg-surface)'} strokeWidth={2} strokeDasharray={v === null ? '3 2' : undefined} />
              {active && <circle cx={x} cy={y} r={r + 3} fill="none" stroke="var(--text-primary)" strokeWidth={1.5} />}
              <text x={x} y={y - r - 4} textAnchor="middle" fontSize={11} fill="var(--text-secondary)">{p.city || p.region || p.country}</text>
            </g>
          );
        })}
      </svg>
      {shown && (
        <div className="pointer-events-none absolute right-2 top-2 w-60 rounded-control border border-line-subtle bg-surface p-2 text-[12px] shadow-sm">
          <div className="font-medium">{shown.label}</div>
          <div>Brand mentioned: <RateText rate={shown.brand_mention_rate} /></div>
          <div>Cited: <RateText rate={shown.citation_frequency} compact /></div>
          <div>Top competitor: {topCompetitor(shown.ranking)?.name ?? '—'}</div>
          <LocationEvidence v={shown.verification} />
        </div>
      )}
      <p className="mt-1 text-[11px] text-ink-muted">Circle size: valid answers. Fill strength: brand mention rate (darker = higher). Dashed outline: not measured. Approximate coordinates.</p>
    </div>
  );
}

export function GeoMapView({ pid, filters, openEvidence }: ViewProps) {
  const q = useGeoLocations(pid, filters);
  const caps = useGeoCapabilities(pid);
  const exe = useGeoExecution(pid, filters);
  const [selected, setSelected] = useState<string | null>(null);
  const [table, setTable] = useState(false);
  if (!q.data) return <Loading q={q} />;
  const locs = q.data.locations;
  const sel_ = locs.find((l) => l.location_key === selected);
  return (
    <div className="space-y-4">
      {locs.length <= 1 && (
        <Card><p className="text-[13px]">Add locations to a prompt (for example Kolkata, Mumbai and Delhi) and use {'{city}'} in its text to compare the same question across markets.</p></Card>
      )}
      <Card title="Geographic visibility" actions={<button type="button" className="text-[11px] text-accent hover:underline" onClick={() => setTable((t) => !t)}>{table ? 'Show map' : 'Show table'}</button>}>
        {table ? <LocationTable locs={locs} /> : <GeoMap locs={locs} onSelect={setSelected} selected={selected} />}
      </Card>
      {sel_ && <LocationDetail loc={sel_} openEvidence={openEvidence} />}
      <Card title="Execution and failures by location">
        {!exe.data ? <Loading q={exe} /> : exe.data.rows.length ? (
          <div className="overflow-x-auto">
            <table className="w-full text-[12px]">
              <thead><tr className="border-b border-line-subtle"><Th>Location</Th><Th>Engine</Th><Th>Attempted</Th><Th>Valid</Th><Th>Failed / unavailable</Th><Th>Location targeting</Th><Th>Errors</Th><Th>Last</Th></tr></thead>
              <tbody>{exe.data.rows.map((r) => (
                <tr key={`${r.location_key}-${r.engine_key}`} className="border-b border-line-subtle">
                  <Td>{r.label}</Td><Td>{r.engine_key}</Td><Td>{r.attempted}</Td><Td><RateText rate={r.success_rate} /></Td>
                  <Td>{r.failed} / {r.unavailable}</Td><Td><LocationEvidence v={r.verification} /></Td>
                  <Td className="max-w-[260px] text-[11px]">{r.top_errors.map((e) => <div key={e.error}>{e.error} ×{e.count}</div>)}{!r.top_errors.length && '—'}</Td>
                  <Td><button type="button" className="text-accent hover:underline" onClick={() => openEvidence(r.last_observation_id)}>{relativeTime(r.last_observed_at)}</button></Td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        ) : <Empty>No observations yet.</Empty>}
      </Card>
      {caps.data && (
        <Card title="What each engine can target">
          <table className="w-full text-[12px]">
            <thead><tr className="border-b border-line-subtle"><Th>Engine</Th><Th>Active method</Th><Th>Levels</Th><Th>How</Th></tr></thead>
            <tbody>{caps.data.engines.filter((e) => e.available).map((e) => (
              <tr key={e.engine_key} className="border-b border-line-subtle">
                <Td>{e.name}</Td><Td>{e.active_method}</Td><Td>{e.geo?.levels.length ? e.geo.levels.join(', ') : 'none'}</Td><Td className="text-[11px]">{e.geo?.detail}</Td>
              </tr>
            ))}</tbody>
          </table>
          <p className="mt-2 text-[11px] text-ink-muted">{caps.data.proxy_policy}</p>
        </Card>
      )}
    </div>
  );
}

function LocationTable({ locs }: { locs: GeoLocation[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-[12px]">
        <thead><tr className="border-b border-line-subtle"><Th>Location</Th><Th>Level</Th><Th>Mentioned</Th><Th>Share of voice</Th><Th>Cited</Th><Th>Avg. pos.</Th><Th>Top competitor</Th><Th>Location evidence</Th></tr></thead>
        <tbody>{locs.map((l) => (
          <tr key={l.location_key} className="border-b border-line-subtle">
            <Td className="font-medium">{l.label}{!l.registered && <span className="block text-[11px] font-normal text-ink-muted">not in registry</span>}</Td>
            <Td>{LEVEL_LABEL[l.level]}</Td><Td><RateText rate={l.brand_mention_rate} /></Td><Td><RateText rate={l.share_of_voice} compact /></Td>
            <Td><RateText rate={l.citation_frequency} compact /></Td><Td><MeanText mean={l.avg_brand_position} prefix="#" /></Td>
            <Td>{topCompetitor(l.ranking)?.name ?? '—'}</Td><Td><LocationEvidence v={l.verification} /></Td>
          </tr>
        ))}</tbody>
      </table>
    </div>
  );
}

function LocationDetail({ loc, openEvidence }: { loc: GeoLocation; openEvidence: (id: string) => void }) {
  const s = loc.sentiment.distribution;
  return (
    <Card title={loc.label}>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <MetricTile label="Brand mentioned"><RateText rate={loc.brand_mention_rate} /></MetricTile>
        <MetricTile label="Recommended"><RateText rate={loc.recommendation_rate} /></MetricTile>
        <MetricTile label="Cited"><RateText rate={loc.citation_frequency} /></MetricTile>
        <MetricTile label="Local sentiment" sub="Answers that mention you">{s.positive}+ / {s.neutral}= / {s.mixed}± / {s.negative}−</MetricTile>
      </div>
      <div className="mt-3 grid gap-4 lg:grid-cols-2">
        <div>
          <h3 className="mb-1 text-[12px] font-semibold">Local ranking</h3>
          <RankingTable rows={loc.ranking} />
        </div>
        <div>
          <h3 className="mb-1 text-[12px] font-semibold">Local cited URLs</h3>
          {loc.sources.top_urls.length ? (
            <ul className="space-y-1 text-[12px]">{loc.sources.top_urls.map((u) => (
              <li key={u.canonical_url}><a href={u.url} target="_blank" rel="noreferrer noopener" className="break-all text-accent hover:underline">{u.canonical_url}</a>{' '}
                <CategoryBadge category={u.category} /> <span className="text-ink-muted">×{u.citations}</span>{' '}
                {u.observation_ids[0] && <button type="button" className="text-accent hover:underline" onClick={() => openEvidence(u.observation_ids[0]!)}>Evidence</button>}</li>
            ))}</ul>
          ) : <Empty>No citations here.</Empty>}
          <h3 className="mb-1 mt-3 text-[12px] font-semibold">Source mix</h3>
          <p className="text-[12px]">{Object.entries(loc.sources.category_distribution).filter(([, v]) => v.citations).map(([k, v]) => `${k.toLowerCase()} ${v.share.value}%`).join(' · ') || '—'}</p>
        </div>
      </div>
    </Card>
  );
}

function RankingTable({ rows }: { rows: RankRow[] }) {
  if (!rows.length) return <Empty>Not measured.</Empty>;
  return (
    <table className="w-full text-[12px]">
      <thead><tr className="border-b border-line-subtle"><Th>#</Th><Th>Brand</Th><Th>Mentioned</Th><Th>Recommended</Th><Th>Avg. pos.</Th><Th>Cited</Th></tr></thead>
      <tbody>{rows.map((r) => (
        <tr key={r.entity} className={cn('border-b border-line-subtle', r.entity === 'brand' && 'font-medium')}>
          <Td>{r.rank ?? '—'}</Td><Td>{r.name}{r.entity === 'brand' && <span className="text-ink-muted"> (you)</span>}</Td>
          <Td><RateText rate={r.mention_rate} compact /></Td><Td><RateText rate={r.recommendation_rate} compact /></Td>
          <Td><MeanText mean={r.avg_position} prefix="#" /></Td><Td><RateText rate={r.citation_rate} compact /></Td>
        </tr>
      ))}</tbody>
    </table>
  );
}

// ------------------------------------------------------------------------------ 2. country comparison
export function CountryComparisonView({ pid, filters }: ViewProps) {
  const q = useGeoCountries(pid, filters);
  if (!q.data) return <Loading q={q} />;
  const table = (rows: typeof q.data.countries, label: string) => (
    <table className="w-full text-[12px]">
      <thead><tr className="border-b border-line-subtle"><Th>{label}</Th><Th>Locations</Th><Th>Valid answers</Th><Th>Mentioned</Th><Th>Share of voice</Th><Th>Recommended</Th><Th>Cited</Th><Th>Avg. pos.</Th><Th>Leader</Th><Th>Location evidence</Th></tr></thead>
      <tbody>{rows.map((c) => (
        <tr key={c.key} className="border-b border-line-subtle">
          <Td className="font-medium">{c.label}</Td><Td>{c.locations}</Td><Td>{c.observations.valid}</Td>
          <Td><RateText rate={c.brand_mention_rate} /></Td><Td><RateText rate={c.share_of_voice} compact /></Td><Td><RateText rate={c.recommendation_rate} compact /></Td>
          <Td><RateText rate={c.citation_frequency} compact /></Td><Td><MeanText mean={c.avg_brand_position} prefix="#" /></Td>
          <Td>{c.ranking.find((r) => r.rank === 1)?.name ?? '—'}</Td><Td><LocationEvidence v={c.verification} /></Td>
        </tr>
      ))}</tbody>
    </table>
  );
  return (
    <div className="space-y-4">
      <Card title="Countries">{q.data.countries.length ? <div className="overflow-x-auto">{table(q.data.countries, 'Country')}</div> : <Empty>No observations yet.</Empty>}</Card>
      <Card title="Languages">
        {q.data.languages.length ? <div className="overflow-x-auto">{table(q.data.languages, 'Language')}</div> : <Empty>No observations yet.</Empty>}
        <p className="mt-2 text-[11px] text-ink-muted">Languages compare locations monitored in different languages; a language version of the prompt is used where one is set.</p>
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------ 3. city comparison
export function CityComparisonView({ pid, filters, openEvidence }: ViewProps) {
  const all = useGeoLocations(pid, filters);
  const countries = useMemo(() => Array.from(new Set((all.data?.locations ?? []).filter((l) => l.level !== 'country').map((l) => l.country))).sort(), [all.data]);
  const [country, setCountry] = useState('');
  const cc = country || countries[0] || '';
  const q = useGeoCities(pid, filters, cc);
  const [selected, setSelected] = useState<string | null>(null);
  if (!all.data) return <Loading q={all} />;
  if (!countries.length) return <Card><Empty>No city or region locations yet. Add cities to prompts (for example Kolkata, Mumbai, Delhi).</Empty></Card>;
  const locs = q.data?.locations ?? [];
  const pick = locs.find((l) => l.location_key === selected);
  return (
    <div className="space-y-4">
      <select aria-label="Country" className={sel} value={cc} onChange={(e) => { setCountry(e.target.value); setSelected(null); }}>
        {countries.map((c) => <option key={c} value={c}>{c}</option>)}
      </select>
      {!q.data ? <Loading q={q} /> : (
        <Card title="Cities and regions">
          <div className="overflow-x-auto">
            <table className="w-full text-[12px]">
              <thead><tr className="border-b border-line-subtle"><Th>Place</Th><Th>Mentioned</Th><Th>Avg. pos.</Th><Th>Cited</Th><Th>Sentiment +/−</Th><Th>Top competitor</Th><Th>Local sources</Th><Th>Location evidence</Th></tr></thead>
              <tbody>{locs.map((l) => (
                <tr key={l.location_key} className="border-b border-line-subtle">
                  <Td><button type="button" className="text-left font-medium text-accent hover:underline" onClick={() => setSelected(l.location_key)}>{l.label}</button></Td>
                  <Td><RateText rate={l.brand_mention_rate} /></Td><Td><MeanText mean={l.avg_brand_position} prefix="#" /></Td><Td><RateText rate={l.citation_frequency} compact /></Td>
                  <Td>{l.sentiment.distribution.positive} / {l.sentiment.distribution.negative}</Td>
                  <Td>{topCompetitor(l.ranking) ? <>{topCompetitor(l.ranking)!.name} <RateText rate={topCompetitor(l.ranking)!.mention_rate} compact /></> : '—'}</Td>
                  <Td className="max-w-[220px] text-[11px]">{l.sources.top_urls.slice(0, 2).map((u) => <div key={u.canonical_url} className="truncate">{u.domain}</div>)}{!l.sources.top_urls.length && '—'}</Td>
                  <Td><LocationEvidence v={l.verification} /></Td>
                </tr>
              ))}</tbody>
            </table>
          </div>
          {q.data.country_baseline.length > 0 && (
            <p className="mt-2 text-[12px] text-ink-secondary">Country baseline: {q.data.country_baseline.map((b) => <span key={b.location_key}>{b.label} <RateText rate={b.brand_mention_rate} compact /> </span>)}</p>
          )}
        </Card>
      )}
      {pick && <LocationDetail loc={pick} openEvidence={openEvidence} />}
    </div>
  );
}

// ------------------------------------------------------------------------------ 4. regional prompt explorer
export function RegionalPromptExplorerView({ pid, filters, openEvidence, engineOrder }: ViewProps) {
  const prompts = usePrompts(pid);
  const multi = (prompts.data?.prompts ?? []).filter((p) => p.locations.length > 1);
  const [pidSel, setPidSel] = useState('');
  const promptId = pidSel || multi[0]?.prompt_id || null;
  const q = useGeoPrompt(pid, promptId, filters);
  if (!prompts.data) return <Loading q={prompts} />;
  if (!multi.length) return <Card><Empty>No prompt is monitored in more than one location yet.</Empty></Card>;
  const engines = Array.from(new Set((q.data?.locations ?? []).flatMap((l) => Object.keys(l.engines)))).sort((a, b) => engineOrder.indexOf(a) - engineOrder.indexOf(b));
  return (
    <div className="space-y-4">
      <select aria-label="Prompt" className={cn(sel, 'max-w-full')} value={promptId ?? ''} onChange={(e) => setPidSel(e.target.value)}>
        {multi.map((p) => <option key={p.prompt_id} value={p.prompt_id}>{p.prompt_text} ({p.locations.length} locations)</option>)}
      </select>
      {!q.data ? <Loading q={q} /> : (
        <>
          <Card title="What is asked in each location">
            <ul className="space-y-0.5 text-[12px]">{q.data.asked.map((a) => (
              <li key={a.label}><span className="text-ink-muted">{a.label}:</span> “{a.text}”{a.variant && <span className="text-ink-muted"> ({a.variant} version)</span>}</li>
            ))}</ul>
          </Card>
          <Card title="Answers side by side">
            <div className="overflow-x-auto">
              <table className="w-full text-[12px]">
                <thead><tr className="border-b border-line-subtle"><Th>Location</Th>{engines.map((e) => <Th key={e}>{e}</Th>)}</tr></thead>
                <tbody>{q.data.locations.map((l) => (
                  <tr key={l.location_key} className="border-b border-line-subtle">
                    <Td className="font-medium">{l.label}<div className="font-normal"><RateText rate={l.summary.brand_mention_rate} compact /> mentioned</div></Td>
                    {engines.map((e) => {
                      const c = l.engines[e];
                      if (!c) return <Td key={e}><span className="text-ink-muted">—</span></Td>;
                      return (
                        <Td key={e} className="min-w-[200px]">
                          {c.status !== 'SUCCESS' ? <span className="text-ink-muted">{c.status.toLowerCase()}</span> : (
                            <>
                              <Flag value={c.mentioned} yes={c.position ? `Mentioned #${c.position}` : 'Mentioned'} no="Not mentioned" />
                              {c.recommended && <div className="text-[11px]">Recommended</div>}
                              {c.cited && <div className="text-[11px]">Your page cited</div>}
                              {c.competitors.length > 0 && <div className="text-[11px] text-ink-secondary">{c.competitors.slice(0, 3).map((x) => `${x.name}${x.position ? ` #${x.position}` : ''}`).join(', ')}</div>}
                              {c.cited_urls.length > 0 && <div className="truncate text-[11px] text-ink-muted">{c.cited_urls.slice(0, 2).map((u) => u.domain).join(', ')}</div>}
                            </>
                          )}
                          <div className="text-[11px] text-ink-muted">{LEVEL_LABEL[c.applied_level ?? 'none']} · {STRENGTH_LABEL[c.evidence_strength ?? 'none'] ?? '—'}</div>
                          <button type="button" className="text-[11px] text-accent hover:underline" onClick={() => openEvidence(c.observation_id)}>Evidence</button>
                        </Td>
                      );
                    })}
                  </tr>
                ))}</tbody>
              </table>
            </div>
          </Card>
        </>
      )}
    </div>
  );
}

// ------------------------------------------------------------------------------ 5. local competitor rankings
export function LocalRankingsView({ pid, filters }: ViewProps) {
  const q = useGeoRankings(pid, filters);
  if (!q.data) return <Loading q={q} />;
  if (!q.data.locations.length) return <Card><Empty>No observations yet.</Empty></Card>;
  return (
    <div className="grid gap-4 xl:grid-cols-2">
      {q.data.locations.map((l) => (
        <Card key={l.location_key} title={l.label} actions={<span className="text-[11px] text-ink-muted">{l.observations.valid} valid answers</span>}>
          <RankingTable rows={l.ranking} />
          <div className="mt-2"><LocationEvidence v={l.verification} /></div>
        </Card>
      ))}
    </div>
  );
}

// ------------------------------------------------------------------------------ 6. regional citation history
export function RegionalCitationHistoryView({ pid, filters, openEvidence }: ViewProps) {
  const [granularity, setGranularity] = useState('day');
  const q = useGeoCitationHistory(pid, filters, granularity);
  const order = useLocationOrder(q.data?.series);
  if (!q.data) return <Loading q={q} />;
  const changes = (['acquired', 'lost', 'competitor_gains', 'competitor_losses'] as const).flatMap((k) => q.data!.changes[k].map((i) => ({ kind: k, ...i })));
  const KIND: Record<string, string> = { acquired: 'Citation acquired', lost: 'Citation lost', competitor_gains: 'Competitor gained', competitor_losses: 'Competitor lost' };
  return (
    <div className="space-y-4">
      <select aria-label="Granularity" className={sel} value={granularity} onChange={(e) => setGranularity(e.target.value)}>
        <option value="day">Daily</option><option value="week">Weekly</option><option value="month">Monthly</option>
      </select>
      <Card title="Share of answers citing your pages, by location">
        <PercentLines series={q.data.series.slice(0, 8).map((s) => ({ key: s.location_key, label: s.label, color: colorFor(s.location_key, order),
          values: Object.fromEntries(s.points.map((p) => [p.bucket, p.citation_rate.value])) }))} />
        {q.data.series.length > 8 && <p className="text-[11px] text-ink-muted">Showing the first 8 locations; filter by country to see others.</p>}
      </Card>
      <Card title="Citation changes by location">
        {changes.length ? (
          <table className="w-full text-[12px]">
            <thead><tr className="border-b border-line-subtle"><Th>Location</Th><Th>Change</Th><Th>Prompt</Th><Th>Engine</Th><Th>Detail</Th><Th>Evidence</Th></tr></thead>
            <tbody>{changes.map((c, i) => (
              <tr key={i} className="border-b border-line-subtle">
                <Td>{q.data!.series.find((s) => s.location_key === c.location_key)?.label ?? c.location_key}</Td><Td>{KIND[c.kind]}</Td>
                <Td className="max-w-[240px]">{c.prompt_text}</Td><Td>{c.engine_key}</Td><Td className="max-w-[240px] truncate">{c.url ?? c.name}</Td>
                <Td><button type="button" className="text-accent hover:underline" onClick={() => openEvidence(c.previous_observation_id)}>before</button>{' · '}
                  <button type="button" className="text-accent hover:underline" onClick={() => openEvidence(c.current_observation_id)}>after</button></Td>
              </tr>
            ))}</tbody>
          </table>
        ) : <Empty>No like-for-like citation changes between this period and the previous one.</Empty>}
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------ 7. geographic opportunities
export function GeoOpportunitiesView({ pid, filters, openEvidence }: ViewProps) {
  const q = useGeoOpportunities(pid, filters);
  const send = useAivMutation<{ location_key: string }, { content_item: { item_id: string } }>(pid, 'post', () => '/geo/opportunities/send-to-studio', (b) => ({ ...b, days: filters.days }));
  const [sent, setSent] = useState<Record<string, boolean>>({});
  if (!q.data) return <Loading q={q} />;
  const o = q.data;
  const ev = (ids: string[]) => ids[0] ? <button type="button" className="text-accent hover:underline" onClick={() => openEvidence(ids[0]!)}>Evidence</button> : null;
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        <MetricTile label="Competitor-dominated">{o.counts.competitor_dominated}</MetricTile>
        <MetricTile label="Brand absent">{o.counts.brand_absent}</MetricTile>
        <MetricTile label="Citations declining">{o.counts.citations_declining}</MetricTile>
        <MetricTile label="Local publications">{o.counts.local_publications}</MetricTile>
        <MetricTile label="Pages lack local info" sub={o.customer_pages_checked === null ? 'Run an audit to check' : `${o.customer_pages_checked} pages checked`}>{o.counts.pages_lack_local_info}</MetricTile>
      </div>
      <p className="text-[11px] text-ink-muted">A location is assessed once it has at least {o.thresholds.min_valid_answers} valid answers. Dominance: a competitor mentioned {o.thresholds.competitor_dominance_pts}+ points more often than you. Decline: citation frequency down {o.thresholds.citation_decline_pts}+ points versus the previous period.</p>
      <Card title="Geographic content opportunities">
        {o.content_opportunities.length ? o.content_opportunities.map((c) => (
          <div key={c.location_key} className="border-b border-line-subtle py-3 text-[12px] last:border-0">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <strong>{c.label}</strong>
              <span className="text-[11px] uppercase text-ink-muted">{c.priority} priority</span>
            </div>
            <p className="text-ink-secondary">Why: {c.reasons.join('; ')}.</p>
            <ol className="mt-1 list-decimal space-y-0.5 pl-5">{c.recommendations.map((r, i) => <li key={i}>{r}</li>)}</ol>
            <div className="mt-2 flex items-center gap-3">
              {ev(c.observation_ids)}
              <button type="button" disabled={send.isPending || sent[c.location_key]} className="rounded-control bg-accent px-2.5 py-1 text-[12px] font-medium text-white hover:bg-accent-hover disabled:opacity-50"
                onClick={() => send.mutate({ location_key: c.location_key }, { onSuccess: () => setSent((s) => ({ ...s, [c.location_key]: true })) })}>
                {sent[c.location_key] ? 'Sent to Content Studio' : 'Send to GEO Content Studio'}
              </button>
            </div>
          </div>
        )) : <Empty>No geographic content opportunity in this period.</Empty>}
        {send.error && <p className="text-[11px] text-status-failed">{String((send.error as Error).message)}</p>}
      </Card>
      <div className="grid gap-4 xl:grid-cols-2">
        <Card title="Markets where competitors dominate">
          {o.competitor_dominated.length ? (
            <table className="w-full text-[12px]"><thead><tr className="border-b border-line-subtle"><Th>Location</Th><Th>Competitor</Th><Th>Them</Th><Th>You</Th><Th /></tr></thead>
              <tbody>{o.competitor_dominated.map((d, i) => (
                <tr key={i} className="border-b border-line-subtle"><Td>{d.label}</Td><Td>{d.name}</Td><Td><RateText rate={d.competitor_mention_rate} compact /></Td><Td><RateText rate={d.brand_mention_rate} compact /></Td><Td>{ev(d.observation_ids)}</Td></tr>
              ))}</tbody></table>
          ) : <Empty>None.</Empty>}
        </Card>
        <Card title="Cities where you are absent">
          {o.brand_absent.length ? (
            <ul className="space-y-1 text-[12px]">{o.brand_absent.map((d) => (
              <li key={d.location_key}>{d.label}: {d.valid_answers} answers, none mention you{d.competitors_present.length ? `; ${d.competitors_present.join(', ')} appear` : ''}. {ev(d.observation_ids)}</li>
            ))}</ul>
          ) : <Empty>None.</Empty>}
        </Card>
        <Card title="Regions where citations are declining">
          {o.citations_declining.length ? (
            <ul className="space-y-1 text-[12px]">{o.citations_declining.map((d) => (
              <li key={d.location_key}>{d.label}: <RateText rate={d.previous} compact /> → <RateText rate={d.current} compact /> (−{d.drop_pts} pts) {ev(d.observation_ids)}</li>
            ))}</ul>
          ) : <Empty>None.</Empty>}
        </Card>
        <Card title="Where local publications shape answers">
          {o.local_publications.length ? o.local_publications.map((d) => (
            <div key={d.location_key} className="mb-2 text-[12px]">
              <strong>{d.label}</strong> <span className="text-ink-muted">(<RateText rate={d.share_of_citations} compact /> of citations)</span>
              <ul className="ml-4 list-disc">{d.publications.map((p) => <li key={p.domain}>{p.domain} <CategoryBadge category={p.category} /> ×{p.citations} <span className="text-ink-muted">({p.why.join(', ')})</span></li>)}</ul>
            </div>
          )) : <Empty>None.</Empty>}
        </Card>
      </div>
      <Card title="Markets where your pages lack local information">
        {o.customer_pages_checked === null ? <Empty>Run an audit of your site to check local coverage on your pages.</Empty>
          : o.pages_lack_local_info.length ? (
            <ul className="space-y-1 text-[12px]">{o.pages_lack_local_info.map((d) => (
              <li key={d.location_key}>{d.label}: none of {d.pages_checked} crawled pages names {d.terms.join(' / ')}.</li>
            ))}</ul>
          ) : <Empty>Every monitored city or region is named on at least one of your pages.</Empty>}
      </Card>
    </div>
  );
}

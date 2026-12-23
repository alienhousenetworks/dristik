import { useEffect, useState } from 'react';
import { X } from 'lucide-react';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { relativeTime } from '@/components/measurement/types';
import { useAcknowledgeAlert, useEvaluateAlerts, useProjectAlerts } from '@/features/projects/api';
import type { ViewProps } from '../AiVisibilityPage';
import { useCitationRecords, useObservation, useObservations } from '../api';
import { CategoryBadge, SourceStateText } from './SourceViews';
import { ObservationPerception } from './PerceptionViews';
import { Card, Flag, ObsStatus, locationLabel } from '../components';

const PAGE = 50;
const sel = 'rounded-control border border-line-subtle bg-surface px-2 py-1 text-[12px]';
const AI_RULES = new Set(['prompt_visibility_lost', 'engine_visibility_decline', 'ai_visibility_drop', 'competitor_overtook', 'lost_ai_citation']);

function Highlight({ text, terms }: { text: string; terms: string[] }) {
  const clean = terms.filter((t) => t && t.length >= 2);
  if (!clean.length) return <>{text}</>;
  const re = new RegExp(`(${clean.map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|')})`, 'gi');
  return <>{text.split(re).map((part, i) => (i % 2 ? <mark key={i} className="rounded bg-accent-soft px-0.5 text-ink-primary">{part}</mark> : part))}</>;
}

function AllSources({ pid, observationId, telemetry }: { pid: string; observationId: string; telemetry?: string | null }) {
  const q = useCitationRecords(pid, { days: 730 }, { observation_id: observationId, limit: 200 });
  const recs = q.data?.records ?? [];
  if (!recs.length) return null;
  return (
    <div>
      <h3 className="mb-1 font-semibold">All sources ({recs.length})</h3>
      <p className="mb-1 text-[11px] text-ink-muted">
        {telemetry === 'exposed' ? 'This engine exposed what it retrieved, so retrieved-but-not-cited sources are shown.' : 'This engine does not expose retrieval; only the sources it displayed are known.'}
      </p>
      <table className="w-full"><tbody>{recs.map((r) => (
        <tr key={r.citation_id} className="border-b border-line-subtle align-top">
          <td className="py-1 pr-2">{r.position ? `#${r.position}` : '—'}</td>
          <td className="max-w-[260px] py-1 pr-2"><a href={r.url} target="_blank" rel="noreferrer noopener" className="break-all text-accent hover:underline">{r.title || r.canonical_url}</a>
            {r.answer_segments[0] && <div className="text-[11px] text-ink-muted">“{r.answer_segments[0]}”</div>}</td>
          <td className="py-1 pr-2"><CategoryBadge category={r.category} /></td>
          <td className="py-1"><SourceStateText state={r.state} retrieval={r.retrieval_state} /></td>
        </tr>
      ))}</tbody></table>
    </div>
  );
}

export function EvidenceDrawer({ pid, observationId, onClose }: { pid: string; observationId: string | null; onClose: () => void }) {
  const q = useObservation(pid, observationId);
  useEffect(() => {
    if (!observationId) return;
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [observationId, onClose]);
  if (!observationId) return null;
  const o = q.data;
  const passages = o?.extraction?.brand.passages ?? [];
  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-black/20" onClick={onClose}>
      <aside role="dialog" aria-modal="true" aria-label="Response evidence" className="h-full w-full max-w-[720px] overflow-y-auto bg-surface p-5 shadow-drawer" onClick={(e) => e.stopPropagation()}>
        <div className="mb-3 flex items-start justify-between gap-3">
          <h2 className="text-[16px] font-semibold">Response evidence</h2>
          <button type="button" onClick={onClose} aria-label="Close" className="rounded-control p-1 hover:bg-elevated"><X className="h-4 w-4" /></button>
        </div>
        {q.isLoading && <LoadingSkeleton rows={6} />}
        {q.error ? <ErrorState error={q.error} /> : null}
        {o && (
          <div className="space-y-4 text-[12px]">
            <p className="text-[14px] text-ink-primary">“{o.prompt_text}” <span className="text-[11px] text-ink-muted">v{o.prompt_version}</span></p>
            <dl className="grid grid-cols-2 gap-x-4 gap-y-1 md:grid-cols-3">
              <div><dt className="text-ink-muted">Engine</dt><dd>{o.engine_key}</dd></div>
              <div><dt className="text-ink-muted">Collection</dt><dd>{o.collection ?? '—'} {o.method_id && <span className="text-ink-muted">({o.method_id})</span>}</dd></div>
              <div><dt className="text-ink-muted">Model</dt><dd>{o.model_version || 'not exposed'}</dd></div>
              <div><dt className="text-ink-muted">Observed</dt><dd>{new Date(o.observed_at).toLocaleString()}</dd></div>
              <div><dt className="text-ink-muted">Status</dt><dd><ObsStatus status={o.status} /> {o.attempts > 1 && <span className="text-ink-muted">after {o.attempts} attempts</span>}</dd></div>
              <div><dt className="text-ink-muted">Latency</dt><dd>{o.latency_ms ? `${Math.round(o.latency_ms)} ms` : '—'}</dd></div>
              <div><dt className="text-ink-muted">Requested location</dt><dd>{locationLabel(o.location_key)}</dd></div>
              <div><dt className="text-ink-muted">Verified location</dt><dd>{o.verified_geo ? `${o.verified_geo.country} (${o.verified_geo.source})` : 'not verified'} · <span className="text-ink-muted">{o.geo_status}</span></dd></div>
            </dl>
            {o.sent_prompt && o.sent_prompt !== o.prompt_text && (
              <p className="text-[12px]"><span className="text-ink-muted">Asked: </span>“{o.sent_prompt}”{o.prompt_variant && <span className="text-ink-muted"> ({o.prompt_variant} version)</span>}</p>
            )}
            {o.geo_verification && (
              <div className="rounded-control bg-elevated p-2 text-[12px]">
                <h3 className="mb-1 font-semibold">Location check</h3>
                <p>
                  Requested {o.geo_verification.requested.level}; targeted as <strong>{o.geo_verification.applied.level}</strong>
                  {o.geo_verification.applied.provider_value && <> via “{o.geo_verification.applied.provider_value}”</>}
                  {o.geo_verification.applied.hinted_in_prompt && ' (also stated in the prompt)'}.
                  {' '}Evidence: <strong>{o.geo_verification.evidence_strength}</strong>, verdict: {o.geo_verification.verdict.replace(/_/g, ' ')}.
                </p>
                {o.geo_verification.signals.length > 0 && (
                  <ul className="mt-1 list-disc pl-5">{o.geo_verification.signals.map((sg, i) => (
                    <li key={i}>{sg.supports === true ? 'Supports' : sg.supports === false ? 'Contradicts' : 'Not counted'}: {sg.signal.replace(/_/g, ' ')}, {sg.detail}</li>
                  ))}</ul>
                )}
                <ul className="mt-1 text-[11px] text-ink-muted">{o.geo_verification.limitations.map((l) => <li key={l}>{l}</li>)}</ul>
              </div>
            )}
            {o.error && <p className="rounded-control bg-elevated p-2 text-status-failed">{o.error}</p>}
            {o.status === 'SUCCESS' && (
              <>
                <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
                  <div>Mentioned<div><Flag value={o.brand_mentioned} /></div></div>
                  <div>Recommended<div><Flag value={o.brand_recommended} /></div></div>
                  <div>Position<div>{o.brand_position ? `#${o.brand_position}` : '—'}{o.brand_list_rank ? ` (list #${o.brand_list_rank})` : ''}</div></div>
                  <div>Cited<div><Flag value={o.brand_cited} yes={o.brand_citation_position ? `Yes, #${o.brand_citation_position}` : 'Yes'} /></div></div>
                  <div>Sentiment<div>{o.sentiment ?? '—'}{o.sentiment_score !== null && o.sentiment_score !== undefined ? ` (${Math.round(50 + 50 * o.sentiment_score)}/100)` : ''}</div></div>
                </div>
                <div>
                  <h3 className="mb-1 font-semibold">Perception passages</h3>
                  <ObservationPerception pid={pid} filters={{ days: 30 }} observationId={o.observation_id} />
                </div>
                {passages.length > 0 && (
                  <div>
                    <h3 className="mb-1 font-semibold">Supporting passages</h3>
                    <ul className="list-disc space-y-1 pl-5">{passages.map((p, i) => <li key={i}>{p}</li>)}</ul>
                  </div>
                )}
                {o.competitors.length > 0 && (
                  <div>
                    <h3 className="mb-1 font-semibold">Competitors in this response</h3>
                    <table className="w-full"><tbody>{o.competitors.map((c) => (
                      <tr key={c.hostname} className="border-b border-line-subtle">
                        <td className="py-1 pr-3">{c.name}</td><td className="py-1 pr-3"><Flag value={c.mentioned} yes={c.position ? `Mentioned #${c.position}` : 'Mentioned'} no="Not mentioned" /></td>
                        <td className="py-1 pr-3"><Flag value={c.recommended} yes="Recommended" no="Not recommended" /></td><td className="py-1 pr-3"><Flag value={c.cited} yes="Cited" no="Not cited" /></td>
                      </tr>))}</tbody></table>
                  </div>
                )}
                <div>
                  <h3 className="mb-1 font-semibold">Citations ({o.citations.length})</h3>
                  <ol className="list-decimal space-y-0.5 pl-5">
                    {o.citations.map((c) => (
                      <li key={c.url}><a href={c.url} target="_blank" rel="noreferrer noopener" className="text-accent hover:underline break-all">{c.url}</a> <span className="text-ink-muted">· {c.ownership === 'owned' ? 'yours' : c.ownership === 'competitor' ? `competitor (${c.competitor})` : 'third party'}</span>
                        {c.state && <div><SourceStateText state={c.state} retrieval={c.retrieval_state} />{c.citation_role && <span className="text-[11px] text-ink-muted"> · {c.citation_role}</span>}</div>}</li>
                    ))}
                  </ol>
                  {!o.citations.length && <p className="text-ink-muted">No sources were cited in the answer.</p>}
                </div>
                <AllSources pid={pid} observationId={o.observation_id} telemetry={o.retrieval_telemetry} />
                {o.text_links && o.text_links.length > 0 && (
                  <div>
                    <h3 className="mb-1 font-semibold">Links written in the answer text</h3>
                    <p className="mb-1 text-[11px] text-ink-muted">Not counted as citations: the engine did not return them as sources.</p>
                    <ul className="space-y-0.5">{o.text_links.map((u) => <li key={u} className="break-all">{u}</li>)}</ul>
                  </div>
                )}
              </>
            )}
            <div>
              <h3 className="mb-1 font-semibold">Original response</h3>
              <pre className="max-h-[480px] overflow-auto whitespace-pre-wrap rounded-control bg-elevated p-3 font-sans text-[12px] leading-relaxed">
                {o.raw_content ? <Highlight text={o.raw_content} terms={o.competitors.map((c) => c.name)} /> : <span className="text-ink-muted">{o.status === 'SUCCESS' ? 'The engine showed no answer for this query (for example, no AI Overview on the results page).' : 'No response was captured.'}</span>}
              </pre>
              {o.extraction && <p className="mt-1 text-[11px] text-ink-muted">Extraction method: {o.extraction.method} (whole-word matching; recommendation and sentiment are lexical).</p>}
            </div>
          </div>
        )}
      </aside>
    </div>
  );
}

export function EvidenceView({ pid, filters, openEvidence }: ViewProps) {
  const [status, setStatus] = useState(filters.status ?? '');
  const [mentioned, setMentioned] = useState<string>(filters.mentioned === undefined ? '' : String(filters.mentioned));
  const [page, setPage] = useState(0);
  useEffect(() => setStatus(filters.status ?? ''), [filters.status]);
  const q = useObservations(pid, filters, { status: status || undefined, mentioned: mentioned === '' ? undefined : mentioned === 'true', limit: PAGE, offset: page * PAGE });
  return (
    <Card title="Response evidence explorer" actions={
      <div className="flex gap-2">
        <select aria-label="Status" className={sel} value={status} onChange={(e) => { setStatus(e.target.value); setPage(0); }}>
          <option value="">All statuses</option><option value="SUCCESS">Observed</option><option value="FAILED">Failed</option>
          <option value="UNAVAILABLE">Unavailable</option><option value="EMPTY">Empty</option><option value="FAILED,UNAVAILABLE,EMPTY">Not valid</option>
        </select>
        <select aria-label="Mentioned" className={sel} value={mentioned} onChange={(e) => { setMentioned(e.target.value); setPage(0); }}>
          <option value="">Mentioned or not</option><option value="true">Brand mentioned</option><option value="false">Brand not mentioned</option>
        </select>
      </div>}>
      {q.isLoading ? <LoadingSkeleton rows={6} /> : q.error ? <ErrorState error={q.error} /> : (
        <>
          <div className="overflow-x-auto">
            <table className="w-full text-[12px]">
              <thead><tr className="border-b border-line-subtle text-left text-[12px] text-ink-muted">
                <th className="py-2 pr-3">When</th><th className="py-2 pr-3">Prompt</th><th className="py-2 pr-3">Engine</th><th className="py-2 pr-3">Location</th><th className="py-2 pr-3">Status</th><th className="py-2 pr-3">Mentioned</th><th className="py-2 pr-3">Cited</th><th className="py-2 pr-3">Excerpt</th>
              </tr></thead>
              <tbody>
                {(q.data?.observations ?? []).map((o) => (
                  <tr key={o.observation_id} className="cursor-pointer border-b border-line-subtle align-top hover:bg-elevated" onClick={() => openEvidence(o.observation_id)}>
                    <td className="whitespace-nowrap py-2 pr-3">{relativeTime(o.observed_at)}</td>
                    <td className="max-w-[260px] py-2 pr-3"><button type="button" className="text-left hover:text-accent">{o.prompt_text}</button></td>
                    <td className="py-2 pr-3">{o.engine_key}<div className="text-[11px] text-ink-muted">{o.model_version}</div></td>
                    <td className="py-2 pr-3">{locationLabel(o.location_key)}</td>
                    <td className="py-2 pr-3"><ObsStatus status={o.status} /></td>
                    <td className="py-2 pr-3"><Flag value={o.brand_mentioned} yes={o.brand_position ? `#${o.brand_position}` : 'Yes'} /></td>
                    <td className="py-2 pr-3"><Flag value={o.brand_cited} /></td>
                    <td className="max-w-[320px] py-2 pr-3 text-ink-secondary">{o.error ?? o.excerpt}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {!q.data?.observations.length && <p className="py-4 text-[12px] text-ink-muted">No observations match these filters.</p>}
          <div className="mt-2 flex items-center gap-2 text-[12px]">
            <button type="button" className={sel} disabled={page === 0} onClick={() => setPage((p) => p - 1)}>Previous</button>
            <span className="text-ink-muted">Page {page + 1}</span>
            <button type="button" className={sel} disabled={(q.data?.observations.length ?? 0) < PAGE} onClick={() => setPage((p) => p + 1)}>Next</button>
          </div>
        </>
      )}
    </Card>
  );
}

export function AlertsView({ pid, openEvidence }: ViewProps) {
  const [showAck, setShowAck] = useState(false);
  const q = useProjectAlerts(pid, showAck);
  const evaluate = useEvaluateAlerts(pid);
  const ack = useAcknowledgeAlert(pid);
  if (q.isLoading) return <LoadingSkeleton rows={4} />;
  if (q.error) return <ErrorState error={q.error} />;
  const alerts = (q.data?.alerts ?? []).filter((a) => AI_RULES.has(a.rule));
  const checks = (evaluate.data?.checks ?? []).filter((c) => AI_RULES.has(c.rule));
  return (
    <Card title="AI visibility alerts" actions={
      <div className="flex items-center gap-2 text-[12px]">
        <label className="inline-flex items-center gap-1"><input type="checkbox" checked={showAck} onChange={(e) => setShowAck(e.target.checked)} /> Show acknowledged</label>
        <button type="button" className={sel} disabled={evaluate.isPending} onClick={() => evaluate.mutate()}>Check now</button>
      </div>}>
      {checks.length > 0 && (
        <ul className="mb-3 space-y-0.5 text-[11px] text-ink-muted">{checks.map((c) => <li key={c.rule}>{q.data?.rule_labels?.[c.rule] ?? c.rule}: {c.status} — {c.reason}</li>)}</ul>
      )}
      {alerts.length ? (
        <ul className="space-y-3">
          {alerts.map((a) => {
            const lost = (a.evidence?.lost as { current_observation_id?: string; previous_observation_id?: string; engine?: string }[] | undefined) ?? [];
            return (
              <li key={a.alert_id} className="rounded-control border border-line-subtle p-3">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div>
                    <div className="text-[13px] font-medium">{a.title}</div>
                    <div className="text-[12px] text-ink-secondary">{a.detail}</div>
                    <div className="text-[11px] text-ink-muted">{a.severity} · {relativeTime(a.created_at)} · {q.data?.rule_labels?.[a.rule] ?? a.rule}</div>
                  </div>
                  {!a.acknowledged_at && <button type="button" className={sel} onClick={() => ack.mutate(a.alert_id)}>Acknowledge</button>}
                </div>
                {lost.length > 0 && (
                  <div className="mt-2 flex flex-wrap gap-2 text-[11px]">
                    {lost.slice(0, 6).map((l, i) => (
                      <span key={i}>{l.engine}: {l.previous_observation_id && <button type="button" className="text-accent hover:underline" onClick={() => openEvidence(l.previous_observation_id!)}>before</button>}{' / '}{l.current_observation_id && <button type="button" className="text-accent hover:underline" onClick={() => openEvidence(l.current_observation_id!)}>now</button>}</span>
                    ))}
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      ) : <p className="text-[12px] text-ink-muted">No AI visibility alerts. Alerts compare observations of the same prompt, engine and location; failed runs never trigger them.</p>}
      <p className="mt-3 text-[11px] text-ink-muted">Thresholds and webhook delivery are configured on the project alerts page.</p>
    </Card>
  );
}

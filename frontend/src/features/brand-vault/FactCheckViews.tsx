import { useState } from 'react';
import { relativeTime } from '@/components/measurement/types';
import {
  FACT_STATUSES, STATUS_LABELS, useBvMutation, useFactAlerts, useFactDashboard, useFactResults, useImpersonation,
  type Candidate, type FactAlert, type FactResult, type FactStatus,
} from './api';
import { Card, Empty, FactBadge, Loading, MutationError, RISK_TONE, Td, Th, Tile, btn, input, link, pct, primary, sel } from './ui';
import type { BvViewProps } from './BrandVaultPage';

function ResultRow({ r }: { r: FactResult }) {
  return (
    <tr className="border-t border-line-subtle">
      <Td><FactBadge status={r.status} /></Td>
      <Td>{r.statement ? <q className="italic">{r.statement}</q> : <span className="text-ink-muted">(nothing said)</span>}<span className="block text-[11px] text-ink-secondary">{r.explanation}</span></Td>
      <Td>{r.engine_key.replace(/_/g, ' ')}<span className="block text-[11px] text-ink-muted">{r.prompt_text}</span></Td>
      <Td>{relativeTime(r.observed_at)}</Td>
    </tr>
  );
}

function ResultsTable({ rows }: { rows: FactResult[] }) {
  if (!rows.length) return <Empty>No results.</Empty>;
  return (
    <table className="w-full text-[12px]">
      <thead><tr><Th>Result</Th><Th>What the AI said</Th><Th>Engine and prompt</Th><Th>When</Th></tr></thead>
      <tbody>{rows.map((r) => <ResultRow key={r.result_id} r={r} />)}</tbody>
    </table>
  );
}

// ------------------------------------------------------------------------------ dashboard
export function FactCheckDashboardView({ pid, days }: BvViewProps) {
  const q = useFactDashboard(pid, days);
  const [status, setStatus] = useState<FactStatus | ''>('');
  const res = useFactResults(pid, days, status || undefined);
  const run = useBvMutation<Record<string, never>, { checked: number }>(pid, 'post', () => '/factcheck/run');
  if (!q.data) return <Loading q={q} />;
  const d = q.data;
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Tile label="Accuracy" value={pct(d.accuracy.value)} sub={d.accuracy.denominator ? `${d.accuracy.numerator} of ${d.accuracy.denominator} checkable statements` : 'nothing checkable yet'} />
        <Tile label="Errors" value={pct(d.error_rate.value)} sub={`${d.statuses.CONTRADICTED} contradicted · ${d.statuses.OUTDATED} outdated`} />
        <Tile label="Unverifiable" value={d.statuses.UNVERIFIABLE} sub="no approved claim covers them; not errors" />
        <Tile label="Answers checked" value={d.answers_checked} sub={`last ${d.days} days`} />
      </div>
      <p className="text-[11px] text-ink-muted">{d.accuracy_basis}</p>
      <div className="grid gap-4 lg:grid-cols-3">
        <Card title="Results by status">
          <table className="w-full text-[12px]"><tbody>
            {FACT_STATUSES.map((s) => (
              <tr key={s} className="border-t border-line-subtle"><Td><button type="button" className="hover:underline" onClick={() => setStatus(s)}><FactBadge status={s} /></button></Td><Td className="text-right tabular-nums">{d.statuses[s]}</Td></tr>
            ))}
          </tbody></table>
        </Card>
        <Card title="Issue types">
          {!d.issues.length ? <Empty>No issues found.</Empty> : (
            <table className="w-full text-[12px]"><tbody>{d.issues.map((i) => <tr key={i.issue_type} className="border-t border-line-subtle"><Td>{i.label}</Td><Td className="text-right tabular-nums">{i.count}</Td></tr>)}</tbody></table>
          )}
        </Card>
        <Card title="Accuracy by engine">
          {!d.engines.length ? <Empty>No answers checked.</Empty> : (
            <table className="w-full text-[12px]"><tbody>{d.engines.map((e) => (
              <tr key={e.engine_key} className="border-t border-line-subtle"><Td>{e.engine_key.replace(/_/g, ' ')}</Td><Td className="text-right">{pct(e.accuracy.value)}<span className="block text-[11px] text-ink-muted">n={e.accuracy.denominator}</span></Td></tr>
            ))}</tbody></table>
          )}
        </Card>
      </div>
      {d.most_contested_claims.length > 0 && (
        <Card title="Approved claims AI gets wrong most often">
          <ul className="space-y-1 text-[12px]">{d.most_contested_claims.map((c) => <li key={c.claim_id}><span className="font-medium">{c.subject}</span>: {c.statement} <span className="text-ink-muted">· {c.results} wrong statements</span></li>)}</ul>
        </Card>
      )}
      <Card title={status ? `${STATUS_LABELS[status]} statements` : 'All checked statements'} actions={
        <div className="flex items-center gap-2">
          <select aria-label="Filter by result" className={sel} value={status} onChange={(e) => setStatus(e.target.value as FactStatus | '')}>
            <option value="">All results</option>{FACT_STATUSES.map((s) => <option key={s} value={s}>{STATUS_LABELS[s]}</option>)}
          </select>
          <button type="button" className={btn} disabled={run.isPending} onClick={() => run.mutate({})}>Check new answers now</button>
        </div>}>
        {run.data && <p role="status" className="mb-2 text-[12px]">Checked {run.data.checked} answers.</p>}
        {!res.data ? <Loading q={res} /> : <ResultsTable rows={res.data.results} />}
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------ alerts
const ALERT_STATUSES = ['open', 'acknowledged', 'resolved', 'dismissed'] as const;

export function FactAlertsView({ pid, days, kind }: BvViewProps & { kind: 'contradictions' | 'outdated' }) {
  const q = useFactAlerts(pid, kind, days);
  const set = useBvMutation<{ key: string; status: string; note: string }>(pid, 'put', () => '/alerts/status');
  const [show, setShow] = useState<'open' | 'all'>('open');
  if (!q.data) return <Loading q={q} />;
  const list = q.data.alerts.filter((a) => show === 'all' || a.status === 'open');
  const intro = kind === 'contradictions'
    ? 'AI answers that state something your approved claims say is wrong.'
    : 'AI answers repeating facts that used to be true: a superseded or retired claim, or a past price, service or certification.';
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-[12px] text-ink-secondary">{intro} {q.data.open} open.</p>
        <select aria-label="Show alerts" className={sel} value={show} onChange={(e) => setShow(e.target.value as 'open' | 'all')}><option value="open">Open only</option><option value="all">All</option></select>
      </div>
      {!list.length && <Card><Empty>{show === 'open' ? 'No open alerts.' : 'No alerts.'}</Empty></Card>}
      {list.map((a) => <AlertCard key={a.key} a={a} onStatus={(status, note) => set.mutate({ key: a.key, status, note })} busy={set.isPending} />)}
      <MutationError error={set.error} />
    </div>
  );
}

function AlertCard({ a, onStatus, busy }: { a: FactAlert; onStatus: (s: string, note: string) => void; busy: boolean }) {
  const [open, setOpen] = useState(false);
  const sevTone = a.severity === 'critical' ? 'text-severity-critical' : a.severity === 'high' ? 'text-severity-high' : 'text-severity-medium';
  return (
    <Card title={<span className="flex flex-wrap items-center gap-2"><span className={`text-[11px] font-semibold uppercase ${sevTone}`}>{a.severity}</span>{a.issue_label}<FactBadge status={a.status_type} /></span>}
      actions={<select aria-label="Alert status" className={sel} value={a.status} disabled={busy} onChange={(e) => onStatus(e.target.value, '')}>{ALERT_STATUSES.map((s) => <option key={s} value={s}>{s}</option>)}</select>}>
      <div className="grid gap-3 text-[12px] md:grid-cols-2">
        <div><span className="text-[11px] font-medium uppercase tracking-wide text-ink-muted">AI said</span><p>{a.ai_values.map((v) => v.raw).join(', ') || a.results[0]?.statement}</p></div>
        <div><span className="text-[11px] font-medium uppercase tracking-wide text-ink-muted">Approved fact</span><p>{a.claim ? `${a.claim.statement}${a.claim.status !== 'approved' ? ` (${a.claim.status} v${a.claim.version})` : ''}` : '—'}</p></div>
      </div>
      <p className="mt-2 text-[12px] text-ink-secondary">{a.explanation}</p>
      <p className="mt-1 text-[11px] text-ink-muted">{a.answers} answers · {a.engines.map((e) => e.replace(/_/g, ' ')).join(', ')} · first seen {relativeTime(a.first_seen)}, last {relativeTime(a.last_seen)}</p>
      <button type="button" className={`${link} mt-1 text-[12px]`} onClick={() => setOpen(!open)}>{open ? 'Hide answers' : 'Show answers'}</button>
      {open && <div className="mt-2"><ResultsTable rows={a.results} /></div>}
    </Card>
  );
}

// ------------------------------------------------------------------------------ impersonation
const VERDICT_TEXT: Record<string, string> = {
  impersonation_risk: 'Impersonation risk', similar_name_business: 'Similar-named business', competitor: 'Competitor',
  redirects_to_official: 'Redirects to your site', parked: 'Parked / for sale', unreachable: 'No readable page',
  uses_brand_name: 'Mentions your brand', unrelated: 'Unrelated', unverified_social_profile: 'Unverified social profile', unchecked: 'Not checked yet',
};
const REVIEW = ['open', 'confirmed', 'dismissed', 'official', 'competitor'] as const;

export function ImpersonationView({ pid, days }: BvViewProps) {
  const q = useImpersonation(pid, days);
  const discover = useBvMutation<{ check_variants: boolean }, { discovered: Record<string, number>; checked: number }>(pid, 'post', () => '/impersonation/discover');
  const add = useBvMutation<{ target: string }, Candidate>(pid, 'post', () => '/impersonation/candidates');
  const recheck = useBvMutation<{ candidate_ids: string[] }>(pid, 'post', () => '/impersonation/check');
  const review = useBvMutation<{ id: string; status: string; note: string }>(pid, 'put', (b) => `/impersonation/${b.id}/review`, ({ status, note }) => ({ status, note }));
  const [target, setTarget] = useState('');
  if (!q.data) return <Loading q={q} />;
  const d = q.data;
  return (
    <div className="space-y-4">
      <Card title="Look for impersonation" actions={
        <button type="button" className={primary} disabled={discover.isPending} onClick={() => discover.mutate({ check_variants: true })}>{discover.isPending ? 'Scanning…' : 'Scan AI answers and look-alike domains'}</button>}>
        <p className="text-[12px] text-ink-secondary">{d.method}</p>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <input aria-label="Domain or URL to check" className={`${input} max-w-sm`} placeholder="suspicious-domain.com or https://…" value={target} onChange={(e) => setTarget(e.target.value)} />
          <button type="button" className={btn} disabled={target.length < 3 || add.isPending} onClick={() => add.mutate({ target }, { onSuccess: () => setTarget('') })}>Check this</button>
        </div>
        {discover.data && <p role="status" className="mt-2 text-[12px]">Found {Object.entries(discover.data.discovered).map(([k, v]) => `${v} ${k.replace(/_/g, ' ')}`).join(', ')}; checked {discover.data.checked}.</p>}
        <MutationError error={discover.error ?? add.error ?? recheck.error ?? review.error} />
      </Card>
      <Card title={`Candidates (${d.candidates.length})`}>
        {!d.candidates.length ? <Empty>No candidates yet. Run a scan, or add a domain you are worried about.</Empty> : (
          <table className="w-full text-[12px]">
            <thead><tr><Th>Target</Th><Th>Verdict</Th><Th>Why</Th><Th>Found in</Th><Th>Review</Th></tr></thead>
            <tbody>{d.candidates.map((c) => (
              <tr key={c.candidate_id} className="border-t border-line-subtle">
                <Td><span className="font-medium">{c.target}</span><span className="block text-[11px] text-ink-muted">{c.kind.replace('_', ' ')} · similarity {c.similarity.score ?? '—'}</span></Td>
                <Td><span className={`font-medium ${RISK_TONE[c.risk] ?? ''}`}>{VERDICT_TEXT[c.verdict] ?? c.verdict}</span><span className="block text-[11px] text-ink-muted">risk: {c.risk}{c.checked_at ? ` · checked ${relativeTime(c.checked_at)}` : ''}</span></Td>
                <Td>{c.check ? <><p>{c.check.explanation}</p><ul className="mt-1 list-disc pl-4 text-[11px] text-ink-secondary">{c.check.signals.filter(Boolean).map((s) => <li key={s}>{s}</li>)}</ul></> : <span className="text-ink-muted">{c.similarity.reason}</span>}</Td>
                <Td>{c.sources.slice(0, 3).map((s, i) => <span key={i} className="block text-[11px]">{s.type.replace(/_/g, ' ')}{s.detail ? `: ${s.detail.slice(0, 60)}` : ''}</span>)}</Td>
                <Td>
                  <select aria-label={`Review ${c.target}`} className={sel} value={c.review_status} disabled={review.isPending} onChange={(e) => review.mutate({ id: c.candidate_id, status: e.target.value, note: '' })}>
                    {REVIEW.map((r) => <option key={r} value={r}>{r === 'official' ? 'ours (official)' : r}</option>)}
                  </select>
                  <button type="button" className={`${btn} mt-1 block`} disabled={recheck.isPending} onClick={() => recheck.mutate({ candidate_ids: [c.candidate_id] })}>Re-check</button>
                </Td>
              </tr>
            ))}</tbody>
          </table>
        )}
      </Card>
      <Card title="AI answers pointing to look-alike sites or misattributing your brand">
        <ResultsTable rows={d.ai_answer_findings} />
      </Card>
    </div>
  );
}

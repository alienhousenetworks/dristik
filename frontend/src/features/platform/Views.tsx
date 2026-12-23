import { useState } from 'react';
import { useAuth } from '@/features/auth-public/useAuth';
import { Card, Empty, Loading, Td, Th, Tile, btn, input, primary, sel } from '@/features/brand-vault/ui';
import {
  actions, errText, num, useAct, useBudgets, useCalls, useClasses, useEntities, useExecutions, useHealth, useRecent, useTrace, useUnitCosts, useUsage, usd,
  type Agg, type Budget, type UnitStat, type Check, type Envelope, type Execution,
} from './api';

type Go = (v: string, extra?: Record<string, string>) => void;

const CLASS_TONE: Record<string, string> = {
  RAW: 'bg-elevated text-ink-primary', MEASURED: 'bg-status-ok-bg text-status-ok', DERIVED: 'bg-status-info-bg text-status-info',
  ESTIMATED: 'bg-status-degraded-bg text-status-degraded', EXTERNAL: 'bg-provenance-ai-bg text-provenance-ai', CUSTOMER_SUPPLIED: 'bg-provenance-external-bg text-provenance-external',
};
const STATUS_TONE: Record<string, string> = {
  succeeded: 'bg-status-ok-bg text-status-ok', running: 'bg-status-info-bg text-status-info', queued: 'bg-elevated text-ink-secondary', waiting: 'bg-status-degraded-bg text-status-degraded',
  partial: 'bg-status-degraded-bg text-status-degraded', failed: 'bg-status-failed-bg text-status-failed', cancelled: 'bg-elevated text-ink-secondary',
  pass: 'bg-status-ok-bg text-status-ok', warn: 'bg-status-degraded-bg text-status-degraded', fail: 'bg-status-failed-bg text-status-failed', error: 'bg-status-failed-bg text-status-failed',
  not_applicable: 'bg-elevated text-ink-secondary', ok: 'bg-status-ok-bg text-status-ok', warning: 'bg-status-degraded-bg text-status-degraded', exceeded: 'bg-status-failed-bg text-status-failed',
};

export function Pill({ v, text }: { v: string; text?: string }) {
  return <span className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${STATUS_TONE[v] ?? CLASS_TONE[v] ?? 'bg-elevated text-ink-secondary'}`}>{text ?? v.replace(/_/g, ' ')}</span>;
}

function Err({ e }: { e: unknown }) {
  return e ? <div role="alert" className="text-[11px] text-status-failed">{errText(e)}</div> : null;
}

const when = (s: string | null | undefined) => (s ? new Date(s).toLocaleString() : '—');

// ------------------------------------------------------------------------------ AI usage and cost
function AggTable({ rows, keyLabel, labels }: { rows: Agg[]; keyLabel: string; labels?: Record<string, string> }) {
  if (!rows.length) return <Empty>No AI calls in this period.</Empty>;
  return (
    <table className="w-full text-[12px]">
      <thead><tr><Th>{keyLabel}</Th><Th>Calls</Th><Th>Input tokens</Th><Th>Output tokens</Th><Th>Cached</Th><Th>Cost</Th><Th>of which billed</Th><Th>Unpriced</Th><Th>Errors</Th></tr></thead>
      <tbody>{rows.map((r) => (
        <tr key={String(r.key ?? r.day)}>
          <Td>{r.label ?? labels?.[String(r.key)] ?? r.key ?? r.day}</Td><Td>{num(r.calls)}</Td><Td>{num(r.input_tokens)}</Td><Td>{num(r.output_tokens)}</Td>
          <Td>{num(r.cached_tokens)}</Td><Td>{usd(r.cost_usd)}</Td><Td>{usd(r.actual_usd)}</Td><Td>{num(r.unpriced)}</Td><Td>{num(r.errors)}</Td>
        </tr>))}</tbody>
    </table>
  );
}

function BudgetForm({ features, jobFeatures }: { features: Record<string, string>; jobFeatures: string[] }) {
  const [b, setB] = useState<{ scope: 'ai' | 'jobs'; feature: string; period: 'day' | 'month'; enforcement: 'block' | 'warn'; limit: string; kind: string }>(
    { scope: 'ai', feature: '*', period: 'month', enforcement: 'block', limit: '', kind: 'limit_usd' });
  const save = useAct(actions.putBudget);
  const opts = b.scope === 'ai' ? Object.entries(features) : jobFeatures.map((f) => [f, f] as [string, string]);
  const kinds = b.scope === 'ai' ? [['limit_usd', 'Spend (USD)'], ['limit_calls', 'Model calls']] : [['limit_jobs', 'Jobs per period'], ['max_concurrent', 'Concurrent jobs']];
  const submit = () => save.mutate({ scope: b.scope, feature: b.feature, period: b.period, enforcement: b.enforcement, [b.kind]: Number(b.limit) });
  return (
    <div className="flex flex-wrap items-end gap-2 text-[12px]">
      <label>Scope <select aria-label="Budget scope" className={sel} value={b.scope}
        onChange={(e) => { const scope = e.target.value as 'ai' | 'jobs'; setB({ ...b, scope, feature: '*', kind: scope === 'ai' ? 'limit_usd' : 'max_concurrent' }); }}>
        <option value="ai">AI spend</option><option value="jobs">Background jobs</option></select></label>
      <label>Feature <select aria-label="Budget feature" className={sel} value={b.feature} onChange={(e) => setB({ ...b, feature: e.target.value })}>
        <option value="*">All features</option>{opts.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
      <label>Limit <select aria-label="Limit kind" className={sel} value={b.kind} onChange={(e) => setB({ ...b, kind: e.target.value })}>
        {kinds.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
      <input aria-label="Limit value" className={`${input} w-24`} inputMode="decimal" value={b.limit} onChange={(e) => setB({ ...b, limit: e.target.value })} />
      {b.kind !== 'max_concurrent' && <label>per <select aria-label="Budget period" className={sel} value={b.period} onChange={(e) => setB({ ...b, period: e.target.value as 'day' | 'month' })}>
        <option value="day">day</option><option value="month">month</option></select></label>}
      <label>When reached <select aria-label="Enforcement" className={sel} value={b.enforcement} onChange={(e) => setB({ ...b, enforcement: e.target.value as 'block' | 'warn' })}>
        <option value="block">block new work</option><option value="warn">warn only</option></select></label>
      <button type="button" className={primary} disabled={!b.limit || Number.isNaN(Number(b.limit)) || save.isPending} onClick={submit}>Save limit</button>
      <Err e={save.error} />
    </div>
  );
}

function limitText(b: Budget) {
  if (b.limit_usd !== null) return `${usd(b.limit_usd, 2)} / ${b.period}`;
  if (b.limit_calls !== null) return `${num(b.limit_calls)} calls / ${b.period}`;
  if (b.limit_jobs !== null) return `${num(b.limit_jobs)} jobs / ${b.period}`;
  return `${num(b.max_concurrent)} at once`;
}

function UnitRows({ rows }: { rows: (UnitStat & { name: string })[] }) {
  if (!rows.length) return <Empty>No priced AI calls in this period.</Empty>;
  return (
    <table className="w-full text-[12px]">
      <thead><tr><Th>Unit</Th><Th>Samples</Th><Th>p50</Th><Th>p90</Th><Th>Mean</Th><Th>Max</Th><Th>Total</Th></tr></thead>
      <tbody>{rows.map((r) => (
        <tr key={r.name}><Td>{r.name}</Td><Td>{num(r.samples)}</Td><Td>{usd(r.p50_usd, 4)}</Td><Td>{usd(r.p90_usd, 4)}</Td>
          <Td>{usd(r.mean_usd, 4)}</Td><Td>{usd(r.max_usd, 4)}</Td><Td>{usd(r.total_usd, 2)}</Td></tr>))}</tbody>
    </table>
  );
}

/** Real cost per check, per audit run and per project-month, measured from the ledger. */
export function UnitCostsCard({ days, staff }: { days: number; staff: boolean }) {
  const [allOrgs, setAllOrgs] = useState(false);
  const q = useUnitCosts(days, allOrgs);
  const d = q.data;
  const unpriced = d ? Object.values(d.unpriced_calls).reduce((a, b) => a + b, 0) : 0;
  return (
    <Card title="Cost per unit" actions={staff ? (
      <label className="flex items-center gap-1 text-[11px]"><input type="checkbox" checked={allOrgs} onChange={(e) => setAllOrgs(e.target.checked)} /> All organisations</label>
    ) : undefined}>
      <Loading q={q} />
      {d && <div className="space-y-3">
        <p className="text-[11px] text-ink-muted">{d.notes}{unpriced ? ` ${num(unpriced)} unpriced call(s) are not included.` : ''}{d.truncated ? ' Only the most recent calls were read.' : ''}</p>
        <div className="grid grid-cols-2 gap-3 md:grid-cols-3">
          <Tile label="One AI check (p90)" value={usd(d.per_call.find((r) => r.feature === 'ai_visibility')?.p90_usd ?? 0, 4)}
            sub={`p50 ${usd(d.per_call.find((r) => r.feature === 'ai_visibility')?.p50_usd ?? 0, 4)} · one prompt on one engine`} />
          <Tile label="One audit (p90)" value={usd(d.per_execution.find((r) => r.feature === 'site_audit')?.p90_usd ?? 0, 3)}
            sub={`p50 ${usd(d.per_execution.find((r) => r.feature === 'site_audit')?.p50_usd ?? 0, 3)} · per audit run`} />
          <Tile label="One project-month (p90)" value={usd(d.per_project_month.p90_usd, 2)} sub={`p50 ${usd(d.per_project_month.p50_usd, 2)} · ${num(d.per_project_month.samples)} project(s)`} />
        </div>
        <UnitRows rows={d.per_check_by_engine.map((r) => ({ ...r, name: `Check · ${r.engine}` }))} />
        <UnitRows rows={d.per_execution.map((r) => ({ ...r, name: `Run · ${r.label}` }))} />
      </div>}
      <Err e={q.error} />
    </Card>
  );
}

export function UsageView() {
  const [days, setDays] = useState(30);
  const q = useUsage(days);
  const me = useAuth().user;
  const budgets = useBudgets();
  const [feature, setFeature] = useState('');
  const calls = useCalls(feature || undefined);
  const del = useAct(actions.deleteBudget);
  const d = q.data;
  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2 text-[12px]">Period
        <select aria-label="Period" className={sel} value={days} onChange={(e) => setDays(Number(e.target.value))}>
          {[7, 30, 90, 365].map((n) => <option key={n} value={n}>Last {n} days</option>)}</select>
      </div>
      <Loading q={q} />
      {d && <>
        <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
          <Tile label="AI cost" value={usd(d.totals.cost_usd, 2)} sub={`${usd(d.totals.actual_usd, 2)} billed by providers · ${usd(d.totals.estimated_usd, 2)} estimated`} />
          <Tile label="Model calls" value={num(d.totals.calls)} sub={`${num(d.totals.errors)} failed · ${num(d.totals.cache_hits)} served from cache`} />
          <Tile label="Input tokens" value={num(d.totals.input_tokens)} sub={`${num(d.totals.cached_tokens)} cached`} />
          <Tile label="Output tokens" value={num(d.totals.output_tokens)} />
          <Tile label="Unpriced calls" value={num(d.totals.unpriced)} sub="No price available: excluded from cost, not counted as free" />
        </div>
        <UnitCostsCard days={days} staff={Boolean(me?.permissions?.includes('system:manage'))} />
        <Card title="Spend by feature"><AggTable rows={d.by_feature} keyLabel="Feature" /></Card>
        <div className="grid gap-4 lg:grid-cols-2">
          <Card title="By provider and model"><AggTable rows={d.by_model} keyLabel="Provider / model" /></Card>
          <Card title="By workflow"><AggTable rows={d.by_workflow} keyLabel="Workflow" /></Card>
        </div>
        <Card title="Most expensive executions"><AggTable rows={d.by_execution} keyLabel="Execution" /></Card>
        <Card title="Daily"><AggTable rows={d.by_day} keyLabel="Day" /></Card>
      </>}
      <Card title="Budgets and quotas" actions={<span className="text-[11px] text-ink-muted">Checked before each model call or job is started.</span>}>
        <Loading q={budgets} />
        {budgets.data && <>
          {budgets.data.budgets.length ? (
            <table className="mb-3 w-full text-[12px]">
              <thead><tr><Th>Scope</Th><Th>Feature</Th><Th>Limit</Th><Th>Used</Th><Th>When reached</Th><Th>State</Th><Th /></tr></thead>
              <tbody>{budgets.data.budgets.map((b) => (
                <tr key={b.budget_id}>
                  <Td>{b.scope === 'ai' ? 'AI spend' : 'Jobs'}</Td><Td>{b.feature === '*' ? 'All features' : budgets.data.features[b.feature] ?? b.feature}</Td>
                  <Td>{limitText(b)}</Td>
                  <Td>{b.scope === 'ai' ? `${b.limit_usd !== null ? usd(b.spent_usd, 2) : num(b.spent_calls)} (${b.used_pct ?? 0}%)` : '—'}</Td>
                  <Td>{b.enforcement === 'block' ? 'Block' : 'Warn'}</Td><Td>{b.state ? <Pill v={b.state} /> : '—'}</Td>
                  <Td><button type="button" className={btn} onClick={() => del.mutate(b.budget_id)}>Remove</button></Td>
                </tr>))}</tbody>
            </table>) : <Empty>No limits set: AI spend and jobs are not capped.</Empty>}
          <BudgetForm features={budgets.data.features} jobFeatures={budgets.data.job_features} />
          <Err e={del.error} />
        </>}
      </Card>
      <Card title="Recent AI calls" actions={d && <select aria-label="Filter calls by feature" className={sel} value={feature} onChange={(e) => setFeature(e.target.value)}>
        <option value="">All features</option>{Object.entries(d.features).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>}>
        <Loading q={calls} />
        {calls.data && (calls.data.calls.length ? (
          <table className="w-full text-[12px]">
            <thead><tr><Th>Time</Th><Th>Feature</Th><Th>Provider / model</Th><Th>Tokens in / out</Th><Th>Cost</Th><Th>Basis</Th><Th>Execution</Th><Th>Status</Th></tr></thead>
            <tbody>{calls.data.calls.map((c) => (
              <tr key={c.call_id}>
                <Td>{when(c.created_at)}</Td><Td>{d?.features[c.feature] ?? c.feature}</Td><Td>{c.provider ?? '?'} / {c.model ?? '?'}</Td>
                <Td>{num(c.input_tokens)} / {num(c.output_tokens)}</Td><Td>{usd(c.cost_usd, 6)}</Td><Td>{c.cost_basis.replace(/_/g, ' ')}</Td>
                <Td className="font-mono text-[10px]">{c.execution_id ?? '—'}</Td><Td>{c.status === 'ok' ? 'ok' : <span title={c.error ?? ''}>{c.status}</span>}</Td>
              </tr>))}</tbody>
          </table>) : <Empty>No AI calls recorded yet.</Empty>)}
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------------------ executions
const SOURCES: [string, string][] = [['', 'All sources'], ['job', 'Background jobs'], ['workflow', 'Workflows'], ['ai_visibility', 'AI visibility runs'], ['integration', 'Integration syncs']];
const STATUSES: [string, string][] = [['', 'Any status'], ['running', 'Running'], ['queued', 'Queued'], ['waiting', 'Waiting'], ['failed', 'Failed'],
  ['dead_letter', 'Dead letter'], ['partial', 'Partial'], ['succeeded', 'Succeeded'], ['cancelled', 'Cancelled']];

export function ExecutionsView({ go }: { go: Go }) {
  const [f, setF] = useState({ days: 7, source: '', status: '' });
  const q = useExecutions(f);
  const cancel = useAct(actions.cancel);
  const retry = useAct(actions.retry);
  const [open, setOpen] = useState<string | null>(null);
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2 text-[12px]">
        <select aria-label="Source" className={sel} value={f.source} onChange={(e) => setF({ ...f, source: e.target.value })}>{SOURCES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
        <select aria-label="Status" className={sel} value={f.status} onChange={(e) => setF({ ...f, status: e.target.value })}>{STATUSES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
        <select aria-label="Days" className={sel} value={f.days} onChange={(e) => setF({ ...f, days: Number(e.target.value) })}>{[1, 7, 30, 90].map((n) => <option key={n} value={n}>Last {n} days</option>)}</select>
      </div>
      <Loading q={q} />
      {q.data && <>
        <div className="grid grid-cols-3 gap-3 md:grid-cols-6">
          {(['running', 'queued', 'waiting', 'failed', 'succeeded'] as const).map((s) => <Tile key={s} label={s} value={num(q.data.counts[s] ?? 0)} />)}
          <Tile label="Dead letter" value={num(q.data.dead_letter)} sub="Failed with no retry left" />
        </div>
        {Object.entries(q.data.unavailable_sources).map(([s, why]) => (
          <div key={s} role="alert" className="rounded-card border border-status-degraded bg-status-degraded-bg px-3 py-2 text-[12px]">{s} executions could not be read: {why}</div>))}
        <Err e={cancel.error ?? retry.error} />
        {q.data.items.length ? (
          <table className="w-full text-[12px]">
            <thead><tr><Th>Started</Th><Th>Execution</Th><Th>Feature</Th><Th>Status</Th><Th>Duration</Th><Th>Attempts</Th><Th>AI cost</Th><Th /></tr></thead>
            <tbody>{q.data.items.map((x: Execution) => {
              const k = `${x.source}:${x.id}`;
              return [
                <tr key={k}>
                  <Td>{when(x.started_at ?? x.created_at)}</Td>
                  <Td><button type="button" className="text-left text-accent hover:underline" onClick={() => setOpen(open === k ? null : k)}>{x.label}</button>
                    <div className="text-[10px] text-ink-muted">{x.source} · {x.id}</div></Td>
                  <Td>{x.feature}</Td>
                  <Td><Pill v={x.status} />{x.dead_letter && <span className="ml-1"><Pill v="fail" text="dead letter" /></span>}
                    {x.cancel_requested && x.status === 'running' && <span className="ml-1 text-[10px] text-ink-muted">cancelling…</span>}</Td>
                  <Td>{x.duration_s === null ? '—' : `${x.duration_s}s`}</Td><Td>{x.attempts ?? '—'}{x.max_attempts ? ` / ${x.max_attempts}` : ''}</Td>
                  <Td>{x.ai ? `${usd(x.ai.cost_usd)} (${x.ai.calls} calls${x.ai.unpriced_calls ? `, ${x.ai.unpriced_calls} unpriced` : ''})` : '—'}</Td>
                  <Td className="whitespace-nowrap">
                    {x.can_cancel && <button type="button" className={btn} disabled={cancel.isPending} onClick={() => cancel.mutate({ source: x.source, id: x.id })}>Cancel</button>}
                    {x.can_retry && <button type="button" className={`${btn} ml-1`} disabled={retry.isPending} onClick={() => retry.mutate({ source: x.source, id: x.id })}>Retry</button>}
                  </Td>
                </tr>,
                open === k && (
                  <tr key={`${k}-d`}><td className="bg-elevated px-2 py-1.5" colSpan={8}>
                    <div className="space-y-1 text-[11px]">
                      {x.error && <div className="text-status-failed">Error: {x.error}</div>}
                      {x.detail && <div>{x.detail}</div>}
                      {x.next_retry_at && <div>Next retry: {when(x.next_retry_at)}</div>}
                      {x.counts && <div>{Object.entries(x.counts).map(([a, b]) => `${a}: ${b}`).join(' · ')}</div>}
                      <div>Created {when(x.created_at)} · finished {when(x.finished_at)}{x.subject ? ` · subject ${x.subject}` : ''}</div>
                      {x.ai && <button type="button" className={btn} onClick={() => go('evidence', { kind: 'ai_execution', id: x.id })}>Inspect AI calls and cost</button>}
                    </div>
                  </td></tr>),
              ];
            })}</tbody>
          </table>) : <Empty>No executions match these filters.</Empty>}
      </>}
    </div>
  );
}

// ------------------------------------------------------------------------------ evidence explorer
function Field({ k, v }: { k: string; v: unknown }) {
  const text = v === null || v === undefined || v === '' ? '—' : typeof v === 'object' ? JSON.stringify(v, null, 1) : String(v);
  return (<><dt className="text-ink-muted">{k}</dt><dd className="break-words">{text.length > 300 ? <pre className="max-h-40 overflow-auto whitespace-pre-wrap text-[10px]">{text}</pre> : text}</dd></>);
}

export function EnvelopeCard({ env, onTrace }: { env: Envelope; onTrace: (kind: string, id: string) => void }) {
  return (
    <Card title={<span className="flex flex-wrap items-center gap-2"><Pill v={env.classification} />{env.label}</span>}
      actions={<span className="text-[11px] text-ink-muted">{env.kind}</span>}>
      <div className="space-y-3 text-[12px]">
        <div className="text-[11px] text-ink-muted">{env.classification_meaning}{env.presentable_as_measurement ? '' : ' Not presented as a measurement.'}</div>
        {env.state === 'not_collected' && <div role="status" className="rounded-card border border-status-degraded bg-status-degraded-bg px-3 py-2">Not collected: no value is shown, and this is not a negative result.</div>}
        {env.synthetic && <div role="status" className="rounded-card border border-status-degraded bg-status-degraded-bg px-3 py-2">Test or synthetic record — not real-world evidence.</div>}
        {env.validation.length > 0 && <div role="alert" className="rounded-card border border-status-failed bg-status-failed-bg px-3 py-2 text-status-failed">
          Evidence rule violations: {env.validation.join(' ')}</div>}
        <dl className="grid grid-cols-[10rem_1fr] gap-x-3 gap-y-1">
          <Field k="Value" v={env.value} /><Field k="Source" v={env.source} /><Field k="Collected" v={env.collected_at ? when(env.collected_at) : null} />
          <Field k="Method" v={`${env.method} (${env.method_kind})`} /><Field k="Reference" v={env.reference} /><Field k="Processing version" v={env.processing_version} />
          <Field k="Confidence" v={env.confidence === null ? null : `${Math.round(env.confidence * 100)}%${env.confidence_basis ? ` — ${env.confidence_basis}` : ''}`} />
          <Field k="Tenant" v={`${env.tenant.org_id}${env.tenant.project_id ? ` / ${env.tenant.project_id}` : ''}`} />
          <Field k="Freshness" v={env.freshness.age_hours === null ? null
            : `${env.freshness.age_hours} h old${env.freshness.expected_within_hours ? ` (expected within ${env.freshness.expected_within_hours} h)` : ''}${env.freshness.stale ? ' — STALE' : ''}`} />
          <Field k="Methodology" v={env.methodology} />
        </dl>
        {env.supporting_content && <div>
          <div className="mb-1 font-medium">Supporting content <span className="font-mono text-[10px] text-ink-muted">sha256 {env.supporting_content_sha256?.slice(0, 16)}…</span></div>
          <pre className="max-h-64 overflow-auto whitespace-pre-wrap rounded bg-elevated p-2 text-[11px]">{env.supporting_content}</pre></div>}
        {Object.keys(env.fields).length > 0 && <details><summary className="cursor-pointer font-medium">Recorded fields</summary>
          <dl className="mt-1 grid grid-cols-[10rem_1fr] gap-x-3 gap-y-1">{Object.entries(env.fields).map(([k, v]) => <Field key={k} k={k} v={v} />)}</dl></details>}
        {env.links.length > 0 && <div>
          <div className="mb-1 font-medium">Trace further</div>
          <ul className="space-y-1">{env.links.map((l) => (
            <li key={`${l.kind}:${l.id}`}>{l.relation} →{' '}
              {l.traceable ? <button type="button" className="text-accent hover:underline" onClick={() => onTrace(l.kind, l.id)}>{l.label}</button>
                : l.kind === 'web_page' && /^https?:\/\//.test(l.id) ? <a className="text-accent hover:underline" href={l.id} target="_blank" rel="noreferrer noopener">{l.label}</a>
                : <span>{l.label}</span>}
              <span className="ml-1 text-[10px] text-ink-muted">({l.kind})</span></li>))}</ul></div>}
      </div>
    </Card>
  );
}

export function EvidenceView({ kind, id, go }: { kind: string; id: string; go: Go }) {
  const classes = useClasses();
  const [k, setK] = useState(kind || 'ai_observation');
  const recent = useRecent(k);
  const [manual, setManual] = useState('');
  const trace = useTrace(kind, id);
  const open = (kk: string, ii: string) => go('evidence', { kind: kk, id: ii });
  return (
    <div className="grid gap-4 lg:grid-cols-[22rem_1fr]">
      <div className="space-y-3">
        <Card title="Evidence classifications">
          <ul className="space-y-1 text-[11px]">{classes.data?.classes.map((c) => <li key={c.key}><Pill v={c.key} /> {c.description}</li>)}</ul>
        </Card>
        <Card title="Browse records">
          <select aria-label="Evidence kind" className={`${sel} mb-2 w-full`} value={k} onChange={(e) => setK(e.target.value)}>
            {(classes.data?.kinds ?? []).map((x) => <option key={x} value={x}>{x.replace(/_/g, ' ')}</option>)}</select>
          <div className="mb-2 flex gap-1">
            <input aria-label="Record id" className={input} placeholder="Record id" value={manual} onChange={(e) => setManual(e.target.value)} />
            <button type="button" className={btn} disabled={!manual} onClick={() => open(k, manual.trim())}>Trace</button>
          </div>
          <Loading q={recent} />
          {recent.data && (recent.data.items.length ? (
            <ul className="max-h-[28rem] space-y-1 overflow-auto text-[11px]">{recent.data.items.map((r) => (
              <li key={r.id}><button type="button" className="w-full text-left hover:underline" onClick={() => open(k, r.id)}>
                <span className="text-accent">{r.label || r.id}</span><span className="block text-[10px] text-ink-muted">{r.status} · {when(r.at)}</span></button></li>))}</ul>)
            : <Empty>No {k.replace(/_/g, ' ')} records yet.</Empty>)}
        </Card>
      </div>
      <div>
        {!id && <Empty>Pick a record to see where its value came from, how it was collected and processed, and the evidence behind it.</Empty>}
        {id && <Loading q={trace} />}
        {id && trace.error && <Err e={trace.error} />}
        {trace.data && <EnvelopeCard env={trace.data} onTrace={open} />}
      </div>
    </div>
  );
}

// ------------------------------------------------------------------------------ data health
const CATEGORY: Record<string, string> = {
  status_truth: 'Truthful statuses', referential_integrity: 'Referential integrity', tenant_isolation: 'Tenant isolation', duplicates: 'Duplicates',
  classification: 'Evidence classification', cost_accounting: 'Cost accounting', timestamps: 'Timestamps', freshness: 'Freshness', indexing: 'Indexing',
};

export function HealthView({ go }: { go: Go }) {
  const q = useHealth();
  const runNow = useAct(actions.runHealth);
  const latest = runNow.data ?? q.data?.latest ?? null;
  const groups: Record<string, Check[]> = {};
  (latest?.checks ?? []).forEach((c) => { (groups[c.category] ??= []).push(c); });
  const trace = (kind: string, id: string) => go('evidence', { kind, id });
  return (
    <div className="space-y-3">
      <div className="flex items-center gap-3">
        <button type="button" className={primary} disabled={runNow.isPending} onClick={() => runNow.mutate(undefined)}>{runNow.isPending ? 'Checking…' : 'Run checks now'}</button>
        {latest && <span className="text-[12px] text-ink-muted">Last checked {when(latest.started_at)} — <Pill v={latest.status} /></span>}
        <Err e={runNow.error} />
      </div>
      <Loading q={q} />
      {!latest && q.data && <Empty>Data health has not been checked yet. Run the checks to see consistency, freshness and truthfulness problems. They then re-run daily.</Empty>}
      {latest && <>
        <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
          {(['pass', 'warn', 'fail', 'error', 'not_applicable'] as const).map((s) => <Tile key={s} label={s.replace('_', ' ')} value={num(latest.summary?.[s] ?? 0)} />)}
        </div>
        {Object.entries(groups).map(([cat, checks]) => (
          <Card key={cat} title={CATEGORY[cat] ?? cat}>
            <table className="w-full text-[12px]">
              <tbody>{checks.map((c) => (
                <tr key={c.key}>
                  <Td className="w-24"><Pill v={c.status} /></Td><Td className="font-medium">{c.title}</Td>
                  <Td>{c.detail}{c.count > 0 && c.category !== 'freshness' ? ` (${num(c.count)})` : ''}
                    {c.samples.length > 0 && <div className="mt-1 flex flex-wrap gap-1">{c.samples.map((s) => c.evidence_kind
                      ? <button key={s} type="button" className="font-mono text-[10px] text-accent hover:underline" onClick={() => trace(String(c.evidence_kind), s)}>{s}</button>
                      : <span key={s} className="font-mono text-[10px]">{s}</span>)}</div>}</Td>
                </tr>))}</tbody>
            </table>
          </Card>))}
      </>}
      {q.data && q.data.history.length > 1 && <Card title="History">
        <ul className="text-[12px]">{q.data.history.map((h) => <li key={h.run_id}>{when(h.started_at)} · <Pill v={h.status} /> · {h.trigger}</li>)}</ul></Card>}
    </div>
  );
}

// ------------------------------------------------------------------------------ entities
export function EntitiesView() {
  const q = useEntities();
  return (
    <Card title="Unified entity model" actions={<span className="text-[11px] text-ink-muted">Counts are live for your organisation.</span>}>
      <Loading q={q} />
      {q.data && (
        <table className="w-full text-[12px]">
          <thead><tr><Th>Entity</Th><Th>Identity</Th><Th>Stored in</Th><Th>History</Th><Th>Evidence</Th><Th>Records</Th><Th>Latest</Th></tr></thead>
          <tbody>{q.data.entities.map((e) => (
            <tr key={e.key}>
              <Td className="font-medium">{e.label}</Td><Td>{e.identity}</Td><Td>{e.storage}{e.table ? <span className="block font-mono text-[10px] text-ink-muted">{e.table}</span> : null}</Td>
              <Td>{e.history}</Td><Td>{e.evidence ? <Pill v={e.evidence.split(' ')[0] ?? ''} text={e.evidence} /> : '—'}</Td>
              <Td>{e.count === null ? 'n/a' : e.available ? num(e.count) : 'not used yet'}</Td><Td>{when(e.last_at)}</Td>
            </tr>))}</tbody>
        </table>)}
    </Card>
  );
}

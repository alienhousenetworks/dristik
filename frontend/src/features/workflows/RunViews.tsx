import { useState } from 'react';
import { API_BASE } from '@/api/client';
import { Card, Empty, Loading, MutationError, Td, Th, Tile, btn, input, link, primary, sel } from '@/features/brand-vault/ui';
import { ACTIVE, base, num, secs, useApprovals, useCosts, useEvents, useMeta, useRun, useRuns, useWorkflowAudit, useWorkflows, useWMutation, usd, when,
  type Approval, type Run } from './api';
import { RunCanvas } from './Canvas';
import type { WViewProps } from './WorkflowsPage';
import { Explain, Json, Row, StatusBadge } from './ui';

function RunTable({ runs, goTo, showWorkflow = true }: { runs: Run[]; goTo: WViewProps['goTo']; showWorkflow?: boolean }) {
  return (
    <table className="w-full text-[12px]">
      <thead><tr><Th>Run</Th>{showWorkflow && <Th>Workflow</Th>}<Th>Status</Th><Th>Now at</Th><Th>Steps</Th><Th>Retries</Th><Th>Duration</Th><Th>Tokens</Th><Th>Cost</Th><Th>Started by</Th></tr></thead>
      <tbody>
        {runs.map((r) => (
          <tr key={r.run_id} className="border-t border-line-subtle">
            <Td><button type="button" className={link} onClick={() => goTo('inspector', r.run_id)}>{when(r.created_at)}</button>
              {r.is_test ? <span className="ml-1 text-[10px] text-ink-muted">test</span> : null}</Td>
            {showWorkflow && <Td>{r.workflow_name}{r.version ? <span className="text-[10px] text-ink-muted"> v{r.version}</span> : null}</Td>}
            <Td><StatusBadge status={r.status} /></Td>
            <Td>{r.progress.current.join(', ') || '—'}</Td>
            <Td>{r.progress.completed}/{r.progress.total}{r.progress.failed.length ? <span className="text-severity-critical"> · failed: {r.progress.failed.join(', ')}</span> : null}</Td>
            <Td>{r.progress.retries}</Td>
            <Td>{secs(r.progress.duration_s)}</Td>
            <Td>{num(r.input_tokens + r.output_tokens)}</Td>
            <Td>{usd(r.cost_usd)}{r.unpriced_calls ? <span className="text-[10px] text-ink-muted"> +{r.unpriced_calls} unpriced</span> : null}</Td>
            <Td>{r.trigger_type === 'manual' ? r.created_by : r.trigger_type}</Td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** Execution Monitor: runs in progress, refreshed every few seconds, plus the latest finished ones. */
export function MonitorView({ pid, goTo }: WViewProps) {
  const q = useRuns(pid, { limit: '60' }, true);
  const runs = q.data?.runs ?? [];
  const active = runs.filter((r) => ACTIVE.includes(r.status));
  const done = runs.filter((r) => !ACTIVE.includes(r.status)).slice(0, 15);
  const today = runs.filter((r) => r.created_at.slice(0, 10) === new Date().toISOString().slice(0, 10));
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-2 md:grid-cols-5">
        <Tile label="Running now" value={active.filter((r) => r.status === 'running').length} />
        <Tile label="Awaiting approval" value={active.filter((r) => r.status === 'waiting_approval').length} />
        <Tile label="Retrying / paused" value={active.filter((r) => r.status === 'retry_wait' || r.status === 'paused').length} />
        <Tile label="Failed today" value={today.filter((r) => r.status === 'failed').length} />
        <Tile label="Spent today" value={usd(today.reduce((s, r) => s + r.cost_usd, 0))} />
      </div>
      <Card title="In progress"><Loading q={q} />{active.length ? <RunTable runs={active} goTo={goTo} /> : <Empty>Nothing is running.</Empty>}</Card>
      <Card title="Recently finished">{done.length ? <RunTable runs={done} goTo={goTo} /> : <Empty>No runs yet.</Empty>}</Card>
    </div>
  );
}

/** Node Inspector: one run's graph with every step's state, inputs, outputs, logs, usage, approvals and artifacts. */
export function InspectorView({ pid, focus, goTo }: WViewProps) {
  const meta = useMeta(pid);
  const q = useRun(pid, focus);
  const [node, setNode] = useState<string | null>(null);
  const control = useWMutation<{ action: string }>(pid, 'post', (b) => `-runs/${focus}/${b.action}`, () => ({}));
  if (!focus) return <Empty>Open a run from the Execution Monitor or Workflow History.</Empty>;
  if (!q.data || !meta.data) return <Loading q={q} />;
  const r = q.data;
  const active = ACTIVE.includes(r.status);
  const nr = node ? r.nodes[node] : null;
  const gnode = r.graph.nodes.find((n) => n.id === node);
  const art = (id: string, dl = false) => `${API_BASE}${base(pid)}-artifacts/${id}${dl ? '?download=true' : ''}`;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-[14px] font-medium">{r.workflow_name}</h3>
        <StatusBadge status={r.status} />
        {r.is_test ? <span className="text-[11px] text-ink-muted">test run of the draft</span> : <span className="text-[11px] text-ink-muted">version {r.version}</span>}
        <span className="flex-1" />
        {active && r.status !== 'paused' && <button type="button" className={btn} onClick={() => control.mutate({ action: 'pause' })}>Pause</button>}
        {(r.status === 'paused' || r.status === 'failed') && <button type="button" className={primary} onClick={() => control.mutate({ action: 'resume' })}>
          {r.status === 'failed' ? 'Resume from failure' : 'Resume'}</button>}
        {active && <button type="button" className={btn} onClick={() => control.mutate({ action: 'cancel' })}>Cancel</button>}
        <button type="button" className={btn} onClick={() => goTo('builder', r.workflow_id)}>Edit workflow</button>
      </div>
      <MutationError error={control.error} />
      {r.error && <p role="alert" className="text-[12px] text-severity-critical">{r.error}</p>}
      {(r.pause_requested && r.status === 'running') ? <p className="text-[12px] text-status-degraded">Pausing after the steps in progress finish…</p> : null}
      <div className="grid grid-cols-2 gap-2 md:grid-cols-6">
        <Tile label="Steps done" value={`${r.progress.completed}/${r.progress.total}`} sub={r.progress.skipped ? `${r.progress.skipped} skipped` : undefined} />
        <Tile label="Duration" value={secs(r.progress.duration_s)} />
        <Tile label="Retries" value={r.progress.retries} sub={r.resume_count ? `resumed ${r.resume_count}×` : undefined} />
        <Tile label="Model calls · tokens" value={`${r.model_calls} · ${num(r.input_tokens + r.output_tokens)}`} />
        <Tile label="API calls" value={r.api_calls} sub={r.external_api_calls ? `${r.external_api_calls} paid` : undefined} />
        <Tile label="Cost (actual / max est.)" value={usd(r.cost_usd)} sub={`${r.estimated_max_cost_usd !== null ? `max ${usd(r.estimated_max_cost_usd)}` : ''}${r.unpriced_calls ? ` · ${r.unpriced_calls} unpriced` : ''}`} />
      </div>
      <RunCanvas meta={meta.data} nodes={r.graph.nodes} edges={r.graph.edges} states={r.nodes} selected={node} onSelect={setNode} />
      <div className="grid gap-3 lg:grid-cols-2">
        <Card title={nr && gnode ? `${gnode.name}` : 'Step details'}>
          {!nr || !gnode ? <Explain>Click a step on the graph to see what it received, produced and logged.</Explain> : (
            <div className="space-y-2">
              <Row label="Status"><StatusBadge status={nr.status} />{nr.port && nr.port !== 'out' ? ` → ${nr.port}` : ''}</Row>
              <Row label="Attempt">{nr.attempt}{nr.next_attempt_at ? ` · next try ${when(nr.next_attempt_at)}` : ''}</Row>
              <Row label="Started · finished">{when(nr.started_at)} · {when(nr.finished_at)} ({secs(nr.duration_s)})</Row>
              {nr.model_calls > 0 && <Row label="Model">{nr.model} · {nr.model_calls} call(s) · {num(nr.input_tokens)} in / {num(nr.output_tokens)} out · {usd(nr.cost_usd)}</Row>}
              {nr.api_calls > 0 && <Row label="Data calls">{nr.api_calls}{nr.external_api_calls ? ` (${nr.external_api_calls} paid)` : ''}</Row>}
              {nr.error && <p role="alert" className="text-[12px] text-severity-critical">{nr.error}</p>}
              <details open><summary className="cursor-pointer text-[12px] font-medium">Output</summary><Json value={nr.output} /></details>
              <details><summary className="cursor-pointer text-[12px] font-medium">Input (configuration and upstream data)</summary><Json value={nr.input} /></details>
              <details><summary className="cursor-pointer text-[12px] font-medium">Log ({nr.logs.length})</summary>
                <ul className="space-y-0.5 text-[11px]">{nr.logs.map((l, i) => <li key={i}><span className="text-ink-muted">{when(l.at)}</span> <b>{l.kind}</b> {JSON.stringify(Object.fromEntries(Object.entries(l).filter(([k]) => k !== 'at' && k !== 'kind')))}</li>)}</ul>
              </details>
            </div>
          )}
        </Card>
        <div className="space-y-3">
          <Card title="Output artifacts">
            {r.artifacts.length === 0 ? <Explain>No artifacts.</Explain> : (
              <ul className="space-y-1 text-[12px]">
                {r.artifacts.map((a) => (
                  <li key={a.artifact_id}>{a.title} <span className="text-ink-muted">({a.kind}, {num(a.size)} chars)</span>{' '}
                    <a className={link} href={art(a.artifact_id)} target="_blank" rel="noreferrer">View</a> · <a className={link} href={art(a.artifact_id, true)}>Download</a></li>
                ))}
              </ul>
            )}
          </Card>
          <Card title="Approval history">
            {r.approvals.length === 0 ? <Explain>No approvals in this run.</Explain> : r.approvals.map((a) => <ApprovalLine key={a.approval_id} a={a} />)}
          </Card>
          <Card title="Trigger"><Json value={r.trigger} max={160} /></Card>
          <Card title="Audit log">
            <ul className="max-h-60 space-y-0.5 overflow-auto text-[11px]">
              {r.audit.map((a) => <li key={a.audit_id}><span className="text-ink-muted">{when(a.at)}</span> {a.actor} · <b>{a.action}</b> {Object.keys(a.detail).length ? JSON.stringify(a.detail) : ''}</li>)}
            </ul>
          </Card>
        </div>
      </div>
    </div>
  );
}

function ApprovalLine({ a }: { a: Approval }) {
  return (
    <div className="border-b border-line-subtle py-1 text-[12px] last:border-0">
      <StatusBadge status={a.status} /> {a.message}
      <div className="text-[11px] text-ink-muted">requested {when(a.requested_at)}{a.decided_by ? ` · ${a.status} by ${a.decided_by} ${when(a.decided_at)}` : ` · expires ${when(a.expires_at)}`}{a.note ? ` · “${a.note}”` : ''}</div>
    </div>
  );
}

/** Workflow History: all runs, filterable, plus the workflow's change log (edits, publishes, status changes). */
export function HistoryView({ pid, focus, goTo }: WViewProps) {
  const wfs = useWorkflows(pid, true);
  const [wid, setWid] = useState(focus ?? '');
  const [status, setStatus] = useState('');
  const q = useRuns(pid, { workflow_id: wid || undefined, status: status || undefined, limit: '200' });
  const audit = useWorkflowAudit(pid, wid || null);
  const events = useEvents(pid);
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-2">
        <select className={sel} aria-label="Filter by workflow" value={wid} onChange={(e) => setWid(e.target.value)}>
          <option value="">All workflows</option>
          {(wfs.data?.workflows ?? []).map((w) => <option key={w.workflow_id} value={w.workflow_id}>{w.name}</option>)}
        </select>
        <select className={sel} aria-label="Filter by status" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">Any status</option>
          {['succeeded', 'failed', 'cancelled', 'waiting_approval', 'running', 'paused', 'queued'].map((s) => <option key={s} value={s}>{s.replace('_', ' ')}</option>)}
        </select>
      </div>
      <Card title="Runs"><Loading q={q} />{q.data?.runs.length ? <RunTable runs={q.data.runs} goTo={goTo} showWorkflow={!wid} /> : <Empty>No runs match.</Empty>}</Card>
      {wid && (
        <Card title="Change log">
          <ul className="space-y-0.5 text-[11px]">
            {(audit.data?.audit ?? []).filter((a) => !a.run_id).map((a) => <li key={a.audit_id}><span className="text-ink-muted">{when(a.at)}</span> {a.actor} · <b>{a.action}</b> {Object.keys(a.detail).length ? JSON.stringify(a.detail) : ''}</li>)}
          </ul>
        </Card>
      )}
      <EventsCard pid={pid} data={events.data} />
    </div>
  );
}

function EventsCard({ pid, data }: { pid: string; data: ReturnType<typeof useEvents>['data'] }) {
  const detect = useWMutation<void, { runs_started: number }>(pid, 'post', () => '-events/detect', () => ({}));
  const test = useWMutation<{ event_type: string }, { runs_started: number }>(pid, 'post', () => '-events/test', (b) => ({ event_type: b.event_type, payload: {} }));
  const [et, setEt] = useState('citation_lost');
  if (!data) return null;
  return (
    <Card title="Trigger events" actions={<button type="button" className={btn} disabled={detect.isPending} onClick={() => detect.mutate()}>Check for events now</button>}>
      <Explain>Events come from data Dristik already collects. The first check of each source only records what already exists, so publishing a workflow never replays old changes.</Explain>
      <table className="mt-2 w-full text-[12px]">
        <thead><tr><Th>Event</Th><Th>Source</Th><Th>Listening</Th><Th>Last check</Th></tr></thead>
        <tbody>
          {Object.entries(data.detectors).map(([k, d]) => (
            <tr key={k} className="border-t border-line-subtle">
              <Td>{d.label}</Td><Td className="text-ink-secondary">{d.source}</Td><Td>{d.listening ? 'yes' : '—'}</Td>
              <Td>{d.detector ? `${when(d.detector.last_run_at)} · ${d.detector.status}: ${d.detector.detail}` : 'not checked'}</Td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="mt-2 flex items-center gap-2 text-[12px]">
        <select className={sel} aria-label="Test event type" value={et} onChange={(e) => setEt(e.target.value)}>
          {Object.entries(data.detectors).map(([k, d]) => <option key={k} value={k}>{d.label}</option>)}
        </select>
        <button type="button" className={btn} onClick={() => test.mutate({ event_type: et })}>Send a test event</button>
        {test.data && <span role="status">Started {test.data.runs_started} run(s).</span>}
        {detect.data && <span role="status">Started {detect.data.runs_started} run(s).</span>}
      </div>
      <MutationError error={detect.error || test.error} />
      {data.events.length > 0 && (
        <ul className="mt-2 max-h-48 space-y-0.5 overflow-auto text-[11px]">
          {data.events.map((e) => <li key={e.event_id}><span className="text-ink-muted">{when(e.created_at)}</span> <b>{data.detectors[e.event_type]?.label ?? e.event_type}</b> · {e.source}{e.dispatched ? '' : ' · pending'} {JSON.stringify(e.payload).slice(0, 160)}</li>)}
        </ul>
      )}
    </Card>
  );
}

/** Approval Inbox: pending decisions first, with the context the workflow produced, then the decision history. */
export function ApprovalsView({ pid, goTo }: WViewProps) {
  const pending = useApprovals(pid, 'pending');
  const all = useApprovals(pid);
  const meta = useMeta(pid);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const decide = useWMutation<{ id: string; decision: string }>(pid, 'post', (b) => `-approvals/${b.id}`, (b) => ({ decision: b.decision, note: notes[b.id] ?? '' }));
  const can = meta.data?.can.approve;
  return (
    <div className="space-y-4">
      <Card title={`Waiting for a decision (${pending.data?.approvals.length ?? 0})`}>
        <Loading q={pending} />
        {!can && <Explain>You can see requests but your role cannot approve them.</Explain>}
        {pending.data?.approvals.length === 0 && <Empty>Nothing to approve.</Empty>}
        <div className="space-y-3">
          {(pending.data?.approvals ?? []).map((a) => (
            <div key={a.approval_id} className="rounded-md border border-line-subtle p-3" aria-label={`Approval ${a.message}`}>
              <p className="text-[13px] font-medium">{a.message}</p>
              <p className="text-[11px] text-ink-muted">{a.workflow_name} · step {a.node_id} · requested {when(a.requested_at)} · expires {when(a.expires_at)}
                {a.approvers.length ? ` · approvers: ${a.approvers.join(', ')}` : ''} · <button type="button" className={link} onClick={() => goTo('inspector', a.run_id)}>open run</button></p>
              <details className="mt-1"><summary className="cursor-pointer text-[12px]">What you are approving</summary><Json value={a.context} /></details>
              <div className="mt-2 flex items-center gap-2">
                <input className={input} placeholder="Note (required to reject)" aria-label="Decision note" value={notes[a.approval_id] ?? ''}
                  onChange={(e) => setNotes({ ...notes, [a.approval_id]: e.target.value })} />
                <button type="button" className={primary} disabled={!can || decide.isPending} onClick={() => decide.mutate({ id: a.approval_id, decision: 'approved' })}>Approve</button>
                <button type="button" className={btn} disabled={!can || decide.isPending || !(notes[a.approval_id] ?? '').trim()} onClick={() => decide.mutate({ id: a.approval_id, decision: 'rejected' })}>Reject</button>
              </div>
            </div>
          ))}
        </div>
        <MutationError error={decide.error} />
      </Card>
      <Card title="Decision history">
        {(all.data?.approvals ?? []).filter((a) => a.status !== 'pending').map((a) => <ApprovalLine key={a.approval_id} a={a} />)}
      </Card>
    </div>
  );
}

/** Cost Dashboard: actual spend, tokens, model and API usage by workflow, day and model, against estimates. */
export function CostsView({ pid }: WViewProps) {
  const [days, setDays] = useState(30);
  const q = useCosts(pid, days);
  const wfs = useWorkflows(pid);
  if (!q.data) return <Loading q={q} />;
  const t = q.data.totals;
  const maxDay = Math.max(0.0001, ...q.data.by_day.map((d) => d.cost_usd ?? 0));
  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2 text-[12px]">
        Period
        <select className={sel} aria-label="Period" value={days} onChange={(e) => setDays(Number(e.target.value))}>
          {[7, 30, 90, 365].map((d) => <option key={d} value={d}>last {d} days</option>)}
        </select>
      </div>
      <div className="grid grid-cols-2 gap-2 md:grid-cols-6">
        <Tile label="Actual cost" value={usd(t.cost_usd)} sub={t.unpriced_calls ? `${t.unpriced_calls} unpriced calls not included` : undefined} />
        <Tile label="Estimated max" value={usd(t.estimated_max_cost_usd)} sub="sum of per-run limits" />
        <Tile label="Runs" value={t.runs} />
        <Tile label="Tokens" value={num(t.input_tokens + t.output_tokens)} sub={`${num(t.input_tokens)} in · ${num(t.output_tokens)} out`} />
        <Tile label="Model calls" value={num(t.model_calls)} />
        <Tile label="API calls" value={num(t.api_calls)} sub={`${t.external_api_calls} paid data calls`} />
      </div>
      <Explain>{q.data.note}</Explain>
      <Card title="By day">
        {q.data.by_day.length === 0 ? <Empty>No runs in this period.</Empty> : (
          <div className="flex h-32 items-end gap-1" aria-label="Cost by day">
            {q.data.by_day.map((d) => (
              <div key={d.day} className="flex-1" title={`${d.day}: ${usd(d.cost_usd)} · ${d.runs} runs`}>
                <div className="rounded-t bg-accent" style={{ height: `${Math.max(2, ((d.cost_usd ?? 0) / maxDay) * 110)}px` }} />
              </div>
            ))}
          </div>
        )}
      </Card>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="By workflow">
          <table className="w-full text-[12px]">
            <thead><tr><Th>Workflow</Th><Th>Runs</Th><Th>Tokens</Th><Th>Cost</Th><Th>Max est.</Th></tr></thead>
            <tbody>{q.data.by_workflow.map((w) => (
              <tr key={w.workflow_id} className="border-t border-line-subtle">
                <Td>{w.name ?? wfs.data?.workflows.find((x) => x.workflow_id === w.workflow_id)?.name ?? w.workflow_id}</Td>
                <Td>{w.runs}</Td><Td>{num(w.tokens)}</Td><Td>{usd(w.cost_usd)}</Td><Td>{usd(w.estimated_max_cost_usd)}</Td>
              </tr>
            ))}</tbody>
          </table>
        </Card>
        <Card title="By model">
          <table className="w-full text-[12px]">
            <thead><tr><Th>Model</Th><Th>Calls</Th><Th>Tokens in / out</Th><Th>Cost</Th></tr></thead>
            <tbody>{q.data.by_model.map((m) => (
              <tr key={m.model} className="border-t border-line-subtle">
                <Td>{m.model}</Td><Td>{m.calls}</Td><Td>{num(m.input_tokens)} / {num(m.output_tokens)}</Td>
                <Td>{usd(m.cost_usd)}{m.unpriced_calls ? <span className="text-[10px] text-ink-muted"> +{m.unpriced_calls} unpriced</span> : null}</Td>
              </tr>
            ))}</tbody>
          </table>
        </Card>
      </div>
    </div>
  );
}

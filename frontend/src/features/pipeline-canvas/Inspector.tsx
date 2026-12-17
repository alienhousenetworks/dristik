import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import {
  Bot,
  Brain,
  Check,
  Copy,
  FastForward,
  FileInput,
  FileOutput,
  Info,
  Loader2,
  Lock,
  MessageSquareCode,
  Play,
  SkipForward,
  Terminal as TerminalIcon,
  Wrench,
  X,
} from 'lucide-react';
import { cn } from '@/lib/cn';
import { useAgentIo, useTrace, type CanvasAgent, type CanvasNode, type CanvasPayload, type CanvasSection, type CanvasWorker, type TraceEvent } from './api';
import type { CanvasActions, Selection } from './CanvasGraph';
import { aggregateStatus } from './CanvasGraph';
import {
  TONE_COLOR,
  formatMs,
  formatTime,
  groupLlmCalls,
  latestExecution,
  shortAgentId,
  statusLabel,
  statusTone,
  toTerminalLines,
  type LlmCall,
  type TerminalLine,
} from './format';

type Tab = 'about' | 'input' | 'prompt' | 'thinking' | 'output' | 'logs';

const TABS: { id: Tab; label: string; icon: typeof Info }[] = [
  { id: 'about', label: 'About', icon: Info },
  { id: 'input', label: 'Input', icon: FileInput },
  { id: 'prompt', label: 'Prompt', icon: MessageSquareCode },
  { id: 'thinking', label: 'Thinking', icon: Brain },
  { id: 'output', label: 'Output', icon: FileOutput },
  { id: 'logs', label: 'Logs', icon: TerminalIcon },
];

/* ------------------------------------------------------------------ shared UI */

function StatusChip({ status }: { status: string }) {
  const color = TONE_COLOR[statusTone(status)];
  return (
    <span
      className="rounded px-1.5 py-[1px] font-mono text-[10px] font-semibold uppercase tracking-wide"
      style={{ color, background: `color-mix(in srgb, ${color} 12%, transparent)` }}
    >
      {statusLabel(status)}
    </span>
  );
}

function Block({ title, children, right }: { title: string; children: ReactNode; right?: ReactNode }) {
  return (
    <section className="space-y-1.5">
      <div className="flex items-center justify-between">
        <h4 className="text-[10.5px] font-semibold uppercase tracking-wider text-ink-muted">{title}</h4>
        {right}
      </div>
      {children}
    </section>
  );
}

function KeyVals({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[110px_1fr] gap-x-3 gap-y-1 text-[12px]">
      {rows.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-ink-muted">{k}</dt>
          <dd className="min-w-0 break-words text-ink-primary">{v ?? '—'}</dd>
        </div>
      ))}
    </dl>
  );
}

function CopyButton({ text }: { text: string }) {
  const [done, setDone] = useState(false);
  return (
    <button
      type="button"
      onClick={() => {
        void navigator.clipboard?.writeText(text);
        setDone(true);
        window.setTimeout(() => setDone(false), 1200);
      }}
      className="inline-flex items-center gap-1 rounded border border-line-subtle px-1.5 py-0.5 text-[10px] text-ink-secondary hover:text-accent"
    >
      {done ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
      {done ? 'Copied' : 'Copy'}
    </button>
  );
}

function CodeBlock({ text, maxH = 'max-h-[320px]' }: { text: string; maxH?: string }) {
  return (
    <pre className={cn('overflow-auto whitespace-pre-wrap break-words rounded-md border border-line-subtle bg-terminal p-2.5 font-mono text-[11px] leading-relaxed text-slate-200', maxH)}>
      {text}
    </pre>
  );
}

function Json({ value, maxH }: { value: unknown; maxH?: string }) {
  const text = useMemo(() => (typeof value === 'string' ? value : JSON.stringify(value, null, 2)), [value]);
  return <CodeBlock text={text} maxH={maxH} />;
}

function Empty({ children }: { children: ReactNode }) {
  return <div className="rounded-md border border-dashed border-line-subtle px-3 py-4 text-center text-[12px] text-ink-muted">{children}</div>;
}

const LEVEL_COLOR: Record<TerminalLine['level'], string> = {
  info: 'text-slate-300',
  ok: 'text-[var(--status-ok)]',
  warn: 'text-[var(--status-degraded)]',
  error: 'text-[var(--status-failed)]',
  model: 'text-sky-300',
  debug: 'text-slate-500',
};

export function TerminalView({ lines, height = 'h-[360px]', follow = true }: { lines: TerminalLine[]; height?: string; follow?: boolean }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (follow && ref.current) ref.current.scrollTop = ref.current.scrollHeight;
  }, [lines.length, follow]);
  return (
    <div ref={ref} className={cn('overflow-auto rounded-md bg-terminal p-2 font-mono text-[11px] leading-[1.55]', height)}>
      {lines.length === 0 ? (
        <div className="text-slate-500">$ no log lines recorded yet</div>
      ) : (
        lines.map((l) => (
          <div key={l.key} className="flex gap-2 whitespace-pre-wrap break-words">
            <span className="shrink-0 text-slate-500">{formatTime(l.ts)}</span>
            <span className="shrink-0 text-slate-400">[{l.source}]</span>
            <span className={LEVEL_COLOR[l.level]}>{l.text}</span>
          </div>
        ))
      )}
    </div>
  );
}

function CallPicker({ calls, active, onPick, labelFor }: { calls: LlmCall[]; active: number; onPick: (i: number) => void; labelFor?: (c: LlmCall) => string }) {
  if (calls.length <= 1) return null;
  return (
    <div className="flex flex-wrap gap-1">
      {calls.map((c, i) => (
        <button
          key={c.call_id}
          type="button"
          onClick={() => onPick(i)}
          className={cn(
            'rounded border px-2 py-0.5 font-mono text-[10px]',
            i === active ? 'border-accent bg-accent-soft text-accent' : 'border-line-subtle text-ink-secondary hover:border-accent',
          )}
        >
          #{i + 1} {labelFor ? labelFor(c) : ''}
          {c.failed ? ' ✕' : c.completed ? '' : ' …'}
        </button>
      ))}
    </div>
  );
}

function PromptView({ calls, labelFor, fallback }: { calls: LlmCall[]; labelFor?: (c: LlmCall) => string; fallback: ReactNode }) {
  const [active, setActive] = useState(0);
  useEffect(() => setActive(Math.max(0, calls.length - 1)), [calls.length]);
  const call = calls[active];
  if (!call?.started) return <>{fallback}</>;
  const p = call.started.payload;
  return (
    <div className="space-y-3">
      <CallPicker calls={calls} active={active} onPick={setActive} labelFor={labelFor} />
      <KeyVals
        rows={[
          ['Model', `${p.provider ?? '?'} / ${p.model ?? '?'}`],
          ['Sent at', formatTime(call.started.created_at)],
          ['Temperature', String(p.temperature ?? '—')],
          ['Max tokens', String(p.max_tokens ?? '—')],
        ]}
      />
      <Block title="System prompt" right={<CopyButton text={String(p.system_prompt ?? '')} />}>
        <CodeBlock text={String(p.system_prompt || '(empty)')} />
      </Block>
      <Block title="User prompt" right={<CopyButton text={String(p.user_prompt ?? '')} />}>
        <CodeBlock text={String(p.user_prompt || '(empty)')} />
      </Block>
    </div>
  );
}

function ThinkingView({ calls, labelFor, emptyText }: { calls: LlmCall[]; labelFor?: (c: LlmCall) => string; emptyText: string }) {
  const [active, setActive] = useState(0);
  useEffect(() => setActive(Math.max(0, calls.length - 1)), [calls.length]);
  const call = calls[active];
  if (!call) return <Empty>{emptyText}</Empty>;
  const done = call.completed?.payload;
  return (
    <div className="space-y-3">
      <CallPicker calls={calls} active={active} onPick={setActive} labelFor={labelFor} />
      {call.failed ? (
        <div className="rounded-md border border-[var(--status-failed)] bg-status-failed-bg p-2 text-[12px] text-[var(--status-failed)]">
          Model call failed: {String(call.failed.payload.error ?? '')}
        </div>
      ) : null}
      {!done && !call.failed ? (
        <div className="flex items-center gap-2 text-[12px] text-ink-secondary">
          <Loader2 className="h-3.5 w-3.5 animate-spin" /> Waiting for the model to respond…
        </div>
      ) : null}
      {done ? (
        <>
          <KeyVals
            rows={[
              ['Duration', formatMs(done.duration_ms)],
              ['Tokens', `${done.prompt_tokens ?? 0} in · ${done.completion_tokens ?? 0} out`],
            ]}
          />
          <Block title="Model reasoning" right={done.thinking ? <CopyButton text={String(done.thinking)} /> : undefined}>
            {done.thinking ? (
              <CodeBlock text={String(done.thinking)} />
            ) : (
              <Empty>This model or provider returned no reasoning text for this call.</Empty>
            )}
          </Block>
          <Block title="Raw model response" right={<CopyButton text={String(done.content ?? '')} />}>
            <CodeBlock text={String(done.content || '(empty)')} />
          </Block>
        </>
      ) : null}
    </div>
  );
}

/* ------------------------------------------------------------------ header + run bar */

function RunBar({
  actions,
  kind,
  id,
  runnable,
  blockedReason,
}: {
  actions: CanvasActions;
  kind: 'section' | 'node' | 'agent';
  id: string;
  runnable: boolean;
  blockedReason?: string;
}) {
  if (!actions.canExecute) {
    return <p className="text-[11px] text-ink-muted">View only: running needs the “mission:create” permission.</p>;
  }
  const pending = actions.pendingKey === `${kind}:${id}` || actions.pendingKey?.startsWith(`plan:${id}`);
  return (
    <div className="space-y-1.5">
      <div className="flex flex-wrap gap-1.5">
        <button
          type="button"
          disabled={!runnable || Boolean(pending)}
          onClick={() => actions.onRun(kind, id)}
          className="inline-flex items-center gap-1.5 rounded-control bg-accent px-3 py-1.5 text-[12px] font-medium text-white hover:bg-accent-hover disabled:cursor-not-allowed disabled:opacity-40"
        >
          {pending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : runnable ? <Play className="h-3.5 w-3.5" /> : <Lock className="h-3.5 w-3.5" />}
          Run {kind === 'section' ? 'phase' : kind === 'node' ? 'step' : 'agent'}
        </button>
        {kind === 'node' ? (
          <>
            <button
              type="button"
              disabled={Boolean(pending)}
              onClick={() => actions.onRunPlan(id, 'upstream')}
              className="inline-flex items-center gap-1.5 rounded-control border border-line-subtle bg-elevated px-2.5 py-1.5 text-[12px] text-ink-primary hover:border-accent disabled:opacity-40"
            >
              <SkipForward className="h-3.5 w-3.5" /> Run up to here
            </button>
            <button
              type="button"
              disabled={Boolean(pending) || !runnable}
              onClick={() => actions.onRunPlan(id, 'downstream')}
              className="inline-flex items-center gap-1.5 rounded-control border border-line-subtle bg-elevated px-2.5 py-1.5 text-[12px] text-ink-primary hover:border-accent disabled:opacity-40"
            >
              <FastForward className="h-3.5 w-3.5" /> Run from here
            </button>
          </>
        ) : null}
      </div>
      {!runnable && blockedReason ? (
        <p className="flex items-start gap-1 text-[11px] text-[var(--status-degraded)]">
          <Lock className="mt-0.5 h-3 w-3 shrink-0" /> {blockedReason}
        </p>
      ) : null}
    </div>
  );
}

function Shell({
  kindLabel,
  title,
  subtitle,
  status,
  onClose,
  runBar,
  tabs,
  tab,
  setTab,
  children,
}: {
  kindLabel: string;
  title: string;
  subtitle: string;
  status: string;
  onClose: () => void;
  runBar: ReactNode;
  tabs: Tab[];
  tab: Tab;
  setTab: (t: Tab) => void;
  children: ReactNode;
}) {
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="space-y-2 border-b border-line-subtle px-4 pb-3 pt-3">
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <span className="text-[10px] font-semibold uppercase tracking-wider text-ink-muted">{kindLabel}</span>
              <StatusChip status={status} />
            </div>
            <h3 className="mt-0.5 text-[15px] font-semibold leading-tight text-ink-primary">{title}</h3>
            <p className="truncate font-mono text-[10.5px] text-ink-muted" title={subtitle}>
              {subtitle}
            </p>
          </div>
          <button type="button" onClick={onClose} aria-label="Close inspector" className="rounded p-1 text-ink-muted hover:bg-canvas hover:text-ink-primary">
            <X className="h-4 w-4" />
          </button>
        </div>
        {runBar}
      </div>
      <div className="flex gap-0.5 overflow-x-auto border-b border-line-subtle px-2" role="tablist">
        {TABS.filter((t) => tabs.includes(t.id)).map((t) => (
          <button
            key={t.id}
            type="button"
            role="tab"
            aria-selected={tab === t.id}
            onClick={() => setTab(t.id)}
            className={cn(
              'inline-flex items-center gap-1 whitespace-nowrap border-b-2 px-2.5 py-2 text-[12px]',
              tab === t.id ? 'border-accent font-medium text-accent' : 'border-transparent text-ink-secondary hover:text-ink-primary',
            )}
          >
            <t.icon className="h-3.5 w-3.5" />
            {t.label}
          </button>
        ))}
      </div>
      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-4 py-3">{children}</div>
    </div>
  );
}

/* ------------------------------------------------------------------ agent */

function AgentInspector({
  data,
  agent,
  auditId,
  live,
  actions,
  tab,
  setTab,
}: {
  data: CanvasPayload;
  agent: CanvasAgent;
  auditId: string;
  live: boolean;
  actions: CanvasActions;
  tab: Tab;
  setTab: (t: Tab) => void;
}) {
  const { events, loading } = useTrace(auditId, { agentId: agent.agent_id }, live);
  const io = useAgentIo(auditId, agent.agent_id);
  const lastRun = useMemo(() => latestExecution(events, 'agent.started'), [events]);
  const started = lastRun.find((e) => e.kind === 'agent.started');
  const finished = [...lastRun].reverse().find((e) => e.kind === 'agent.finished');
  const calls = useMemo(() => groupLlmCalls(lastRun), [lastRun]);
  const lines = useMemo(() => toTerminalLines(events), [events]);
  const input = started?.payload.input;
  const output = finished?.payload.output ?? (io.data?.result as Record<string, unknown> | null);
  const owner = agent.node_id ? data.graph.nodes[agent.node_id] : undefined;
  const isCode = agent.execution_mode === 'deterministic';

  const templates = (
    <div className="space-y-3">
      <Empty>
        {isCode
          ? 'This specialist runs code checks only and sends no prompt to a model.'
          : 'No model call recorded for this specialist in this run yet. These are the templates it sends when it calls a model.'}
      </Empty>
      <Block title="Task card (this specialist)" right={<CopyButton text={agent.task_card} />}>
        <CodeBlock text={agent.task_card} />
      </Block>
      {!isCode ? (
        <Block title="Shared specialist system prompt">
          {io.isLoading ? <Loader2 className="h-4 w-4 animate-spin text-ink-muted" /> : <CodeBlock text={io.data?.prompt_templates.specialist_system || '(not available)'} />}
        </Block>
      ) : null}
    </div>
  );

  return (
    <Shell
      kindLabel="Agent"
      title={agent.agent_name}
      subtitle={agent.agent_id}
      status={agent.status}
      onClose={() => actions.onSelect(null)}
      tab={tab}
      setTab={setTab}
      tabs={['about', 'input', 'prompt', 'thinking', 'output', 'logs']}
      runBar={
        <RunBar
          actions={actions}
          kind="agent"
          id={agent.agent_id}
          runnable={agent.can_run_separately}
          blockedReason={agent.status === 'running' ? 'Already running' : agent.missing_dependencies.length ? `Waiting for: ${agent.missing_dependencies.join(', ')}` : undefined}
        />
      }
    >
      {tab === 'about' ? (
        <>
          <Block title="What it does">
            <p className="text-[12.5px] leading-relaxed text-ink-primary">{agent.description}</p>
          </Block>
          <KeyVals
            rows={[
              ['Step', owner?.title ?? agent.node_id],
              ['Domain', agent.domain],
              ['Wave', agent.wave !== null ? `${agent.wave + 1} of ${data.total_waves}` : '—'],
              ['Runs as', isCode ? 'Code only (no AI)' : agent.execution_mode === 'hybrid' ? 'Code checks, then AI verification' : 'AI model'],
              ['Models', agent.allowed_models.join(', ')],
              ['Token budget', agent.token_budget],
              ['Timeout', `${agent.timeout_sec}s`],
              ['Risk', agent.risk_level],
            ]}
          />
          <Block title="Depends on">
            {agent.dependencies.length ? (
              <div className="flex flex-wrap gap-1">
                {agent.dependencies.map((d) => (
                  <button
                    key={d}
                    type="button"
                    onClick={() => actions.onSelect({ kind: 'agent', id: d })}
                    className="inline-flex items-center gap-1 rounded border border-line-subtle bg-canvas px-1.5 py-0.5 font-mono text-[10.5px] text-ink-secondary hover:border-accent hover:text-accent"
                  >
                    <span className="h-1.5 w-1.5 rounded-full" style={{ background: TONE_COLOR[statusTone(data.agents[d]?.status)] }} />
                    {shortAgentId(d)}
                  </button>
                ))}
              </div>
            ) : (
              <p className="text-[12px] text-ink-muted">No upstream specialists; runs in the first wave of its step.</p>
            )}
          </Block>
          {agent.capabilities.length ? (
            <Block title="Capabilities">
              <p className="font-mono text-[11px] text-ink-secondary">{agent.capabilities.join(' · ')}</p>
            </Block>
          ) : null}
          {agent.required_evidence.length ? (
            <Block title="Required evidence">
              <p className="font-mono text-[11px] text-ink-secondary">{agent.required_evidence.join(' · ')}</p>
            </Block>
          ) : null}
          {agent.forbidden_operations.length ? (
            <Block title="Forbidden operations">
              <p className="font-mono text-[11px] text-ink-secondary">{agent.forbidden_operations.join(' · ')}</p>
            </Block>
          ) : null}
        </>
      ) : null}

      {tab === 'input' ? (
        loading && !started ? (
          <Loader2 className="h-4 w-4 animate-spin text-ink-muted" />
        ) : input ? (
          <>
            <KeyVals
              rows={[
                ['Started', formatTime(started?.created_at)],
                ['Pages', input.pages_available],
                ['Evidence', `${input.evidence_slice_count} sent of ${input.evidence_total} collected`],
                ['Prior claims', input.prior_claims_on_blackboard],
              ]}
            />
            <Block title="Upstream specialist results">
              {(input.dependencies ?? []).length ? (
                <div className="space-y-1.5">
                  {input.dependencies.map((d: { agent_id: string; status: string; claims_count: number; top_claims: string[] }) => (
                    <div key={d.agent_id} className="rounded-md border border-line-subtle p-2">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono text-[11px] text-ink-primary">{shortAgentId(d.agent_id)}</span>
                        <span className="flex items-center gap-1.5 text-[10.5px] text-ink-muted">
                          <StatusChip status={d.status} /> {d.claims_count} claims
                        </span>
                      </div>
                      {d.top_claims.filter(Boolean).map((c, i) => (
                        <p key={i} className="mt-1 text-[11px] text-ink-secondary">
                          • {c}
                        </p>
                      ))}
                    </div>
                  ))}
                </div>
              ) : (
                <p className="text-[12px] text-ink-muted">None: this specialist works from evidence only.</p>
              )}
            </Block>
            <Block title={`Evidence sent (first ${(input.evidence_slice ?? []).length})`}>
              <div className="max-h-[300px] overflow-auto rounded-md border border-line-subtle">
                <table className="w-full text-left text-[11px]">
                  <thead className="sticky top-0 bg-elevated text-ink-muted">
                    <tr>
                      <th className="px-2 py-1 font-medium">ID</th>
                      <th className="px-2 py-1 font-medium">Source</th>
                      <th className="px-2 py-1 font-medium">Observation</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(input.evidence_slice ?? []).map((ev: { id: string; analyzer: string; source_type: string; url: string; text: string }) => (
                      <tr key={ev.id} className="border-t border-line-subtle align-top">
                        <td className="px-2 py-1 font-mono text-ink-secondary">{ev.id}</td>
                        <td className="px-2 py-1 text-ink-secondary">{ev.analyzer || ev.source_type}</td>
                        <td className="px-2 py-1 text-ink-primary">
                          <div className="line-clamp-3">{String(ev.text ?? '')}</div>
                          {ev.url ? <div className="truncate font-mono text-[10px] text-ink-muted">{ev.url}</div> : null}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Block>
          </>
        ) : (
          <Empty>No input recorded yet. Run this agent, or run its step, to capture what it receives.</Empty>
        )
      ) : null}

      {tab === 'prompt' ? <PromptView calls={calls} fallback={templates} /> : null}

      {tab === 'thinking' ? (
        <ThinkingView
          calls={calls}
          emptyText={isCode ? 'Code-only specialist: there is no model reasoning to show.' : 'No model call recorded for this specialist yet.'}
        />
      ) : null}

      {tab === 'output' ? (
        output ? (
          <AgentOutput output={output as Record<string, unknown>} durationMs={finished?.payload.duration_ms} finishedAt={finished?.created_at} />
        ) : (
          <Empty>No output yet.</Empty>
        )
      ) : null}

      {tab === 'logs' ? <TerminalView lines={lines} height="h-[calc(100vh-360px)] min-h-[280px]" /> : null}
    </Shell>
  );
}

function AgentOutput({
  output,
  durationMs,
  finishedAt,
  showClaims = true,
}: {
  output: Record<string, unknown>;
  durationMs?: number;
  finishedAt?: string;
  showClaims?: boolean;
}) {
  const claims = (output.claims as Array<Record<string, unknown>>) ?? [];
  const observations = output.observations as Record<string, unknown> | undefined;
  return (
    <>
      <KeyVals
        rows={[
          ['Status', <StatusChip key="s" status={String(output.status ?? 'unknown')} />],
          ...(output.summary ? ([['Summary', String(output.summary)]] as [string, ReactNode][]) : []),
          ...(output.mode ? ([['Mode', String(output.mode)]] as [string, ReactNode][]) : []),
          ['Finished', formatTime(finishedAt)],
          ['Duration', formatMs(durationMs)],
          ...(showClaims ? ([['Claims', String(output.claims_count ?? claims.length)]] as [string, ReactNode][]) : []),
          ...(output.unavailable_reason ? ([['Reason', String(output.unavailable_reason)]] as [string, ReactNode][]) : []),
        ]}
      />
      {showClaims ? (
      <Block title="Claims produced">
        {claims.length ? (
          <div className="space-y-1.5">
            {claims.map((c, i) => (
              <div key={String(c.claim_id ?? i)} className="rounded-md border border-line-subtle p-2">
                <div className="flex items-start justify-between gap-2">
                  <p className="text-[12px] text-ink-primary">{String(c.statement ?? '')}</p>
                  {c.severity ? <span className="shrink-0 font-mono text-[10px] text-ink-muted">{String(c.severity)}</span> : null}
                </div>
                {c.recommendation ? <p className="mt-1 text-[11px] text-ink-secondary">→ {String(c.recommendation)}</p> : null}
                {Array.isArray(c.evidence_refs) && c.evidence_refs.length ? (
                  <p className="mt-1 font-mono text-[10px] text-ink-muted">evidence: {(c.evidence_refs as string[]).join(', ')}</p>
                ) : null}
              </div>
            ))}
          </div>
        ) : (
          <p className="text-[12px] text-ink-muted">No claims.</p>
        )}
      </Block>
      ) : null}
      {observations && Object.keys(observations).length ? (
        <Block title={showClaims ? 'Observations' : 'Result'}>
          <Json value={observations} />
        </Block>
      ) : null}
    </>
  );
}


/* ------------------------------------------------------------------ worker */

const WORKER_RUNS_AS: Record<CanvasWorker['mode'], string> = {
  code: 'Code only (no AI)',
  ai: 'AI model',
  hybrid: 'Code, with AI where the tier allows',
};

function WorkerInspector({
  data,
  worker,
  auditId,
  live,
  actions,
  tab,
  setTab,
}: {
  data: CanvasPayload;
  worker: CanvasWorker;
  auditId: string;
  live: boolean;
  actions: CanvasActions;
  tab: Tab;
  setTab: (t: Tab) => void;
}) {
  const { events, loading } = useTrace(auditId, { agentId: worker.worker_id }, live);
  const lastRun = useMemo(() => latestExecution(events, 'agent.started'), [events]);
  const started = lastRun.find((e) => e.kind === 'agent.started');
  const finished = [...lastRun].reverse().find((e) => e.kind === 'agent.finished');
  const calls = useMemo(() => groupLlmCalls(lastRun), [lastRun]);
  const lines = useMemo(() => toTerminalLines(events), [events]);
  const input = started?.payload.input as Record<string, unknown> | undefined;
  const output = finished?.payload.output as Record<string, unknown> | undefined;
  const step = data.graph.nodes[worker.node_id];
  const siblings = (data.node_workers?.[worker.node_id] ?? []).map((id) => data.workers?.[id]).filter((w): w is CanvasWorker => Boolean(w));
  const stepBlocked = step
    ? step.pipeline_only
      ? 'Its step runs only inside a full pipeline execution (Run All).'
      : step.missing_dependencies.length
        ? `Its step is waiting for: ${step.missing_dependencies.map((m) => data.graph.nodes[m]?.title ?? m).join(', ')}`
        : step.status === 'running'
          ? 'Its step is already running'
          : undefined
    : 'Unknown step';

  return (
    <Shell
      kindLabel="Worker"
      title={worker.name}
      subtitle={worker.worker_id}
      status={worker.status}
      onClose={() => actions.onSelect(null)}
      tab={tab}
      setTab={setTab}
      tabs={['about', 'input', 'prompt', 'thinking', 'output', 'logs']}
      runBar={
        step ? (
          <div className="space-y-1.5">
            <p className="text-[11px] text-ink-muted">A worker runs as part of its step. Running it runs “{step.title}”.</p>
            <RunBar actions={actions} kind="node" id={step.node_id} runnable={step.can_run_separately} blockedReason={stepBlocked} />
          </div>
        ) : null
      }
    >
      {tab === 'about' ? (
        <>
          <Block title="What it does">
            <p className="text-[12.5px] leading-relaxed text-ink-primary">{worker.description}</p>
          </Block>
          <KeyVals
            rows={[
              [
                'Step',
                step ? (
                  <button
                    key="step"
                    type="button"
                    onClick={() => actions.onSelect({ kind: 'step', id: step.node_id })}
                    className="text-accent hover:underline"
                  >
                    {step.title}
                  </button>
                ) : (
                  worker.node_id
                ),
              ],
              ['Runs as', WORKER_RUNS_AS[worker.mode] ?? worker.mode],
              ['Order', `${worker.order + 1} of ${siblings.length} in this step`],
              ['Last update', formatTime(worker.updated_at ?? undefined)],
              ['Duration', formatMs(worker.duration_ms ?? undefined)],
            ]}
          />
          {siblings.length > 1 ? (
            <Block title="Workers in this step (run order)">
              <div className="flex flex-wrap gap-1">
                {siblings.map((w) => (
                  <button
                    key={w.worker_id}
                    type="button"
                    onClick={() => actions.onSelect({ kind: 'worker', id: w.worker_id })}
                    className={cn(
                      'inline-flex items-center gap-1 rounded border px-1.5 py-0.5 font-mono text-[10.5px] hover:border-accent hover:text-accent',
                      w.worker_id === worker.worker_id ? 'border-accent text-accent' : 'border-line-subtle bg-canvas text-ink-secondary',
                    )}
                  >
                    <span className="h-1.5 w-1.5 rounded-full" style={{ background: TONE_COLOR[statusTone(w.status)] }} />
                    {w.name}
                  </button>
                ))}
              </div>
            </Block>
          ) : null}
          {worker.summary || worker.unavailable_reason ? (
            <Block title="Latest result">
              <p className="text-[12px] text-ink-primary">{worker.summary ?? worker.unavailable_reason}</p>
            </Block>
          ) : null}
        </>
      ) : null}

      {tab === 'input' ? (
        loading && !started ? (
          <Loader2 className="h-4 w-4 animate-spin text-ink-muted" />
        ) : input ? (
          <>
            <KeyVals rows={[['Started', formatTime(started?.created_at)]]} />
            <Block title="What it received">
              <Json value={input} />
            </Block>
          </>
        ) : (
          <Empty>No input recorded yet. Run its step, or a full audit, to capture what this worker receives.</Empty>
        )
      ) : null}

      {tab === 'prompt' ? (
        <PromptView
          calls={calls}
          fallback={
            <Empty>
              {worker.mode === 'code'
                ? 'This worker runs code only and sends no prompt to a model.'
                : 'No model call recorded for this worker in this run yet. Prompts appear here once it calls a model.'}
            </Empty>
          }
        />
      ) : null}

      {tab === 'thinking' ? (
        <ThinkingView
          calls={calls}
          emptyText={worker.mode === 'code' ? 'Code-only worker: there is no model reasoning to show.' : 'No model call recorded for this worker yet.'}
        />
      ) : null}

      {tab === 'output' ? (
        output ? (
          <AgentOutput output={output} durationMs={finished?.payload.duration_ms} finishedAt={finished?.created_at} showClaims={false} />
        ) : (
          <Empty>{worker.status === 'running' ? 'Still running…' : 'No output yet.'}</Empty>
        )
      ) : null}

      {tab === 'logs' ? <TerminalView lines={lines} height="h-[calc(100vh-360px)] min-h-[280px]" /> : null}
    </Shell>
  );
}

/* ------------------------------------------------------------------ step */

function StepInspector({
  data,
  node,
  auditId,
  live,
  actions,
  tab,
  setTab,
}: {
  data: CanvasPayload;
  node: CanvasNode;
  auditId: string;
  live: boolean;
  actions: CanvasActions;
  tab: Tab;
  setTab: (t: Tab) => void;
}) {
  const { events } = useTrace(auditId, { nodeId: node.node_id }, live, 600);
  const agentIds = data.node_agents[node.node_id] ?? [];
  const workerIds = data.node_workers?.[node.node_id] ?? [];
  const lastRun = useMemo(() => latestExecution(events, 'node.started'), [events]);
  const started = lastRun.find((e) => e.kind === 'node.started');
  const finished = [...lastRun].reverse().find((e) => e.kind === 'node.finished');
  const calls = useMemo(() => groupLlmCalls(events), [events]);
  const lines = useMemo(() => toTerminalLines(events), [events]);
  const agentLabel = (c: LlmCall) => shortAgentId(String(c.started?.agent_id ?? c.completed?.agent_id ?? ''));
  const blocked = node.pipeline_only
    ? 'Runs only inside a full pipeline execution (Run All).'
    : node.missing_dependencies.length
      ? `Waiting for: ${node.missing_dependencies.map((m) => data.graph.nodes[m]?.title ?? m).join(', ')}`
      : node.status === 'running'
        ? 'Already running'
        : undefined;

  return (
    <Shell
      kindLabel="Step"
      title={node.title}
      subtitle={`${node.node_id} · ${node.section_title}`}
      status={node.status}
      onClose={() => actions.onSelect(null)}
      tab={tab}
      setTab={setTab}
      tabs={['about', 'input', 'prompt', 'thinking', 'output', 'logs']}
      runBar={<RunBar actions={actions} kind="node" id={node.node_id} runnable={node.can_run_separately} blockedReason={blocked} />}
    >
      {tab === 'about' ? (
        <>
          <Block title="What it does">
            <p className="text-[12.5px] leading-relaxed text-ink-primary">{node.description}</p>
          </Block>
          <KeyVals
            rows={[
              ['Executor', node.agent_name],
              ['Phase', node.section_title],
              ['Specialists', agentIds.length ? `${agentIds.length} AI / code specialists` : 'None'],
              ['Workers', workerIds.length ? `${workerIds.length} engines / gates / pipeline agents` : 'None'],
              ['Run mode', node.pipeline_only ? 'Full pipeline only' : 'Can run on its own'],
            ]}
          />
          <Block title="Upstream steps">
            {node.dependencies.length ? (
              <div className="flex flex-wrap gap-1">
                {node.dependencies.map((d) => (
                  <button
                    key={d}
                    type="button"
                    onClick={() => actions.onSelect({ kind: 'step', id: d })}
                    className="inline-flex items-center gap-1 rounded border border-line-subtle bg-canvas px-1.5 py-0.5 text-[11px] text-ink-secondary hover:border-accent hover:text-accent"
                  >
                    <span className="h-1.5 w-1.5 rounded-full" style={{ background: TONE_COLOR[statusTone(data.graph.nodes[d]?.status)] }} />
                    {data.graph.nodes[d]?.title ?? d}
                  </button>
                ))}
              </div>
            ) : (
              <p className="text-[12px] text-ink-muted">None: this is an entry step.</p>
            )}
          </Block>
          {agentIds.length ? (
            <Block title="Specialists in this step">
              <div className="space-y-1">
                {agentIds.map((a) => (
                  <button
                    key={a}
                    type="button"
                    onClick={() => actions.onSelect({ kind: 'agent', id: a })}
                    className="flex w-full items-center justify-between gap-2 rounded border border-line-subtle px-2 py-1 text-left hover:border-accent"
                  >
                    <span className="flex min-w-0 items-center gap-1.5">
                      <Bot className="h-3 w-3 shrink-0 text-ink-muted" />
                      <span className="truncate text-[11.5px] text-ink-primary">{data.agents[a]?.agent_name ?? a}</span>
                    </span>
                    <StatusChip status={data.agents[a]?.status ?? 'pending'} />
                  </button>
                ))}
              </div>
            </Block>
          ) : null}
          {workerIds.length ? (
            <Block title="Workers in this step (run order)">
              <div className="space-y-1">
                {workerIds.map((w) => (
                  <button
                    key={w}
                    type="button"
                    onClick={() => actions.onSelect({ kind: 'worker', id: w })}
                    className="flex w-full items-center justify-between gap-2 rounded border border-line-subtle px-2 py-1 text-left hover:border-accent"
                  >
                    <span className="flex min-w-0 items-center gap-1.5">
                      <Wrench className="h-3 w-3 shrink-0 text-ink-muted" />
                      <span className="truncate text-[11.5px] text-ink-primary">{data.workers?.[w]?.name ?? w}</span>
                    </span>
                    <StatusChip status={data.workers?.[w]?.status ?? 'pending'} />
                  </button>
                ))}
              </div>
            </Block>
          ) : null}
        </>
      ) : null}

      {tab === 'input' ? (
        started ? (
          <>
            <KeyVals rows={[['Started', formatTime(started.created_at)]]} />
            <Block title="Upstream step outputs received">
              {(started.payload.input?.upstream ?? []).length ? (
                <div className="space-y-1.5">
                  {started.payload.input.upstream.map((u: { node_id: string; title: string; status: string; output_summary: string | null; evidence_count: number; claims_count: number }) => (
                    <div key={u.node_id} className="rounded-md border border-line-subtle p-2">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-[11.5px] font-medium text-ink-primary">{u.title}</span>
                        <StatusChip status={u.status} />
                      </div>
                      <p className="mt-0.5 text-[11px] text-ink-secondary">
                        {u.output_summary ?? 'no summary'} · {u.evidence_count} evidence · {u.claims_count} claims
                      </p>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="text-[12px] text-ink-muted">Entry step: works from the audit settings and target URL.</p>
              )}
            </Block>
          </>
        ) : (
          <Empty>No run of this step recorded yet.</Empty>
        )
      ) : null}

      {tab === 'prompt' ? (
        <PromptView
          calls={calls}
          labelFor={agentLabel}
          fallback={<Empty>{agentIds.length ? 'No model calls recorded for this step yet. Open an agent to see its prompt templates.' : 'Code step: it sends no prompts to a model.'}</Empty>}
        />
      ) : null}

      {tab === 'thinking' ? <ThinkingView calls={calls} labelFor={agentLabel} emptyText="No model calls recorded for this step yet." /> : null}

      {tab === 'output' ? (
        <>
          <KeyVals
            rows={[
              ['Status', <StatusChip key="s" status={node.status} />],
              ['Finished', formatTime(finished?.created_at ?? node.completed_at)],
              ['Duration', formatMs(finished?.payload.duration_ms ?? node.duration_ms)],
              ['Summary', node.output_summary ?? '—'],
              ['Evidence', node.evidence_count],
              ['Claims', node.claims_count],
              ['Findings', node.findings_count],
              ...(node.error_message ? ([['Error', <span key="e" className="text-[var(--status-failed)]">{node.error_message}</span>]] as [string, ReactNode][]) : []),
            ]}
          />
          {agentIds.length ? (
            <Block title="Specialist results">
              <div className="space-y-1">
                {agentIds.map((a) => {
                  const ag = data.agents[a];
                  return (
                    <div key={a} className="flex items-center justify-between gap-2 rounded border border-line-subtle px-2 py-1">
                      <span className="truncate text-[11.5px] text-ink-primary">{ag?.agent_name ?? a}</span>
                      <span className="flex shrink-0 items-center gap-1.5 text-[10.5px] text-ink-muted">
                        {ag?.claims_count ?? 0} claims <StatusChip status={ag?.status ?? 'pending'} />
                      </span>
                    </div>
                  );
                })}
              </div>
            </Block>
          ) : null}
        </>
      ) : null}

      {tab === 'logs' ? <TerminalView lines={lines} height="h-[calc(100vh-360px)] min-h-[280px]" /> : null}
    </Shell>
  );
}

/* ------------------------------------------------------------------ phase */

function PhaseInspector({
  data,
  section,
  events,
  actions,
  tab,
  setTab,
}: {
  data: CanvasPayload;
  section: CanvasSection;
  events: TraceEvent[];
  actions: CanvasActions;
  tab: Tab;
  setTab: (t: Tab) => void;
}) {
  const nodes = section.node_ids.map((id) => data.graph.nodes[id]).filter((n): n is CanvasNode => Boolean(n));
  const status = aggregateStatus(nodes.map((n) => n.status));
  const ids = useMemo(() => new Set(section.node_ids), [section.node_ids]);
  const phaseEvents = useMemo(() => events.filter((e) => e.node_id && ids.has(e.node_id)), [events, ids]);
  const lines = useMemo(() => toTerminalLines(phaseEvents), [phaseEvents]);
  const upstream = Array.from(
    new Set(
      nodes
        .flatMap((n) => n.dependencies)
        .filter((d) => !ids.has(d))
        .map((d) => data.graph.nodes[d]?.section_title)
        .filter((t): t is string => Boolean(t)),
    ),
  );
  const agents = nodes.flatMap((n) => data.node_agents[n.node_id] ?? []);

  return (
    <Shell
      kindLabel="Phase"
      title={section.title}
      subtitle={section.section_id}
      status={status}
      onClose={() => actions.onSelect(null)}
      tab={tab}
      setTab={setTab}
      tabs={['about', 'input', 'output', 'logs']}
      runBar={
        <RunBar
          actions={actions}
          kind="section"
          id={section.section_id}
          runnable
        />
      }
    >
      {tab === 'about' ? (
        <>
          <Block title="What it does">
            <p className="text-[12.5px] leading-relaxed text-ink-primary">{section.description}</p>
          </Block>
          <KeyVals
            rows={[
              ['Steps', nodes.length],
              ['Specialists', agents.length],
              ['Run phase', 'Runs its steps in order and stops at the first failure. Run-all-only steps are skipped.'],
            ]}
          />
          <Block title="Steps">
            <div className="space-y-1">
              {nodes.map((n) => (
                <button
                  key={n.node_id}
                  type="button"
                  onClick={() => actions.onSelect({ kind: 'step', id: n.node_id })}
                  className="flex w-full items-center justify-between gap-2 rounded border border-line-subtle px-2 py-1 text-left hover:border-accent"
                >
                  <span className="truncate text-[11.5px] text-ink-primary">{n.title}</span>
                  <StatusChip status={n.status} />
                </button>
              ))}
            </div>
          </Block>
        </>
      ) : null}
      {tab === 'input' ? (
        <Block title="Receives from phases">
          {upstream.length ? (
            <ul className="list-inside list-disc text-[12px] text-ink-primary">
              {upstream.map((u) => (
                <li key={u}>{u}</li>
              ))}
            </ul>
          ) : (
            <p className="text-[12px] text-ink-muted">Entry phase: starts from the target URL and audit settings.</p>
          )}
        </Block>
      ) : null}
      {tab === 'output' ? (
        <div className="space-y-1.5">
          {nodes.map((n) => (
            <div key={n.node_id} className="rounded-md border border-line-subtle p-2">
              <div className="flex items-center justify-between gap-2">
                <span className="text-[11.5px] font-medium text-ink-primary">{n.title}</span>
                <StatusChip status={n.status} />
              </div>
              <p className="mt-0.5 text-[11px] text-ink-secondary">
                {n.output_summary ?? 'no summary'} · {n.claims_count} claims · {formatMs(n.duration_ms)}
              </p>
              {n.error_message ? <p className="mt-0.5 text-[11px] text-[var(--status-failed)]">{n.error_message}</p> : null}
            </div>
          ))}
        </div>
      ) : null}
      {tab === 'logs' ? <TerminalView lines={lines} height="h-[calc(100vh-360px)] min-h-[280px]" /> : null}
    </Shell>
  );
}

/* ------------------------------------------------------------------ entry */

export function Inspector({
  data,
  selection,
  auditId,
  live,
  actions,
  globalEvents,
}: {
  data: CanvasPayload;
  selection: Selection;
  auditId: string;
  live: boolean;
  actions: CanvasActions;
  globalEvents: TraceEvent[];
}) {
  const [tab, setTab] = useState<Tab>('about');
  const selKey = selection ? `${selection.kind}:${selection.id}` : '';
  useEffect(() => {
    if (selection?.kind === 'phase' && ['prompt', 'thinking'].includes(tab)) setTab('about');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selKey]);

  if (!selection) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-2 px-6 text-center">
        <Info className="h-5 w-5 text-ink-muted" />
        <p className="text-[13px] font-medium text-ink-primary">Select a phase, step, agent or worker</p>
        <p className="text-[12px] text-ink-muted">
          Click a card to see what it does, its input, the prompt sent, the model’s thinking, its output and its logs. Double-click a phase or step to open it.
        </p>
      </div>
    );
  }
  if (selection.kind === 'agent') {
    const agent = data.agents[selection.id];
    if (!agent) return null;
    return <AgentInspector key={selKey} data={data} agent={agent} auditId={auditId} live={live} actions={actions} tab={tab} setTab={setTab} />;
  }
  if (selection.kind === 'worker') {
    const worker = data.workers?.[selection.id];
    if (!worker) return null;
    return <WorkerInspector key={selKey} data={data} worker={worker} auditId={auditId} live={live} actions={actions} tab={tab} setTab={setTab} />;
  }
  if (selection.kind === 'step') {
    const node = data.graph.nodes[selection.id];
    if (!node) return null;
    return <StepInspector key={selKey} data={data} node={node} auditId={auditId} live={live} actions={actions} tab={tab} setTab={setTab} />;
  }
  const section = data.graph.sections.find((s) => s.section_id === selection.id);
  if (!section) return null;
  return <PhaseInspector key={selKey} data={data} section={section} events={globalEvents} actions={actions} tab={tab} setTab={setTab} />;
}

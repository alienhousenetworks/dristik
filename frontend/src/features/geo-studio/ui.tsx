import type { ReactNode } from 'react';
import { cn } from '@/lib/cn';
import { errText, label, type Finding, type Gate, type GateStatus } from './api';

const TONE: Record<string, string> = {
  pass: 'bg-status-ok-bg text-status-ok', supported: 'bg-status-ok-bg text-status-ok', live: 'bg-status-ok-bg text-status-ok',
  verified: 'bg-status-ok-bg text-status-ok', APPROVED: 'bg-status-ok-bg text-status-ok', PUBLISHED: 'bg-status-ok-bg text-status-ok',
  SENT: 'bg-status-info-bg text-status-info', RESPONDED: 'bg-status-info-bg text-status-info', QUALIFIED: 'bg-status-info-bg text-status-info', IN_REVIEW: 'bg-status-info-bg text-status-info',
  AWAITING_APPROVAL: 'bg-status-degraded-bg text-status-degraded', CHANGES_REQUESTED: 'bg-status-degraded-bg text-status-degraded', warn: 'bg-status-degraded-bg text-status-degraded',
  needs_verification: 'bg-status-degraded-bg text-status-degraded', scheduled: 'bg-status-degraded-bg text-status-degraded', pending_merge: 'bg-status-degraded-bg text-status-degraded',
  draft_created: 'bg-status-degraded-bg text-status-degraded', pending: 'bg-elevated text-ink-secondary', not_run: 'bg-elevated text-ink-muted',
  DRAFT: 'bg-elevated text-ink-secondary', DRAFTED: 'bg-elevated text-ink-secondary', DISCOVERED: 'bg-elevated text-ink-secondary',
  fail: 'bg-status-failed-bg text-status-failed', unsupported: 'bg-status-failed-bg text-status-failed', failed: 'bg-status-failed-bg text-status-failed', blocked: 'bg-status-failed-bg text-status-failed',
  REJECTED: 'bg-status-failed-bg text-status-failed', PUBLISH_FAILED: 'bg-status-failed-bg text-status-failed', ARCHIVED: 'bg-elevated text-ink-muted', CLOSED: 'bg-elevated text-ink-muted',
};

export function Badge({ value, text }: { value: string | null | undefined; text?: string }) {
  if (!value) return <span className="text-ink-muted">—</span>;
  return <span className={cn('inline-block whitespace-nowrap rounded px-1.5 py-0.5 text-[10px] font-semibold', TONE[value] ?? 'bg-elevated text-ink-secondary')}>{text ?? label(value)}</span>;
}

export function Err({ error }: { error: unknown }) {
  if (!error) return null;
  return <p role="alert" className="text-[12px] text-severity-critical">{errText(error)}</p>;
}

export function Findings({ items, empty = 'No findings.' }: { items: Finding[]; empty?: string }) {
  if (!items.length) return <p className="text-[12px] text-ink-muted">{empty}</p>;
  return (
    <ul className="space-y-1">
      {items.map((f, i) => (
        <li key={i} className="flex gap-2 text-[12px]">
          <Badge value={f.severity === 'info' ? 'pending' : f.severity} text={f.severity} />
          <span className="text-ink-primary">{f.message}</span>
        </li>
      ))}
    </ul>
  );
}

export function GateCard({ title, gate, hard, children }: { title: string; gate: Gate | undefined; hard?: boolean; children?: ReactNode }) {
  return (
    <div className="rounded-card border border-line-subtle bg-surface p-3">
      <div className="mb-1 flex items-center justify-between gap-2">
        <h3 className="text-[13px] font-semibold text-ink-primary">{title}{hard && <span className="ml-1 text-[10px] font-normal text-ink-muted">(must pass)</span>}</h3>
        <Badge value={gate?.status ?? 'not_run'} />
      </div>
      {gate ? (
        <>
          <p className="mb-2 text-[12px] text-ink-secondary">{gate.summary}</p>
          <Findings items={gate.findings} />
          {children}
        </>
      ) : <p className="text-[12px] text-ink-muted">Run the quality gates to see this check.</p>}
    </div>
  );
}

export function Score({ v }: { v: number | null | undefined }) {
  if (v === null || v === undefined) return <span className="text-ink-muted" title="Not measured">n/m</span>;
  const tone = v >= 70 ? 'text-status-ok' : v >= 45 ? 'text-status-degraded' : 'text-status-failed';
  return <span className={cn('font-semibold tabular-nums', tone)}>{Math.round(v)}</span>;
}

export function GateDots({ summary, order }: { summary: Record<string, GateStatus | undefined> | null | undefined; order: string[] }) {
  if (!summary) return <span className="text-[11px] text-ink-muted">Gates not run</span>;
  return (
    <span className="inline-flex gap-0.5" aria-label="Gate results">
      {order.map((k) => {
        const s = summary[k] ?? 'not_run';
        const c = s === 'pass' ? 'bg-status-ok' : s === 'warn' ? 'bg-status-degraded' : s === 'fail' ? 'bg-status-failed' : 'bg-line-strong';
        return <span key={k} title={`${label(k)}: ${s}`} className={cn('h-2 w-2 rounded-full', c)} />;
      })}
    </span>
  );
}

export function Tabs<T extends string>({ items, value, onChange, counts, aria }: { items: readonly (readonly [T, string])[]; value: T; onChange: (v: T) => void;
  counts?: Partial<Record<T, number>>; aria: string }) {
  return (
    <nav className="flex flex-wrap items-center gap-1 border-b border-line-subtle pb-2" aria-label={aria}>
      {items.map(([id, text]) => (
        <button key={id} type="button" onClick={() => onChange(id)} aria-current={value === id ? 'page' : undefined}
          className={cn('rounded-control px-3 py-1.5 text-[12px] font-medium', value === id ? 'bg-accent text-white' : 'text-ink-secondary hover:bg-elevated hover:text-ink-primary')}>
          {text}{counts?.[id] ? ` (${counts[id]})` : ''}
        </button>
      ))}
    </nav>
  );
}

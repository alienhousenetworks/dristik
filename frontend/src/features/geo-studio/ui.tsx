import type { ReactNode } from 'react';
import { cn } from '@/lib/cn';
import { errText, label, type Finding, type Gate, type GateStatus } from './api';

const TONE: Record<string, string> = {
  pass: 'bg-emerald-500/15 text-emerald-700', supported: 'bg-emerald-500/15 text-emerald-700', live: 'bg-emerald-500/15 text-emerald-700',
  verified: 'bg-emerald-500/15 text-emerald-700', APPROVED: 'bg-emerald-500/15 text-emerald-700', PUBLISHED: 'bg-emerald-500/15 text-emerald-700',
  SENT: 'bg-sky-500/15 text-sky-700', RESPONDED: 'bg-sky-500/15 text-sky-700', QUALIFIED: 'bg-sky-500/15 text-sky-700', IN_REVIEW: 'bg-sky-500/15 text-sky-700',
  AWAITING_APPROVAL: 'bg-amber-500/15 text-amber-700', CHANGES_REQUESTED: 'bg-amber-500/15 text-amber-700', warn: 'bg-amber-500/15 text-amber-700',
  needs_verification: 'bg-amber-500/15 text-amber-700', scheduled: 'bg-amber-500/15 text-amber-700', pending_merge: 'bg-amber-500/15 text-amber-700',
  draft_created: 'bg-amber-500/15 text-amber-700', pending: 'bg-slate-500/10 text-ink-secondary', not_run: 'bg-slate-500/10 text-ink-muted',
  DRAFT: 'bg-slate-500/10 text-ink-secondary', DRAFTED: 'bg-slate-500/10 text-ink-secondary', DISCOVERED: 'bg-slate-500/10 text-ink-secondary',
  fail: 'bg-red-500/15 text-red-700', unsupported: 'bg-red-500/15 text-red-700', failed: 'bg-red-500/15 text-red-700', blocked: 'bg-red-500/15 text-red-700',
  REJECTED: 'bg-red-500/15 text-red-700', PUBLISH_FAILED: 'bg-red-500/15 text-red-700', ARCHIVED: 'bg-slate-500/10 text-ink-muted', CLOSED: 'bg-slate-500/10 text-ink-muted',
};

export function Badge({ value, text }: { value: string | null | undefined; text?: string }) {
  if (!value) return <span className="text-ink-muted">—</span>;
  return <span className={cn('inline-block whitespace-nowrap rounded px-1.5 py-0.5 text-[10px] font-semibold', TONE[value] ?? 'bg-slate-500/10 text-ink-secondary')}>{text ?? label(value)}</span>;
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
  const tone = v >= 70 ? 'text-emerald-700' : v >= 45 ? 'text-amber-700' : 'text-red-700';
  return <span className={cn('font-semibold tabular-nums', tone)}>{Math.round(v)}</span>;
}

export function GateDots({ summary, order }: { summary: Record<string, GateStatus | undefined> | null | undefined; order: string[] }) {
  if (!summary) return <span className="text-[11px] text-ink-muted">Gates not run</span>;
  return (
    <span className="inline-flex gap-0.5" aria-label="Gate results">
      {order.map((k) => {
        const s = summary[k] ?? 'not_run';
        const c = s === 'pass' ? 'bg-emerald-500' : s === 'warn' ? 'bg-amber-500' : s === 'fail' ? 'bg-red-500' : 'bg-slate-300';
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

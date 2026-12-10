import type { ReactNode } from 'react';
import { cn } from '@/lib/cn';
import type { NodeStatus, RunStatus, WfStatus } from './api';

const TONE: Record<string, string> = {
  succeeded: 'bg-emerald-500/15 text-emerald-600', active: 'bg-emerald-500/15 text-emerald-600', approved: 'bg-emerald-500/15 text-emerald-600',
  running: 'bg-sky-500/15 text-sky-600', queued: 'bg-sky-500/10 text-sky-600', retry_wait: 'bg-amber-500/15 text-amber-600',
  waiting_approval: 'bg-violet-500/15 text-violet-600', pending: 'bg-elevated text-ink-muted', paused: 'bg-amber-500/15 text-amber-700',
  failed: 'bg-red-500/15 text-red-600', rejected: 'bg-red-500/10 text-red-600', cancelled: 'bg-elevated text-ink-secondary',
  skipped: 'bg-elevated text-ink-muted', draft: 'bg-elevated text-ink-secondary', archived: 'bg-elevated text-ink-muted', expired: 'bg-elevated text-ink-muted',
};
const LABEL: Record<string, string> = {
  retry_wait: 'retrying', waiting_approval: 'awaiting approval', pending: 'not started', active: 'active', draft: 'draft',
};

export function StatusBadge({ status }: { status: RunStatus | NodeStatus | WfStatus | string }) {
  return <span className={cn('inline-block rounded-full px-2 py-0.5 text-[11px] font-medium', TONE[status] ?? 'bg-elevated text-ink-secondary')}>{LABEL[status] ?? status.replace('_', ' ')}</span>;
}

export const NODE_COLOR: Record<string, string> = {
  start: '#0ea5e9', data: '#64748b', ai: '#8b5cf6', analysis: '#10b981', logic: '#f59e0b', output: '#ec4899',
};

export function Json({ value, max = 320 }: { value: unknown; max?: number }) {
  if (value === null || value === undefined) return <p className="text-[12px] text-ink-muted">Nothing.</p>;
  return <pre className="overflow-auto rounded-control bg-elevated p-2 text-[11px] leading-snug" style={{ maxHeight: max }}>{typeof value === 'string' ? value : JSON.stringify(value, null, 2)}</pre>;
}

export function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex gap-2 text-[12px]">
      <span className="w-36 shrink-0 text-ink-muted">{label}</span>
      <span className="min-w-0 break-words">{children}</span>
    </div>
  );
}

export function Explain({ children }: { children: ReactNode }) {
  return <p className="text-[12px] text-ink-secondary">{children}</p>;
}

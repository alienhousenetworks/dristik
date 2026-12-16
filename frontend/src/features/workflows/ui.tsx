import type { ReactNode } from 'react';
import { cn } from '@/lib/cn';
import type { NodeStatus, RunStatus, WfStatus } from './api';

const TONE: Record<string, string> = {
  succeeded: 'bg-status-ok-bg text-status-ok', active: 'bg-status-ok-bg text-status-ok', approved: 'bg-status-ok-bg text-status-ok',
  running: 'bg-status-info-bg text-status-info', queued: 'bg-status-info-bg text-status-info', retry_wait: 'bg-status-degraded-bg text-status-degraded',
  waiting_approval: 'bg-provenance-ai-bg text-provenance-ai', pending: 'bg-elevated text-ink-muted', paused: 'bg-status-degraded-bg text-status-degraded',
  failed: 'bg-status-failed-bg text-status-failed', rejected: 'bg-status-failed-bg text-status-failed', cancelled: 'bg-elevated text-ink-secondary',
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

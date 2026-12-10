import type { ReactNode } from 'react';
import { AlertOctagon, AlertTriangle, CheckCircle2, Clock, HelpCircle, MinusCircle, ShieldAlert } from 'lucide-react';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { ApiError } from '@/api/client';
import { cn } from '@/lib/cn';
import { STATUS_LABELS, type ClaimStatus, type FactStatus, type Validity } from './api';

export function Loading({ q }: { q: { isLoading: boolean; error: unknown } }) {
  if (q.isLoading) return <LoadingSkeleton rows={5} />;
  if (q.error) return <ErrorState error={q.error} />;
  return null;
}
export function Th({ children, className }: { children?: ReactNode; className?: string }) {
  return <th className={cn('py-2 pr-3 text-left text-[11px] font-medium uppercase tracking-wide text-ink-muted', className)}>{children}</th>;
}
export function Td({ children, className }: { children?: ReactNode; className?: string }) {
  return <td className={cn('py-1.5 pr-3 align-top', className)}>{children}</td>;
}
export function Empty({ children }: { children: ReactNode }) {
  return <p className="text-[12px] text-ink-muted">{children}</p>;
}
export function Card({ title, actions, children, className }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={cn('rounded-card border border-line-subtle bg-surface p-4', className)}>
      {(title || actions) && (
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          {title && <h2 className="text-[13px] font-semibold text-ink-primary">{title}</h2>}
          {actions}
        </div>
      )}
      {children}
    </section>
  );
}
export function Tile({ label, value, sub }: { label: string; value: ReactNode; sub?: ReactNode }) {
  return (
    <div className="rounded-card border border-line-subtle bg-surface p-3">
      <div className="text-[11px] font-medium uppercase tracking-wide text-ink-muted">{label}</div>
      <div className="mt-1 text-[20px] font-semibold text-ink-primary">{value}</div>
      {sub && <div className="mt-0.5 text-[11px] text-ink-secondary">{sub}</div>}
    </div>
  );
}
export function MutationError({ error }: { error: unknown }) {
  if (!error) return null;
  const msg = error instanceof ApiError ? error.detail : error instanceof Error ? error.message : String(error);
  return <p role="alert" className="text-[12px] text-severity-critical">{msg}</p>;
}

export const input = 'w-full rounded-control border border-line-subtle bg-surface px-2 py-1 text-[12px]';
export const sel = 'rounded-control border border-line-subtle bg-surface px-2 py-1 text-[12px]';
export const btn = 'rounded-control border border-line-subtle bg-surface px-2 py-0.5 text-[11px] hover:bg-elevated disabled:opacity-50';
export const primary = 'rounded-control bg-accent px-3 py-1 text-[12px] font-medium text-white hover:bg-accent-hover disabled:opacity-50';
export const link = 'text-accent hover:underline';

const FACT_META: Record<FactStatus, { icon: typeof CheckCircle2; tone: string }> = {
  VERIFIED: { icon: CheckCircle2, tone: 'text-status-ok' },
  CONTRADICTED: { icon: AlertOctagon, tone: 'text-severity-critical' },
  OUTDATED: { icon: Clock, tone: 'text-severity-high' },
  PARTIALLY_SUPPORTED: { icon: MinusCircle, tone: 'text-severity-medium' },
  UNVERIFIABLE: { icon: HelpCircle, tone: 'text-ink-secondary' },
  OMITTED: { icon: MinusCircle, tone: 'text-ink-secondary' },
  IMPERSONATION_RISK: { icon: ShieldAlert, tone: 'text-severity-critical' },
};
/** Status with icon and words, never colour alone. */
export function FactBadge({ status }: { status: FactStatus }) {
  const m = FACT_META[status];
  const Icon = m.icon;
  return <span className={cn('inline-flex items-center gap-1 whitespace-nowrap text-[12px] font-medium', m.tone)}><Icon className="h-3.5 w-3.5" aria-hidden />{STATUS_LABELS[status]}</span>;
}

const CLAIM_TEXT: Record<ClaimStatus, string> = { proposed: 'Proposed (not approved)', approved: 'Approved', rejected: 'Rejected', superseded: 'Superseded', retired: 'Retired' };
export function ClaimStatusBadge({ status }: { status: ClaimStatus }) {
  const tone = status === 'approved' ? 'text-status-ok' : status === 'proposed' ? 'text-severity-medium' : 'text-ink-muted';
  const Icon = status === 'approved' ? CheckCircle2 : status === 'proposed' ? AlertTriangle : MinusCircle;
  return <span className={cn('inline-flex items-center gap-1 whitespace-nowrap text-[12px]', tone)}><Icon className="h-3.5 w-3.5" aria-hidden />{CLAIM_TEXT[status]}</span>;
}
const VALIDITY_TEXT: Record<Validity, string> = { current: 'Current', not_yet_valid: 'Not yet valid', expired: 'Expired', review_overdue: 'Re-verification due', inactive: 'Not in force' };
export function ValidityText({ v }: { v: Validity }) {
  const tone = v === 'current' ? 'text-ink-secondary' : v === 'inactive' ? 'text-ink-muted' : 'text-severity-high';
  return <span className={cn('text-[11px]', tone)}>{VALIDITY_TEXT[v]}</span>;
}
export const RISK_TONE: Record<string, string> = { high: 'text-severity-critical', medium: 'text-severity-high', low: 'text-severity-low', none: 'text-ink-muted', unknown: 'text-ink-muted' };
export const fmtDate = (s: string | null | undefined) => (s ? new Date(s).toLocaleDateString() : '—');
export const pct = (v: number | null | undefined) => (v === null || v === undefined ? 'n/a' : `${v}%`);

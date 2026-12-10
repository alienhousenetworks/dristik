import type { ReactNode } from 'react';
import { AlertOctagon, AlertTriangle, CheckCircle2, HelpCircle, MinusCircle } from 'lucide-react';
import { cn } from '@/lib/cn';
import type { Band, CheckStatus, Concept } from './api';

const CHECK: Record<CheckStatus, { icon: typeof CheckCircle2; tone: string; text: string }> = {
  pass: { icon: CheckCircle2, tone: 'text-status-ok', text: 'Pass' },
  warn: { icon: AlertTriangle, tone: 'text-severity-high', text: 'Needs work' },
  fail: { icon: AlertOctagon, tone: 'text-severity-critical', text: 'Fail' },
  not_applicable: { icon: MinusCircle, tone: 'text-ink-muted', text: 'Not applicable' },
  not_measured: { icon: HelpCircle, tone: 'text-ink-muted', text: 'Not measured' },
};

/** A check's status with an icon and words, never colour alone. */
export function CheckText({ status }: { status: CheckStatus | string }) {
  const m = CHECK[status as CheckStatus] ?? CHECK.not_measured;
  const Icon = m.icon;
  return <span className={cn('inline-flex items-center gap-1 whitespace-nowrap text-[12px] font-medium', m.tone)}><Icon className="h-3.5 w-3.5" aria-hidden />{m.text}</span>;
}

const BAND: Record<Band, { text: string; tone: string }> = {
  strong: { text: 'Strong', tone: 'bg-status-ok/10 text-status-ok' },
  fair: { text: 'Fair', tone: 'bg-severity-medium/10 text-severity-medium' },
  weak: { text: 'Weak', tone: 'bg-severity-high/10 text-severity-high' },
  poor: { text: 'Poor', tone: 'bg-severity-critical/10 text-severity-critical' },
  not_scored: { text: 'Not scored', tone: 'bg-elevated text-ink-muted' },
};

/** A readiness score with its band in words. ``kind`` says which of the three concepts it is. */
export function Score({ value, band, kind = 'readiness' }: { value: number | null | undefined; band?: Band; kind?: 'readiness' | 'citation' }) {
  const b = band ?? toBand(value);
  return (
    <span className="inline-flex items-center gap-1.5" title={kind === 'readiness' ? 'Readiness score: deterministic, not a probability' : 'Citation readiness: deterministic, not a probability'}>
      <span className="text-[13px] font-semibold tabular-nums text-ink-primary">{value === null || value === undefined ? '—' : Math.round(value)}</span>
      <span className={cn('rounded px-1.5 py-0.5 text-[10px] font-medium', BAND[b].tone)}>{BAND[b].text}</span>
    </span>
  );
}
export const toBand = (v: number | null | undefined): Band => (v === null || v === undefined ? 'not_scored' : v >= 80 ? 'strong' : v >= 60 ? 'fair' : v >= 40 ? 'weak' : 'poor');

/** Horizontal bar with the value printed beside it. */
export function Bar({ value, label }: { value: number | null | undefined; label: string }) {
  const v = value === null || value === undefined ? null : Math.max(0, Math.min(100, value));
  return (
    <div className="flex items-center gap-2" role="img" aria-label={`${label}: ${v === null ? 'not scored' : Math.round(v)} of 100`}>
      <div className="h-2 flex-1 rounded bg-elevated">
        {v !== null && <div className="h-2 rounded bg-accent" style={{ width: `${v}%` }} />}
      </div>
      <span className="w-8 text-right text-[12px] tabular-nums text-ink-secondary">{v === null ? '—' : Math.round(v)}</span>
    </div>
  );
}

const PRIORITY: Record<string, string> = { P1: 'bg-severity-critical/10 text-severity-critical', P2: 'bg-severity-high/10 text-severity-high', P3: 'bg-elevated text-ink-secondary' };
export function PriorityBadge({ p }: { p: string }) {
  return <span className={cn('rounded px-1.5 py-0.5 text-[11px] font-semibold', PRIORITY[p] ?? PRIORITY.P3)}>{p}</span>;
}

const QSTATUS: Record<string, string> = {
  open: 'Open', in_progress: 'In progress', done: 'Done, awaiting re-check', verified: 'Verified by re-grade', dismissed: 'Dismissed',
};
export const queueStatusText = (s: string) => QSTATUS[s] ?? s;

/** The three concepts, side by side, so a score is never read as a probability. */
export function Concepts({ concepts }: { concepts: Concept[] | undefined }) {
  if (!concepts?.length) return null;
  return (
    <dl className="grid gap-2 sm:grid-cols-3" aria-label="What the numbers mean">
      {concepts.map((c) => (
        <div key={c.key} className="rounded-card border border-line-subtle bg-surface p-3">
          <dt className="text-[12px] font-semibold text-ink-primary">{c.label}</dt>
          <dd className="mt-0.5 text-[11px] text-ink-secondary">{c.meaning}</dd>
        </div>
      ))}
    </dl>
  );
}

export function JsonBlock({ value, label }: { value: unknown; label: string }) {
  return (
    <pre aria-label={label} className="max-h-72 overflow-auto rounded-control border border-line-subtle bg-elevated p-2 text-[11px] leading-snug">
      {JSON.stringify(value, null, 2)}
    </pre>
  );
}

export function shortUrl(u: string) {
  try {
    const x = new URL(u);
    return `${x.hostname.replace(/^www\./, '')}${x.pathname === '/' ? '' : x.pathname}`;
  } catch {
    return u;
  }
}

export function Note({ children }: { children: ReactNode }) {
  return <p className="text-[11px] text-ink-muted">{children}</p>;
}

export const pctText = (v: number | null | undefined) => (v === null || v === undefined ? '—' : `${(v * 100).toFixed(1)}%`);

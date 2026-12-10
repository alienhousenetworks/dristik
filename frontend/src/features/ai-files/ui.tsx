import type { ReactNode } from 'react';
import { AlertOctagon, AlertTriangle, CheckCircle2, Info, MinusCircle } from 'lucide-react';
import { cn } from '@/lib/cn';

const TONE = {
  pass: { icon: CheckCircle2, tone: 'text-status-ok', text: 'Pass' },
  passed: { icon: CheckCircle2, tone: 'text-status-ok', text: 'Passed' },
  warn: { icon: AlertTriangle, tone: 'text-severity-high', text: 'Warning' },
  warning: { icon: AlertTriangle, tone: 'text-severity-high', text: 'Warning' },
  fail: { icon: AlertOctagon, tone: 'text-severity-critical', text: 'Fail' },
  failed: { icon: AlertOctagon, tone: 'text-severity-critical', text: 'Failed' },
  error: { icon: AlertOctagon, tone: 'text-severity-critical', text: 'Error' },
  info: { icon: Info, tone: 'text-ink-secondary', text: 'Info' },
  not_run: { icon: MinusCircle, tone: 'text-ink-muted', text: 'Not run' },
} as const;

/** Status with an icon and words, never colour alone. */
export function StatusText({ status, label }: { status: string; label?: string }) {
  const m = TONE[status as keyof typeof TONE] ?? TONE.info;
  const Icon = m.icon;
  return <span className={cn('inline-flex items-center gap-1 whitespace-nowrap text-[12px] font-medium', m.tone)}><Icon className="h-3.5 w-3.5" aria-hidden />{label ?? m.text}</span>;
}

const RELEASE_TONE: Record<string, string> = {
  published: 'bg-status-ok/10 text-status-ok', draft: 'bg-severity-medium/10 text-severity-medium', approved: 'bg-accent/10 text-accent',
  superseded: 'bg-elevated text-ink-muted', rejected: 'bg-elevated text-ink-muted',
};
const RELEASE_TEXT: Record<string, string> = {
  draft: 'Waiting for review', approved: 'Approved, not published', published: 'Published', superseded: 'Replaced', rejected: 'Rejected',
};
export function ReleaseBadge({ status }: { status: string }) {
  return <span className={cn('rounded px-1.5 py-0.5 text-[11px] font-medium', RELEASE_TONE[status] ?? 'bg-elevated')}>{RELEASE_TEXT[status] ?? status}</span>;
}

const ACCESS: Record<string, { text: string; tone: string; icon: typeof CheckCircle2 }> = {
  allowed: { text: 'Allowed', tone: 'text-status-ok', icon: CheckCircle2 },
  partial: { text: 'Allowed, some paths closed', tone: 'text-severity-medium', icon: MinusCircle },
  blocked: { text: 'Blocked', tone: 'text-severity-critical', icon: AlertOctagon },
};
export function AccessText({ access }: { access: string }) {
  const m = ACCESS[access] ?? ACCESS.allowed!;
  const Icon = m.icon;
  return <span className={cn('inline-flex items-center gap-1 whitespace-nowrap text-[12px] font-medium', m.tone)}><Icon className="h-3.5 w-3.5" aria-hidden />{m.text}</span>;
}

export function CodeBlock({ children, label, className }: { children: ReactNode; label?: string; className?: string }) {
  return (
    <pre aria-label={label} className={cn('max-h-[28rem] overflow-auto whitespace-pre-wrap break-words rounded-control border border-line-subtle bg-elevated p-3 font-mono text-[11px] leading-relaxed text-ink-primary', className)}>
      {children}
    </pre>
  );
}

export function DiffBlock({ diff }: { diff: string }) {
  if (!diff) return <p className="text-[12px] text-ink-muted">No changes.</p>;
  return (
    <CodeBlock>
      {diff.split('\n').map((line, i) => (
        <span key={i} className={cn('block', line.startsWith('+') && !line.startsWith('+++') ? 'bg-status-ok/10 text-status-ok' : line.startsWith('-') && !line.startsWith('---') ? 'bg-severity-critical/10 text-severity-critical' : line.startsWith('@@') ? 'text-ink-muted' : '')}>
          {line || ' '}
        </span>
      ))}
    </CodeBlock>
  );
}

export function IssueList({ items }: { items: { severity: string; message: string; line?: number | null }[] }) {
  if (!items.length) return <p className="text-[12px] text-status-ok">No issues.</p>;
  return (
    <ul className="space-y-1">
      {items.map((i, n) => (
        <li key={n} className="flex items-start gap-2 text-[12px]">
          <StatusText status={i.severity} />
          <span className="text-ink-secondary">{i.line ? `Line ${i.line}: ` : ''}{i.message}</span>
        </li>
      ))}
    </ul>
  );
}

export const shortUrl = (u: string) => u.replace(/^https?:\/\/(www\.)?/, '');

import React, { useState } from 'react';
import { ChevronDown, ChevronRight, X } from 'lucide-react';
import { cn } from '../../lib/cn';

export type StatusTone =
  | 'healthy'
  | 'verified'
  | 'completed'
  | 'warning'
  | 'partial'
  | 'critical'
  | 'unavailable'
  | 'stale'
  | 'neutral'
  | 'info';

const STATUS_DOT: Record<StatusTone, string> = {
  healthy: 'bg-good',
  verified: 'bg-good',
  completed: 'bg-good',
  warning: 'bg-warn',
  partial: 'bg-warn',
  critical: 'bg-bad',
  unavailable: 'bg-ink-400',
  stale: 'bg-warn',
  neutral: 'bg-ink-400',
  info: 'bg-pine',
};

const STATUS_TEXT: Record<StatusTone, string> = {
  healthy: 'text-good',
  verified: 'text-good',
  completed: 'text-good',
  warning: 'text-warn',
  partial: 'text-warn',
  critical: 'text-bad',
  unavailable: 'text-ink-400',
  stale: 'text-warn',
  neutral: 'text-ink-500',
  info: 'text-pine',
};

export function StatusIndicator({
  tone = 'neutral',
  label,
  className,
}: {
  tone?: StatusTone;
  label: string;
  className?: string;
}) {
  return (
    <span className={cn('inline-flex items-center gap-1.5 text-xs font-medium', STATUS_TEXT[tone], className)}>
      <span className={cn('h-1.5 w-1.5 rounded-full shrink-0', STATUS_DOT[tone])} aria-hidden />
      <span>{label}</span>
    </span>
  );
}

export interface MetricItem {
  label: string;
  value: React.ReactNode;
  unit?: string;
  hint?: string;
  tone?: 'default' | 'good' | 'warn' | 'bad' | 'accent';
}

export function MetricGroup({
  items,
  columns,
  className,
}: {
  items: MetricItem[];
  columns?: 2 | 3 | 4 | 5;
  className?: string;
}) {
  const cols = columns ?? (items.length <= 2 ? 2 : items.length === 3 ? 3 : items.length === 4 ? 4 : 5);
  const gridClass =
    cols === 2
      ? 'grid-cols-1 sm:grid-cols-2'
      : cols === 3
        ? 'grid-cols-1 sm:grid-cols-3'
        : cols === 4
          ? 'grid-cols-2 lg:grid-cols-4'
          : 'grid-cols-2 sm:grid-cols-3 lg:grid-cols-5';

  return (
    <div
      className={cn(
        'rounded-lg border border-line bg-paper-50 overflow-hidden grid divide-y sm:divide-y-0 sm:divide-x divide-line',
        gridClass,
        className,
      )}
    >
      {items.map((item, idx) => {
        const toneClass =
          item.tone === 'good'
            ? 'text-good'
            : item.tone === 'warn'
              ? 'text-warn'
              : item.tone === 'bad'
                ? 'text-bad'
                : item.tone === 'accent'
                  ? 'text-pine'
                  : 'text-ink';
        return (
          <div key={`${item.label}-${idx}`} className="px-4 py-3.5 min-w-0">
            <p className="text-xs font-medium text-ink-500 truncate">{item.label}</p>
            <div className="mt-1.5 flex items-baseline gap-1.5">
              <span data-kpi className={cn('text-[26px] font-semibold leading-none tracking-tight tabular-nums', toneClass)}>
                {item.value}
              </span>
              {item.unit && <span className="text-xs text-ink-400 font-medium">{item.unit}</span>}
            </div>
            {item.hint && <p className="mt-1.5 text-xs text-ink-500 leading-snug">{item.hint}</p>}
          </div>
        );
      })}
    </div>
  );
}

export function ScoreDisplay({
  score,
  label = 'Overall score',
  max = 100,
  subtitle,
  size = 'lg',
  className,
}: {
  score: number | null | undefined;
  label?: string;
  max?: number;
  subtitle?: string;
  size?: 'md' | 'lg';
  className?: string;
}) {
  const valid = score != null && Number.isFinite(score);
  const tone = !valid
    ? 'text-ink-400'
    : score >= 75
      ? 'text-good'
      : score >= 50
        ? 'text-warn'
        : 'text-bad';

  return (
    <div className={cn('flex flex-col', className)}>
      <span className="text-xs font-medium text-ink-500">{label}</span>
      <div className="mt-1 flex items-baseline gap-1.5">
        <span
          data-kpi
          className={cn(
            'font-semibold leading-none tracking-tight tabular-nums',
            size === 'lg' ? 'text-[34px]' : 'text-[26px]',
            tone,
          )}
        >
          {valid ? (Number.isInteger(score) ? score : score.toFixed(1)) : '—'}
        </span>
        <span className="text-xs text-ink-400 font-medium">/ {max}</span>
      </div>
      {subtitle && <span className="mt-1 text-xs text-ink-500">{subtitle}</span>}
    </div>
  );
}

export function FilterToolbar({
  children,
  actions,
  className,
}: {
  children: React.ReactNode;
  actions?: React.ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cn(
        'flex flex-wrap items-center justify-between gap-3 rounded-lg border border-line bg-paper-50 px-3.5 py-2.5',
        className,
      )}
    >
      <div className="flex flex-wrap items-center gap-2.5 min-w-0 flex-1">{children}</div>
      {actions && <div className="flex flex-wrap items-center gap-2 shrink-0">{actions}</div>}
    </div>
  );
}

export function ExpandableSection({
  title,
  subtitle,
  badge,
  meta,
  defaultOpen = false,
  children,
  className,
}: {
  title: React.ReactNode;
  subtitle?: React.ReactNode;
  badge?: React.ReactNode;
  meta?: React.ReactNode;
  defaultOpen?: boolean;
  children: React.ReactNode;
  className?: string;
}) {
  const [open, setOpen] = useState(defaultOpen);

  return (
    <div className={cn('rounded-lg border border-line bg-paper-50 overflow-hidden', className)}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="w-full px-4 py-3.5 flex items-start justify-between gap-4 text-left hover:bg-paper-100/60 transition-colors"
      >
        <div className="flex items-start gap-2.5 min-w-0">
          <span className="mt-0.5 text-ink-400 shrink-0">
            {open ? <ChevronDown className="w-4 h-4" /> : <ChevronRight className="w-4 h-4" />}
          </span>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-[14px] font-semibold text-ink">{title}</span>
              {badge}
            </div>
            {subtitle && <p className="mt-0.5 text-xs text-ink-500 leading-relaxed">{subtitle}</p>}
          </div>
        </div>
        {meta && <div className="shrink-0 flex items-center gap-2">{meta}</div>}
      </button>
      {open && <div className="border-t border-line px-4 py-4 bg-paper/40">{children}</div>}
    </div>
  );
}

export function InspectorPanel({
  title,
  subtitle,
  badges,
  onClose,
  mode = 'drawer',
  children,
  footer,
  className,
}: {
  title: React.ReactNode;
  subtitle?: React.ReactNode;
  badges?: React.ReactNode;
  onClose: () => void;
  mode?: 'drawer' | 'docked';
  children: React.ReactNode;
  footer?: React.ReactNode;
  className?: string;
}) {
  const body = (
    <aside
      aria-label={typeof title === 'string' ? title : 'Detail inspector'}
      className={cn(
        'flex flex-col bg-paper-50 border-line',
        mode === 'drawer'
          ? 'w-full max-w-[520px] h-full border-l overflow-hidden'
          : 'w-full lg:w-[460px] shrink-0 rounded-lg border overflow-hidden max-h-[calc(100vh-140px)] lg:sticky lg:top-[84px]',
        className,
      )}
      onClick={(e) => e.stopPropagation()}
    >
      <div className="sticky top-0 z-10 px-5 py-3.5 border-b border-line bg-paper-50 flex items-start justify-between gap-3">
        <div className="min-w-0 space-y-1">
          {badges && <div className="flex flex-wrap items-center gap-1.5">{badges}</div>}
          <h3 className="text-[15px] font-semibold text-ink leading-snug">{title}</h3>
          {subtitle && <p className="text-xs text-ink-500 truncate font-mono">{subtitle}</p>}
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close inspector"
          className="p-1.5 rounded-md text-ink-400 hover:text-ink hover:bg-paper-100 shrink-0"
        >
          <X className="w-4 h-4" />
        </button>
      </div>
      <div className="flex-1 overflow-y-auto px-5 py-4 space-y-5">{children}</div>
      {footer && <div className="px-5 py-3 border-t border-line bg-paper-100/50">{footer}</div>}
    </aside>
  );

  if (mode === 'docked') return body;

  return (
    <div className="fixed inset-0 z-modal flex justify-end scrim" onClick={onClose}>
      {body}
    </div>
  );
}

export interface ComparisonRow {
  label: string;
  before: React.ReactNode;
  after: React.ReactNode;
  status?: React.ReactNode;
}

export function ComparisonView({
  title,
  beforeLabel = 'Before',
  afterLabel = 'After',
  rows,
  className,
}: {
  title?: string;
  beforeLabel?: string;
  afterLabel?: string;
  rows: ComparisonRow[];
  className?: string;
}) {
  return (
    <div className={cn('rounded-lg border border-line bg-paper-50 overflow-hidden', className)}>
      {title && (
        <div className="px-4 py-3 border-b border-line bg-paper-100/60">
          <h4 className="text-sm font-semibold text-ink">{title}</h4>
        </div>
      )}
      <div className="overflow-x-auto">
        <table>
          <thead>
            <tr>
              <th className="w-[22%]">Dimension</th>
              <th className="w-[34%]">{beforeLabel}</th>
              <th className="w-[34%]">{afterLabel}</th>
              {rows.some((r) => r.status != null) && <th className="w-[10%]">Status</th>}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, idx) => (
              <tr key={`${row.label}-${idx}`}>
                <td className="font-medium text-ink">{row.label}</td>
                <td className="text-ink-600">{row.before}</td>
                <td className="text-ink">{row.after}</td>
                {rows.some((r) => r.status != null) && <td>{row.status ?? '—'}</td>}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export interface TimelineEntry {
  id: string;
  date: string;
  title: string;
  subtitle?: string;
  score?: number | null;
  delta?: number | null;
  tone?: StatusTone;
  meta?: React.ReactNode;
  onClick?: () => void;
}

export function Timeline({
  items,
  empty = 'No historical audits recorded yet.',
  className,
}: {
  items: TimelineEntry[];
  empty?: string;
  className?: string;
}) {
  if (items.length === 0) {
    return (
      <div className={cn('rounded-lg border border-line bg-paper-50 px-5 py-8 text-center text-sm text-ink-500', className)}>
        {empty}
      </div>
    );
  }

  return (
    <ol className={cn('relative border-l border-line ml-2.5 space-y-4', className)}>
      {items.map((item) => {
        const dot = STATUS_DOT[item.tone ?? 'info'];
        return (
          <li key={item.id} className="pl-5 relative">
            <span
              className={cn(
                'absolute -left-[5px] top-1.5 h-2.5 w-2.5 rounded-full ring-4 ring-paper',
                dot,
              )}
              aria-hidden
            />
            <div
              onClick={item.onClick}
              className={cn(
                'rounded-lg border border-line bg-paper-50 px-4 py-3 flex flex-wrap items-center justify-between gap-3',
                item.onClick && 'cursor-pointer hover:border-pine/60 transition-colors',
              )}
            >
              <div className="min-w-0 space-y-0.5">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-xs font-mono text-ink-400">{item.date}</span>
                  <span className="text-sm font-semibold text-ink">{item.title}</span>
                </div>
                {item.subtitle && <p className="text-xs text-ink-500">{item.subtitle}</p>}
              </div>
              <div className="flex items-center gap-3 shrink-0">
                {item.meta}
                {item.score != null && (
                  <span className="font-mono text-sm font-semibold text-ink tabular-nums">
                    {Math.round(item.score)}/100
                  </span>
                )}
                {item.delta != null && item.delta !== 0 && (
                  <span
                    className={cn(
                      'font-mono text-xs font-semibold px-1.5 py-0.5 rounded',
                      item.delta > 0 ? 'bg-good/15 text-good' : 'bg-bad/15 text-bad',
                    )}
                  >
                    {item.delta > 0 ? `+${item.delta.toFixed(1)}` : item.delta.toFixed(1)}
                  </span>
                )}
              </div>
            </div>
          </li>
        );
      })}
    </ol>
  );
}

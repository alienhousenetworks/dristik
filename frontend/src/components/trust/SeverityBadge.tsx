import { AlertCircle, AlertTriangle, Info, OctagonAlert, ShieldAlert } from 'lucide-react';
import type { Severity } from '@/api/types';
import { cn } from '@/lib/cn';

const SEVERITY_MAP: Record<
  Severity,
  { label: string; icon: typeof OctagonAlert; classes: string }
> = {
  CRITICAL: {
    label: 'Critical',
    icon: OctagonAlert,
    classes: 'bg-[var(--sev-critical-bg)] text-[var(--sev-critical)] border-[var(--sev-critical)]/30',
  },
  HIGH: {
    label: 'High',
    icon: ShieldAlert,
    classes: 'bg-[var(--sev-high-bg)] text-[var(--sev-high)] border-[var(--sev-high)]/30',
  },
  MEDIUM: {
    label: 'Medium',
    icon: AlertTriangle,
    classes: 'bg-[var(--sev-medium-bg)] text-[var(--sev-medium)] border-[var(--sev-medium)]/30',
  },
  LOW: {
    label: 'Low',
    icon: AlertCircle,
    classes: 'bg-[var(--sev-low-bg)] text-[var(--sev-low)] border-[var(--sev-low)]/30',
  },
  INFO: {
    label: 'Info',
    icon: Info,
    classes: 'bg-[var(--sev-info-bg)] text-[var(--sev-info)] border-[var(--sev-info)]/30',
  },
};

export function SeverityBadge({ severity, className }: { severity: Severity; className?: string }) {
  const cfg = SEVERITY_MAP[severity];
  const Icon = cfg.icon;
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1 rounded-[6px] border px-2 py-0.5 text-[11px] font-semibold uppercase tracking-wide',
        cfg.classes,
        className,
      )}
    >
      <Icon className="h-3 w-3 shrink-0" strokeWidth={1.75} aria-hidden="true" />
      <span>{cfg.label}</span>
    </span>
  );
}

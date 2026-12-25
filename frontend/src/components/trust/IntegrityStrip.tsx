import { AlertTriangle, CheckCircle2, Info, ShieldAlert } from 'lucide-react';
import type { EngineSource, NarrativeMode } from '@/api/types';
import { cn } from '@/lib/cn';

export function EngineChip({ engine, className }: { engine: EngineSource; className?: string }) {
  return (
    <span
      className={cn(
        'inline-flex items-center rounded-[6px] border border-line-subtle bg-elevated px-2 py-0.5 font-mono text-[11px] font-medium text-ink-secondary',
        className,
      )}
    >
      {engine}
    </span>
  );
}

export function AiStatusBanner({
  mode,
  model,
  reason,
  className,
}: {
  mode: NarrativeMode;
  model?: string | null;
  reason?: string | null;
  className?: string;
}) {
  if (mode === 'ai_generated') {
    return (
      <div
        className={cn(
          'inline-flex items-center gap-1.5 rounded-[6px] border border-[var(--prov-ai)]/30 bg-[var(--prov-ai-bg)] px-2.5 py-1 text-[11px] font-medium text-[var(--prov-ai)]',
          className,
        )}
      >
        <Info className="h-3.5 w-3.5 shrink-0" />
        <span>AI analysis{model ? ` · ${model}` : ''}</span>
      </div>
    );
  }

  const text =
    mode === 'deterministic_fallback'
      ? 'Deterministic text — AI narrative unavailable'
      : mode === 'excluded'
        ? 'Rule-based report. AI-written analysis is not part of this plan.'
        : 'AI narrative unavailable';

  return (
    <div
      role="status"
      className={cn(
        'flex items-center gap-2 rounded-control border border-[var(--sev-high)]/30 bg-[var(--sev-high-bg)] px-3 py-2 text-[12px] font-medium text-[var(--sev-high)]',
        className,
      )}
    >
      <AlertTriangle className="h-4 w-4 shrink-0" />
      <span>
        {text}
        {reason ? ` (${reason})` : ''}
      </span>
    </div>
  );
}

export interface IntegrityStripProps {
  certificationStatus?: string | null;
  publicationStatus?: string | null;
  blockerCount?: number;
  withheldCount?: number;
  repairCount?: number;
  narrativeMode?: NarrativeMode | null;
  onInspectIntegrity?: () => void;
  className?: string;
}

export function IntegrityStrip({
  certificationStatus,
  publicationStatus,
  blockerCount = 0,
  withheldCount = 0,
  repairCount = 0,
  narrativeMode,
  onInspectIntegrity,
  className,
}: IntegrityStripProps) {
  const hasBlockers = blockerCount > 0;
  return (
    <div
      className={cn(
        'flex flex-wrap items-center justify-between gap-3 rounded-card border border-line-subtle bg-surface px-4 py-2.5 text-[12px]',
        className,
      )}
    >
      <div className="flex flex-wrap items-center gap-3">
        <span className="inline-flex items-center gap-1.5 font-medium text-ink-primary">
          {hasBlockers ? (
            <ShieldAlert className="h-4 w-4 text-[var(--sev-critical)]" />
          ) : (
            <CheckCircle2 className="h-4 w-4 text-[var(--status-ok)]" />
          )}
          <span>{certificationStatus ?? publicationStatus ?? 'Integrity status not provided'}</span>
        </span>
        <span className="text-ink-muted">·</span>
        <span className="tabular-nums text-ink-secondary">Blockers: {blockerCount}</span>
        <span className="tabular-nums text-ink-secondary">Withheld sections: {withheldCount}</span>
        <span className="tabular-nums text-ink-secondary">Repairs: {repairCount}</span>
        {narrativeMode === 'deterministic_fallback' ? (
          <span className="rounded bg-[var(--sev-high-bg)] px-2 py-0.5 font-medium text-[var(--sev-high)]">
            Deterministic fallback
          </span>
        ) : null}
      </div>
      {onInspectIntegrity ? (
        <button
          type="button"
          onClick={onInspectIntegrity}
          className="font-medium text-accent hover:underline"
        >
          Inspect integrity
        </button>
      ) : null}
    </div>
  );
}

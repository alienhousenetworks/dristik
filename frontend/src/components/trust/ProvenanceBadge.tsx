import type { EpistemicClass } from '@/api/types';
import { cn } from '@/lib/cn';

const CONFIG: Record<
  EpistemicClass,
  { label: string; styleClass: string; shape: 'solid-diamond' | 'outlined-diamond' | 'dotted-diamond' | 'square' | 'hatched' }
> = {
  PYTHON_VERIFIED: {
    label: 'Verified · Python',
    styleClass: 'bg-[var(--prov-python-bg)] text-[var(--prov-python)] border-[var(--prov-python)]/30',
    shape: 'solid-diamond',
  },
  EXTERNALLY_VERIFIED: {
    label: 'Verified · External',
    styleClass: 'bg-[var(--prov-external-bg)] text-[var(--prov-external)] border-[var(--prov-external)]/30',
    shape: 'solid-diamond',
  },
  AI_INFERRED: {
    label: 'AI analysis',
    styleClass: 'bg-[var(--prov-ai-bg)] text-[var(--prov-ai)] border-[var(--prov-ai)]/40',
    shape: 'outlined-diamond',
  },
  HYPOTHESIS: {
    label: 'Hypothesis',
    styleClass: 'bg-[var(--prov-hypothesis-bg)] text-[var(--prov-hypothesis)] border-dashed border-[var(--prov-hypothesis)]/50',
    shape: 'dotted-diamond',
  },
  RECOMMENDATION: {
    label: 'Proposed',
    styleClass: 'bg-[var(--prov-proposed-bg)] text-[var(--prov-proposed)] border-[var(--prov-proposed)]/40',
    shape: 'square',
  },
  NOT_MEASURED: {
    label: 'Not measured',
    styleClass: 'surface-hatched text-[var(--prov-unmeasured)] border-[var(--border-strong)]',
    shape: 'hatched',
  },
};

function ProvenanceGlyph({ shape }: { shape: (typeof CONFIG)[EpistemicClass]['shape'] }) {
  if (shape === 'square') {
    return (
      <svg width="9" height="9" viewBox="0 0 10 10" aria-hidden="true" className="shrink-0">
        <rect x="1.5" y="1.5" width="7" height="7" fill="none" stroke="currentColor" strokeWidth="1.6" />
      </svg>
    );
  }
  if (shape === 'hatched') {
    return (
      <svg width="9" height="9" viewBox="0 0 10 10" aria-hidden="true" className="shrink-0">
        <circle cx="5" cy="5" r="3.5" fill="none" stroke="currentColor" strokeWidth="1.4" strokeDasharray="2 1.5" />
      </svg>
    );
  }
  return (
    <svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true" className="shrink-0">
      <polygon
        points="5,1 9,5 5,9 1,5"
        fill={shape === 'solid-diamond' ? 'currentColor' : 'none'}
        stroke="currentColor"
        strokeWidth="1.5"
        strokeDasharray={shape === 'dotted-diamond' ? '1.8 1.5' : undefined}
      />
    </svg>
  );
}

export interface ProvenanceBadgeProps {
  epistemicClass: EpistemicClass;
  reason?: string | null;
  className?: string;
}

export function ProvenanceBadge({ epistemicClass, reason, className }: ProvenanceBadgeProps) {
  const cfg = CONFIG[epistemicClass];
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1.5 rounded-[6px] border px-2 py-0.5 text-[11px] font-medium leading-4',
        cfg.styleClass,
        className,
      )}
    >
      <ProvenanceGlyph shape={cfg.shape} />
      <span>
        {cfg.label}
        {epistemicClass === 'NOT_MEASURED' && reason ? `: ${reason}` : ''}
      </span>
    </span>
  );
}

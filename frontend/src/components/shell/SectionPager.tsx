import { ChevronLeft, ChevronRight } from 'lucide-react';
import { cn } from '@/lib/cn';

export interface PagerSection {
  id: string;
  label: string;
  path: string;
  number?: string | null;
}

/**
 * Where you are inside a multi-section workspace, with previous/next.
 * The full section list lives in the sidebar, so pages no longer repeat it as a tab strip.
 */
export function SectionPager({
  trail,
  sections,
  activeId,
  onNavigate,
  ariaLabel,
}: {
  /** Breadcrumb before the section name, e.g. ['GEO', 'Observed in AI']. */
  trail: string[];
  sections: PagerSection[];
  activeId: string;
  onNavigate: (path: string) => void;
  ariaLabel: string;
}) {
  const index = sections.findIndex((s) => s.id === activeId);
  const current = sections[index];
  const prev = index > 0 ? sections[index - 1] : undefined;
  const next = index >= 0 && index < sections.length - 1 ? sections[index + 1] : undefined;

  const navButton = (target: PagerSection | undefined, dir: 'prev' | 'next') => (
    <button
      type="button"
      disabled={!target}
      onClick={() => target && onNavigate(target.path)}
      aria-label={target ? `${dir === 'prev' ? 'Previous' : 'Next'} section: ${target.label}` : undefined}
      title={target?.label}
      className={cn(
        'inline-flex max-w-[220px] items-center gap-1 rounded-control border border-line-subtle bg-surface px-2 py-1 text-[12px] transition-colors duration-micro',
        target ? 'text-ink-secondary hover:bg-elevated hover:text-ink-primary' : 'cursor-default opacity-40',
      )}
    >
      {dir === 'prev' ? <ChevronLeft className="h-3.5 w-3.5 shrink-0" /> : null}
      <span className="truncate">{target?.label ?? (dir === 'prev' ? 'Previous' : 'Next')}</span>
      {dir === 'next' ? <ChevronRight className="h-3.5 w-3.5 shrink-0" /> : null}
    </button>
  );

  return (
    <nav aria-label={ariaLabel} className="flex flex-wrap items-center justify-between gap-2 border-b border-line-subtle pb-3">
      <ol className="flex min-w-0 flex-wrap items-center gap-1.5 text-[12px] text-ink-muted">
        {trail.map((t) => (
          <li key={t} className="flex items-center gap-1.5">
            <span>{t}</span>
            <ChevronRight className="h-3 w-3" aria-hidden />
          </li>
        ))}
        <li aria-current="page" className="flex items-center gap-1.5 font-medium text-ink-primary">
          {current?.number ? <span className="font-mono text-[10px] text-ink-muted">{current.number}</span> : null}
          {current?.label}
          {index >= 0 ? (
            <span className="font-mono text-[10.5px] font-normal text-ink-muted">
              {index + 1}/{sections.length}
            </span>
          ) : null}
        </li>
      </ol>
      <div className="flex items-center gap-1.5">
        {navButton(prev, 'prev')}
        {navButton(next, 'next')}
      </div>
    </nav>
  );
}

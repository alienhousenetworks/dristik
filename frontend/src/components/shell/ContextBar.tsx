import { ChevronRight } from 'lucide-react';
import type { EngineSource } from '@/api/types';
import { useUiStore } from '@/stores/uiStore';
import { EngineChip } from '@/components/trust/IntegrityStrip';

const ENGINES: EngineSource[] = [
  'Core',
  'SEO Engine',
  'GEO Enterprise',
  'GEO Pipeline',
  'CRO Enterprise',
  'Behavioural',
];

export function ContextBar() {
  const context = useUiStore((s) => s.context);
  const setContext = useUiStore((s) => s.setContext);

  const segments = [
    { label: 'Org', value: context.organizationName ?? 'Active organisation' },
    { label: 'Workspace', value: context.workspaceName ?? 'Default workspace' },
    { label: 'Domain', value: context.domain ?? 'All domains' },
    ...(context.auditId ? [{ label: 'Audit', value: context.auditId }] : []),
  ];

  return (
    <div
      aria-label="Active workspace context"
      className="flex flex-wrap items-center justify-between gap-2 border-b border-line-subtle bg-elevated/60 px-4 py-2 text-[12px] lg:px-6"
    >
      <ol className="flex flex-wrap items-center gap-1.5 text-ink-secondary">
        {segments.map((seg, idx) => (
          <li key={seg.label} className="flex items-center gap-1.5">
            {idx > 0 ? <ChevronRight className="h-3.5 w-3.5 text-ink-muted" /> : null}
            <span className="text-[11px] text-ink-muted">{seg.label}:</span>
            <span className={seg.label === 'Audit' ? 'font-mono text-ink-primary' : 'font-medium text-ink-primary'}>
              {seg.value}
            </span>
          </li>
        ))}
        {context.auditStatus ? (
          <li className="ml-1 rounded bg-surface px-2 py-0.5 font-mono text-[11px] text-ink-secondary border border-line-subtle">
            {context.auditStatus}
          </li>
        ) : null}
      </ol>

      <div className="flex items-center gap-2">
        <label htmlFor="engine-context-select" className="text-[11px] text-ink-muted">
          Engine:
        </label>
        <select
          id="engine-context-select"
          value={context.engine}
          onChange={(e) => setContext({ engine: e.target.value as EngineSource })}
          className="rounded-[6px] border border-line-subtle bg-surface px-2 py-0.5 font-mono text-[11px] text-ink-primary"
        >
          {ENGINES.map((eng) => (
            <option key={eng} value={eng}>
              {eng}
            </option>
          ))}
        </select>
        <EngineChip engine={context.engine} className="hidden sm:inline-flex" />
      </div>
    </div>
  );
}

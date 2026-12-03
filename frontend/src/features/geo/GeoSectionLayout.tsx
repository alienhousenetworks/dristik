import { useState, type ReactNode } from 'react';
import type { UseQueryResult } from '@tanstack/react-query';
import type { EpistemicClass } from '@/api/types';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { NotMeasured } from '@/components/trust/NotMeasured';
import { ProvenanceBadge } from '@/components/trust/ProvenanceBadge';
import { AiSourceBadge } from '@/components/trust/AiSource';
import { cn } from '@/lib/cn';
import { SYSTEM_LABEL, type GeoSectionMeta } from './geoSections';
import type { GeoMention, GeoPromptRun, GeoResponse, GeoTestingMode } from './geoTypes';

export { DataTableCard, KpiGrid, normalizeSeverity, type KpiStat } from '@/features/seo/SeoSectionLayout';

// ─── Formatting helpers (never coerce missing values to 0) ──────────────────

export function fmtPct(value: number | null | undefined): string | null {
  return typeof value === 'number' && !Number.isNaN(value) ? `${Math.round(value * 10) / 10}%` : null;
}

export function fmtNum(value: number | null | undefined): string | null {
  return typeof value === 'number' && !Number.isNaN(value) ? String(Math.round(value * 10) / 10) : null;
}

export function fmtDate(value: string | null | undefined): string | null {
  if (!value) return null;
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? value : d.toLocaleString();
}

export function isSimulated(mode?: GeoTestingMode | string | null, state?: string | null): boolean {
  return mode === 'SYNTHETIC_TEST' || state === 'SIMULATION_ONLY';
}

// ─── Section chrome ─────────────────────────────────────────────────────────

const SYSTEM_PROVENANCE: Record<GeoSectionMeta['system'], EpistemicClass> = {
  readiness: 'PYTHON_VERIFIED',
  observed: 'EXTERNALLY_VERIFIED',
  shared: 'PYTHON_VERIFIED',
};

export function GeoSectionHeader({
  section,
  provenance,
  note,
}: {
  section: GeoSectionMeta;
  provenance?: EpistemicClass;
  note?: string;
}) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-2">
      <div>
        <div className="flex flex-wrap items-center gap-2 font-mono text-[11px] uppercase tracking-wider text-ink-muted">
          <span>Section {section.number} · {SYSTEM_LABEL[section.system]}</span>
          {section.system === 'readiness' ? (
            <AiSourceBadge kind="deterministic" />
          ) : section.system === 'observed' ? (
            <AiSourceBadge kind="ai" label="Live AI platform answers" />
          ) : (
            <AiSourceBadge kind="not_configured" label="Mixed: AI + deterministic" />
          )}
        </div>
        <h2 className="text-[17px] font-semibold text-ink-primary">{section.label}</h2>
        <p className="text-[12px] text-ink-secondary">{section.subtitle}</p>
        {note ? <p className="mt-1 max-w-3xl text-[11px] text-ink-muted">{note}</p> : null}
      </div>
      <ProvenanceBadge epistemicClass={provenance ?? SYSTEM_PROVENANCE[section.system]} />
    </div>
  );
}

export function Card({ title, children, action, className }: { title?: string; children: ReactNode; action?: ReactNode; className?: string }) {
  return (
    <section className={cn('rounded-card border border-line-subtle bg-surface p-5', className)}>
      {title || action ? (
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          {title ? <h3 className="text-[14px] font-semibold text-ink-primary">{title}</h3> : <span />}
          {action}
        </div>
      ) : null}
      {children}
    </section>
  );
}

export function Pill({ children, tone = 'neutral' }: { children: ReactNode; tone?: 'neutral' | 'good' | 'bad' | 'warn' | 'ai' }) {
  const tones = {
    neutral: 'border-line-subtle bg-elevated text-ink-secondary',
    good: 'border-[var(--prov-python)]/30 bg-[var(--prov-python-bg)] text-[var(--prov-python)]',
    bad: 'border-[var(--sev-high)]/30 bg-[var(--sev-high-bg)] text-[var(--sev-high)]',
    warn: 'border-[var(--sev-medium)]/30 bg-[var(--sev-medium-bg)] text-[var(--sev-medium)]',
    ai: 'border-[var(--prov-ai)]/40 bg-[var(--prov-ai-bg)] text-[var(--prov-ai)]',
  } as const;
  return (
    <span className={cn('inline-flex items-center rounded-full border px-2 py-0.5 font-mono text-[10.5px] font-medium', tones[tone])}>
      {children}
    </span>
  );
}

export function YesNo({ value, yes = 'Yes', no = 'No' }: { value: boolean | null | undefined; yes?: string; no?: string }) {
  if (value === null || value === undefined) return <Pill>Not measured</Pill>;
  return <Pill tone={value ? 'good' : 'bad'}>{value ? yes : no}</Pill>;
}

export function ModeBadge({ mode, state }: { mode?: GeoTestingMode | string | null; state?: string | null }) {
  if (isSimulated(mode, state)) return <Pill tone="ai">Simulated</Pill>;
  if (!mode) return null;
  return <Pill>{String(mode).replace(/_/g, ' ').toLowerCase()}</Pill>;
}

export function Url({ href }: { href: string }) {
  return (
    <a href={href} target="_blank" rel="noreferrer noopener" className="break-all font-mono text-[11.5px] text-accent hover:underline">
      {href}
    </a>
  );
}

/**
 * Renders loading / error / not-configured states for one or more queries, then children.
 * A 404 from the GEO API means the artifact was never produced for this audit.
 */
export function QueryGate({
  queries,
  children,
  emptyReason,
}: {
  queries: Array<UseQueryResult<unknown>>;
  children: ReactNode;
  emptyReason?: string;
}) {
  if (queries.some((q) => q.isLoading)) return <LoadingSkeleton rows={4} />;
  const failed = queries.find((q) => q.error);
  if (failed) {
    const status = (failed.error as { status?: number } | null)?.status;
    if (status === 404) {
      return <NotMeasured status="DATA_UNAVAILABLE" reason={emptyReason ?? 'This GEO artifact was not produced for the selected audit.'} />;
    }
    return <ErrorState error={failed.error} onRetry={() => void failed.refetch()} />;
  }
  return <>{children}</>;
}

// ─── Observed answer row (provider, prompt, timestamp, verbatim response) ────

export function ObservedAnswer({
  response,
  run,
  prompt,
  mentions,
}: {
  response: GeoResponse;
  run?: GeoPromptRun;
  prompt?: string;
  mentions?: GeoMention[];
}) {
  const [open, setOpen] = useState(false);
  return (
    <li className="py-3">
      <button type="button" onClick={() => setOpen((v) => !v)} className="w-full text-left" aria-expanded={open}>
        <div className="flex flex-wrap items-center gap-1.5">
          <Pill>{run?.platform_name || response.platform_id}</Pill>
          {response.model_version || run?.model_version ? <Pill>{response.model_version || run?.model_version}</Pill> : null}
          <ModeBadge mode={response.testing_mode ?? run?.testing_mode} state={response.data_quality_state} />
          <Pill tone={response.brand_mentioned ? 'good' : 'neutral'}>{response.brand_mentioned ? 'Brand mentioned' : 'No brand mention'}</Pill>
          <Pill tone={response.brand_cited ? 'good' : 'neutral'}>{response.brand_cited ? 'Website cited' : 'Website not cited'}</Pill>
          {response.brand_recommended ? <Pill tone="good">Recommended</Pill> : null}
          <span className="ml-auto font-mono text-[11px] text-ink-muted">{fmtDate(run?.executed_at ?? response.created_at) ?? 'timestamp unavailable'}</span>
        </div>
        <div className="mt-1.5 text-[13px] font-medium text-ink-primary">{prompt || run?.original_prompt || response.prompt_id}</div>
      </button>
      {open ? (
        <div className="mt-2 space-y-2">
          <pre className="max-h-80 overflow-auto whitespace-pre-wrap rounded-control border border-line-subtle bg-elevated p-3 font-mono text-[11.5px] text-ink-primary">
            {response.response_text || '(empty response)'}
          </pre>
          {response.raw_citations && response.raw_citations.length > 0 ? (
            <ul className="space-y-0.5">
              {response.raw_citations.map((u) => (
                <li key={u}>
                  <Url href={u} />
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-[11px] text-ink-muted">Provider returned no citation URLs for this answer.</p>
          )}
          {mentions && mentions.length > 0 ? (
            <div className="flex flex-wrap gap-1">
              {mentions.map((m) => (
                <Pill key={m.mention_id} tone={m.is_target_brand ? 'good' : 'neutral'}>
                  {m.entity_name}
                  {typeof m.ordinal_position === 'number' ? ` #${m.ordinal_position}` : ''}
                </Pill>
              ))}
            </div>
          ) : null}
        </div>
      ) : null}
    </li>
  );
}

export function RateBar({ label, value }: { label: string; value: number | null | undefined }) {
  const measured = typeof value === 'number';
  return (
    <div className="space-y-1">
      <div className="flex items-center justify-between text-[12px]">
        <span className="text-ink-secondary">{label}</span>
        <span className="font-mono tabular-nums text-ink-primary">{fmtPct(value) ?? 'Not measured'}</span>
      </div>
      <div className={cn('h-1.5 rounded-full', measured ? 'bg-elevated' : 'surface-hatched')}>
        {measured ? <div className="h-1.5 rounded-full bg-accent" style={{ width: `${Math.max(0, Math.min(100, value as number))}%` }} /> : null}
      </div>
    </div>
  );
}

/** Neutral explanatory banner (not a measurement state). */
export function Callout({ children }: { children: ReactNode }) {
  return (
    <div className="rounded-control border border-line-subtle bg-elevated/50 px-4 py-2.5 text-[12px] text-ink-secondary">
      {children}
    </div>
  );
}

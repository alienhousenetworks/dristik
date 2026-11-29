import type { ReactNode } from 'react';
import type { Severity } from '@/api/types';
import { EmptyState } from '@/components/states/DataStates';
import { NotMeasured } from '@/components/trust/NotMeasured';
import { ProvenanceBadge } from '@/components/trust/ProvenanceBadge';
import { SeverityBadge } from '@/components/trust/SeverityBadge';
import type { ForensicFinding } from '@/components/drawers/FindingDetailContent';
import type { SeoSectionMeta } from './seoSections';
import type { SeoHistoryResponse, SeoRemediationTask } from './seoTypes';

export function normalizeSeverity(value?: string | null): Severity {
  const upper = String(value ?? '').toUpperCase();
  if (upper === 'CRITICAL' || upper === 'HIGH' || upper === 'MEDIUM' || upper === 'LOW' || upper === 'INFO') {
    return upper;
  }
  if (upper === 'ERROR') return 'HIGH';
  if (upper === 'WARNING') return 'MEDIUM';
  return 'INFO';
}

export interface KpiStat {
  label: string;
  value: string | number | null | undefined;
  hint?: string;
}

export function KpiGrid({ stats }: { stats: KpiStat[] }) {
  return (
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
      {stats.map((s) => (
        <div
          key={s.label}
          className="rounded-card border border-line-subtle bg-surface px-4 py-3.5"
        >
          <div className="text-[11px] font-medium uppercase tracking-wider text-ink-muted">
            {s.label}
          </div>
          <div className="mt-1.5 font-mono text-[20px] font-semibold tabular-nums text-ink-primary">
            {s.value ?? '—'}
          </div>
          {s.hint ? <div className="mt-0.5 text-[11px] text-ink-secondary">{s.hint}</div> : null}
        </div>
      ))}
    </div>
  );
}

export function DataTableCard({
  title,
  count,
  columns,
  rows,
  emptyTitle,
  emptyDescription,
  headerAction,
}: {
  title: string;
  count?: number;
  columns: string[];
  rows: ReactNode[][];
  emptyTitle: string;
  emptyDescription: string;
  headerAction?: ReactNode;
}) {
  return (
    <section className="rounded-card border border-line-subtle bg-surface p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-[14px] font-semibold text-ink-primary">
          {title}
          {typeof count === 'number' ? (
            <span className="ml-1.5 font-mono text-[12px] font-normal text-ink-muted">
              ({count})
            </span>
          ) : null}
        </h3>
        {headerAction}
      </div>
      {rows.length === 0 ? (
        <div className="mt-3">
          <EmptyState title={emptyTitle} description={emptyDescription} />
        </div>
      ) : (
        <div className="mt-3 overflow-x-auto">
          <table className="w-full border-collapse text-left text-[12px]">
            <thead>
              <tr className="border-b border-line-subtle text-[11px] uppercase tracking-wider text-ink-muted">
                {columns.map((col) => (
                  <th key={col} className="py-2 pr-4 font-medium">
                    {col}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-line-subtle">
              {rows.map((cells, rIdx) => (
                <tr key={rIdx} className="hover:bg-elevated/50">
                  {cells.map((cell, cIdx) => (
                    <td key={cIdx} className="py-2.5 pr-4 align-top text-ink-primary">
                      {cell}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

export function filterFindingsForSection(
  findings: ForensicFinding[],
  section: SeoSectionMeta,
): ForensicFinding[] {
  if (section.findingKeywords.length === 0) return [];
  if (section.id === 'overview' || section.id === 'issues') return findings;
  return findings.filter((f) => {
    const haystack = [f.pillar, f.category, f.title, f.rule_id, f.description]
      .filter(Boolean)
      .join(' ')
      .toLowerCase();
    return section.findingKeywords.some((kw) => haystack.includes(kw));
  });
}

export interface SeoSectionLayoutProps {
  section: SeoSectionMeta;
  engineMode: 'Core' | 'SEO Engine';
  summary: ReactNode;
  dataTable?: ReactNode;
  findings: ForensicFinding[];
  onSelectFinding: (finding: ForensicFinding) => void;
  impactNote?: string | null;
  recommendations?: Array<{ title: string; detail?: string; priority?: string; owner?: string }>;
  tasks?: SeoRemediationTask[];
  history?: SeoHistoryResponse | null;
  onNavigateHistory?: () => void;
  hideEvidenceAndRecommendations?: boolean;
  hideHistoryStrip?: boolean;
}

export function SeoSectionLayout({
  section,
  engineMode,
  summary,
  dataTable,
  findings,
  onSelectFinding,
  impactNote,
  recommendations = [],
  tasks = [],
  history,
  onNavigateHistory,
  hideEvidenceAndRecommendations = false,
  hideHistoryStrip = false,
}: SeoSectionLayoutProps) {
  const recItems =
    recommendations.length > 0
      ? recommendations
      : findings
          .filter((f) => Boolean(f.recommendation))
          .slice(0, 6)
          .map((f) => ({
            title: f.title,
            detail: typeof f.recommendation === 'string' ? f.recommendation : undefined,
            priority: f.severity ?? undefined,
          }));

  const highCount = findings.filter((f) =>
    ['CRITICAL', 'HIGH'].includes(String(f.severity ?? '').toUpperCase()),
  ).length;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <div className="font-mono text-[11px] uppercase tracking-wider text-ink-muted">
            Section {section.number} · {engineMode}
          </div>
          <h2 className="text-[17px] font-semibold text-ink-primary">{section.label}</h2>
          <p className="text-[12px] text-ink-secondary">{section.subtitle}</p>
        </div>
        <ProvenanceBadge
          epistemicClass={engineMode === 'SEO Engine' ? 'PYTHON_VERIFIED' : 'PYTHON_VERIFIED'}
        />
      </div>

      {/* 1. Summary */}
      {summary}

      {/* 2. Data Table */}
      {dataTable}

      {!hideEvidenceAndRecommendations ? (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          {/* 3. Evidence & Findings */}
          <section className="rounded-card border border-line-subtle bg-surface p-5">
            <h3 className="text-[14px] font-semibold text-ink-primary">
              Evidence & Detected Issues{' '}
              <span className="font-mono text-[12px] font-normal text-ink-muted">
                ({findings.length})
              </span>
            </h3>
            {findings.length === 0 ? (
              <div className="mt-3">
                <EmptyState
                  title="No issues detected in this section"
                  description="No verified findings matched this section's diagnostic scope for the selected audit."
                />
              </div>
            ) : (
              <ul className="mt-3 divide-y divide-line-subtle">
                {findings.slice(0, 12).map((f, idx) => (
                  <li key={f.finding_id ?? idx}>
                    <button
                      type="button"
                      onClick={() => onSelectFinding(f)}
                      className="flex w-full items-center justify-between gap-3 py-2.5 text-left hover:bg-elevated/60"
                    >
                      <div className="min-w-0">
                        <div className="truncate text-[13px] font-medium text-ink-primary">
                          {f.title}
                        </div>
                        {f.rule_id || f.category ? (
                          <div className="font-mono text-[11px] text-ink-muted">
                            {[f.rule_id, f.category].filter(Boolean).join(' · ')}
                          </div>
                        ) : null}
                      </div>
                      {f.severity ? <SeverityBadge severity={f.severity} /> : null}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>

          {/* 4 & 5. Impact & Recommendations */}
          <section className="space-y-4 rounded-card border border-line-subtle bg-surface p-5">
            <div>
              <h3 className="text-[14px] font-semibold text-ink-primary">Impact Assessment</h3>
              <p className="mt-1.5 text-[12px] leading-relaxed text-ink-secondary">
                {impactNote ||
                  (findings.length > 0
                    ? `${findings.length} verified issue(s) detected (${highCount} critical/high). Impact reflects observed technical diagnostics; traffic or revenue impact is not inferred without connected analytics.`
                    : 'No verified technical defects observed in this section for the crawled sample.')}
              </p>
            </div>

            <div className="border-t border-line-subtle pt-3">
              <h3 className="text-[14px] font-semibold text-ink-primary">
                Recommendations ({recItems.length + tasks.length})
              </h3>
              {recItems.length === 0 && tasks.length === 0 ? (
                <p className="mt-2 text-[12px] text-ink-muted">
                  No section-specific remediation actions required for this audit.
                </p>
              ) : (
                <ul className="mt-2 space-y-2">
                  {tasks.slice(0, 5).map((t) => (
                    <li
                      key={t.task_id}
                      className="rounded-control border border-line-subtle bg-elevated/50 px-3 py-2 text-[12px]"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-medium text-ink-primary">{t.problem ?? t.task_id}</span>
                        {t.priority ? (
                          <span className="font-mono text-[11px] text-accent">{t.priority}</span>
                        ) : null}
                      </div>
                      {t.acceptance_criteria ? (
                        <p className="mt-1 text-[11px] text-ink-secondary">
                          {t.acceptance_criteria}
                        </p>
                      ) : null}
                    </li>
                  ))}
                  {recItems.slice(0, 5).map((r, i) => (
                    <li
                      key={`${r.title}-${i}`}
                      className="rounded-control border border-line-subtle bg-elevated/40 px-3 py-2 text-[12px]"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-medium text-ink-primary">{r.title}</span>
                        {r.priority ? <SeverityBadge severity={normalizeSeverity(r.priority)} /> : null}
                      </div>
                      {r.detail ? (
                        <p className="mt-1 text-[11px] text-ink-secondary">{r.detail}</p>
                      ) : null}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </section>
        </div>
      ) : null}

      {/* 6. History Strip */}
      {!hideHistoryStrip ? (
        history?.has_history ? (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-control border border-line-subtle bg-elevated/50 px-4 py-2.5 text-[12px]">
            <div className="text-ink-secondary">
              <span className="font-medium text-ink-primary">Historical baseline available:</span>{' '}
              {history.historical_runs.length} prior run(s) for{' '}
              <span className="font-mono">{history.domain}</span>
              {typeof history.score_delta === 'number' ? (
                <span className="ml-2 font-mono font-semibold text-ink-primary">
                  Score delta: {history.score_delta >= 0 ? `+${history.score_delta}` : history.score_delta}
                </span>
              ) : null}
            </div>
            {onNavigateHistory ? (
              <button
                type="button"
                onClick={onNavigateHistory}
                className="rounded-control border border-line-subtle bg-surface px-2.5 py-1 text-[12px] font-medium text-accent hover:bg-elevated"
              >
                View Audit History →
              </button>
            ) : null}
          </div>
        ) : (
          <NotMeasured
            status="INSUFFICIENT_DATA"
            reason="No prior audit runs recorded for this domain yet. Run a follow-up audit to unlock historical deltas."
          />
        )
      ) : null}
    </div>
  );
}

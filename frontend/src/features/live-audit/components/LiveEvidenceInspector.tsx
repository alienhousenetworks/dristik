import { Link } from '@/lib/projectRouting';
import type { EpistemicClass } from '@/api/types';
import { SeverityBadge } from '@/components/trust/SeverityBadge';
import { ProvenanceBadge } from '@/components/trust/ProvenanceBadge';
import type { LiveFindingRecord } from '../hooks/useLiveAuditSession';

export function LiveEvidenceInspector({
  auditId,
  findings,
  selectedFindingId,
  onSelectFinding,
}: {
  auditId?: string;
  findings: LiveFindingRecord[];
  selectedFindingId: string | null;
  onSelectFinding: (id: string) => void;
}) {
  const selected =
    findings.find((f) => (f.finding_id ?? f.id) === selectedFindingId) ?? findings[0] ?? null;

  return (
    <section
      aria-label="Evidence Intelligence"
      className="flex h-full min-h-[540px] flex-col rounded-card border border-line-subtle bg-surface"
    >
      <div className="border-b border-line-subtle px-3.5 py-3">
        <h2 className="text-[14px] font-semibold text-ink-primary">
          Evidence Intelligence ({findings.length})
        </h2>
      </div>

      <div className="flex-1 overflow-y-auto p-3.5">
        {!selected ? (
          <p className="py-10 text-center text-[12px] text-ink-muted">
            Verified findings and DOM/visual evidence will appear here as specialists report.
          </p>
        ) : (
          <div className="space-y-4">
            <div>
              <div className="flex flex-wrap items-center gap-1.5">
                {selected.severity ? <SeverityBadge severity={selected.severity} /> : null}
                <ProvenanceBadge
                  epistemicClass={(selected.epistemic_class ?? selected.provenance_class ?? 'PYTHON_VERIFIED') as EpistemicClass}
                />
                {selected.pillar ? (
                  <span className="font-mono text-[10px] uppercase text-ink-muted">
                    {selected.pillar}
                  </span>
                ) : null}
              </div>
              <h3 className="mt-2 text-[14px] font-semibold text-ink-primary">{selected.title}</h3>
              {selected.finding_id || selected.id ? (
                <div className="mt-0.5 font-mono text-[11px] text-ink-muted">
                  ID: {selected.finding_id ?? selected.id}
                </div>
              ) : null}
            </div>

            {selected.observed_value || selected.expected_condition ? (
              <div className="space-y-2 rounded-control border border-line-subtle bg-elevated p-3 text-[12px]">
                {selected.observed_value ? (
                  <div>
                    <div className="text-[12px] font-medium text-ink-muted">Observed</div>
                    <div className="mt-0.5 text-ink-primary">{selected.observed_value}</div>
                  </div>
                ) : null}
                {selected.expected_condition ? (
                  <div>
                    <div className="text-[12px] font-medium text-ink-muted">Expected</div>
                    <div className="mt-0.5 text-ink-secondary">{selected.expected_condition}</div>
                  </div>
                ) : null}
              </div>
            ) : null}

            {selected.recommended_solution ? (
              <div>
                <div className="text-[12px] font-medium text-ink-muted">
                  Recommended Correction
                </div>
                <p className="mt-1 text-[12px] text-ink-secondary">{selected.recommended_solution}</p>
              </div>
            ) : null}

            {selected.visual_anchor?.confidence !== undefined ? (
              <div className="font-mono text-[11px] text-ink-muted">
                Visual anchor confidence: {Math.round(selected.visual_anchor.confidence * 100)}%
              </div>
            ) : null}

            <div className="border-t border-line-subtle pt-3">
              <div className="mb-2 text-[12px] font-medium text-ink-muted">
                Findings in Run
              </div>
              <ul className="space-y-1">
                {findings.slice(0, 12).map((f, idx) => {
                  const fid = f.finding_id ?? f.id ?? String(idx);
                  const active = fid === (selected.finding_id ?? selected.id);
                  return (
                    <li key={fid}>
                      <button
                        type="button"
                        onClick={() => onSelectFinding(fid)}
                        className={`w-full truncate rounded-control px-2 py-1.5 text-left text-[12px] ${
                          active
                            ? 'bg-accent-soft font-medium text-accent'
                            : 'text-ink-secondary hover:bg-elevated'
                        }`}
                      >
                        {f.title}
                      </button>
                    </li>
                  );
                })}
              </ul>
              <Link
                to={auditId ? `/findings?audit_id=${encodeURIComponent(auditId)}` : '/findings'}
                className="mt-3 inline-block text-[12px] font-medium text-accent hover:underline"
              >
                Open Findings Explorer →
              </Link>
            </div>
          </div>
        )}
      </div>
    </section>
  );
}

import { useState } from 'react';
import { ExternalLink, Image as ImageIcon } from 'lucide-react';

/**
 * Normalized finding drill-down returned by GET /findings/{id} as `evidence_view`.
 * It is the same model the PDF audit books render, so the drawer and the PDF
 * always agree. The drawer shows it untruncated, with full-size captures.
 */
export interface EvidenceViewItem {
  eid: string;
  path: string;
  selector: string;
  text: string;
  source: string;
}

export interface EvidenceViewPatch {
  title: string;
  target: string;
  before: string;
  after: string;
  explanation: string;
  withheld_reason: string;
}

export interface EvidenceBBox {
  x: number;
  y: number;
  width: number;
  height: number;
  document_width?: number;
  document_height?: number;
  above_the_fold?: boolean;
}

export interface EvidenceView {
  source_id: string;
  display_id: string;
  pillar: string;
  pillar_name?: string;
  pillars: string[];
  title: string;
  severity: string;
  triage: 'broken' | 'risk';
  priority: string;
  owner: string;
  effort: string;
  hours: string;
  window: string;
  affected_paths: string[];
  affected_count: number;
  sample_size: number;
  merged_count: number;
  problem: string;
  impact: string;
  impact_outcomes: string[];
  who_affected: string;
  expected: string;
  evidence: EvidenceViewItem[];
  evidence_ids: string[];
  root_cause: string;
  related: string[];
  confidence: number | null;
  confidence_label: string;
  confidence_basis: string;
  action: string;
  steps: string[];
  patch: EvidenceViewPatch | null;
  verification: string[];
  connector_note: string;
  screenshot_note: string;
  screenshot_url: string;
  full_page_url: string;
  screenshot_bbox: EvidenceBBox | null;
  screenshot_anchored: boolean;
}

const isCode = (t: string) => t.trimStart().startsWith('<') || /^[{[]/.test(t.trimStart());

function Part({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-1 gap-1 border-b border-line-subtle py-2.5 last:border-b-0 sm:grid-cols-[132px_1fr] sm:gap-3">
      <div className="font-mono text-[10px] font-semibold uppercase tracking-wider text-ink-muted">{label}</div>
      <div className="min-w-0 text-[13px] text-ink-primary">{children}</div>
    </div>
  );
}

function Capture({ view }: { view: EvidenceView }) {
  const [fullPage, setFullPage] = useState(false);
  const bbox = view.screenshot_bbox;
  const canLocate = Boolean(view.screenshot_anchored && bbox && view.full_page_url && bbox.document_width && bbox.document_height);
  const src = fullPage && canLocate ? view.full_page_url : view.screenshot_url;
  if (!src) return null;
  const box =
    fullPage && canLocate && bbox
      ? {
          left: `${(bbox.x / bbox.document_width!) * 100}%`,
          top: `${(bbox.y / bbox.document_height!) * 100}%`,
          width: `${(bbox.width / bbox.document_width!) * 100}%`,
          height: `${(bbox.height / bbox.document_height!) * 100}%`,
        }
      : null;
  return (
    <figure className="mt-2">
      <div className={`relative overflow-auto rounded border border-line-subtle bg-elevated ${fullPage ? 'max-h-[520px]' : ''}`}>
        <img src={src} alt={view.screenshot_note || 'Captured page area'} className="block w-full" loading="lazy" />
        {box ? (
          <div
            aria-hidden
            className="pointer-events-none absolute rounded-sm border-2 border-[var(--sev-critical,#b91c1c)] bg-[rgba(185,28,28,0.08)]"
            style={box}
          />
        ) : null}
      </div>
      <figcaption className="mt-1 flex flex-wrap items-center justify-between gap-2 text-[11px] text-ink-muted">
        <span>{view.screenshot_note}</span>
        <span className="flex gap-3">
          {canLocate ? (
            <button type="button" onClick={() => setFullPage((v) => !v)} className="inline-flex items-center gap-1 font-medium text-accent">
              <ImageIcon className="h-3 w-3" />
              {fullPage ? 'Show affected section' : 'Show on full page'}
            </button>
          ) : null}
          <a href={src} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-medium text-accent">
            <ExternalLink className="h-3 w-3" /> Open image
          </a>
        </span>
      </figcaption>
    </figure>
  );
}

export function EvidenceDrilldown({ view }: { view: EvidenceView }) {
  const broken = view.triage === 'broken';
  return (
    <section
      className={`rounded-card border border-line-subtle border-l-4 bg-surface p-4 ${broken ? 'border-l-[var(--sev-critical,#b91c1c)]' : 'border-l-[var(--sev-medium,#b45309)]'}`}
    >
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[11px] text-ink-muted">
        <span className={`font-semibold uppercase ${broken ? 'text-[var(--sev-critical,#b91c1c)]' : 'text-[var(--sev-medium,#b45309)]'}`}>
          {broken ? '● Broken' : '▲ At risk'}
        </span>
        <span className="font-semibold text-ink-primary">{view.display_id}</span>
        <span>{view.pillar_name ?? view.pillar}</span>
        <span>Priority {view.priority}</span>
        <span>Owner {view.owner}</span>
        {view.effort ? <span>Effort {view.effort}{view.hours ? ` (${view.hours})` : ''}</span> : null}
        {view.window ? <span>{view.window}</span> : null}
        {view.merged_count > 1 ? <span>×{view.merged_count} merged</span> : null}
        <span>
          {view.affected_count}
          {view.sample_size ? ` of ${view.sample_size}` : ''} URLs
        </span>
      </div>
      <p className="mt-1 text-[11px] text-ink-muted">Same analysis as the PDF audit book, shown here in full.</p>

      <div className="mt-2">
        <Part label="What we found">
          <p>{view.problem}</p>
          {view.affected_paths.length ? (
            <ul className="mt-1.5 flex flex-wrap gap-1.5 font-mono text-[11px]">
              {view.affected_paths.map((p) => (
                <li key={p} className="rounded bg-elevated px-1.5 py-0.5 text-ink-secondary">
                  {p}
                </li>
              ))}
            </ul>
          ) : null}
        </Part>

        <Part label="Why flagged">
          {view.root_cause ? <p>{view.root_cause}</p> : null}
          {view.related.length ? (
            <p className="mt-1 text-[12px] text-ink-secondary">Related observations merged here: {view.related.join(' · ')}</p>
          ) : null}
          {view.confidence !== null || view.confidence_label ? (
            <p className="mt-1 text-[12px] text-ink-secondary">
              Confidence: <b>{[view.confidence_label, view.confidence !== null ? view.confidence.toFixed(2) : ''].filter(Boolean).join(' · ')}</b>
              {view.confidence_basis ? <span className="text-ink-muted"> — {view.confidence_basis}</span> : null}
            </p>
          ) : null}
          {!view.root_cause && !view.related.length && view.confidence === null ? (
            <span className="text-ink-muted">Flagged by rule evaluation; no further analysis was recorded.</span>
          ) : null}
        </Part>

        <Part label="Why it matters">
          {view.impact ? <p>{view.impact}</p> : <span className="text-ink-muted">Impact not quantified for this finding.</span>}
          {view.impact_outcomes.length || view.who_affected ? (
            <p className="mt-1 text-[12px] text-ink-secondary">
              {view.impact_outcomes.length ? `Affects ${view.impact_outcomes.join(', ')}. ` : ''}
              {view.who_affected ? `Who: ${view.who_affected}.` : ''}
            </p>
          ) : null}
        </Part>

        <Part label="Evidence">
          {view.expected ? (
            <p className="mb-2 text-[12px]">
              <b>Expected:</b> {view.expected}
            </p>
          ) : null}
          {view.evidence.length ? (
            <ul className="space-y-2">
              {view.evidence.map((e, i) => (
                <li key={`${e.eid}-${i}`} className="rounded border border-line-subtle bg-elevated p-2.5">
                  <div className="font-mono text-[10.5px] text-ink-muted">
                    {[e.eid, e.path === 'site' ? 'site-wide' : e.path, e.selector, e.source].filter(Boolean).join(' · ')}
                  </div>
                  {isCode(e.text) ? (
                    <pre className="mt-1 overflow-x-auto whitespace-pre-wrap break-all font-mono text-[11px] text-ink-primary">{e.text}</pre>
                  ) : (
                    <p className="mt-1 text-[12px] text-ink-primary">{e.text}</p>
                  )}
                </li>
              ))}
            </ul>
          ) : (
            <span className="text-ink-muted">No captured snippet is attached to this finding.</span>
          )}
          {view.evidence_ids.length ? (
            <p className="mt-2 font-mono text-[10.5px] text-ink-muted">Evidence IDs: {view.evidence_ids.join(', ')}</p>
          ) : null}
          {view.screenshot_url ? <Capture view={view} /> : null}
        </Part>

        <Part label="How to fix">
          {view.action ? <p>{view.action}</p> : <span className="text-ink-muted">No fix recorded.</span>}
          {view.steps.length ? (
            <ol className="mt-1.5 list-decimal space-y-1 pl-5 text-[12px]">
              {view.steps.map((s, i) => (
                <li key={i}>{s}</li>
              ))}
            </ol>
          ) : null}
          {view.patch ? (
            view.patch.withheld_reason ? (
              <p className="mt-2 text-[12px] italic text-ink-muted">Code patch withheld: {view.patch.withheld_reason}</p>
            ) : (
              <div className="mt-2 space-y-1.5">
                <div className="font-mono text-[10.5px] text-ink-muted">{view.patch.target || 'Implementation patch'}</div>
                {view.patch.before ? (
                  <pre className="overflow-x-auto rounded border-l-2 border-[var(--sev-critical,#b91c1c)] bg-elevated p-2.5 font-mono text-[11px]">{view.patch.before}</pre>
                ) : null}
                <pre className="overflow-x-auto rounded border-l-2 border-[var(--sev-low,#15803d)] bg-elevated p-2.5 font-mono text-[11px]">{view.patch.after}</pre>
                {view.patch.explanation ? <p className="text-[12px] text-ink-secondary">{view.patch.explanation}</p> : null}
              </div>
            )
          ) : null}
        </Part>

        <Part label="How to verify">
          <ul className="list-disc space-y-1 pl-5 text-[12px]">
            {view.verification.map((v, i) => (
              <li key={i}>{v}</li>
            ))}
          </ul>
          {view.connector_note ? <p className="mt-1 text-[12px] text-ink-muted">{view.connector_note}</p> : null}
        </Part>
      </div>
    </section>
  );
}

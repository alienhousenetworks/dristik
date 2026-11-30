import { useState, type ReactNode } from 'react';
import { useMutation } from '@tanstack/react-query';
import { ChevronDown, ChevronRight, Copy, Download, RefreshCw } from 'lucide-react';
import { api } from '@/api/client';
import type { EngineSource, EpistemicClass, NarrativeMode, Severity } from '@/api/types';
import { SeverityBadge } from '@/components/trust/SeverityBadge';
import { ProvenanceBadge } from '@/components/trust/ProvenanceBadge';
import { AiStatusBanner, EngineChip } from '@/components/trust/IntegrityStrip';
import { ErrorState } from '@/components/states/DataStates';

export interface ForensicFinding {
  finding_id?: string;
  id?: string;
  title: string;
  severity?: Severity;
  severity_justification?: string | null;
  category?: string | null;
  subcategory?: string | null;
  pillar?: string | null;
  owning_chapter?: string | null;
  provenance_class?: EpistemicClass;
  verification_status?: string | null;
  scope?: string | null;
  engine?: EngineSource | string | null;
  resolution_status?: string | null;
  status?: string | null;
  assignee_id?: string | null;
  due_date?: string | null;
  release_status?: string | null;
  rule_id?: string | null;
  held_from_executive?: boolean;

  observed_value?: string | null;
  raw_observation?: string | null;
  affected_urls?: string[];
  affected_url_count?: number | null;
  affected_percentage?: number | null;
  sample_size?: number | null;
  surfaces_affected?: string[];
  selector?: string | null;
  url?: string | null;

  expected_condition?: string | null;
  observed_values?: unknown;
  difference_observed_expected?: string | null;

  evidence_ids?: string[];
  evidence?: Array<{
    id?: string;
    source?: string;
    timestamp?: string;
    url?: string;
    hash?: string;
    source_method?: string;
    selector?: string | null;
    element?: string | null;
    snippet?: string | null;
    excerpt?: string | null;
    visual_snapshot_url?: string | null;
  }>;
  first_detected_at?: string | null;
  last_verified_at?: string | null;

  confidence?: number | null;
  confidence_label?: string | null;
  confidence_rubric?: string | null;
  confidence_basis?: string | null;
  source_agreement?: string | null;
  adversarial_reviewed?: boolean | null;

  algo_trace?: Array<{
    rule_id?: string;
    input?: unknown;
    threshold?: unknown;
    observed?: unknown;
    status?: string;
  }>;

  ai_understanding?: string | null;
  reasoning?: string | null;
  narrative_mode?: NarrativeMode | null;
  agent_id?: string | null;

  root_cause?: string | null;
  root_cause_status?: string | null;
  mechanism?: string | null;
  secondary_symptoms?: string[];
  alternatives?: string[];
  diagnostic_gap?: string | null;

  impact?: string | null;
  impact_level?: string | null;
  why_it_matters?: string | null;
  user_experience_impact?: string | null;
  risk_of_inaction?: string | null;
  outcome_metric?: string | null;

  recommended_solution?: string | null;
  implementation_steps?: string[];
  estimated_effort?: string | null;

  code_patch?: string | null;

  validation_criteria?: string | null;
  acceptance_criteria?: string | null;
  retest_history?: Array<{ timestamp?: string; status?: string; notes?: string }>;

  limitations?: string | null;
  data_limitations?: string | null;

  [key: string]: unknown;
}

function Section({
  index,
  title,
  empty,
  children,
}: {
  index: number;
  title: string;
  empty: boolean;
  children?: ReactNode;
}) {
  const [open, setOpen] = useState(!empty);
  return (
    <section className="rounded-control border border-line-subtle bg-surface">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        className="flex w-full items-center justify-between gap-2 px-3.5 py-2.5 text-left"
      >
        <span className="flex items-center gap-2 text-[13px] font-semibold text-ink-primary">
          <span className="font-mono text-[11px] text-ink-muted">
            {String(index).padStart(2, '0')}
          </span>
          <span>{title}</span>
        </span>
        <span className="flex items-center gap-2 text-[11px] text-ink-muted">
          {empty ? <span>Not provided</span> : null}
          {open ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
        </span>
      </button>
      {open ? (
        <div className="border-t border-line-subtle px-3.5 py-3 text-[13px] text-ink-secondary">
          {empty ? <span className="text-[12px] text-ink-muted">Not provided by backend.</span> : children}
        </div>
      ) : null}
    </section>
  );
}

export function FindingDetailContent({ finding }: { finding: ForensicFinding }) {
  const fid = finding.finding_id ?? finding.id ?? '';
  const [copiedJson, setCopiedJson] = useState(false);
  const [assigneeInput, setAssigneeInput] = useState(finding.assignee_id ?? '');

  const assignMutation = useMutation({
    mutationFn: () => api.post(`/findings/${fid}/assign`, { owner: assigneeInput.trim() }),
  });

  const retestMutation = useMutation({
    mutationFn: () => api.post(`/findings/${fid}/retest`, { passed: true }),
  });

  const rawJson = JSON.stringify(finding, null, 2);

  const handleCopyJson = async () => {
    try {
      await navigator.clipboard.writeText(rawJson);
      setCopiedJson(true);
      setTimeout(() => setCopiedJson(false), 1800);
    } catch {
      // Ignore clipboard failure
    }
  };

  const handleDownloadJson = () => {
    const blob = new Blob([rawJson], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `finding-${fid || 'record'}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const hasWhatWhere = Boolean(
    finding.observed_value ||
      finding.raw_observation ||
      finding.affected_urls?.length ||
      finding.url ||
      finding.selector,
  );
  const hasExpectedActual = Boolean(
    finding.expected_condition || finding.observed_values || finding.difference_observed_expected,
  );
  const hasEvidence = Boolean(finding.evidence?.length || finding.evidence_ids?.length);
  const hasVerification = Boolean(
    finding.confidence !== undefined && finding.confidence !== null ||
      finding.confidence_label ||
      finding.confidence_rubric ||
      finding.adversarial_reviewed !== undefined && finding.adversarial_reviewed !== null,
  );
  const hasAlgoTrace = Boolean(finding.algo_trace?.length);
  const hasAi = Boolean(finding.ai_understanding || finding.reasoning);
  const hasRootCause = Boolean(finding.root_cause || finding.mechanism || finding.diagnostic_gap);
  const hasImpact = Boolean(
    finding.impact || finding.why_it_matters || finding.risk_of_inaction || finding.outcome_metric,
  );
  const hasRec = Boolean(finding.recommended_solution || finding.implementation_steps?.length);
  const hasPatch = Boolean(finding.code_patch);
  const hasAcceptance = Boolean(
    finding.validation_criteria || finding.acceptance_criteria || finding.retest_history?.length,
  );
  const hasLimitations = Boolean(finding.limitations || finding.data_limitations);

  return (
    <div className="space-y-3">
      {/* 01. Header */}
      <div className="rounded-card border border-line-subtle bg-surface p-4">
        <div className="flex flex-wrap items-center gap-1.5">
          {finding.severity ? <SeverityBadge severity={finding.severity} /> : null}
          <ProvenanceBadge epistemicClass={finding.provenance_class ?? 'PYTHON_VERIFIED'} />
          {finding.scope ? (
            <span className="rounded bg-elevated px-2 py-0.5 font-mono text-[10px] text-ink-secondary">
              {finding.scope}
            </span>
          ) : null}
          {finding.engine ? <EngineChip engine={finding.engine as EngineSource} /> : null}
          {finding.held_from_executive ? (
            <span className="rounded bg-[var(--sev-high-bg)] px-2 py-0.5 text-[10px] font-semibold text-[var(--sev-high)]">
              Held from executive
            </span>
          ) : null}
        </div>
        <h2 className="mt-2 text-[17px] font-semibold text-ink-primary">{finding.title}</h2>
        {finding.severity_justification ? (
          <p className="mt-1 text-[12px] text-ink-secondary">{finding.severity_justification}</p>
        ) : null}
        <div className="mt-2.5 flex flex-wrap gap-x-4 gap-y-1 font-mono text-[11px] text-ink-muted">
          {fid ? <span>id: {fid}</span> : null}
          {finding.rule_id ? <span>rule: {finding.rule_id}</span> : null}
          {finding.verification_status ? <span>verification: {finding.verification_status}</span> : null}
          {finding.resolution_status || finding.status ? (
            <span>status: {finding.resolution_status ?? finding.status}</span>
          ) : null}
        </div>
      </div>

      {/* 02. What & Where */}
      <Section index={2} title="What & Where" empty={!hasWhatWhere}>
        <div className="space-y-2">
          {finding.observed_value || finding.raw_observation ? (
            <p className="text-ink-primary">{finding.observed_value ?? finding.raw_observation}</p>
          ) : null}
          <div className="flex flex-wrap gap-3 font-mono text-[11px] text-ink-muted">
            {typeof finding.affected_url_count === 'number' ? (
              <span>affected_urls: {finding.affected_url_count}</span>
            ) : null}
            {typeof finding.affected_percentage === 'number' ? (
              <span>affected_%: {finding.affected_percentage}%</span>
            ) : null}
            {typeof finding.sample_size === 'number' ? (
              <span>sample_size: {finding.sample_size}</span>
            ) : null}
            {finding.selector ? <span>selector: {finding.selector}</span> : null}
          </div>
          {finding.affected_urls?.length ? (
            <ul className="max-h-36 space-y-1 overflow-y-auto rounded bg-elevated p-2 font-mono text-[11px]">
              {finding.affected_urls.slice(0, 25).map((u) => (
                <li key={u} className="truncate text-ink-primary">
                  {u}
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      </Section>

      {/* 03. Expected vs Actual */}
      <Section index={3} title="Expected vs Actual" empty={!hasExpectedActual}>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className="rounded bg-elevated p-2.5">
            <div className="text-[10px] font-semibold uppercase text-ink-muted">Expected</div>
            <div className="mt-1 text-[12px] text-ink-primary">
              {finding.expected_condition ?? 'Not provided'}
            </div>
          </div>
          <div className="rounded bg-elevated p-2.5">
            <div className="text-[10px] font-semibold uppercase text-ink-muted">Observed / Diff</div>
            <div className="mt-1 text-[12px] text-ink-primary">
              {finding.difference_observed_expected ??
                (finding.observed_values ? JSON.stringify(finding.observed_values) : 'Not provided')}
            </div>
          </div>
        </div>
      </Section>

      {/* 04. Evidence */}
      <Section index={4} title="Evidence" empty={!hasEvidence}>
        <div className="space-y-2">
          {finding.evidence?.map((ev, i) => (
            <div key={ev.id ?? i} className="rounded border border-line-subtle bg-elevated p-2.5 font-mono text-[11px]">
              <div className="text-ink-primary">{ev.id ?? `evidence-${i + 1}`}</div>
              {ev.url ? <div className="truncate text-ink-secondary">url: {ev.url}</div> : null}
              {ev.selector || ev.element ? <div className="text-ink-secondary">selector: {ev.selector ?? ev.element}</div> : null}
              {ev.snippet || ev.excerpt ? (
                <pre className="mt-1 overflow-x-auto whitespace-pre-wrap break-all rounded bg-surface p-2 text-ink-primary">{ev.snippet ?? ev.excerpt}</pre>
              ) : null}
              {ev.visual_snapshot_url ? (
                <a href={ev.visual_snapshot_url} target="_blank" rel="noreferrer" className="text-accent">
                  open capture
                </a>
              ) : null}
              {ev.hash ? <div className="truncate text-ink-muted">sha: {ev.hash}</div> : null}
              {ev.timestamp ? <div className="text-ink-muted">captured: {ev.timestamp}</div> : null}
            </div>
          ))}
          {!finding.evidence?.length && finding.evidence_ids?.length ? (
            <div className="flex flex-wrap gap-1.5 font-mono text-[11px]">
              {finding.evidence_ids.map((eid) => (
                <span key={eid} className="rounded bg-elevated px-2 py-0.5 text-ink-primary">
                  {eid}
                </span>
              ))}
            </div>
          ) : null}
        </div>
      </Section>

      {/* 05. Verification Class */}
      <Section index={5} title="Verification Class & Confidence" empty={!hasVerification}>
        <dl className="grid grid-cols-2 gap-2 text-[12px]">
          <div>
            <dt className="text-ink-muted">Confidence</dt>
            <dd className="font-mono text-ink-primary">
              {typeof finding.confidence === 'number'
                ? `${Math.round(finding.confidence * 100)}%`
                : finding.confidence_label ?? 'Not provided'}
            </dd>
          </div>
          <div>
            <dt className="text-ink-muted">Adversarial Reviewed</dt>
            <dd className="font-mono text-ink-primary">
              {finding.adversarial_reviewed === true
                ? 'Yes'
                : finding.adversarial_reviewed === false
                  ? 'No'
                  : 'Not provided'}
            </dd>
          </div>
          {finding.confidence_rubric ? (
            <div className="col-span-2">
              <dt className="text-ink-muted">Rubric / Basis</dt>
              <dd className="text-ink-secondary">
                {finding.confidence_rubric} {finding.confidence_basis ?? ''}
              </dd>
            </div>
          ) : null}
        </dl>
      </Section>

      {/* 06. Algorithm Trace */}
      <Section index={6} title="Algorithm Trace" empty={!hasAlgoTrace}>
        {hasAlgoTrace ? (
          <table className="w-full border-collapse font-mono text-[11px]">
            <thead>
              <tr className="border-b border-line-subtle text-left text-ink-muted">
                <th className="py-1 pr-2">Rule</th>
                <th className="py-1 pr-2">Threshold</th>
                <th className="py-1 pr-2">Observed</th>
                <th className="py-1">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line-subtle">
              {finding.algo_trace!.map((row, idx) => (
                <tr key={idx}>
                  <td className="py-1 pr-2 text-ink-primary">{row.rule_id ?? '—'}</td>
                  <td className="py-1 pr-2">{JSON.stringify(row.threshold ?? '—')}</td>
                  <td className="py-1 pr-2">{JSON.stringify(row.observed ?? '—')}</td>
                  <td className="py-1">{row.status ?? '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <span>No rule-engine trace recorded.</span>
        )}
      </Section>

      {/* 07. AI Understanding (strictly separated visually) */}
      <Section index={7} title="AI Understanding" empty={!hasAi}>
        <div className="space-y-2 rounded-control border border-[var(--prov-ai)]/30 bg-[var(--prov-ai-bg)] p-3">
          <AiStatusBanner mode={finding.narrative_mode ?? 'ai_generated'} />
          <p className="text-[13px] text-ink-primary">
            {finding.ai_understanding ?? finding.reasoning}
          </p>
          {finding.agent_id ? (
            <div className="font-mono text-[11px] text-ink-muted">Agent: {finding.agent_id}</div>
          ) : null}
        </div>
      </Section>

      {/* 08. Root Cause & Causal Chain */}
      <Section index={8} title="Root Cause & Causal Chain" empty={!hasRootCause}>
        <div className="space-y-1.5">
          {finding.root_cause ? <p className="text-ink-primary">{finding.root_cause}</p> : null}
          {finding.mechanism ? <p className="text-[12px]">Mechanism: {finding.mechanism}</p> : null}
          {finding.diagnostic_gap ? (
            <p className="text-[12px] text-ink-muted">Diagnostic gap: {finding.diagnostic_gap}</p>
          ) : null}
        </div>
      </Section>

      {/* 09. Business Impact */}
      <Section index={9} title="Business Impact" empty={!hasImpact}>
        <div className="space-y-1.5">
          {finding.why_it_matters ? <p className="text-ink-primary">{finding.why_it_matters}</p> : null}
          {finding.risk_of_inaction ? (
            <p className="text-[12px]">Risk of inaction: {finding.risk_of_inaction}</p>
          ) : null}
          {finding.outcome_metric ? (
            <p className="font-mono text-[11px] text-ink-muted">Outcome metric: {finding.outcome_metric}</p>
          ) : null}
        </div>
      </Section>

      {/* 10. Recommendation */}
      <Section index={10} title="Recommendation" empty={!hasRec}>
        <div className="space-y-2">
          <ProvenanceBadge epistemicClass="RECOMMENDATION" />
          {finding.recommended_solution ? (
            <p className="text-ink-primary">{finding.recommended_solution}</p>
          ) : null}
          {finding.implementation_steps?.length ? (
            <ol className="list-decimal space-y-1 pl-5 text-[12px]">
              {finding.implementation_steps.map((s, idx) => (
                <li key={idx}>{s}</li>
              ))}
            </ol>
          ) : null}
        </div>
      </Section>

      {/* 11. Code Patch */}
      <Section index={11} title="Code Patch" empty={!hasPatch}>
        <pre className="overflow-x-auto rounded bg-elevated p-3 font-mono text-[11px] text-ink-primary">
          {finding.code_patch}
        </pre>
      </Section>

      {/* 12. Acceptance & Verification */}
      <Section index={12} title="Acceptance & Verification" empty={!hasAcceptance && !fid}>
        <div className="space-y-2">
          {finding.acceptance_criteria || finding.validation_criteria ? (
            <p>{finding.acceptance_criteria ?? finding.validation_criteria}</p>
          ) : null}
          {fid ? (
            <button
              type="button"
              disabled={retestMutation.isPending}
              onClick={() => retestMutation.mutate()}
              className="inline-flex items-center gap-1.5 rounded-control border border-line-subtle bg-elevated px-3 py-1.5 text-[12px] font-medium text-ink-primary hover:border-accent"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              {retestMutation.isPending ? 'Retesting…' : 'Trigger Retest'}
            </button>
          ) : null}
          {retestMutation.error ? <ErrorState error={retestMutation.error} /> : null}
        </div>
      </Section>

      {/* 13. Limitations */}
      <Section index={13} title="Limitations" empty={!hasLimitations}>
        <p>{finding.limitations ?? finding.data_limitations}</p>
      </Section>

      {/* 14. Workflow */}
      <Section index={14} title="Workflow & Ownership" empty={!fid}>
        <div className="flex flex-wrap items-center gap-2">
          <input
            value={assigneeInput}
            onChange={(e) => setAssigneeInput(e.target.value)}
            placeholder="Assignee user ID or email"
            className="min-w-[200px] flex-1 rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 text-[12px]"
          />
          <button
            type="button"
            disabled={assignMutation.isPending || !assigneeInput.trim()}
            onClick={() => assignMutation.mutate()}
            className="rounded-control bg-accent px-3 py-1.5 text-[12px] font-medium text-white hover:bg-accent-hover disabled:opacity-50"
          >
            {assignMutation.isPending ? 'Assigning…' : 'Assign'}
          </button>
        </div>
        {assignMutation.error ? <div className="mt-2"><ErrorState error={assignMutation.error} /></div> : null}
      </Section>

      {/* 15. Raw JSON (L3) */}
      <Section index={15} title="Raw JSON (L3)" empty={false}>
        <div className="mb-2 flex items-center gap-2">
          <button
            type="button"
            onClick={() => void handleCopyJson()}
            className="inline-flex items-center gap-1 rounded border border-line-subtle bg-elevated px-2.5 py-1 text-[11px] font-medium text-ink-primary"
          >
            <Copy className="h-3 w-3" />
            {copiedJson ? 'Copied' : 'Copy JSON'}
          </button>
          <button
            type="button"
            onClick={handleDownloadJson}
            className="inline-flex items-center gap-1 rounded border border-line-subtle bg-elevated px-2.5 py-1 text-[11px] font-medium text-ink-primary"
          >
            <Download className="h-3 w-3" />
            Download
          </button>
        </div>
        <pre className="max-h-72 overflow-auto rounded bg-elevated p-3 font-mono text-[11px] text-ink-primary">
          {rawJson}
        </pre>
      </Section>
    </div>
  );
}

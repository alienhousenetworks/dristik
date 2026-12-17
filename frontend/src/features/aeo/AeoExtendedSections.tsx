import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { api, API_BASE } from '@/api/client';
import { NotMeasured } from '@/components/trust/NotMeasured';
import { SeverityBadge } from '@/components/trust/SeverityBadge';
import type { ForensicFinding } from '@/components/drawers/FindingDetailContent';
import { DataTableCard, KpiGrid, normalizeSeverity } from '@/features/seo/SeoSectionLayout';
import { AeoSectionFrame } from './AeoCoreSections';
import type { AeoSectionMeta } from './aeoSections';
import type {
  AeoAnalyticsPayload,
  AeoHistoryPayload,
  AeoIntelligencePayload,
  AeoRemediationProposal,
  AeoRemediationsPayload,
  AeoReportPayload,
} from './aeoTypes';

export interface AeoExtendedProps {
  section: AeoSectionMeta;
  engineMode: 'Core' | 'AEO Enterprise';
  auditId: string | null;
  report: AeoReportPayload | undefined;
  analytics: AeoAnalyticsPayload | undefined;
  intelligence: AeoIntelligencePayload | undefined;
  history: AeoHistoryPayload | undefined;
  remediations?: AeoRemediationsPayload | undefined;
  findings: ForensicFinding[];
  onSelectFinding: (f: ForensicFinding) => void;
  onNavigate: (path: string) => void;
  onSelectAudit: (auditId: string) => void;
}

function fmtNum(v: number | null | undefined, suffix = ''): string {
  return typeof v === 'number' ? `${Math.round(v)}${suffix}` : '—';
}

export function AeoExtendedSections(props: AeoExtendedProps) {
  const {
    section,
    engineMode,
    auditId,
    report,
    analytics,
    intelligence,
    history,
    remediations,
    findings,
    onSelectFinding,
    onNavigate,
    onSelectAudit,
  } = props;

  const queryClient = useQueryClient();
  const [queueError, setQueueError] = useState<string | null>(null);

  const invalidateRemediations = () => {
    setQueueError(null);
    void queryClient.invalidateQueries({ queryKey: ['aeo', 'remediations', auditId] });
  };

  const approveMutation = useMutation({
    mutationFn: (proposalId: string) =>
      api.post(`/reports/${auditId}/aeo-remediations/${encodeURIComponent(proposalId)}/approve`, {}),
    onSuccess: invalidateRemediations,
    onError: (err: unknown) => setQueueError(err instanceof Error ? err.message : 'Failed to approve proposal.'),
  });

  const executeMutation = useMutation({
    mutationFn: (p: AeoRemediationProposal) =>
      api.post(`/reports/${auditId}/aeo-remediations/${encodeURIComponent(p.proposal_id)}/execute`, {
        current_content_hash: p.original_content_hash,
        adapter: 'DOWNLOADABLE_PATCH',
      }),
    onSuccess: invalidateRemediations,
    onError: (err: unknown) => setQueueError(err instanceof Error ? err.message : 'Failed to execute proposal.'),
  });

  const verifyMutation = useMutation({
    mutationFn: (proposalId: string) =>
      api.post(`/reports/${auditId}/aeo-remediations/${encodeURIComponent(proposalId)}/verify`, {
        verified: true,
        verification_note: 'Verified from AEO Remediation Queue',
      }),
    onSuccess: invalidateRemediations,
    onError: (err: unknown) => setQueueError(err instanceof Error ? err.message : 'Failed to verify proposal.'),
  });

  const busy = approveMutation.isPending || executeMutation.isPending || verifyMutation.isPending;

  // 09. Structured Data
  if (section.id === 'structured-data') {
    const schema = report?.schema_validation;
    return (
      <AeoSectionFrame section={section} engineMode={engineMode}>
        <KpiGrid
          stats={[
            { label: 'Schema Validity Score', value: fmtNum(analytics?.pillar_b_technical_eligibility?.structured_data_validity_score) },
            { label: 'Pages With Schema', value: schema?.total_pages_with_schema },
            { label: 'JSON-LD / Microdata', value: `${schema?.json_ld_blocks ?? 0} / ${schema?.microdata_blocks ?? 0}` },
            { label: 'Errors / Warnings', value: `${schema?.entities_with_errors_count ?? 0} / ${schema?.entities_with_warnings_count ?? 0}` },
          ]}
        />
        {schema?.detected_types?.length ? (
          <div className="flex flex-wrap gap-1.5">
            {schema.detected_types.map((t) => (
              <span
                key={t}
                className="rounded-control border border-line-subtle bg-surface px-2 py-0.5 font-mono text-[11px] text-ink-secondary"
              >
                {t}
              </span>
            ))}
          </div>
        ) : null}
        <DataTableCard
          title="JSON-LD & Schema Validation Issues"
          count={schema?.issues?.length ?? 0}
          columns={['URL', 'Schema Type', 'Field', 'Severity', 'Message']}
          rows={(schema?.issues ?? []).slice(0, 30).map((iss) => [
            <span key="u" className="font-mono text-[11px] break-all">{iss.url}</span>,
            <span key="t" className="font-mono text-[11px]">{iss.schema_type}</span>,
            <span key="f" className="font-mono text-[11px]">{iss.field}</span>,
            <SeverityBadge key="s" severity={normalizeSeverity(iss.severity)} />,
            <span key="m" className="text-ink-secondary">{iss.message}</span>,
          ])}
          emptyTitle="No structured data errors detected"
          emptyDescription="Detected JSON-LD and Microdata blocks passed syntax and property checks."
        />
      </AeoSectionFrame>
    );
  }

  // 10. Extractability
  if (section.id === 'extractability') {
    const reports = intelligence?.passage_extractability ?? [];
    const allPassages = reports.flatMap((r) => r.passages ?? []);
    const directCount = reports.reduce((acc, r) => acc + (r.direct_answer_passages_count ?? 0), 0);
    const pages = report?.crawl_manifest?.pages ?? [];
    const renderDiscrepancies = pages.filter((p) => Boolean(p.rendering_discrepancy)).length;

    return (
      <AeoSectionFrame section={section} engineMode={engineMode}>
        <KpiGrid
          stats={[
            { label: 'Avg Extractability', value: fmtNum(intelligence?.summary?.avg_passage_extractability_score) },
            { label: 'Passages Analyzed', value: allPassages.length },
            { label: 'Grade-A Direct Passages', value: directCount },
            { label: 'DOM Render Discrepancies', value: renderDiscrepancies },
          ]}
        />
        <DataTableCard
          title="Passage-Level Extractability Evidence"
          count={allPassages.length}
          columns={['Heading / URL', 'Grade', 'Words', 'Factual Density', 'Self-Contained', 'Hash']}
          rows={allPassages.slice(0, 35).map((p) => [
            <div key="h" className="space-y-0.5">
              <div className="font-medium">{p.heading_context || 'General Passage'}</div>
              <div className="font-mono text-[11px] break-all text-ink-muted">{p.url}</div>
            </div>,
            <span key="g" className="font-mono text-[11px]">{p.extractability_grade}</span>,
            <span key="w" className="font-mono tabular-nums">{p.word_count}</span>,
            <span key="fd" className="font-mono tabular-nums">{Math.round(p.factual_density_pct)}%</span>,
            <span key="sc">{p.is_self_contained ? 'Yes' : 'No'}</span>,
            <span key="ha" className="font-mono text-[11px] text-ink-muted">{p.content_hash}</span>,
          ])}
          emptyTitle="No extractable passages analyzed"
          emptyDescription="Passage extractability runs on crawled page HTML once pages are fetched."
        />
      </AeoSectionFrame>
    );
  }

  // 11. Search Intent
  if (section.id === 'search-intent') {
    const questions = intelligence?.question_universe?.questions ?? [];
    const intentCounts: Record<string, number> = {};
    for (const q of questions) {
      intentCounts[q.intent] = (intentCounts[q.intent] ?? 0) + 1;
    }
    const taPages = report?.topical_authority?.pages ?? [];
    const mismatches = taPages.filter((p) => p.intent_mismatch);

    return (
      <AeoSectionFrame section={section} engineMode={engineMode}>
        <KpiGrid
          stats={[
            { label: 'Informational', value: intentCounts.INFORMATIONAL ?? 0 },
            { label: 'Commercial', value: intentCounts.COMMERCIAL ?? 0 },
            { label: 'Transactional', value: intentCounts.TRANSACTIONAL ?? 0 },
            { label: 'Intent Mismatches', value: mismatches.length },
          ]}
        />
        <DataTableCard
          title="Question Search Intent & Funnel Stage"
          count={questions.length}
          columns={['Question', 'Intent', 'Funnel Stage', 'Importance', 'Topic Cluster']}
          rows={questions.slice(0, 35).map((q) => [
            <span key="q" className="font-medium">{q.question_text}</span>,
            <span key="i" className="font-mono text-[11px]">{q.intent}</span>,
            <span key="f" className="font-mono text-[11px] text-ink-secondary">{q.funnel_stage}</span>,
            <span key="b" className="font-mono text-[11px]">{q.business_importance}</span>,
            <span key="t" className="text-ink-secondary">{q.topic_cluster}</span>,
          ])}
          emptyTitle="No search intent classifications"
          emptyDescription="Run an AEO audit to classify questions by search intent and funnel stage."
        />
      </AeoSectionFrame>
    );
  }

  // 12. Topic & Entity Coverage
  if (section.id === 'entities') {
    const ta = report?.topical_authority;
    const questions = intelligence?.question_universe?.questions ?? [];
    const clusterCounts = new Map<string, { count: number; entities: Set<string> }>();
    for (const q of questions) {
      const entry = clusterCounts.get(q.topic_cluster) ?? { count: 0, entities: new Set<string>() };
      entry.count += 1;
      if (q.entity_name) entry.entities.add(q.entity_name);
      clusterCounts.set(q.topic_cluster, entry);
    }

    return (
      <AeoSectionFrame section={section} engineMode={engineMode}>
        <KpiGrid
          stats={[
            { label: 'Topical Coverage', value: fmtNum(ta?.topical_coverage_score) },
            { label: 'Topic Clusters', value: clusterCounts.size },
            { label: 'Resolved Entity', value: report?.resolved_entity?.canonical_name || '—' },
            { label: 'Unbacked Claims', value: ta?.unbacked_claims_total ?? 0 },
          ]}
        />
        <DataTableCard
          title="Topic Clusters & Named Entities"
          count={clusterCounts.size}
          columns={['Topic Cluster', 'Questions Mapped', 'Entities Referenced']}
          rows={Array.from(clusterCounts.entries()).map(([cluster, info]) => [
            <span key="c" className="font-medium">{cluster}</span>,
            <span key="n" className="font-mono tabular-nums">{info.count}</span>,
            <span key="e" className="text-ink-secondary">
              {info.entities.size > 0 ? Array.from(info.entities).join(', ') : '—'}
            </span>,
          ])}
          emptyTitle="No topic clusters mapped"
          emptyDescription="Topic and entity coverage appears once the question universe and topical authority analyzers run."
        />
      </AeoSectionFrame>
    );
  }

  // 13. Competitor Answers
  if (section.id === 'competitors') {
    const bakeoff = report?.competitor_bakeoff;
    const evals = bakeoff?.evaluations ?? [];

    return (
      <AeoSectionFrame section={section} engineMode={engineMode}>
        <KpiGrid
          stats={[
            { label: 'Competitor Domain', value: bakeoff?.competitor_domain || '—' },
            { label: 'Target Wins', value: bakeoff?.target_wins ?? 0 },
            { label: 'Competitor Wins', value: bakeoff?.competitor_wins ?? 0 },
            { label: 'Ties', value: bakeoff?.ties ?? 0 },
          ]}
        />
        {!bakeoff || evals.length === 0 ? (
          <NotMeasured
            status="NOT_CONFIGURED"
            reason="No competitor answer bakeoff was executed for this audit. Configure competitors to compare side-by-side answer coverage on the same question set."
            actionLabel="Open Competitor Workspace"
            onAction={() => onNavigate('/competitors')}
          />
        ) : (
          <DataTableCard
            title={`Competitor Answer Comparison vs ${bakeoff.competitor_domain}`}
            count={evals.length}
            columns={['Question', 'Target Status', 'Competitor Status', 'Winner', 'Answerability Gap']}
            rows={evals.map((e) => [
              <span key="q" className="font-medium">{e.question_title}</span>,
              <span key="t" className="font-mono text-[11px]">{e.target_status}</span>,
              <span key="c" className="font-mono text-[11px]">{e.competitor_status}</span>,
              <span key="w" className="font-mono text-[11px] uppercase">{e.winner}</span>,
              <span key="g" className="text-ink-secondary">
                {e.answerability_gap || e.reason_competitor_won || e.commercial_takeaway || '—'}
              </span>,
            ])}
            emptyTitle="No competitor comparisons"
            emptyDescription="No side-by-side question evaluations were recorded."
          />
        )}
      </AeoSectionFrame>
    );
  }

  // 14. Recommendations
  if (section.id === 'recommendations') {
    const graphRecs = intelligence?.question_page_graph?.remediation_recommendations ?? [];
    const proposals = ((intelligence as Record<string, unknown> | undefined)?.remediation_plan as {
      proposals?: Array<{
        question_id?: string;
        question_text?: string;
        target_url?: string;
        grounding_status?: string;
        deployable?: boolean;
        proposed_html_block?: string;
        proposed_faq_jsonld?: Record<string, unknown> | string | null;
      }>;
    } | undefined)?.proposals ?? [];
    const compRecs = (intelligence?.answer_completeness ?? [])
      .filter((c) => Boolean(c.remediation_note))
      .map((c) => ({
        title: c.question_text,
        page: c.target_url,
        guidance: c.remediation_note ?? '',
      }));
    const sandboxRecs = (report?.dynamic_sandbox_evaluations ?? [])
      .filter((s) => Boolean(s.section_update_recommendation))
      .map((s) => ({
        title: s.generated_question,
        page: s.target_update_page || s.source_url || '—',
        guidance: s.section_update_recommendation ?? '',
      }));
    const queueProposals = remediations?.proposals ?? [];

    return (
      <AeoSectionFrame section={section} engineMode={engineMode}>
        <KpiGrid
          stats={[
            { label: 'Remediation Queue', value: queueProposals.length },
            { label: 'Deployable Patches', value: proposals.filter((p) => p.deployable).length },
            { label: 'AEO Findings', value: findings.length },
            { label: 'Answer Fixes', value: compRecs.length },
          ]}
        />
        {queueError ? (
          <div className="rounded-control border border-red-500/30 bg-red-500/10 px-3 py-2 text-[12px] text-red-400">
            {queueError}
          </div>
        ) : null}
        <DataTableCard
          title="AEO Remediation Approval & Execution Queue"
          count={queueProposals.length}
          columns={['Proposal / Target', 'Type', 'Approval', 'Execution', 'Actions']}
          rows={queueProposals.map((p) => {
            const label =
              String(p.proposed_content?.question_text || p.finding_id || p.proposal_id);
            const canApprove = p.approval_status !== 'APPROVED';
            const canExecute = p.approval_status === 'APPROVED' && p.execution_status === 'READY_TO_EXECUTE';
            const canVerify = p.execution_status === 'EXECUTED';
            return [
              <div key="t" className="space-y-0.5">
                <div className="font-medium">{label}</div>
                <div className="font-mono text-[11px] break-all text-ink-muted">{p.target_url || 'Sitewide'}</div>
              </div>,
              <span key="rt" className="font-mono text-[11px]">{p.remediation_type}</span>,
              <span key="as" className="font-mono text-[11px]">{p.approval_status}</span>,
              <span key="es" className="font-mono text-[11px]">{p.execution_status}</span>,
              <div key="act" className="flex flex-wrap items-center gap-1.5">
                {canApprove ? (
                  <button
                    type="button"
                    disabled={busy || !auditId}
                    onClick={() => approveMutation.mutate(p.proposal_id)}
                    className="rounded-control border border-line-subtle px-2 py-1 text-[11px] font-medium text-accent hover:bg-accent-soft disabled:opacity-40"
                  >
                    Approve
                  </button>
                ) : null}
                {canExecute ? (
                  <button
                    type="button"
                    disabled={busy || !auditId}
                    onClick={() => executeMutation.mutate(p)}
                    className="rounded-control border border-line-subtle px-2 py-1 text-[11px] font-medium text-accent hover:bg-accent-soft disabled:opacity-40"
                  >
                    Execute
                  </button>
                ) : null}
                {canVerify ? (
                  <button
                    type="button"
                    disabled={busy || !auditId}
                    onClick={() => verifyMutation.mutate(p.proposal_id)}
                    className="rounded-control border border-line-subtle px-2 py-1 text-[11px] font-medium text-accent hover:bg-accent-soft disabled:opacity-40"
                  >
                    Verify
                  </button>
                ) : null}
                {!canApprove && !canExecute && !canVerify ? (
                  <span className="font-mono text-[11px] text-ink-muted">Complete</span>
                ) : null}
              </div>,
            ];
          })}
          emptyTitle="No queued remediation proposals"
          emptyDescription="Proposals from the AEO remediation plan are auto-materialized here for approval, execution, and verification."
        />
        {proposals.length > 0 && (
          <DataTableCard
            title="Actionable HTML & FAQPage JSON-LD Remediation Patches"
            count={proposals.length}
            columns={['Question', 'Target Page', 'Grounding', 'Deployable Patch']}
            rows={proposals.slice(0, 15).map((p, idx) => {
              const jsonLdStr = p.proposed_faq_jsonld
                ? typeof p.proposed_faq_jsonld === 'string'
                  ? p.proposed_faq_jsonld
                  : JSON.stringify(p.proposed_faq_jsonld, null, 2)
                : '';
              const patchBundle = [p.proposed_html_block || '', jsonLdStr].filter(Boolean).join('\n\n');
              return [
                <span key={`q-${idx}`} className="font-medium">{p.question_text || p.question_id || 'Question'}</span>,
                <span key={`u-${idx}`} className="font-mono text-[11px] break-all text-ink-secondary">{p.target_url || 'Sitewide'}</span>,
                <span key={`g-${idx}`} className="font-mono text-[11px]">{p.grounding_status || (p.deployable ? 'GROUNDED' : 'NEEDS_FACTS')}</span>,
                <div key={`a-${idx}`} className="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={!patchBundle}
                    onClick={() => {
                      if (patchBundle && typeof navigator !== 'undefined' && navigator.clipboard) {
                        void navigator.clipboard.writeText(patchBundle);
                      }
                    }}
                    className="rounded-control border border-line-subtle px-2 py-1 text-[11px] font-medium text-accent hover:bg-accent-soft disabled:opacity-40"
                  >
                    {p.deployable ? 'Copy HTML + JSON-LD' : 'Copy Fact Brief'}
                  </button>
                </div>,
              ];
            })}
            emptyTitle="No remediation patches"
            emptyDescription="Grounded HTML and JSON-LD patches appear here when unanswered questions are detected."
          />
        )}
        <DataTableCard
          title="Prioritized AEO Remediation Actions"
          count={findings.length + compRecs.length + sandboxRecs.length + graphRecs.length}
          columns={['Issue / Question', 'Affected Page', 'Implementation Guidance', 'Action']}
          rows={[
            ...findings.slice(0, 20).map((f) => [
              <span key="t" className="font-medium">{f.title}</span>,
              <span key="p" className="font-mono text-[11px] text-ink-secondary">
                {f.category || f.pillar || 'AEO'}
              </span>,
              <span key="g" className="text-ink-secondary">
                {typeof f.recommendation === 'string' ? f.recommendation : 'Inspect finding evidence'}
              </span>,
              <button
                key="a"
                type="button"
                onClick={() => onSelectFinding(f)}
                className="text-[12px] font-medium text-accent hover:underline"
              >
                Inspect →
              </button>,
            ]),
            ...compRecs.slice(0, 15).map((r) => [
              <span key="t" className="font-medium">{r.title}</span>,
              <span key="p" className="font-mono text-[11px] break-all text-ink-secondary">{r.page}</span>,
              <span key="g" className="text-ink-secondary">{r.guidance}</span>,
              <span key="a" className="font-mono text-[11px] text-ink-muted">Completeness</span>,
            ]),
            ...sandboxRecs.slice(0, 15).map((r) => [
              <span key="t" className="font-medium">{r.title}</span>,
              <span key="p" className="font-mono text-[11px] break-all text-ink-secondary">{r.page}</span>,
              <span key="g" className="text-ink-secondary">{r.guidance}</span>,
              <span key="a" className="font-mono text-[11px] text-ink-muted">Section Update</span>,
            ]),
            ...graphRecs.slice(0, 10).map((text) => [
              <span key="t" className="font-medium">Question-Page Graph Action</span>,
              <span key="p" className="font-mono text-[11px] text-ink-muted">Sitewide</span>,
              <span key="g" className="text-ink-secondary">{text}</span>,
              <span key="a" className="font-mono text-[11px] text-ink-muted">Graph</span>,
            ]),
          ]}
          emptyTitle="No AEO recommendations generated"
          emptyDescription="Prioritized remediation guidance appears once AEO findings or answer gaps are detected."
        />
      </AeoSectionFrame>
    );
  }

  // 15. Audit History
  if (section.id === 'history') {
    const snapshots = history?.history ?? [];
    return (
      <AeoSectionFrame section={section} engineMode={engineMode}>
        <KpiGrid
          stats={[
            { label: 'Domain', value: history?.domain || report?.domain || '—' },
            { label: 'Persisted Snapshots', value: history?.total_snapshots ?? snapshots.length },
            { label: 'Latest Formula', value: snapshots[snapshots.length - 1]?.formula_version || 'aeo-four-pillars-v1' },
            { label: 'History Status', value: snapshots.length >= 2 ? 'Trend Ready' : 'Baseline Only' },
          ]}
        />
        {snapshots.length < 2 ? (
          <NotMeasured
            status="INSUFFICIENT_DATA"
            reason={
              history?.policy ||
              'At least two completed audits with persisted AEO scorecards are required to compare historical score changes.'
            }
          />
        ) : null}
        <DataTableCard
          title="Historical AEO Pillar Scorecards"
          count={snapshots.length}
          columns={['Analysis ID', 'Captured At', 'Formula', 'Content Readiness', 'Tech Eligibility', 'Action']}
          rows={snapshots.map((s) => [
            <span key="id" className="font-mono text-[11px]">{s.analysis_id}</span>,
            <span key="at" className="font-mono text-[11px] text-ink-secondary">
              {new Date(s.captured_at).toLocaleString()}
            </span>,
            <span key="fv" className="font-mono text-[11px]">{s.formula_version}</span>,
            <span key="pa" className="font-mono font-semibold tabular-nums">
              {fmtNum(s.scorecard?.pillar_a_content_readiness?.composite_readiness_score)}
            </span>,
            <span key="pb" className="font-mono font-semibold tabular-nums">
              {fmtNum(s.scorecard?.pillar_b_technical_eligibility?.composite_eligibility_score)}
            </span>,
            <button
              key="act"
              type="button"
              onClick={() => onSelectAudit(s.analysis_id)}
              className="text-[12px] font-medium text-accent hover:underline"
            >
              Load Audit →
            </button>,
          ])}
          emptyTitle="No historical AEO snapshots"
          emptyDescription="Completed audits with persisted AEO scorecards appear here chronologically."
        />
      </AeoSectionFrame>
    );
  }

  // Exports (all 8 real deliverables from dirstik/backend/app/aeo/router.py)
  const deliverables = auditId
    ? [
        {
          name: 'AEO Master Audit Report (HTML)',
          format: 'HTML',
          description: 'Standalone responsive 55-section AEO Master Audit Report.',
          href: `${API_BASE}/reports/${auditId}/aeo-report?format=html`,
        },
        {
          name: 'AEO Master Audit Report (JSON)',
          format: 'JSON',
          description: 'Structured 55-section machine-readable AEO JSON payload.',
          href: `${API_BASE}/reports/${auditId}/aeo-report?format=json`,
        },
        {
          name: 'AEO Certified Audit Book (PDF)',
          format: 'PDF',
          description: 'Printable adaptive PDF AEO audit book.',
          href: `${API_BASE}/reports/${auditId}/aeo-report?format=pdf`,
        },
        {
          name: 'AEO Remediation Tracker',
          format: 'CSV',
          description: 'Prioritized AEO remediation tasks, owners, and acceptance checks.',
          href: `${API_BASE}/reports/${auditId}/export/aeo-remediation-tracker.csv`,
        },
        {
          name: 'AEO Question Dataset',
          format: 'CSV',
          description: 'Complete question inventory, intent classifications, and page mappings.',
          href: `${API_BASE}/reports/${auditId}/export/aeo-question-dataset.csv`,
        },
        {
          name: 'AEO Live Benchmark Export',
          format: 'CSV',
          description: 'Structured benchmark comparison rows where observed tests exist.',
          href: `${API_BASE}/reports/${auditId}/export/aeo-live-benchmark.csv`,
        },
        {
          name: 'AEO Brand Facts Ledger',
          format: 'CSV',
          description: 'Verified brand facts and entity attributes extracted from the crawl.',
          href: `${API_BASE}/reports/${auditId}/export/aeo-brand-facts.csv`,
        },
        {
          name: 'AEO Evidence Ledger',
          format: 'CSV',
          description: 'Evidence-backed audit trail with hashes, URLs, and observation timestamps.',
          href: `${API_BASE}/reports/${auditId}/export/aeo-evidence-ledger.csv`,
        },
      ]
    : [];

  return (
    <AeoSectionFrame section={section} engineMode={engineMode}>
      <DataTableCard
        title="Certified AEO Reports & CSV Deliverables"
        count={deliverables.length}
        columns={['Deliverable', 'Format', 'Description', 'Download']}
        rows={deliverables.map((d) => [
          <span key="n" className="font-medium">{d.name}</span>,
          <span key="f" className="font-mono text-[11px]">{d.format}</span>,
          <span key="d" className="text-ink-secondary">{d.description}</span>,
          <a
            key="a"
            href={d.href}
            target="_blank"
            rel="noreferrer"
            className="text-[12px] font-medium text-accent hover:underline"
          >
            Download →
          </a>,
        ])}
        emptyTitle="Select an audit to export AEO deliverables"
        emptyDescription="Reports and CSV exports are generated from completed audit runs."
      />
    </AeoSectionFrame>
  );
}

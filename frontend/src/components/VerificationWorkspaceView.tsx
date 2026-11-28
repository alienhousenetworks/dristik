import React from 'react';
import { ExecutiveReport } from '../types';
import { VerificationProofCard } from './VerificationProofCard';
import { RegressionDetectionView } from './RegressionDetectionView';
import { ComparativeEvidenceMatrix } from './ComparativeEvidenceMatrix';
import { Badge, MetricGroup, Section, StatusIndicator, Timeline, TimelineEntry } from './ui';

interface VerificationWorkspaceViewProps {
  report: ExecutiveReport;
  analysisId?: string;
}

export function VerificationWorkspaceView({ report }: VerificationWorkspaceViewProps) {
  const allFindings = report.findings || [];
  const verifiedFindings = allFindings.filter(
    (f) => f.remediation_verification || f.verification_status === 'VERIFIED' || f.resolution_status === 'VERIFIED_FIXED'
  );
  const resolvedCount = allFindings.filter((f) => f.resolution_status === 'RESOLVED' || f.resolution_status === 'VERIFIED_FIXED').length;
  const openCount = allFindings.length - resolvedCount;
  const reg = report.regression_report as any;

  const timelineEntries: TimelineEntry[] = [
    {
      id: report.analysis_id || 'current',
      date: report.generated_at ? new Date(report.generated_at).toLocaleDateString() : 'Current run',
      title: `Audit snapshot — ${report.domain}`,
      subtitle: `${allFindings.length} findings evaluated · ${verifiedFindings.length} verified proofs recorded`,
      score: report.scores?.overall_score ?? null,
      delta: typeof reg?.score_delta === 'number' ? reg.score_delta : null,
      tone: 'completed',
      meta: <Badge tone="pine">Latest audit</Badge>,
    },
    ...(reg?.previous_audit_id
      ? [
          {
            id: String(reg.previous_audit_id),
            date: reg.previous_audit_date ? new Date(reg.previous_audit_date).toLocaleDateString() : 'Previous run',
            title: `Baseline audit — ${report.domain}`,
            subtitle: 'Prior snapshot used for regression & improvement comparison',
            score: typeof reg.previous_score === 'number' ? reg.previous_score : null,
            tone: 'neutral' as const,
            meta: <Badge tone="neutral">Baseline</Badge>,
          },
        ]
      : []),
  ];

  return (
    <div className="space-y-7">
      {/* Header */}
      <section className="rounded-lg border border-line bg-paper-50 overflow-hidden">
        <div className="p-5 border-b border-line flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-1 max-w-3xl">
            <div className="flex items-center gap-2.5">
              <span className="text-xs font-medium text-pine">Diagnostics &amp; Operations / Verification</span>
              <StatusIndicator tone="verified" label="Deterministic re-crawl verification" />
            </div>
            <h1 className="text-2xl font-semibold text-ink tracking-tight">History, Verification &amp; Regression</h1>
            <p className="text-[13px] text-ink-500 leading-relaxed">
              Re-check affected pages, compare before and after evidence against prior audits, and record verified improvements. A generated patch is never proof that a change shipped or passed.
            </p>
          </div>
        </div>

        <MetricGroup
          className="border-0 rounded-none"
          columns={4}
          items={[
            { label: 'Total findings tracked', value: allFindings.length },
            { label: 'Verified proofs', value: verifiedFindings.length, tone: verifiedFindings.length > 0 ? 'good' : 'default' },
            { label: 'Resolved items', value: resolvedCount, tone: resolvedCount > 0 ? 'good' : 'default' },
            { label: 'Open / persistent', value: openCount, tone: openCount > 0 ? 'warn' : 'good' },
          ]}
        />
      </section>

      {/* Audit Comparison Timeline */}
      <Section
        title="Audit Comparison Timeline"
        description="Chronological audit snapshots for regression and verified improvement tracking."
      >
        <Timeline items={timelineEntries} />
      </Section>

      {/* Verification Pipeline Stages */}
      <Section
        title="Verification Lifecycle"
        description="Fixed is never Verified until automated re-crawl evidence confirms the defect is resolved."
      >
        <div className="rounded-lg border border-line bg-paper-50 grid grid-cols-1 sm:grid-cols-5 divide-y sm:divide-y-0 sm:divide-x divide-line overflow-hidden">
          {[
            { step: '01', title: 'Fix', desc: 'Apply the proposed patch or config change' },
            { step: '02', title: 'Recheck page', desc: 'Fetch the live affected URL again' },
            { step: '03', title: 'Test', desc: 'Re-run the deterministic rule check' },
            { step: '04', title: 'Compare', desc: 'Diff before and after DOM evidence' },
            { step: '05', title: 'Record', desc: 'Seal the verification outcome' },
          ].map((s) => (
            <div key={s.step} className="p-4 space-y-1">
              <div className="flex items-center gap-2">
                <span className="font-mono text-xs text-pine font-semibold">{s.step}</span>
                <span className="text-[13px] font-semibold text-ink">{s.title}</span>
              </div>
              <p className="text-xs text-ink-500 leading-snug">{s.desc}</p>
            </div>
          ))}
        </div>
      </Section>

      {/* Regression Detection */}
      {report.regression_report && <RegressionDetectionView report={report} />}

      {/* Comparative Benchmark */}
      <ComparativeEvidenceMatrix
        targetDomain={report.domain}
        manifest={report.crawl_manifest}
        pages={report.crawl_manifest?.pages}
        report={report}
      />

      {/* Certified Verification Proofs */}
      {verifiedFindings.length > 0 && (
        <Section title={`Certified Verification Proofs (${verifiedFindings.length})`}>
          <div className="space-y-4">
            {verifiedFindings.slice(0, 5).map((f) => (
              <VerificationProofCard key={f.finding_id} finding={f} />
            ))}
          </div>
        </Section>
      )}
    </div>
  );
}

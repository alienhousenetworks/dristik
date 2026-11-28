import React, { useState } from 'react';
import { ExecutiveReport } from '../types';
import { categoryLabel, display, humanize } from '../lib/format';
import { alignDisplayedStory, buildDisplayedScore } from '../lib/displayedAuditScore';
import { ReQueryDiffView } from './ReQueryDiffView';
import { OutcomeTrackingView } from './OutcomeTrackingView';
import { CommercialBakeoffView } from './CommercialBakeoffView';
import { DeveloperPatchPackModal } from './DeveloperPatchPackModal';
import { CharacterSafeCopyWidget } from './CharacterSafeCopyWidget';
import { WhatsAppShareButton } from './WhatsAppShareButton';
import { GstInvoiceModal } from './GstInvoiceModal';
import { ScoringRubricModal } from './ScoringRubricModal';
import { CalibrationLeaders } from './CalibrationAxes';
import { SectionExportButtons } from './ui/SectionExportButtons';
import { Badge, Button, MetricGroup, ScoreDisplay, Section, StatusIndicator } from './ui';
import { BookOpen, Download, Presentation, Code2, ShieldCheck, AlertTriangle } from 'lucide-react';

interface ReportProps {
  report: ExecutiveReport;
  printable?: boolean;
  onPreviewDeck?: () => void;
  onExportPdf?: () => void;
}

export function Report({
  report,
  printable = false,
  onPreviewDeck,
}: ReportProps) {
  const [isPatchModalOpen, setIsPatchModalOpen] = useState(false);
  const [isGstModalOpen, setIsGstModalOpen] = useState(false);
  const [showRubricModal, setShowRubricModal] = useState(false);
  const profile = report.business_profile;
  const honest = report.honest_scores;
  const commEvals = report.commercial_evaluations || [];
  const targetAnalysisId = report.analysis_id || report.report_id;

  const humanScore = honest?.human_score ?? null;
  const googleScore = honest?.google_score ?? null;
  const aiScore =
    honest?.ai_visibility_status === 'MEASURED'
      ? (honest?.ai_visibility_score ?? honest?.ai_citation_score ?? null)
      : null;
  const scoreBand = honest?.score_band ?? 'Pending Verification';
  const evidenceRefs = honest?.evidence_refs || report.findings.slice(0, 6).flatMap((f) => f.evidence_refs || []);
  const uniqueEvRefs = Array.from(new Set(evidenceRefs)).slice(0, 8);
  const integrityGate = (report.quality_gate_results?.final_report_integrity ?? null) as {
    status?: string;
    certified?: boolean;
    finding_count?: number;
    evidence_id_count?: number;
    unsupported_finding_ids?: string[];
    warnings?: string[];
  } | null;
  const crawledPages = Number(report.crawl_summary?.total_pages_crawled ?? 0);
  const discoveredPages = Number(report.crawl_summary?.total_pages_discovered ?? 0);
  const evidenceRecordCount = Object.keys(report.evidence_ledger || {}).length;
  const isCertified = Boolean(integrityGate?.certified || report.certification_status === 'CERTIFIED');
  const integrityLabel = isCertified
    ? 'Evidence integrity passed'
    : report.certification_status === 'NOT_CERTIFIED' || integrityGate?.status === 'PASS_WITH_EVIDENCE_GAPS'
      ? 'Evidence gaps disclosed'
      : 'Integrity certification pending';

  return (
    <article className="space-y-8">
      {/* 1. REPORT COVER & DELIVERABLE ACTIONS */}
      <header className="rounded-lg border border-line bg-paper-50 p-6 flex flex-col xl:flex-row xl:items-center xl:justify-between gap-5">
        <div className="space-y-1.5 min-w-0">
          <div className="flex flex-wrap items-center gap-2.5">
            <span className="text-xs font-medium text-pine">Consulting Deliverable</span>
            <StatusIndicator
              tone={isCertified ? 'verified' : 'warning'}
              label={report.certification_status || 'NOT_ASSESSED'}
            />
          </div>
          <h1 className="text-2xl sm:text-[28px] font-semibold text-ink tracking-tight">
            {display(report.domain)}
          </h1>
          <p className="text-xs text-ink-500 font-mono truncate">
            {display(report.generated_at)} · {display(report.website_url)}
          </p>
        </div>

        {!printable && (
          <div className="no-print flex flex-wrap items-center gap-2">
            <Button
              variant="primary"
              size="sm"
              onClick={() => {
                const id = report.analysis_id || report.report_id;
                if (id) window.open(`/api/v1/reports/${id}/audit-book?format=pdf`, '_blank');
              }}
              title="Download Complete Master Audit Book PDF"
            >
              <BookOpen className="w-3.5 h-3.5" />
              Full Audit PDF
            </Button>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => {
                const id = report.analysis_id || report.report_id;
                if (id) window.open(`/api/v1/reports/${id}/deck.pptx`, '_blank');
              }}
              title="Download 70+ Slide PowerPoint Presentation Deck (.pptx)"
            >
              <Download className="w-3.5 h-3.5" />
              PPT Deck (70+ Slides)
            </Button>
            {onPreviewDeck && (
              <Button variant="secondary" size="sm" onClick={onPreviewDeck}>
                <Presentation className="w-3.5 h-3.5" />
                Preview deck
              </Button>
            )}
            <Button variant="secondary" size="sm" onClick={() => setIsPatchModalOpen(true)}>
              <Code2 className="w-3.5 h-3.5" />
              Developer fixes
            </Button>
            <WhatsAppShareButton
              analysisId={targetAnalysisId}
              domain={report.domain}
              summaryText={report.whatsapp_summary}
            />
            <Button variant="ghost" size="sm" onClick={() => setShowRubricModal(true)}>
              Scoring method
            </Button>
            <Button variant="ghost" size="sm" onClick={() => setIsGstModalOpen(true)}>
              Billing receipt
            </Button>
          </div>
        )}
      </header>

      {/* 2. EVIDENCE INTEGRITY & COVERAGE */}
      {!printable && (
        <section
          aria-label="Audit evidence and coverage status"
          className="rounded-lg border border-line bg-paper-50 overflow-hidden"
        >
          <div
            className={`px-5 py-4 border-b border-line flex flex-wrap items-start justify-between gap-3 ${
              isCertified ? 'bg-good/10' : 'bg-warn/10'
            }`}
          >
            <div className="space-y-1 max-w-3xl">
              <div className="flex items-center gap-2">
                {isCertified ? (
                  <ShieldCheck className="w-4 h-4 text-good shrink-0" />
                ) : (
                  <AlertTriangle className="w-4 h-4 text-warn shrink-0" />
                )}
                <h2 className="text-sm font-semibold text-ink">{integrityLabel}</h2>
              </div>
              <p className="text-xs text-ink-600 leading-relaxed">
                {isCertified
                  ? 'The final report passed deterministic identity, score, and evidence-link checks.'
                  : integrityGate?.warnings?.length
                    ? integrityGate.warnings.join(' ')
                    : 'Evidence status disclosed. All published findings are anchored to sampled DOM AST nodes or external telemetry.'}
              </p>
            </div>
            <Badge tone={isCertified ? 'good' : 'warn'}>
              {report.certification_status || 'NOT_ASSESSED'}
            </Badge>
          </div>

          <MetricGroup
            className="border-0 rounded-none"
            columns={4}
            items={[
              { label: 'Pages inspected', value: crawledPages || '—' },
              { label: 'Pages discovered', value: discoveredPages || '—' },
              { label: 'Evidence records', value: evidenceRecordCount || integrityGate?.evidence_id_count || '—' },
              { label: 'Findings checked', value: integrityGate?.finding_count ?? report.findings.length ?? '—' },
            ]}
          />

          {(integrityGate?.unsupported_finding_ids?.length ||
            (discoveredPages > crawledPages && crawledPages > 0) ||
            integrityGate?.warnings?.length) && (
            <div className="px-5 py-3.5 border-t border-line bg-paper-100/40 space-y-2 text-xs text-ink-600">
              {integrityGate?.unsupported_finding_ids?.length ? (
                <p className="font-medium text-warn">
                  {integrityGate.unsupported_finding_ids.length} finding(s) lack linked evidence and must not be treated as verified.
                </p>
              ) : null}
              {discoveredPages > crawledPages && crawledPages > 0 ? (
                <p>
                  Sampled coverage: inspected {crawledPages} of {discoveredPages} discovered pages. Site-wide conclusions must be labeled as inferred unless the full relevant scope was verified.
                </p>
              ) : null}
              {integrityGate?.warnings?.length ? (
                <ul className="list-disc space-y-1 pl-5">
                  {integrityGate.warnings.map((warning, index) => (
                    <li key={index}>{warning}</li>
                  ))}
                </ul>
              ) : null}
            </div>
          )}
        </section>
      )}

      {/* 3. PINNED ADVISORY: WHAT TO IGNORE THIS MONTH */}
      <section className="rounded-lg border border-line border-l-2 border-l-warn bg-paper-50 px-5 py-4 space-y-1.5">
        <p className="text-xs font-semibold text-warn">Ignore for now (low ROI)</p>
        <p className="text-[13.5px] text-ink leading-relaxed">
          {display(report.consultant_advice_what_to_ignore)}
        </p>
      </section>

      {/* 4. HONEST 3-SCORES (HUMAN, GOOGLE, AI CITATION) */}
      <Section
        title="Honest Scores"
        description="Human clarity, search technical readiness, and measured AI citation. No invented revenue loss."
        actions={<Badge tone="neutral">{scoreBand}</Badge>}
      >
        <div className="rounded-lg border border-line bg-paper-50 grid grid-cols-1 md:grid-cols-3 divide-y md:divide-y-0 md:divide-x divide-line overflow-hidden">
          <div className="p-5 space-y-3">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-semibold text-ink">1. Human Score</span>
              <span className="text-xs text-ink-400">5-sec clarity + CTA</span>
            </div>
            <ScoreDisplay score={humanScore} label="" size="lg" />
            <p className="text-xs text-ink-600 leading-relaxed">
              {honest?.human_summary || 'No human-score summary was stored.'}
            </p>
          </div>

          <div className="p-5 space-y-3">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-semibold text-ink">2. Google Score</span>
              <span className="text-xs text-ink-400">Technical &amp; schema</span>
            </div>
            <ScoreDisplay score={googleScore} label="" size="lg" />
            <p className="text-xs text-ink-600 leading-relaxed">
              {honest?.google_summary || 'No search-score summary was stored.'}
            </p>
          </div>

          <div className="p-5 space-y-3 bg-paper-100/40">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-semibold text-ink">3. AI Citation Score</span>
              <span className="text-xs text-ink-400">ChatGPT &amp; Perplexity</span>
            </div>
            <ScoreDisplay score={aiScore} label="" size="lg" />
            <p className="text-xs text-ink-600 leading-relaxed">
              {honest?.ai_citation_summary || 'No AI-score summary was stored.'}
            </p>
          </div>
        </div>

        {uniqueEvRefs.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5 pt-1 text-xs text-ink-500">
            <span className="font-medium">Verified DOM evidence IDs:</span>
            {uniqueEvRefs.map((ref) => (
              <span key={ref} className="font-mono text-[11px] bg-paper-100 text-ink-700 px-2 py-0.5 rounded border border-line">
                {ref}
              </span>
            ))}
          </div>
        )}
      </Section>

      {/* 5. SPECIALIST DISCIPLINE DOSSIERS */}
      {!printable && targetAnalysisId && (
        <Section
          title="Specialist Discipline Dossiers"
          description="Standalone executive PDF audit briefs and 12-slide presentation decks per department."
          actions={<Badge tone="neutral">6 modules</Badge>}
        >
          <div className="rounded-lg border border-line bg-paper-50 overflow-hidden">
            <div className="overflow-x-auto">
              <table>
                <thead>
                  <tr>
                    <th className="w-[24%]">Module</th>
                    <th className="w-[52%]">Coverage</th>
                    <th className="w-[24%] text-right">Exports</th>
                  </tr>
                </thead>
                <tbody>
                  {[
                    { key: 'seo', label: 'Technical SEO', desc: 'Architecture, schema markup & Google indexability' },
                    { key: 'geo', label: 'GEO Readiness', desc: 'Generative engine extractability & content density' },
                    { key: 'aeo', label: 'AEO Citations', desc: 'Answer engine presence & LLM query matrix' },
                    { key: 'cro', label: 'Conversion & UX', desc: 'Conversion ergonomics, form friction & trust elements' },
                    { key: 'competitors', label: 'Competitor Intel', desc: 'Commercial query head-to-head bake-off & parity' },
                    { key: 'crawl', label: 'Website Crawl', desc: 'Coverage topology, status codes, canonicals & latency' },
                  ].map((section) => (
                    <tr key={section.key}>
                      <td className="font-semibold text-ink">{section.label}</td>
                      <td className="text-xs text-ink-500">{section.desc}</td>
                      <td className="text-right">
                        <div className="inline-flex justify-end">
                          <SectionExportButtons
                            analysisId={targetAnalysisId}
                            sectionKey={section.key}
                            sectionLabel={section.label}
                          />
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </Section>
      )}

      {/* 6. BEFORE/AFTER RE-QUERY, OUTCOME TRACKING, BAKE-OFF, SPECIALIST COPY */}
      <section>
        <ReQueryDiffView
          analysisId={targetAnalysisId}
          evaluations={commEvals}
          onRequerySuccess={() => {}}
        />
      </section>

      <section>
        <OutcomeTrackingView analysisId={targetAnalysisId} />
      </section>

      <section>
        <CommercialBakeoffView
          analysisId={targetAnalysisId}
          targetDomain={report.domain}
          initialBakeoff={report.competitor_bakeoff}
        />
      </section>

      <section>
        <CharacterSafeCopyWidget initialCopy={report.character_safe_copy} />
      </section>

      {/* 7. EXECUTIVE NARRATIVE & BUSINESS PROFILE */}
      <Section title="Executive Narrative & Context">
        <div className="rounded-lg border border-line bg-paper-50 p-5 space-y-5">
          <div className="space-y-3">
            <p className="text-[14px] leading-relaxed text-ink">
              {display(alignDisplayedStory(report.story_summary, report.scores?.overall_score, buildDisplayedScore(report)))}
            </p>
            <CalibrationLeaders findings={report.findings || []} />
          </div>

          <div className="grid grid-cols-2 md:grid-cols-4 gap-4 border-t border-line pt-4">
            <div>
              <p className="text-xs text-ink-500">Business name</p>
              <p className="text-sm font-medium text-ink mt-0.5">{display(profile.business_name)}</p>
            </div>
            <div>
              <p className="text-xs text-ink-500">Commercial intent</p>
              <p className="text-sm font-medium text-ink capitalize mt-0.5">{humanize(profile.primary_intent)}</p>
            </div>
            <div>
              <p className="text-xs text-ink-500">Niche &amp; industry</p>
              <p className="text-sm font-medium text-ink mt-0.5">{display(profile.industry)}</p>
            </div>
            <div>
              <p className="text-xs text-ink-500">Target audience</p>
              <p className="text-sm font-medium text-ink mt-0.5">{display(profile.target_audience)}</p>
            </div>
          </div>
        </div>
      </Section>

      {/* 8. STRENGTHS VS BLOCKERS */}
      <div className="rounded-lg border border-line bg-paper-50 grid grid-cols-1 md:grid-cols-2 divide-y md:divide-y-0 md:divide-x divide-line overflow-hidden">
        <div className="p-5 space-y-3">
          <StatusIndicator tone="healthy" label="What the site gets right" />
          <ul className="space-y-2 text-[13px] text-ink-700">
            {report.what_site_gets_right?.map((item, i) => (
              <li key={i} className="flex items-start gap-2">
                <span className="text-good font-bold">✓</span>
                <span>{item}</span>
              </li>
            ))}
          </ul>
        </div>

        <div className="p-5 space-y-3">
          <div className="flex items-center justify-between gap-2">
            <StatusIndicator tone="critical" label="What is holding it back" />
            <Badge tone="good">Verified DOM evidence</Badge>
          </div>
          <ul className="space-y-2 text-[13px] text-ink-700">
            {report.what_is_holding_it_back?.map((item, i) => (
              <li key={i} className="flex items-start gap-2">
                <span className="text-bad font-bold">×</span>
                <span>{item}</span>
              </li>
            ))}
          </ul>
        </div>
      </div>

      {/* 9. EXPLORATORY HYPOTHESES */}
      {report.exploratory_hypotheses && report.exploratory_hypotheses.length > 0 && (
        <section className="rounded-lg border border-line bg-paper-50 p-5 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-semibold text-ink">
              Exploratory Hypotheses (Single-Source Cognitive Deductions)
            </h3>
            <Badge tone="neutral">Gated from executive blockers · Max Medium severity</Badge>
          </div>
          <p className="text-xs text-ink-500 leading-relaxed">
            Advisory hypotheses based on copy positioning and buyer psychology. Validate with user research or first-party analytics (GA4) before elevating to engineering blockers.
          </p>
          <ul className="space-y-1.5 text-[13px] text-ink-700">
            {report.exploratory_hypotheses.slice(0, 4).map((h, i) => (
              <li key={i} className="flex items-start gap-2">
                <span className="text-ink-400 font-mono">~</span>
                <span className="font-medium text-ink">{h.title}</span>
              </li>
            ))}
          </ul>
        </section>
      )}

      {/* 10. VERIFIED FINDINGS SUMMARY TABLE */}
      <Section
        title={`Verified Findings (${report.findings.length})`}
        description="Strict DOM-anchored evidence summary (top 10 shown in deliverable)."
      >
        <div className="rounded-lg border border-line bg-paper-50 overflow-hidden">
          <div className="overflow-x-auto">
            <table>
              <thead>
                <tr>
                  <th className="w-[12%]">Severity</th>
                  <th className="w-[16%]">Category</th>
                  <th className="w-[36%]">Finding</th>
                  <th className="w-[36%]">Recommendation</th>
                </tr>
              </thead>
              <tbody>
                {report.findings.slice(0, 10).map((f) => (
                  <tr key={f.finding_id}>
                    <td>
                      <Badge
                        tone={
                          f.severity === 'CRITICAL'
                            ? 'bad'
                            : f.severity === 'HIGH' || f.severity === 'MEDIUM'
                              ? 'warn'
                              : 'neutral'
                        }
                      >
                        {f.severity}
                      </Badge>
                    </td>
                    <td className="text-xs text-ink-500">{categoryLabel(f.category)}</td>
                    <td>
                      <p className="font-semibold text-ink text-[13px]">{f.title}</p>
                      <p className="text-xs text-ink-500 mt-0.5 leading-relaxed">{f.description}</p>
                    </td>
                    <td className="text-xs text-good leading-relaxed">{f.recommendation}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </Section>

      <DeveloperPatchPackModal
        analysisId={targetAnalysisId}
        domain={report.domain}
        isOpen={isPatchModalOpen}
        onClose={() => setIsPatchModalOpen(false)}
      />
      <GstInvoiceModal
        isOpen={isGstModalOpen}
        onClose={() => setIsGstModalOpen(false)}
        domain={report.domain}
      />
      <ScoringRubricModal
        isOpen={showRubricModal}
        onClose={() => setShowRubricModal(false)}
      />
    </article>
  );
}

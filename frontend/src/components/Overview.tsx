import React from 'react';
import {
  BusinessProfile,
  OverallScoreResult,
  SemanticBusinessRepresentation,
  ContradictionReport,
  HonestScores,
  ExecutiveReport,
  TabId,
} from '../types';
import { synthesizePillars } from '../lib/pillarSynthesis';
import { alignDisplayedStory, buildDisplayedScore } from '../lib/displayedAuditScore';
import { display, scoreTone } from '../lib/format';
import { ExecutiveTopActions } from './ExecutiveTopActions';
import { CalibrationLeaders } from './CalibrationAxes';
import {
  Badge,
  Button,
  ExpandableSection,
  MetricGroup,
  ScoreDisplay,
  Section,
  StatusIndicator,
} from './ui';
import {
  Search,
  Sparkles,
  Bot,
  Zap,
  Swords,
  ArrowRight,
  CheckCircle2,
  AlertTriangle,
  Lightbulb,
  FileCheck,
  Activity,
  FileText,
} from 'lucide-react';

interface OverviewProps {
  scores: OverallScoreResult;
  honestScores?: HonestScores;
  profile: BusinessProfile;
  semantic?: SemanticBusinessRepresentation;
  contradictions?: ContradictionReport[];
  story: string;
  opportunity: string;
  strengths: string[];
  blockers: string[];
  ignore: string;
  report?: ExecutiveReport;
  onNavigate?: (tab: TabId) => void;
  onOpenConnectors?: (tabId?: any) => void;
}

function Field({ label, value }: { label: string; value: string }) {
  return (
    <div className="min-w-0">
      <p className="text-xs font-medium text-ink-500 mb-1">{label}</p>
      <p className="text-[13.5px] text-ink font-medium leading-snug">{value}</p>
    </div>
  );
}

function formatContradictionText(raw: any): string {
  if (!raw) return '';
  if (typeof raw === 'string') {
    const trimmed = raw.trim();
    if (trimmed.startsWith('{') && trimmed.endsWith('}')) {
      try {
        const parsed = JSON.parse(trimmed.replace(/'/g, '"'));
        const parts = [];
        if (parsed.contradiction) parts.push(parsed.contradiction);
        if (parsed.evidence) parts.push(parsed.evidence);
        if (parsed.business_impact) parts.push(`Business Impact: ${parsed.business_impact}`);
        if (parts.length > 0) return parts.join(' — ');
      } catch {
        /* fallback */
      }
    }
    return raw;
  }
  if (typeof raw === 'object') {
    const parts = [];
    if (raw.contradiction) parts.push(raw.contradiction);
    if (raw.evidence) parts.push(raw.evidence);
    if (raw.business_impact) parts.push(`Business Impact: ${raw.business_impact}`);
    if (parts.length > 0) return parts.join(' — ');
  }
  return String(raw);
}

export function Overview({
  scores,
  profile,
  semantic,
  contradictions,
  story,
  opportunity,
  strengths,
  blockers,
  ignore,
  report,
  onNavigate,
}: OverviewProps) {
  const rollup = synthesizePillars(report);
  const activeContradictions = contradictions || (semantic?.contradiction ? [semantic.contradiction] : []);
  const displayed = report ? buildDisplayedScore(report) : null;
  const overallScore = displayed?.composite ?? null;

  const pagesCount = report?.crawl_manifest?.pages?.length ?? null;
  const findingsCount = report?.findings?.length ?? null;
  const hasPatchArrays = Array.isArray(report?.code_patches) || Array.isArray(report?.remediation_patches);
  const patchesCount = hasPatchArrays
    ? (report?.code_patches?.length || 0) + (report?.remediation_patches?.length || 0)
    : null;
  const evidenceCount = report?.evidence_ledger ? Object.keys(report.evidence_ledger).length : null;

  const disciplineRows = [
    {
      id: 'seo' as TabId,
      name: 'Search Intelligence (SEO)',
      shortName: 'SEO',
      icon: Search,
      score: rollup.seo.score,
      grade: rollup.seo.grade,
      summary: 'Crawlability, indexability, metadata, internal linking, redirects, and site architecture.',
      issuesCount: rollup.seo.findingsCount,
    },
    {
      id: 'geo' as TabId,
      name: 'AI Search & Citations (GEO)',
      shortName: 'GEO',
      icon: Sparkles,
      score: rollup.geo.score,
      grade: rollup.geo.grade,
      summary: 'Machine-readable grounding, content extractability, and generative engine readiness.',
      issuesCount: rollup.geo.findingsCount,
    },
    {
      id: 'aeo' as TabId,
      name: 'Answer & Entity (AEO)',
      shortName: 'AEO',
      icon: Bot,
      score: rollup.aeo.score,
      grade: rollup.aeo.grade,
      summary: 'Structured data coverage, entity disambiguation, and direct-answer clarity.',
      issuesCount: rollup.aeo.findingsCount,
    },
    {
      id: 'cro' as TabId,
      name: 'Conversion Intelligence (CRO)',
      shortName: 'CRO',
      icon: Zap,
      score: rollup.cro.score,
      grade: rollup.cro.grade,
      summary: 'Buyer qualification, CTA clarity, form friction, and trust architecture.',
      issuesCount: rollup.cro.findingsCount,
    },
    {
      id: 'competitors' as TabId,
      name: 'Competitor Intelligence',
      shortName: 'Competitors',
      icon: Swords,
      score: rollup.competitors.score,
      grade: rollup.competitors.grade,
      summary: 'Commercial query head-to-head parity and competitive gap analysis.',
      issuesCount: rollup.competitors.findingsCount,
    },
  ];

  const severityTone = (sev?: string): 'bad' | 'warn' | 'neutral' => {
    const s = String(sev || '').toUpperCase();
    if (s === 'CRITICAL') return 'bad';
    if (s === 'HIGH' || s === 'MEDIUM') return 'warn';
    return 'neutral';
  };

  return (
    <div className="space-y-7">
      {/* 1. EXECUTIVE HEADER & UNIFIED METRICS */}
      <section className="rounded-lg border border-line bg-paper-50 overflow-hidden">
        <div className="p-5 sm:p-6 flex flex-col lg:flex-row lg:items-center lg:justify-between gap-6 border-b border-line">
          <div className="space-y-2 max-w-3xl min-w-0">
            <div className="flex flex-wrap items-center gap-3">
              <span className="text-xs font-mono text-pine font-medium">
                {report?.domain || profile?.business_name || 'Intelligence Report'}
              </span>
              <StatusIndicator
                tone={report ? 'completed' : 'neutral'}
                label={report ? 'Analysis complete' : 'Awaiting report'}
              />
              {report?.generated_at && (
                <span className="text-xs text-ink-400">
                  Last analysis · {display(report.generated_at)}
                </span>
              )}
            </div>
            <h1 className="text-2xl sm:text-[28px] font-semibold text-ink tracking-tight leading-tight">
              Executive Overview
            </h1>
            <p className="text-[13.5px] text-ink-500 leading-relaxed">
              Verified intelligence summary anchored to inspected pages, technical diagnostics, and deterministic scoring.
            </p>
            {typeof report?.crawl_manifest?.crawl_health?.sampling_note === 'string' && (
              <p className="text-xs text-ink-600 leading-relaxed border-l-2 border-pine/50 pl-3 pt-0.5">
                {String(report.crawl_manifest.crawl_health.sampling_note)}
              </p>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-5 shrink-0">
            <ScoreDisplay
              score={overallScore}
              label="Overall score"
              subtitle={overallScore != null ? (overallScore >= 75 ? 'Healthy baseline' : overallScore >= 50 ? 'Optimization needed' : 'Critical bottlenecks') : 'Unmeasured'}
            />
            {onNavigate && (
              <div className="flex items-center gap-2">
                <Button variant="secondary" size="sm" onClick={() => onNavigate('report')}>
                  <FileText className="w-3.5 h-3.5" />
                  Full report
                </Button>
                <Button variant="primary" size="sm" onClick={() => onNavigate('findings')}>
                  View findings
                  <ArrowRight className="w-3.5 h-3.5" />
                </Button>
              </div>
            )}
          </div>
        </div>

        <MetricGroup
          className="border-0 rounded-none"
          columns={4}
          items={[
            {
              label: 'Pages inspected',
              value: pagesCount ?? '—',
              hint: report?.crawl_summary?.total_pages_discovered
                ? `of ${report.crawl_summary.total_pages_discovered} discovered`
                : 'Live crawl scope',
            },
            {
              label: 'Verified findings',
              value: findingsCount ?? '—',
              tone: findingsCount && findingsCount > 0 ? 'warn' : 'default',
              hint: 'Across all active disciplines',
            },
            {
              label: 'Evidence records',
              value: evidenceCount ?? '—',
              hint: 'DOM & telemetry anchors',
            },
            {
              label: 'Ready patches',
              value: patchesCount ?? '—',
              tone: patchesCount && patchesCount > 0 ? 'good' : 'default',
              hint: hasPatchArrays ? 'Actionable code directives' : 'Not reported',
            },
          ]}
        />
      </section>

      {/* 2. EXECUTIVE ASSESSMENT & PRIMARY OPPORTUNITY */}
      <Section
        title="Executive Assessment"
        description="Concise evidence-backed interpretation of current site condition and highest-leverage opportunity."
      >
        <div className="rounded-lg border border-line bg-paper-50 grid grid-cols-1 lg:grid-cols-3 divide-y lg:divide-y-0 lg:divide-x divide-line overflow-hidden">
          <div className="lg:col-span-2 p-5 space-y-4">
            <div className="space-y-1.5">
              <p className="text-xs font-medium text-ink-500">Executive narrative</p>
              <p className="text-[14px] text-ink leading-relaxed">
                {display(displayed ? alignDisplayedStory(story, scores?.overall_score, displayed) : story)}
              </p>
            </div>
            <CalibrationLeaders findings={report?.findings || []} />
            {report?.scoring_explanation && (
              <div className="pt-3 border-t border-line/70 flex items-start gap-2.5 text-xs text-ink-500">
                <Activity className="w-4 h-4 text-pine shrink-0 mt-0.5" />
                <div>
                  <span className="font-semibold text-ink-700">Multi-perspective scoring harmony: </span>
                  <span>{report.scoring_explanation}</span>
                </div>
              </div>
            )}
          </div>

          <div className="p-5 bg-paper-100/50 space-y-3 flex flex-col justify-between">
            <div className="space-y-2">
              <div className="flex items-center gap-1.5 text-xs font-semibold text-pine">
                <Lightbulb className="w-4 h-4" />
                <span>Primary strategic opportunity</span>
              </div>
              <p className="text-[13.5px] text-ink leading-relaxed">
                {display(opportunity)}
              </p>
            </div>
            {onNavigate && (
              <button
                type="button"
                onClick={() => onNavigate('execute')}
                className="inline-flex items-center gap-1.5 text-xs font-semibold text-pine hover:underline w-fit pt-2"
              >
                Open execution workspace <ArrowRight className="w-3.5 h-3.5" />
              </button>
            )}
          </div>
        </div>
      </Section>

      {/* IDENTITY CONFLICTS (IF PRESENT) */}
      {activeContradictions.length > 0 && (
        <div className="rounded-lg border border-warn/40 bg-warn/5 p-5 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-warn font-semibold text-sm">
              <AlertTriangle className="w-4 h-4" />
              <span>Identity &amp; categorization conflict</span>
            </div>
            <Badge tone="warn">
              {activeContradictions[0].confidence != null
                ? `${Math.round(activeContradictions[0].confidence * 100)}% confidence`
                : 'Calibrating'}
            </Badge>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <Field label="Declared site type" value={activeContradictions[0].declared_type || 'Unspecified'} />
            <Field label="Detected DOM signals" value={display(activeContradictions[0].detected_type)} />
          </div>
          <p className="text-[13px] text-ink-700 leading-relaxed">
            {formatContradictionText(activeContradictions[0].reason)}
          </p>
        </div>
      )}

      {/* 3. PRIORITY AREAS (CAUSAL GROWTH BOTTLENECKS) */}
      {report?.causal_diagnostic_chains && report.causal_diagnostic_chains.length > 0 && (
        <Section
          title="Priority Strategic Areas"
          description="Causal diagnostic chains linking observed defects to business consequences, prescribed remediation, automated verification, and target outcomes."
        >
          <div className="space-y-3">
            {report.causal_diagnostic_chains.map((chain, idx) => (
              <ExpandableSection
                key={chain.bottleneck_id || idx}
                defaultOpen={idx === 0}
                title={
                  <span className="flex items-center gap-2.5">
                    <span className="font-mono text-xs text-ink-400">
                      {String(idx + 1).padStart(2, '0')}
                    </span>
                    <span>{chain.title}</span>
                  </span>
                }
                subtitle={chain.business_consequence}
                badge={<Badge tone={severityTone(chain.severity)}>{chain.severity}</Badge>}
                meta={
                  <div className="flex items-center gap-2">
                    <Badge tone="neutral">{chain.primary_category}</Badge>
                    <span className="text-xs font-mono text-ink-400 hidden sm:inline">
                      {Math.round((chain.confidence || 0.9) * 100)}% conf.
                    </span>
                  </div>
                }
              >
                <div className="space-y-4 text-[13px]">
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    <div className="rounded-md border border-line bg-paper-50 p-3.5 space-y-2">
                      <p className="text-xs font-semibold text-ink-500">Observed symptoms</p>
                      <ul className="list-disc pl-4 space-y-1 text-ink-700">
                        {chain.observed_symptoms.map((sym, sIdx) => (
                          <li key={sIdx}>{sym}</li>
                        ))}
                      </ul>
                    </div>

                    <div className="rounded-md border border-line bg-paper-50 p-3.5 space-y-2">
                      <p className="text-xs font-semibold text-ink-500">Inferred root cause</p>
                      <p className="text-ink leading-relaxed">{chain.inferred_root_cause}</p>
                      <div className="pt-2 border-t border-line/70">
                        <p className="text-xs font-semibold text-warn">Business consequence</p>
                        <p className="text-ink-600 mt-0.5">{chain.business_consequence}</p>
                      </div>
                    </div>
                  </div>

                  <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                    <div className="rounded-md border border-line bg-paper-50 p-3.5 space-y-1">
                      <p className="text-xs font-semibold text-pine">Prescribed remediation</p>
                      <p className="text-ink font-medium">{chain.prescribed_remediation}</p>
                      {chain.expected_mechanism && (
                        <p className="text-xs text-ink-500 pt-1">{chain.expected_mechanism}</p>
                      )}
                    </div>

                    <div className="rounded-md border border-line bg-paper-50 p-3.5 space-y-1">
                      <p className="text-xs font-semibold text-ink-500">Automated verification</p>
                      <p className="text-ink-700">{chain.verification_step}</p>
                      {chain.external_verification && (
                        <p className="text-xs text-ink-500 pt-1">{chain.external_verification}</p>
                      )}
                    </div>

                    <div className="rounded-md border border-good/30 bg-good/10 p-3.5 space-y-1">
                      <p className="text-xs font-semibold text-good">Target outcome shift</p>
                      <p className="text-ink font-semibold">{chain.projected_outcome}</p>
                    </div>
                  </div>
                </div>
              </ExpandableSection>
            ))}
          </div>
        </Section>
      )}

      {/* 4. INTELLIGENCE DISCIPLINE SCORECARD (STRUCTURED TABLE) */}
      <Section
        title="Intelligence Workspaces"
        description="Discipline performance summary. Select any row to inspect detailed diagnostics and evidence."
      >
        <div className="rounded-lg border border-line bg-paper-50 overflow-hidden">
          <div className="overflow-x-auto">
            <table>
              <thead>
                <tr>
                  <th className="w-[24%]">Discipline</th>
                  <th className="w-[12%]">Score</th>
                  <th className="w-[12%]">Findings</th>
                  <th className="w-[38%]">Scope &amp; coverage</th>
                  <th className="w-[14%] text-right">Workspace</th>
                </tr>
              </thead>
              <tbody>
                {disciplineRows.map((disc) => {
                  const Icon = disc.icon;
                  return (
                    <tr
                      key={disc.id}
                      onClick={() => onNavigate?.(disc.id)}
                      className="cursor-pointer group"
                    >
                      <td>
                        <div className="flex items-center gap-2.5">
                          <span className="h-7 w-7 rounded-md bg-paper-100 border border-line flex items-center justify-center shrink-0">
                            <Icon className="w-3.5 h-3.5 text-pine" />
                          </span>
                          <span className="font-semibold text-ink group-hover:text-pine transition-colors">
                            {disc.name}
                          </span>
                        </div>
                      </td>
                      <td>
                        <div className="flex items-center gap-2">
                          <span
                            data-kpi
                            className={`font-mono text-sm font-semibold tabular-nums ${
                              disc.score != null ? scoreTone(disc.score) : 'text-ink-400'
                            }`}
                          >
                            {disc.score != null ? `${Math.round(disc.score)}/100` : '—'}
                          </span>
                          {disc.score != null && (
                            <Badge tone="neutral">{disc.grade}</Badge>
                          )}
                        </div>
                      </td>
                      <td>
                        <span className="font-mono text-xs text-ink-600 tabular-nums">
                          {disc.issuesCount} logged
                        </span>
                      </td>
                      <td className="text-xs text-ink-500 leading-relaxed">{disc.summary}</td>
                      <td className="text-right">
                        <span className="inline-flex items-center gap-1 text-xs font-medium text-pine group-hover:underline">
                          Open <ArrowRight className="w-3.5 h-3.5" />
                        </span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      </Section>

      {/* 5. STRATEGIC SIGNALS: STRENGTHS, BLOCKERS, WHAT TO IGNORE */}
      <Section title="Strategic Signals">
        <div className="rounded-lg border border-line bg-paper-50 grid grid-cols-1 md:grid-cols-3 divide-y md:divide-y-0 md:divide-x divide-line overflow-hidden">
          <div className="p-5 space-y-3">
            <div className="flex items-center gap-2 text-good text-xs font-semibold">
              <CheckCircle2 className="w-4 h-4" />
              <span>What the site gets right</span>
            </div>
            {strengths.length === 0 ? (
              <p className="text-xs text-ink-400">No strengths recorded.</p>
            ) : (
              <ul className="space-y-2 text-[13px] text-ink-700 list-disc pl-4">
                {strengths.map((item, i) => (
                  <li key={i}>{item}</li>
                ))}
              </ul>
            )}
          </div>

          <div className="p-5 space-y-3">
            <div className="flex items-center gap-2 text-warn text-xs font-semibold">
              <AlertTriangle className="w-4 h-4" />
              <span>What is holding it back</span>
            </div>
            {blockers.length === 0 ? (
              <p className="text-xs text-ink-400">No blockers recorded.</p>
            ) : (
              <ul className="space-y-2 text-[13px] text-ink-700 list-disc pl-4">
                {blockers.map((item, i) => (
                  <li key={i}>{item}</li>
                ))}
              </ul>
            )}
          </div>

          <div className="p-5 space-y-3 bg-paper-100/40">
            <div className="flex items-center gap-2 text-ink-500 text-xs font-semibold">
              <FileCheck className="w-4 h-4" />
              <span>What to ignore (low ROI)</span>
            </div>
            <p className="text-[13px] text-ink-600 leading-relaxed">{display(ignore)}</p>
          </div>
        </div>
      </Section>

      {/* 6. BUSINESS PROFILE & SEMANTIC GROUNDING */}
      <Section title="Business Profile & Positioning">
        <div className="rounded-lg border border-line bg-paper-50 p-5 space-y-4">
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <Field label="Business name" value={profile.business_name || report?.domain || '—'} />
            <Field label="Industry / niche" value={`${profile.industry || 'General'} · ${profile.niche || 'Web'}`} />
            <Field label="Target audience" value={profile.target_audience || 'General Commercial'} />
            <Field label="Business model" value={profile.business_model || 'Enterprise / B2B'} />
          </div>

          <div className="pt-4 border-t border-line grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div>
              <p className="text-xs font-medium text-ink-500 mb-1">5-second value proposition</p>
              <p className="text-[13.5px] text-ink-700">&ldquo;{profile.value_proposition || 'Not explicitly extracted'}&rdquo;</p>
            </div>
            <div>
              <p className="text-xs font-medium text-ink-500 mb-1">Primary call to action (CTA)</p>
              <p className="text-[13.5px] text-good font-mono font-semibold">&ldquo;{profile.primary_cta || 'Not extracted'}&rdquo;</p>
            </div>
          </div>
        </div>
      </Section>

      {/* 7. TOP EXECUTIVE PRIORITY ACTIONS */}
      {report && (
        <Section title="Priority Remediation Plan">
          <ExecutiveTopActions report={report} />
        </Section>
      )}
    </div>
  );
}

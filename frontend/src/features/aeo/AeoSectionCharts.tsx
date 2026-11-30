import type { ReactNode } from 'react';
import type { ForensicFinding } from '@/components/drawers/FindingDetailContent';
import {
  DonutBreakdownChart,
  HorizontalScoreBarChart,
  PillarRadarChart,
  ScoreTrendChart,
  SEVERITY_COLORS,
} from '@/components/charts/Charts';
import type { AeoSectionId } from './aeoSections';
import type {
  AeoAnalyticsPayload,
  AeoHistoryPayload,
  AeoIntelligencePayload,
  AeoReportPayload,
} from './aeoTypes';

function ChartCard({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="rounded-card border border-line-subtle bg-surface p-4">
      <h3 className="mb-2.5 text-[13px] font-semibold text-ink-primary">{title}</h3>
      {children}
    </section>
  );
}

function ChartGrid({ cards }: { cards: ReactNode[] }) {
  const valid = cards.filter(Boolean);
  if (valid.length === 0) return null;
  const cols =
    valid.length === 1
      ? 'grid-cols-1'
      : valid.length === 2
        ? 'grid-cols-1 lg:grid-cols-2'
        : 'grid-cols-1 md:grid-cols-2 xl:grid-cols-3';
  return <div className={`grid gap-4 ${cols}`}>{valid}</div>;
}

const PALETTE = [
  'var(--accent-primary)',
  'var(--prov-python)',
  'var(--prov-ai)',
  'var(--sev-high)',
  'var(--sev-medium)',
  'var(--status-ok)',
];

export function AeoSectionCharts({
  sectionId,
  report,
  analytics,
  intelligence,
  history,
  findings,
}: {
  sectionId: AeoSectionId;
  report?: AeoReportPayload | null;
  analytics?: AeoAnalyticsPayload | null;
  intelligence?: AeoIntelligencePayload | null;
  history?: AeoHistoryPayload | null;
  findings: ForensicFinding[];
}) {
  const cards: ReactNode[] = [];
  const pa = analytics?.pillar_a_content_readiness;
  const pb = analytics?.pillar_b_technical_eligibility;
  const summary = intelligence?.summary ?? analytics?.aeo_intelligence_summary;
  const qGraph = intelligence?.question_page_graph;
  const questions = intelligence?.question_universe?.questions ?? [];

  switch (sectionId) {
    case 'overview': {
      const subScores = [
        { name: 'Question Coverage', value: pa?.question_coverage_pct },
        { name: 'Answer Completeness', value: pa?.answer_completeness_pct },
        { name: 'Clarity & Extractability', value: pa?.clarity_extractability_score },
        { name: 'Factual Support', value: pa?.factual_support_pct },
        { name: 'Freshness', value: pa?.freshness_consistency_score },
        { name: 'Technical Eligibility', value: pb?.composite_eligibility_score },
      ]
        .filter((x): x is { name: string; value: number } => typeof x.value === 'number')
        .map((x) => ({ name: x.name, value: Math.round(x.value) }));

      if (subScores.length > 0) {
        cards.push(
          <ChartCard key="ov-bars" title="AEO Pillar Sub-Scores">
            <HorizontalScoreBarChart data={subScores} />
          </ChartCard>,
        );
      }
      if (subScores.length >= 3) {
        cards.push(
          <ChartCard key="ov-radar" title="AEO Dimension Balance">
            <PillarRadarChart
              data={subScores.map((s) => ({ subject: s.name.split(' ')[0] ?? s.name, value: s.value }))}
              primaryLabel="AEO"
              height={220}
            />
          </ChartCard>,
        );
      }
      if (summary && summary.total_questions > 0) {
        cards.push(
          <ChartCard key="ov-cov" title="Question Coverage">
            <DonutBreakdownChart
              centerLabel="Questions"
              height={175}
              data={[
                { name: 'Fully Answered', value: summary.fully_answered_count, color: 'var(--status-ok)' },
                { name: 'Partially Answered', value: summary.partially_answered_count, color: 'var(--sev-medium)' },
                { name: 'Unanswered', value: summary.unanswered_count, color: 'var(--sev-critical)' },
              ]}
            />
          </ChartCard>,
        );
      }
      break;
    }

    case 'readiness': {
      const techBars = [
        { name: 'Crawlability', value: pb?.crawlability_score },
        { name: 'Indexability', value: pb?.indexability_score },
        { name: 'Internal Discovery', value: pb?.internal_discovery_score },
        { name: 'Structured Data', value: pb?.structured_data_validity_score },
        { name: 'URL Stability', value: pb?.url_stability_score },
      ]
        .filter((x): x is { name: string; value: number } => typeof x.value === 'number')
        .map((x) => ({ name: x.name, value: Math.round(x.value) }));
      if (techBars.length > 0) {
        cards.push(
          <ChartCard key="rd-tech" title="Technical Eligibility Breakdown">
            <HorizontalScoreBarChart data={techBars} height={185} />
          </ChartCard>,
        );
      }
      const coreBars = (analytics?.core_metrics ?? [])
        .filter((m) => typeof m.value === 'number')
        .slice(0, 8)
        .map((m) => ({ name: m.name, value: Math.round(m.value!) }));
      if (coreBars.length > 0) {
        cards.push(
          <ChartCard key="rd-core" title="Core AEO Metrics">
            <HorizontalScoreBarChart data={coreBars} height={185} />
          </ChartCard>,
        );
      }
      break;
    }

    case 'answerability': {
      const ac = intelligence?.answer_completeness ?? [];
      if (ac.length > 0) {
        const byStatus: Record<string, number> = {};
        for (const item of ac) {
          byStatus[item.answer_status] = (byStatus[item.answer_status] ?? 0) + 1;
        }
        cards.push(
          <ChartCard key="ans-stat" title="Answer Status Breakdown">
            <DonutBreakdownChart
              centerLabel="Answers"
              height={175}
              data={Object.entries(byStatus).map(([name, value], i) => ({
                name,
                value,
                color: PALETTE[i % PALETTE.length] ?? 'var(--accent-primary)',
              }))}
            />
          </ChartCard>,
        );
        const pct = (fn: (x: (typeof ac)[number]) => boolean) => Math.round((ac.filter(fn).length / ac.length) * 100);
        cards.push(
          <ChartCard key="ans-qual" title="Answer Quality Signals (%)">
            <HorizontalScoreBarChart
              data={[
                { name: 'Direct Answer', value: pct((x) => x.is_direct_answer) },
                { name: 'Context Preserved', value: pct((x) => x.context_preserved) },
                { name: 'Non-Ambiguous', value: pct((x) => !x.is_ambiguous) },
              ]}
              unit="%"
              height={165}
            />
          </ChartCard>,
        );
      }
      break;
    }

    case 'questions': {
      const nodes = qGraph?.nodes ?? [];
      if (nodes.length > 0) {
        const fully = nodes.filter((n) => n.coverage_status === 'FULLY_ANSWERED').length;
        const partial = nodes.filter((n) => n.coverage_status === 'PARTIALLY_ANSWERED').length;
        const unans = nodes.length - fully - partial;
        cards.push(
          <ChartCard key="q-cov" title="Question Coverage Status">
            <DonutBreakdownChart
              centerLabel="Questions"
              height={175}
              data={[
                { name: 'Fully Answered', value: fully, color: 'var(--status-ok)' },
                { name: 'Partially Answered', value: partial, color: 'var(--sev-medium)' },
                { name: 'Unanswered', value: unans, color: 'var(--sev-critical)' },
              ]}
            />
          </ChartCard>,
        );
      }
      if (questions.length > 0) {
        const byFunnel: Record<string, number> = {};
        for (const q of questions) {
          if (q.funnel_stage) byFunnel[q.funnel_stage] = (byFunnel[q.funnel_stage] ?? 0) + 1;
        }
        const fBars = Object.entries(byFunnel).map(([name, value]) => ({ name, value, color: 'var(--accent-primary)' }));
        if (fBars.length > 0) {
          cards.push(
            <ChartCard key="q-funnel" title="Questions by Funnel Stage">
              <HorizontalScoreBarChart data={fBars} maxValue={Math.max(1, ...fBars.map((b) => b.value))} height={175} />
            </ChartCard>,
          );
        }
      }
      break;
    }

    case 'snippets': {
      const voice = intelligence?.conversational_voice ?? [];
      const scoreBars = voice
        .filter((v) => typeof v.conversational_readiness_score === 'number')
        .slice(0, 8)
        .map((v, i) => ({
          name: (v.url ?? `Page ${i + 1}`).replace(/^https?:\/\/[^/]+/, '') || '/',
          value: Math.round(v.conversational_readiness_score!),
        }));
      if (scoreBars.length > 0) {
        cards.push(
          <ChartCard key="sn-score" title="Conversational Readiness by Page">
            <HorizontalScoreBarChart data={scoreBars} height={180} />
          </ChartCard>,
        );
      }
      const allAudits = voice.flatMap((v) => v.audits ?? []);
      if (allAudits.length > 0) {
        const pass = allAudits.filter((a) => a.readability_pass).length;
        cards.push(
          <ChartCard key="sn-voice" title="Voice Readability Pass Rate">
            <DonutBreakdownChart
              centerLabel="Passages"
              height={175}
              data={[
                { name: 'Pass', value: pass, color: 'var(--status-ok)' },
                { name: 'Needs Simplification', value: allAudits.length - pass, color: 'var(--sev-high)' },
              ]}
            />
          </ChartCard>,
        );
      }
      break;
    }

    case 'content-gaps': {
      if (summary) {
        const slices = [
          { name: 'Unanswered', value: summary.unanswered_count, color: 'var(--sev-critical)' },
          { name: 'Partially Answered', value: summary.partially_answered_count, color: 'var(--sev-medium)' },
          { name: 'Competing Pages', value: summary.competing_pages_count, color: 'var(--sev-high)' },
        ];
        if (slices.some((s) => s.value > 0)) {
          cards.push(
            <ChartCard key="cg-gaps" title="Content Gap Breakdown">
              <DonutBreakdownChart data={slices} centerLabel="Gaps" height={175} />
            </ChartCard>,
          );
        }
      }
      const sandbox = report?.dynamic_sandbox_evaluations ?? [];
      if (sandbox.length > 0) {
        const byRisk: Record<string, number> = {};
        for (const s of sandbox) {
          const r = String(s.answer_risk ?? (s.is_answerable ? 'LOW' : 'HIGH')).toUpperCase();
          byRisk[r] = (byRisk[r] ?? 0) + 1;
        }
        cards.push(
          <ChartCard key="cg-risk" title="Sandbox Answer Risk">
            <DonutBreakdownChart
              centerLabel="Queries"
              height={175}
              data={Object.entries(byRisk).map(([name, value]) => ({
                name,
                value,
                color: SEVERITY_COLORS[name] ?? 'var(--accent-primary)',
              }))}
            />
          </ChartCard>,
        );
      }
      break;
    }

    case 'answer-library': {
      const nodes = qGraph?.nodes ?? [];
      if (nodes.length > 0) {
        const byCat: Record<string, number> = {};
        for (const n of nodes) {
          const c = n.question_category ?? 'General';
          byCat[c] = (byCat[c] ?? 0) + 1;
        }
        const catBars = Object.entries(byCat)
          .map(([name, value]) => ({ name, value, color: 'var(--accent-primary)' }))
          .sort((a, b) => b.value - a.value)
          .slice(0, 8);
        cards.push(
          <ChartCard key="al-cat" title="Extracted Answers by Category">
            <HorizontalScoreBarChart data={catBars} maxValue={Math.max(1, ...catBars.map((b) => b.value))} height={180} />
          </ChartCard>,
        );
      }
      break;
    }

    case 'structure': {
      const hh = report?.heading_hierarchy;
      if (hh) {
        const hBars = [
          { name: 'Missing H1', value: hh.missing_h1?.length ?? 0, color: 'var(--sev-critical)' },
          { name: 'Multiple H1', value: hh.multiple_h1?.length ?? 0, color: 'var(--sev-high)' },
          { name: 'Duplicate H1', value: hh.duplicate_h1?.length ?? 0, color: 'var(--sev-medium)' },
        ].filter((b) => b.value > 0);
        if (hBars.length > 0) {
          cards.push(
            <ChartCard key="st-h1" title="Heading Hierarchy Issues">
              <HorizontalScoreBarChart data={hBars} maxValue={Math.max(1, ...hBars.map((b) => b.value))} height={165} />
            </ChartCard>,
          );
        }
      }
      const passages = (intelligence?.passage_extractability ?? []).flatMap((p) => p.passages ?? []);
      if (passages.length > 0) {
        const pct = (fn: (p: (typeof passages)[number]) => boolean) =>
          Math.round((passages.filter(fn).length / passages.length) * 100);
        cards.push(
          <ChartCard key="st-pass" title="Passage Structure Signals (%)">
            <HorizontalScoreBarChart
              data={[
                { name: 'Self-Contained', value: pct((p) => p.is_self_contained) },
                { name: 'Explicit Definition', value: pct((p) => p.has_explicit_definition) },
                { name: 'Source Attribution', value: pct((p) => p.source_attribution_found) },
              ]}
              unit="%"
              height={165}
            />
          </ChartCard>,
        );
      }
      break;
    }

    case 'structured-data': {
      const sv = report?.schema_validation;
      if (sv) {
        const valSlices = [
          { name: 'Valid Entities', value: sv.valid_entities_count ?? 0, color: 'var(--status-ok)' },
          { name: 'Warnings', value: sv.entities_with_warnings_count ?? 0, color: 'var(--sev-medium)' },
          { name: 'Errors', value: sv.entities_with_errors_count ?? 0, color: 'var(--sev-critical)' },
        ];
        if (valSlices.some((s) => s.value > 0)) {
          cards.push(
            <ChartCard key="sd-val" title="Schema Entity Validation">
              <DonutBreakdownChart data={valSlices} centerLabel="Entities" height={175} />
            </ChartCard>,
          );
        }
        const fmtSlices = [
          { name: 'JSON-LD', value: sv.json_ld_blocks ?? 0, color: 'var(--accent-primary)' },
          { name: 'Microdata', value: sv.microdata_blocks ?? 0, color: 'var(--prov-ai)' },
        ];
        if (fmtSlices.some((s) => s.value > 0)) {
          cards.push(
            <ChartCard key="sd-fmt" title="Structured Data Formats">
              <DonutBreakdownChart data={fmtSlices} centerLabel="Blocks" height={175} />
            </ChartCard>,
          );
        }
      }
      break;
    }

    case 'extractability': {
      const reps = intelligence?.passage_extractability ?? [];
      if (reps.length > 0) {
        const pageBars = [...reps]
          .sort((a, b) => b.overall_extractability_score - a.overall_extractability_score)
          .slice(0, 8)
          .map((r) => ({
            name: r.url.replace(/^https?:\/\/[^/]+/, '') || '/',
            value: Math.round(r.overall_extractability_score),
          }));
        cards.push(
          <ChartCard key="ex-pages" title="Page Extractability Ranking">
            <HorizontalScoreBarChart data={pageBars} height={190} />
          </ChartCard>,
        );
        const allPassages = reps.flatMap((r) => r.passages ?? []);
        if (allPassages.length > 0) {
          const byGrade: Record<string, number> = {};
          for (const p of allPassages) {
            byGrade[p.extractability_grade] = (byGrade[p.extractability_grade] ?? 0) + 1;
          }
          cards.push(
            <ChartCard key="ex-grade" title="Passage Extractability Grades">
              <DonutBreakdownChart
                centerLabel="Passages"
                height={175}
                data={Object.entries(byGrade).map(([name, value], i) => ({
                  name,
                  value,
                  color: PALETTE[i % PALETTE.length] ?? 'var(--accent-primary)',
                }))}
              />
            </ChartCard>,
          );
        }
      }
      break;
    }

    case 'search-intent': {
      if (questions.length > 0) {
        const byIntent: Record<string, number> = {};
        const byPersona: Record<string, number> = {};
        for (const q of questions) {
          if (q.intent) byIntent[q.intent] = (byIntent[q.intent] ?? 0) + 1;
          if (q.audience_persona) byPersona[q.audience_persona] = (byPersona[q.audience_persona] ?? 0) + 1;
        }
        const intSlices = Object.entries(byIntent).map(([name, value], i) => ({
          name,
          value,
          color: PALETTE[i % PALETTE.length] ?? 'var(--accent-primary)',
        }));
        if (intSlices.length > 0) {
          cards.push(
            <ChartCard key="si-int" title="Questions by Search Intent">
              <DonutBreakdownChart data={intSlices} centerLabel="Questions" height={175} />
            </ChartCard>,
          );
        }
        const perBars = Object.entries(byPersona)
          .map(([name, value]) => ({ name, value, color: 'var(--prov-python)' }))
          .sort((a, b) => b.value - a.value)
          .slice(0, 8);
        if (perBars.length > 0) {
          cards.push(
            <ChartCard key="si-per" title="Questions by Audience Persona">
              <HorizontalScoreBarChart data={perBars} maxValue={Math.max(1, ...perBars.map((b) => b.value))} height={175} />
            </ChartCard>,
          );
        }
      }
      break;
    }

    case 'entities': {
      if (questions.length > 0) {
        const byEnt: Record<string, number> = {};
        for (const q of questions) {
          if (q.entity_name) byEnt[q.entity_name] = (byEnt[q.entity_name] ?? 0) + 1;
        }
        const entBars = Object.entries(byEnt)
          .map(([name, value]) => ({ name, value, color: 'var(--accent-primary)' }))
          .sort((a, b) => b.value - a.value)
          .slice(0, 8);
        if (entBars.length > 0) {
          cards.push(
            <ChartCard key="en-top" title="Top Named Entities by Question Count">
              <HorizontalScoreBarChart data={entBars} maxValue={Math.max(1, ...entBars.map((b) => b.value))} height={180} />
            </ChartCard>,
          );
        }
      }
      break;
    }

    case 'competitors': {
      const bo = report?.competitor_bakeoff;
      if (bo && (bo.target_wins > 0 || bo.competitor_wins > 0 || bo.ties > 0)) {
        cards.push(
          <ChartCard key="bo-wlt" title={`Bakeoff Results vs. ${bo.competitor_domain}`}>
            <DonutBreakdownChart
              centerLabel="Questions"
              height={175}
              data={[
                { name: 'Your Wins', value: bo.target_wins, color: 'var(--status-ok)' },
                { name: 'Ties', value: bo.ties, color: 'var(--sev-info)' },
                { name: 'Rival Wins', value: bo.competitor_wins, color: 'var(--sev-critical)' },
              ]}
            />
          </ChartCard>,
        );
      }
      break;
    }

    case 'recommendations': {
      if (findings.length > 0) {
        const sevCounts: Record<string, number> = { CRITICAL: 0, HIGH: 0, MEDIUM: 0, LOW: 0, INFO: 0 };
        for (const f of findings) {
          const s = String(f.severity ?? 'INFO').toUpperCase();
          sevCounts[s] = (sevCounts[s] ?? 0) + 1;
        }
        const slices = Object.entries(sevCounts)
          .filter(([, v]) => v > 0)
          .map(([name, value]) => ({ name, value, color: SEVERITY_COLORS[name] ?? 'var(--sev-info)' }));
        if (slices.length > 0) {
          cards.push(
            <ChartCard key="rec-sev" title="AEO Findings by Severity">
              <DonutBreakdownChart data={slices} centerLabel="Findings" height={175} />
            </ChartCard>,
          );
        }
      }
      break;
    }

    case 'history': {
      const snaps = [...(history?.history ?? [])].reverse();
      if (snaps.length >= 2) {
        const trendData = snaps.map((s, i) => ({
          label: s.captured_at
            ? new Date(s.captured_at).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
            : `Run ${i + 1}`,
          readiness:
            typeof s.scorecard?.pillar_a_content_readiness?.composite_readiness_score === 'number'
              ? Math.round(s.scorecard.pillar_a_content_readiness.composite_readiness_score)
              : null,
          eligibility:
            typeof s.scorecard?.pillar_b_technical_eligibility?.composite_eligibility_score === 'number'
              ? Math.round(s.scorecard.pillar_b_technical_eligibility.composite_eligibility_score)
              : null,
        }));
        cards.push(
          <ChartCard key="hist-aeo" title="AEO Content Readiness vs. Technical Eligibility">
            <ScoreTrendChart
              data={trendData}
              series={[
                { key: 'readiness', name: 'Content Readiness', color: 'var(--accent-primary)' },
                { key: 'eligibility', name: 'Technical Eligibility', color: 'var(--prov-python)' },
              ]}
              height={220}
            />
          </ChartCard>,
        );
      }
      break;
    }

    case 'exports':
      break;
  }

  return <ChartGrid cards={cards} />;
}

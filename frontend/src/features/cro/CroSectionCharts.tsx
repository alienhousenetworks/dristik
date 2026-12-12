import type { ReactNode } from 'react';
import type { ForensicFinding } from '@/components/drawers/FindingDetailContent';
import {
  DivergingDeltaChart,
  DonutBreakdownChart,
  HorizontalScoreBarChart,
  ImpactEffortScatterChart,
  PillarRadarChart,
  ScoreTrendChart,
  SEVERITY_COLORS,
  type ScatterPoint,
} from '@/components/charts/Charts';
import type { CroSectionId } from './croSections';
import type {
  CroAuditListItem,
  CroExperimentItem,
  CroRemediationTask,
  CroReportPayload,
} from './croTypes';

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

function severitySlices(findings: ForensicFinding[]) {
  const counts: Record<string, number> = { CRITICAL: 0, HIGH: 0, MEDIUM: 0, LOW: 0, INFO: 0 };
  for (const f of findings) {
    const s = String(f.severity ?? 'INFO').toUpperCase();
    counts[s] = (counts[s] ?? 0) + 1;
  }
  return Object.entries(counts)
    .filter(([, v]) => v > 0)
    .map(([name, value]) => ({ name, value, color: SEVERITY_COLORS[name] ?? 'var(--sev-info)' }));
}

export function CroSectionCharts({
  sectionId,
  report,
  findings,
  experiments,
  tasks,
  croAudits,
}: {
  sectionId: CroSectionId;
  report?: CroReportPayload | null;
  findings: ForensicFinding[];
  experiments: CroExperimentItem[];
  tasks: CroRemediationTask[];
  croAudits: CroAuditListItem[];
}) {
  const cards: ReactNode[] = [];
  const cro = report?.cro_audit;
  const formAudit = report?.form_audit ?? cro?.form_friction;
  const wcag = report?.wcag_audit;
  const ga4 = report?.lifecycle_revenue?.ga4;

  switch (sectionId) {
    case 'overview': {
      const scores = [
        { name: 'Overall CRO', value: cro?.overall_cro_score },
        { name: 'CTA Action Clarity', value: cro?.cta_analysis?.action_clarity_score },
        { name: 'Trust & Authority', value: cro?.social_proof?.trust_authority_score },
        { name: 'Pricing Transparency', value: cro?.pricing_psychology?.commercial_transparency_score },
        { name: 'Form Friction Score', value: formAudit?.friction_score },
        { name: 'WCAG Compliance', value: wcag?.compliance_score },
        { name: 'Visual UX', value: report?.visual_ux?.overall_visual_ux_score },
      ]
        .filter((x): x is { name: string; value: number } => typeof x.value === 'number')
        .map((x) => ({ name: x.name, value: Math.round(x.value) }));

      if (scores.length > 0) {
        cards.push(
          <ChartCard key="ov-bars" title="CRO Dimension Scores">
            <HorizontalScoreBarChart data={scores} />
          </ChartCard>,
        );
      }
      if (scores.length >= 3) {
        cards.push(
          <ChartCard key="ov-radar" title="CRO Pillar Balance">
            <PillarRadarChart
              data={scores.map((s) => ({ subject: s.name.split(' ')[0] ?? s.name, value: s.value }))}
              primaryLabel="CRO"
              height={230}
            />
          </ChartCard>,
        );
      }
      const sev = severitySlices(findings);
      if (sev.length > 0) {
        cards.push(
          <ChartCard key="ov-sev" title="CRO Findings by Severity">
            <DonutBreakdownChart data={sev} centerLabel="Findings" height={175} />
          </ChartCard>,
        );
      }
      break;
    }

    case 'pages': {
      const sp = cro?.social_proof;
      const sigBars = [
        { name: 'Testimonials', value: sp?.total_testimonials ?? 0, color: 'var(--status-ok)' },
        { name: 'Client Logos', value: sp?.client_logos_detected ?? 0, color: 'var(--accent-primary)' },
        { name: 'Quantified Claims', value: sp?.quantified_proof_claims?.length ?? 0, color: 'var(--prov-python)' },
        { name: 'Trust Badges', value: sp?.trust_badges_detected?.length ?? 0, color: 'var(--prov-ai)' },
      ].filter((b) => b.value > 0);
      if (sigBars.length > 0) {
        cards.push(
          <ChartCard key="pg-trust" title="Detected Trust & Social Proof Signals">
            <HorizontalScoreBarChart data={sigBars} maxValue={Math.max(1, ...sigBars.map((b) => b.value))} height={175} />
          </ChartCard>,
        );
      }
      const sev = severitySlices(findings);
      if (sev.length > 0) {
        cards.push(
          <ChartCard key="pg-sev" title="Copy & Messaging Findings">
            <DonutBreakdownChart data={sev} centerLabel="Findings" height={175} />
          </ChartCard>,
        );
      }
      break;
    }

    case 'elements': {
      const cta = cro?.cta_analysis;
      if (cta) {
        const intentSlices = [
          { name: 'High Intent', value: cta.high_intent_count ?? 0, color: 'var(--status-ok)' },
          { name: 'Exploratory', value: cta.exploratory_count ?? 0, color: 'var(--accent-primary)' },
          { name: 'Passive / Generic', value: cta.passive_generic_count ?? 0, color: 'var(--sev-high)' },
        ];
        if (intentSlices.some((s) => s.value > 0)) {
          cards.push(
            <ChartCard key="el-cta" title="CTA Intent Mix">
              <DonutBreakdownChart data={intentSlices} centerLabel="CTAs" height={175} />
            </ChartCard>,
          );
        }
      }
      if (formAudit && formAudit.total_forms_detected > 0) {
        const formBars = [
          { name: 'Autofill Supported', value: formAudit.forms_with_autofill_support ?? 0, color: 'var(--status-ok)' },
          { name: 'Mobile Keyboards', value: formAudit.forms_with_mobile_keyboards ?? 0, color: 'var(--accent-primary)' },
          { name: 'Privacy Notices', value: formAudit.forms_with_privacy_notices ?? 0, color: 'var(--prov-python)' },
          { name: 'Missing Labels', value: formAudit.forms_with_missing_labels, color: 'var(--sev-critical)' },
          { name: 'No Confirmation', value: formAudit.forms_without_confirmation, color: 'var(--sev-high)' },
        ].filter((b) => b.value > 0);
        if (formBars.length > 0) {
          cards.push(
            <ChartCard key="el-forms" title="Form UX & Compliance Counts">
              <HorizontalScoreBarChart data={formBars} maxValue={Math.max(1, formAudit.total_forms_detected)} height={180} />
            </ChartCard>,
          );
        }
      }
      break;
    }

    case 'friction': {
      if (formAudit?.forms && formAudit.forms.length > 0) {
        const byRisk: Record<string, number> = {};
        for (const f of formAudit.forms) {
          const r = String(f.friction_risk || 'MEDIUM').toUpperCase();
          byRisk[r] = (byRisk[r] ?? 0) + 1;
        }
        cards.push(
          <ChartCard key="fr-risk" title="Forms by Friction Risk">
            <DonutBreakdownChart
              centerLabel="Forms"
              height={175}
              data={Object.entries(byRisk).map(([name, value]) => ({
                name,
                value,
                color: SEVERITY_COLORS[name] ?? 'var(--sev-high)',
              }))}
            />
          </ChartCard>,
        );
      }
      const sev = severitySlices(findings);
      if (sev.length > 0) {
        cards.push(
          <ChartCard key="fr-sev" title="Friction Findings by Severity">
            <DonutBreakdownChart data={sev} centerLabel="Findings" height={175} />
          </ChartCard>,
        );
      }
      break;
    }

    case 'wcag': {
      if (wcag) {
        cards.push(
          <ChartCard key="wc-pass" title="WCAG Checks Passed vs. Violations">
            <DonutBreakdownChart
              centerLabel="Checks"
              height={175}
              data={[
                { name: 'Passed', value: wcag.passed_checks_count, color: 'var(--status-ok)' },
                { name: 'Violations', value: wcag.violations_count, color: 'var(--sev-critical)' },
              ]}
            />
          </ChartCard>,
        );
        if (wcag.principle_scores && Object.keys(wcag.principle_scores).length >= 3) {
          cards.push(
            <ChartCard key="wc-radar" title="WCAG Principle Scores">
              <PillarRadarChart
                data={Object.entries(wcag.principle_scores).map(([subject, val]) => ({
                  subject,
                  value: Math.round(val),
                }))}
                primaryLabel="WCAG"
                height={220}
              />
            </ChartCard>,
          );
        }
        if (wcag.category_breakdown && wcag.category_breakdown.length > 0) {
          cards.push(
            <ChartCard key="wc-cat" title="WCAG Category Scores">
              <HorizontalScoreBarChart
                data={wcag.category_breakdown.map((c) => ({ name: c.name, value: Math.round(c.score) }))}
                height={185}
              />
            </ChartCard>,
          );
        }
      }
      break;
    }

    case 'behavioural': {
      if (ga4 && (typeof ga4.engagement_rate === 'number' || typeof ga4.conversion_rate === 'number')) {
        const bars = [
          { name: 'Engagement Rate', value: ga4.engagement_rate },
          { name: 'Conversion Rate', value: ga4.conversion_rate },
        ]
          .filter((x): x is { name: string; value: number } => typeof x.value === 'number')
          .map((x) => ({
            name: x.name,
            value: Math.round(x.value * (x.value <= 1 ? 100 : 1) * 10) / 10,
          }));
        cards.push(
          <ChartCard key="bh-ga4" title="Observed GA4 Rates (%)">
            <HorizontalScoreBarChart data={bars} unit="%" height={160} />
          </ChartCard>,
        );
      }
      break;
    }

    case 'experiments': {
      if (experiments.length > 0) {
        const byStatus: Record<string, number> = {};
        for (const e of experiments) {
          const s = e.status ?? 'draft';
          byStatus[s] = (byStatus[s] ?? 0) + 1;
        }
        cards.push(
          <ChartCard key="ex-stat" title="Experiments by Status">
            <DonutBreakdownChart
              centerLabel="Tests"
              height={175}
              data={Object.entries(byStatus).map(([name, value], i) => ({
                name,
                value,
                color: PALETTE[i % PALETTE.length] ?? 'var(--accent-primary)',
              }))}
            />
          </ChartCard>,
        );
      }
      break;
    }

    case 'opportunities': {
      const opps = report?.growth_opportunities ?? [];
      const parseLevel = (raw?: string | null): number | null => {
        const v = String(raw ?? '').toLowerCase();
        if (v.includes('low')) return 1;
        if (v.includes('med')) return 2;
        if (v.includes('high') || v.includes('crit')) return 3;
        return null;
      };
      const pts: ScatterPoint[] = [];
      opps.forEach((o, i) => {
        const imp = parseLevel(o.impact);
        const eff = parseLevel(o.effort);
        if (imp !== null && eff !== null) {
          pts.push({
            title: o.title ?? `Opportunity ${i + 1}`,
            impact: imp + ((Math.floor(i / 5) % 5) - 2) * 0.08,
            effort: eff + ((i % 5) - 2) * 0.08,
            severity: 'MEDIUM',
          });
        }
      });
      if (pts.length > 0) {
        cards.push(
          <ChartCard key="op-quad" title="Conversion Opportunities (Impact vs. Effort)">
            <ImpactEffortScatterChart data={pts} height={220} />
          </ChartCard>,
        );
      }
      break;
    }

    case 'checkout-lead': {
      if (formAudit && formAudit.total_forms_detected > 0) {
        const healthy = Math.max(
          0,
          formAudit.total_forms_detected -
            formAudit.forms_with_missing_labels -
            formAudit.forms_without_confirmation,
        );
        cards.push(
          <ChartCard key="cl-forms" title="Lead & Checkout Form Readiness">
            <DonutBreakdownChart
              centerLabel="Forms"
              height={175}
              data={[
                { name: 'Healthy Forms', value: healthy, color: 'var(--status-ok)' },
                { name: 'Missing Labels', value: formAudit.forms_with_missing_labels, color: 'var(--sev-critical)' },
                { name: 'No Confirmation', value: formAudit.forms_without_confirmation, color: 'var(--sev-high)' },
              ]}
            />
          </ChartCard>,
        );
      }
      break;
    }

    case 'mobile': {
      const vps = report?.visual_ux?.viewports;
      if (vps) {
        const vpBars = Object.values(vps).map((vp) => ({
          name: `${vp.device} (${vp.width}px)`,
          value: vp.detected_defects?.length ?? 0,
          color: (vp.detected_defects?.length ?? 0) > 0 ? 'var(--sev-high)' : 'var(--status-ok)',
        }));
        if (vpBars.length > 0) {
          cards.push(
            <ChartCard key="mb-vp" title="Visual Defects by Viewport">
              <HorizontalScoreBarChart data={vpBars} maxValue={Math.max(1, ...vpBars.map((b) => b.value))} height={175} />
            </ChartCard>,
          );
        }
      }
      const sev = severitySlices(findings);
      if (sev.length > 0) {
        cards.push(
          <ChartCard key="mb-sev" title="Mobile CRO Findings">
            <DonutBreakdownChart data={sev} centerLabel="Findings" height={175} />
          </ChartCard>,
        );
      }
      break;
    }

    case 'performance': {
      const gp = report?.google_performance;
      const lab = gp?.lab ?? {};
      const field = gp?.field ?? {};
      const combined = [
        ...Object.entries(lab)
          .filter(([, v]) => typeof v === 'number' && Number.isFinite(v))
          .slice(0, 5)
          .map(([k, v]) => ({ name: `Lab: ${k}`, value: Math.round((v as number) * 100) / 100, color: 'var(--accent-primary)' })),
        ...Object.entries(field)
          .filter(([, v]) => typeof v === 'number' && Number.isFinite(v))
          .slice(0, 5)
          .map(([k, v]) => ({ name: `Field: ${k}`, value: Math.round((v as number) * 100) / 100, color: 'var(--prov-python)' })),
      ];
      if (combined.length > 0) {
        cards.push(
          <ChartCard key="pf-cwv" title="Lab vs. Field Performance">
            <HorizontalScoreBarChart data={combined} maxValue={Math.max(100, ...combined.map((b) => b.value))} />
          </ChartCard>,
        );
      }
      break;
    }

    case 'recommendations': {
      if (tasks.length > 0) {
        const byPrio: Record<string, number> = {};
        const byStatus: Record<string, number> = {};
        for (const t of tasks) {
          const p = String(t.priority ?? 'MEDIUM').toUpperCase();
          const s = String(t.status ?? 'open');
          byPrio[p] = (byPrio[p] ?? 0) + 1;
          byStatus[s] = (byStatus[s] ?? 0) + 1;
        }
        cards.push(
          <ChartCard key="rc-prio" title="Tasks by Priority">
            <DonutBreakdownChart
              centerLabel="Tasks"
              height={175}
              data={Object.entries(byPrio).map(([name, value]) => ({
                name,
                value,
                color: SEVERITY_COLORS[name] ?? 'var(--accent-primary)',
              }))}
            />
          </ChartCard>,
        );
        const sBars = Object.entries(byStatus).map(([name, value]) => ({ name, value, color: 'var(--accent-primary)' }));
        cards.push(
          <ChartCard key="rc-stat" title="Tasks by Status">
            <HorizontalScoreBarChart data={sBars} maxValue={Math.max(1, ...sBars.map((b) => b.value))} height={175} />
          </ChartCard>,
        );
      }
      break;
    }

    case 'benchmarks':
    case 'history': {
      const runs = [...croAudits].reverse();
      if (runs.length >= 2) {
        const trendData = runs.map((r, i) => ({
          label: r.created_at
            ? new Date(r.created_at).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
            : `Run ${i + 1}`,
          score: typeof r.experience_score === 'number' ? Math.round(r.experience_score) : null,
        }));
        cards.push(
          <ChartCard key="hs-line" title="CRO Score History">
            <ScoreTrendChart
              data={trendData}
              series={[{ key: 'score', name: 'CRO Score', color: 'var(--accent-primary)' }]}
              height={220}
            />
          </ChartCard>,
        );
        const deltas = runs
          .slice(1)
          .map((r, i) => {
            const prev = runs[i];
            if (typeof r.experience_score !== 'number' || typeof prev?.experience_score !== 'number') return null;
            const label = r.created_at
              ? new Date(r.created_at).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
              : `Run ${i + 2}`;
            return { name: label, delta: Math.round(r.experience_score - prev.experience_score) };
          })
          .filter((d): d is { name: string; delta: number } => d !== null);
        if (deltas.length > 0) {
          cards.push(
            <ChartCard key="hs-delta" title="Run-over-Run CRO Deltas">
              <DivergingDeltaChart data={deltas} height={220} />
            </ChartCard>,
          );
        }
      }
      break;
    }

    case 'funnels':
    case 'segments':
    case 'exports':
      break;
  }

  return <ChartGrid cards={cards} />;
}

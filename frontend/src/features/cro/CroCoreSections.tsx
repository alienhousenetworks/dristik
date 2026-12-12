import type { ReactNode } from 'react';
import { ScoreRing } from '@/components/trust/ScoreRing';
import { NotMeasured } from '@/components/trust/NotMeasured';
import { ProvenanceBadge } from '@/components/trust/ProvenanceBadge';
import { SeverityBadge } from '@/components/trust/SeverityBadge';
import { EmptyState } from '@/components/states/DataStates';
import { Link } from '@/lib/projectRouting';
import type { ForensicFinding } from '@/components/drawers/FindingDetailContent';
import { DataTableCard, KpiGrid, normalizeSeverity } from '@/features/seo/SeoSectionLayout';
import { CopywritingPanel } from './CopywritingPanel';
import { BehaviorHeatmapPanel } from './BehaviorHeatmapPanel';
import type { CroClassification, CroSectionMeta } from './croSections';
import type {
  CroConnectorItem,
  CroExperimentItem,
  CroReportPayload,
} from './croTypes';

export interface CroCoreProps {
  section: CroSectionMeta;
  engineMode: 'Core' | 'CRO Enterprise';
  croScore: number | null;
  croScoreStatus?: string | null;
  report: CroReportPayload | undefined;
  findings: ForensicFinding[];
  onSelectFinding: (f: ForensicFinding) => void;
  connectors: CroConnectorItem[];
  funnels: Array<Record<string, unknown>>;
  events: Array<Record<string, unknown>>;
  experiments: CroExperimentItem[];
  onNavigate: (path: string) => void;
  /** Selected audit (analysis) id, used for visitor behaviour & heatmaps. */
  auditId?: string | null;
}

function classificationToEpistemic(cls: CroClassification) {
  if (cls === 'OBSERVED') return 'EXTERNALLY_VERIFIED' as const;
  if (cls === 'HYPOTHESIS') return 'HYPOTHESIS' as const;
  return 'PYTHON_VERIFIED' as const;
}

export function CroSectionFrame({
  section,
  engineMode,
  children,
}: {
  section: CroSectionMeta;
  engineMode: 'Core' | 'CRO Enterprise';
  children: ReactNode;
}) {
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <div className="font-mono text-[11px] uppercase tracking-wider text-ink-muted">
            {section.number ? `Section ${section.number}` : 'Deliverables'} · {engineMode} ·{' '}
            {section.classification}
          </div>
          <h2 className="text-[17px] font-semibold text-ink-primary">{section.label}</h2>
          <p className="text-[12px] text-ink-secondary">{section.subtitle}</p>
        </div>
        <ProvenanceBadge epistemicClass={classificationToEpistemic(section.classification)} />
      </div>
      {children}
    </div>
  );
}

export function CroCoreSections(props: CroCoreProps) {
  const {
    section,
    engineMode,
    croScore,
    croScoreStatus,
    report,
    findings,
    onSelectFinding,
    connectors,
    funnels,
    events,
    experiments,
    onNavigate,
  } = props;

  const cro = report?.cro_audit;
  const forms = report?.form_audit ?? cro?.form_friction;
  const wcag = report?.wcag_audit;
  const ga4 = report?.lifecycle_revenue?.ga4;
  const connectedBehavioural = connectors.filter((c) => c.connected).length;

  // 01. Overview
  if (section.id === 'overview') {
    const effectiveCro =
      typeof croScore === 'number'
        ? croScore
        : typeof cro?.overall_cro_score === 'number'
          ? cro.overall_cro_score
          : null;

    return (
      <CroSectionFrame section={section} engineMode={engineMode}>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
          <ScoreRing
            label="Static CRO Score"
            value={{
              score: effectiveCro,
              reason: croScoreStatus === 'UNAVAILABLE' ? 'CRO score unavailable' : 'Not measured',
            }}
          />
          <ScoreRing
            label="WCAG Accessibility (Independent)"
            value={{
              score: typeof wcag?.compliance_score === 'number' ? wcag.compliance_score : null,
              reason: 'WCAG accessibility not measured in this audit',
            }}
          />
          <div className="rounded-card border border-line-subtle bg-surface p-5">
            <div className="text-[12px] font-medium uppercase tracking-wider text-ink-muted">
              Observed Behavioural Telemetry
            </div>
            <dl className="mt-3 grid grid-cols-2 gap-2 font-mono text-[13px]">
              <div>
                <dt className="text-[11px] text-ink-muted">Connectors</dt>
                <dd className="tabular-nums text-ink-primary">{connectedBehavioural}</dd>
              </div>
              <div>
                <dt className="text-[11px] text-ink-muted">Experiments</dt>
                <dd className="tabular-nums text-ink-primary">{experiments.length}</dd>
              </div>
            </dl>
            <p className="mt-3 border-t border-line-subtle pt-2 text-[11px] text-ink-secondary">
              Static CRO inspection and observed user behaviour are strictly separated. Conversion
              rates are never estimated when analytics are disconnected.
            </p>
          </div>
        </div>

        <KpiGrid
          stats={[
            { label: 'CTAs Inspected (STATIC)', value: cro?.cta_analysis?.total_ctas_detected },
            { label: 'Forms Inspected (STATIC)', value: forms?.total_forms_detected },
            { label: 'WCAG Violations (WCAG)', value: wcag?.violations_count },
            {
              label: 'Observed Conv. Rate',
              value:
                ga4?.is_connected && typeof ga4.conversion_rate === 'number'
                  ? `${ga4.conversion_rate}%`
                  : 'Unconnected',
            },
          ]}
        />

        <section className="rounded-card border border-line-subtle bg-surface p-5">
          <h3 className="text-[14px] font-semibold text-ink-primary">
            Priority Conversion & UX Findings ({findings.length})
          </h3>
          {findings.length === 0 ? (
            <div className="mt-3">
              <EmptyState
                title="No CRO findings recorded"
                description="Run an audit with the CRO pillar enabled to inspect static conversion and usability findings."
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
                    <span className="text-[13px] font-medium text-ink-primary">{f.title}</span>
                    {f.severity ? <SeverityBadge severity={normalizeSeverity(f.severity)} /> : null}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>
      </CroSectionFrame>
    );
  }

  // 02. Pages & Copywriting (reuses CopywritingPanel + Value Prop & Social Proof)
  if (section.id === 'pages') {
    const vp = cro?.value_prop;
    const sp = cro?.social_proof;
    return (
      <CroSectionFrame section={section} engineMode={engineMode}>
        <KpiGrid
          stats={[
            { label: 'Value Prop Grade (STATIC)', value: vp?.clarity_grade ?? '—' },
            { label: 'Adjacent Hero CTA', value: vp ? (vp.has_adjacent_cta ? 'Yes' : 'No') : '—' },
            { label: 'Testimonials / Logos', value: `${sp?.total_testimonials ?? 0} / ${sp?.client_logos_detected ?? 0}` },
            { label: 'Trust Authority Score', value: typeof sp?.trust_authority_score === 'number' ? Math.round(sp.trust_authority_score) : '—' },
          ]}
        />
        <p className="text-[12px] text-ink-secondary">
          Classification: <span className="font-mono text-ink-primary">HYPOTHESIS</span> — copywriting
          rewrites are evidence-grounded proposals until validated by an A/B experiment.
        </p>
        <CopywritingPanel pageReports={report?.page_reports ?? []} />
      </CroSectionFrame>
    );
  }

  // 03. Journeys & Funnels (OBSERVED)
  if (section.id === 'funnels') {
    const allFunnels = [...funnels, ...(ga4?.funnels ?? [])];
    return (
      <CroSectionFrame section={section} engineMode={engineMode}>
        {allFunnels.length === 0 ? (
          <NotMeasured
            status="NOT_CONFIGURED"
            reason="No observed funnel telemetry is connected for this workspace. Funnel abandonment and drop-off rates are strictly OBSERVED metrics and are never fabricated from static HTML."
            actionLabel="Connect Analytics"
            onAction={() => onNavigate('/integrations')}
          />
        ) : (
          <DataTableCard
            title="Observed Conversion Funnels"
            count={allFunnels.length}
            columns={['Funnel / Step', 'Details']}
            rows={allFunnels.map((f) => [
              <span key="n" className="font-medium">{String(f.name ?? f.funnel_name ?? 'Funnel')}</span>,
              <pre key="d" className="max-w-xl overflow-auto font-mono text-[11px] text-ink-secondary">
                {JSON.stringify(f)}
              </pre>,
            ])}
            emptyTitle="No funnels observed"
            emptyDescription="Connect GA4 or first-party event ingestion to populate funnel drop-offs."
          />
        )}
      </CroSectionFrame>
    );
  }

  // 04. CTAs & Forms (STATIC)
  if (section.id === 'elements') {
    const ctas = cro?.cta_analysis?.ctas ?? [];
    const formList = forms?.forms ?? [];

    return (
      <CroSectionFrame section={section} engineMode={engineMode}>
        <KpiGrid
          stats={[
            { label: 'Total CTAs', value: cro?.cta_analysis?.total_ctas_detected ?? ctas.length },
            { label: 'High-Intent / Passive', value: `${cro?.cta_analysis?.high_intent_count ?? 0} / ${cro?.cta_analysis?.passive_generic_count ?? 0}` },
            { label: 'Forms Detected', value: forms?.total_forms_detected ?? formList.length },
            { label: 'Missing Form Labels', value: forms?.forms_with_missing_labels ?? 0 },
          ]}
        />
        <DataTableCard
          title="CTA Inventory & Placement (STATIC)"
          count={ctas.length}
          columns={['CTA Text', 'Zone', 'Intent', 'Touch Target', 'Rewrite Hypothesis']}
          rows={ctas.slice(0, 30).map((c) => [
            <span key="t" className="font-medium">{c.cta_text}</span>,
            <span key="z" className="font-mono text-[11px]">{c.placement_zone || 'BODY'}</span>,
            <span key="i" className="font-mono text-[11px] text-ink-secondary">{c.intent_category || '—'}</span>,
            <span key="tt">{c.is_accessible_touch_target === false ? 'Too small' : 'OK'}</span>,
            <span key="rw" className="text-ink-secondary">{c.suggested_rewrite || '—'}</span>,
          ])}
          emptyTitle="No CTAs inspected"
          emptyDescription="Run an audit with the CRO pillar enabled to inspect page CTAs."
        />
        <DataTableCard
          title="Form Usability & Field Audit (STATIC)"
          count={formList.length}
          columns={['Page URL', 'Inputs', 'Missing Labels', 'Autofill', 'Mobile Keyboard', 'Friction Risk']}
          rows={formList.slice(0, 25).map((f) => [
            <span key="u" className="font-mono text-[11px] break-all">{f.page_url}</span>,
            <span key="in" className="font-mono tabular-nums">{f.input_count}</span>,
            <span key="ml" className="font-mono tabular-nums">{f.missing_labels_count}</span>,
            <span key="af" className="font-mono tabular-nums">{f.autofill_supported_count ?? 0}</span>,
            <span key="mk">{f.mobile_keyboard_optimized ? 'Yes' : 'No'}</span>,
            <SeverityBadge key="r" severity={normalizeSeverity(f.friction_risk)} />,
          ])}
          emptyTitle="No forms detected on crawled pages"
          emptyDescription="Lead capture and checkout forms will appear here when present on crawled URLs."
        />
      </CroSectionFrame>
    );
  }

  // 05. Friction Analysis (STATIC)
  if (section.id === 'friction') {
    const passiveCtas = (cro?.cta_analysis?.ctas ?? []).filter((c) => c.is_passive_friction);
    const visualDefects = report?.visual_ux?.critical_visual_defects ?? [];

    return (
      <CroSectionFrame section={section} engineMode={engineMode}>
        <KpiGrid
          stats={[
            { label: 'Form Friction Grade', value: forms?.cro_friction_grade ?? '—' },
            { label: 'Form Friction Score', value: typeof forms?.friction_score === 'number' ? Math.round(forms.friction_score) : '—' },
            { label: 'Passive-Friction CTAs', value: passiveCtas.length },
            { label: 'Visual UX Defects', value: visualDefects.length },
          ]}
        />
        <DataTableCard
          title="Detected Static Usability & Friction Obstacles"
          count={findings.length + visualDefects.length}
          columns={['Friction Signal', 'Source', 'Severity', 'Action']}
          rows={[
            ...findings.slice(0, 25).map((f) => [
              <span key="t" className="font-medium">{f.title}</span>,
              <span key="s" className="font-mono text-[11px] text-ink-secondary">STATIC · {f.category || 'CRO'}</span>,
              f.severity ? <SeverityBadge key="sv" severity={normalizeSeverity(f.severity)} /> : '—',
              <button
                key="a"
                type="button"
                onClick={() => onSelectFinding(f)}
                className="text-[12px] font-medium text-accent hover:underline"
              >
                Inspect →
              </button>,
            ]),
            ...visualDefects.slice(0, 15).map((d) => [
              <span key="t" className="font-medium">{d.title || d.detail || 'Visual defect'}</span>,
              <span key="s" className="font-mono text-[11px] text-ink-secondary">
                STATIC · {d.device || 'Visual'}
              </span>,
              <SeverityBadge key="sv" severity="MEDIUM" />,
              <span key="a" className="font-mono text-[11px] text-ink-muted">{d.url || '—'}</span>,
            ]),
          ]}
          emptyTitle="No static friction obstacles detected"
          emptyDescription="Static form, CTA, and visual layout checks passed without major friction."
        />
      </CroSectionFrame>
    );
  }

  // 06. WCAG Accessibility (STATIC / WCAG — strictly separate from conversion score)
  if (section.id === 'wcag') {
    const violations = wcag?.violations ?? [];
    return (
      <CroSectionFrame section={section} engineMode={engineMode}>
        <KpiGrid
          stats={[
            { label: 'WCAG Compliance Score', value: typeof wcag?.compliance_score === 'number' ? Math.round(wcag.compliance_score) : '—' },
            { label: 'Conformance Status', value: wcag?.conformance_status ?? '—' },
            { label: 'Violations', value: wcag?.violations_count ?? violations.length },
            { label: 'Passed Checks', value: wcag?.passed_checks_count ?? '—' },
          ]}
        />
        <p className="text-[12px] text-ink-secondary">
          WCAG conformance is measured independently and is never blended into the conversion score.
        </p>
        <DataTableCard
          title="WCAG 2.2 Accessibility Violations"
          count={violations.length}
          columns={['Criterion', 'Level', 'Principle', 'URL', 'Severity', 'Description']}
          rows={violations.slice(0, 40).map((v) => [
            <span key="c" className="font-mono text-[11px] font-medium">{v.wcag_criterion}</span>,
            <span key="l" className="font-mono text-[11px]">{v.level}</span>,
            <span key="p" className="text-ink-secondary">{v.principle}</span>,
            <span key="u" className="font-mono text-[11px] break-all text-ink-secondary">{v.url}</span>,
            <SeverityBadge key="s" severity={normalizeSeverity(v.severity)} />,
            <span key="d" className="text-ink-secondary">{v.description}</span>,
          ])}
          emptyTitle="No WCAG accessibility violations recorded"
          emptyDescription="Automated WCAG checks detected zero violations on the inspected pages."
        />
      </CroSectionFrame>
    );
  }

  // 07. Behavioural Analytics (OBSERVED)
  if (section.id === 'behavioural') {
    const allEvents = [...events, ...(ga4?.events ?? [])];
    const hasObserved = Boolean(ga4?.is_connected || connectedBehavioural > 0 || allEvents.length > 0);

    return (
      <CroSectionFrame section={section} engineMode={engineMode}>
        <BehaviorHeatmapPanel auditId={props.auditId} onNavigate={onNavigate} />
        <KpiGrid
          stats={[
            { label: 'Connected Providers', value: connectedBehavioural },
            { label: 'Observed Events', value: allEvents.length },
            {
              label: 'GA4 Engagement Rate',
              value:
                ga4?.is_connected && typeof ga4.engagement_rate === 'number'
                  ? `${ga4.engagement_rate}%`
                  : '—',
            },
            {
              label: 'GA4 Conversion Rate',
              value:
                ga4?.is_connected && typeof ga4.conversion_rate === 'number'
                  ? `${ga4.conversion_rate}%`
                  : '—',
            },
          ]}
        />
        {!hasObserved ? (
          <NotMeasured
            status="NOT_CONFIGURED"
            reason="No behavioural analytics provider (GA4, Clarity/Hotjar, or dristik-events.js SDK) is connected. Clicks, scroll depth, heatmaps, rage clicks, and conversion rates are never fabricated."
            actionLabel="Connect Analytics"
            onAction={() => onNavigate('/integrations')}
          />
        ) : (
          <DataTableCard
            title="Observed Behavioural Events & Connectors"
            count={allEvents.length}
            columns={['Event / Signal', 'Payload']}
            rows={allEvents.slice(0, 30).map((ev) => [
              <span key="e" className="font-mono text-[11px] font-medium">
                {String(ev.event_name ?? ev.name ?? 'event')}
              </span>,
              <span key="p" className="font-mono text-[11px] text-ink-secondary">
                {JSON.stringify(ev)}
              </span>,
            ])}
            emptyTitle="No behavioural events ingested yet"
            emptyDescription="Events sent via dristik-events.js or GA4 appear here once recorded."
          />
        )}
      </CroSectionFrame>
    );
  }

  // 08. Experiments
  return (
    <CroSectionFrame section={section} engineMode={engineMode}>
      <KpiGrid
        stats={[
          { label: 'Total Experiments', value: experiments.length },
          { label: 'Running', value: experiments.filter((e) => String(e.status).toLowerCase() === 'running').length },
          { label: 'Completed', value: experiments.filter((e) => String(e.status).toLowerCase() === 'completed').length },
          { label: 'Draft / Planned', value: experiments.filter((e) => !['running', 'completed'].includes(String(e.status).toLowerCase())).length },
        ]}
      />
      <div className="flex justify-end">
        <Link to="/cro/experiments/new" className="inline-flex items-center rounded-control bg-accent px-3 py-1.5 text-[13px] font-medium text-white hover:bg-accent-hover">
          New experiment
        </Link>
      </div>
      <DataTableCard
        title="CRO Experiments & Statistical Registry"
        count={experiments.length}
        columns={['Experiment', 'Primary Metric', 'Baseline / MDE', 'Duration', 'Status', 'Owner']}
        rows={experiments.map((ex) => [
          <div key="t" className="space-y-0.5">
            {ex.experiment_id ? (
              <Link to={`/cro/experiments/${encodeURIComponent(ex.experiment_id)}`} className="font-medium text-accent hover:underline">{ex.title}</Link>
            ) : (
              <div className="font-medium">{ex.title}</div>
            )}
            {ex.hypothesis_statement ? (
              <div className="text-[11px] text-ink-secondary">{ex.hypothesis_statement}</div>
            ) : null}
          </div>,
          <span key="m" className="text-ink-secondary">{ex.primary_metric || 'Primary Conversion Rate'}</span>,
          <span key="b" className="font-mono text-[11px] tabular-nums">
            {typeof ex.baseline_rate_input === 'number' ? `${(ex.baseline_rate_input * 100).toFixed(1)}%` : '—'} /{' '}
            {typeof ex.minimum_detectable_effect === 'number' ? `${Math.round(ex.minimum_detectable_effect * 100)}%` : '—'}
          </span>,
          <span key="d" className="font-mono text-[11px]">{ex.planned_duration_days ? `${ex.planned_duration_days}d` : '—'}</span>,
          <span key="s" className="font-mono text-[11px] uppercase">{ex.status || 'DRAFT'}</span>,
          <span key="o" className="text-ink-secondary">{ex.owner || '—'}</span>,
        ])}
        emptyTitle="No CRO experiments registered"
        emptyDescription="Create an experiment to fix its hypothesis, sample size, guardrails and decision rule before it runs."
      />
    </CroSectionFrame>
  );
}

import { API_BASE } from '@/api/client';
import { NotMeasured } from '@/components/trust/NotMeasured';
import { SeverityBadge } from '@/components/trust/SeverityBadge';
import type { ForensicFinding } from '@/components/drawers/FindingDetailContent';
import { DataTableCard, KpiGrid, normalizeSeverity } from '@/features/seo/SeoSectionLayout';
import { CroSectionFrame } from './CroCoreSections';
import type { CroSectionMeta } from './croSections';
import type {
  CroAuditListItem,
  CroRemediationTask,
  CroReportPayload,
} from './croTypes';

export interface CroExtendedProps {
  section: CroSectionMeta;
  engineMode: 'Core' | 'CRO Enterprise';
  auditId: string | null;
  domain: string | null;
  report: CroReportPayload | undefined;
  findings: ForensicFinding[];
  onSelectFinding: (f: ForensicFinding) => void;
  tasks: CroRemediationTask[];
  croAudits: CroAuditListItem[];
  coreDomainRuns: Array<{
    analysis_id: string;
    domain: string;
    status: string;
    score_cro?: number | null;
    created_at?: string;
  }>;
  onNavigate: (path: string) => void;
  onSelectAudit: (auditId: string) => void;
}

export function CroExtendedSections(props: CroExtendedProps) {
  const {
    section,
    engineMode,
    auditId,
    domain,
    report,
    findings,
    onSelectFinding,
    tasks,
    croAudits,
    coreDomainRuns,
    onNavigate,
    onSelectAudit,
  } = props;

  const cro = report?.cro_audit;
  const forms = report?.form_audit ?? cro?.form_friction;
  const ga4 = report?.lifecycle_revenue?.ga4;

  // 09. Conversion Opportunities (HYPOTHESIS)
  if (section.id === 'opportunities') {
    const opps = report?.growth_opportunities ?? [];
    const remedies = cro?.actionable_remedies ?? [];
    return (
      <CroSectionFrame section={section} engineMode={engineMode}>
        <KpiGrid
          stats={[
            { label: 'Growth Opportunities', value: opps.length },
            { label: 'CRO Hypotheses', value: remedies.length },
            { label: 'Pricing Transparency', value: typeof cro?.pricing_psychology?.commercial_transparency_score === 'number' ? Math.round(cro.pricing_psychology.commercial_transparency_score) : '—' },
            { label: 'Guarantee Signals', value: cro?.pricing_psychology?.guarantee_signals?.length ?? 0 },
          ]}
        />
        <p className="text-[12px] text-ink-secondary">
          All opportunities below are <span className="font-mono text-ink-primary">HYPOTHESIS</span>{' '}
          items — expected impact must be validated via controlled A/B testing (no guaranteed uplift).
        </p>
        <DataTableCard
          title="Evidence-Backed Conversion Opportunities"
          count={opps.length + remedies.length}
          columns={['Opportunity Hypothesis', 'Category', 'Expected Impact', 'Effort']}
          rows={[
            ...opps.map((o) => [
              <div key="t" className="space-y-0.5">
                <div className="font-medium">{o.title || 'Conversion opportunity'}</div>
                {o.description ? <div className="text-[11px] text-ink-secondary">{o.description}</div> : null}
              </div>,
              <span key="c" className="font-mono text-[11px]">{o.category || 'CRO'}</span>,
              <span key="i" className="text-ink-secondary">{o.impact || 'Hypothesis'}</span>,
              <span key="e" className="text-ink-secondary">{o.effort || '—'}</span>,
            ]),
            ...remedies.map((text) => [
              <span key="t" className="font-medium">{text}</span>,
              <span key="c" className="font-mono text-[11px]">CRO_AUDIT</span>,
              <span key="i" className="text-ink-secondary">Hypothesis (untested)</span>,
              <span key="e" className="text-ink-secondary">—</span>,
            ]),
          ]}
          emptyTitle="No conversion opportunities listed"
          emptyDescription="Run an audit with the CRO pillar enabled to surface evidence-backed hypotheses."
        />
      </CroSectionFrame>
    );
  }

  // 10. Checkout & Lead Flow (STATIC + OBSERVED)
  if (section.id === 'checkout-lead') {
    const pp = cro?.pricing_psychology;
    const formList = forms?.forms ?? [];
    return (
      <CroSectionFrame section={section} engineMode={engineMode}>
        <KpiGrid
          stats={[
            { label: 'Pricing Page Detected', value: pp ? (pp.pricing_page_detected ? 'Yes' : 'No') : '—' },
            { label: 'Pricing Tiers', value: pp?.detected_tiers_count ?? 0 },
            { label: 'Forms w/ Confirmation', value: formList.filter((f) => f.has_confirmation_destination).length },
            { label: 'Forms w/ Privacy Notice', value: forms?.forms_with_privacy_notices ?? formList.filter((f) => f.privacy_notice_present).length },
          ]}
        />
        {!ga4?.is_connected ? (
          <NotMeasured
            status="NOT_CONFIGURED"
            reason="Checkout & lead form abandonment rates require connected analytics telemetry. Below are deterministic static form & pricing flow checks."
          />
        ) : null}
        <DataTableCard
          title="Lead Capture & Checkout Form Flow Inspection (STATIC)"
          count={formList.length}
          columns={['Page URL', 'Required Fields', 'Validation', 'Privacy Notice', 'Confirmation', 'Friction']}
          rows={formList.map((f) => [
            <span key="u" className="font-mono text-[11px] break-all">{f.page_url}</span>,
            <span key="rf" className="font-mono tabular-nums">{f.required_fields_count ?? f.input_count}</span>,
            <span key="v">{f.validation_messages_present ? 'Present' : 'Not detected'}</span>,
            <span key="p">{f.privacy_notice_present ? 'Present' : 'Missing'}</span>,
            <span key="c">{f.has_confirmation_destination ? 'Confirmed' : 'Missing'}</span>,
            <SeverityBadge key="fr" severity={normalizeSeverity(f.friction_risk)} />,
          ])}
          emptyTitle="No lead or checkout forms detected"
          emptyDescription="Lead capture and checkout flows will be audited here when forms are discovered."
        />
      </CroSectionFrame>
    );
  }

  // 11. Mobile Experience (STATIC)
  if (section.id === 'mobile') {
    const mobileVp = report?.visual_ux?.viewports?.mobile;
    const defects = mobileVp?.detected_defects ?? [];
    const ctas = cro?.cta_analysis?.ctas ?? [];
    const smallTouchTargets = ctas.filter((c) => c.is_accessible_touch_target === false);
    const pages = report?.crawl_manifest?.pages ?? [];
    const viewportPresent = pages.filter((p) => Boolean(p.viewport)).length;

    return (
      <CroSectionFrame section={section} engineMode={engineMode}>
        <KpiGrid
          stats={[
            { label: 'Mobile Viewport Defects', value: mobileVp ? defects.length : '—' },
            { label: 'Small CTA Touch Targets', value: smallTouchTargets.length },
            { label: 'Mobile-Keyboard Forms', value: forms?.forms_with_mobile_keyboards ?? 0 },
            { label: 'Viewport Meta Coverage', value: pages.length > 0 ? `${viewportPresent}/${pages.length}` : '—' },
          ]}
        />
        {!mobileVp ? (
          <NotMeasured
            status="NOT_MEASURED"
            reason="Headless mobile viewport screenshot inspection was not captured for this audit. Showing static CTA touch-target and viewport meta checks."
          />
        ) : null}
        <DataTableCard
          title="Mobile Layout & Touch-Target Diagnostics"
          count={defects.length + smallTouchTargets.length}
          columns={['Signal', 'Category', 'Detail']}
          rows={[
            ...defects.map((d) => [
              <span key="s" className="font-medium">{d}</span>,
              <span key="c" className="font-mono text-[11px]">MOBILE_VIEWPORT</span>,
              <span key="dt" className="text-ink-secondary">Detected at {mobileVp?.width}×{mobileVp?.height}px</span>,
            ]),
            ...smallTouchTargets.map((c) => [
              <span key="s" className="font-medium">CTA touch target below recommended size: &ldquo;{c.cta_text}&rdquo;</span>,
              <span key="c" className="font-mono text-[11px]">TOUCH_TARGET</span>,
              <span key="dt" className="font-mono text-[11px] break-all text-ink-secondary">{c.page_url}</span>,
            ]),
          ]}
          emptyTitle="No mobile CRO defects detected"
          emptyDescription="Mobile viewport, touch-target, and form input checks reported no defects."
        />
      </CroSectionFrame>
    );
  }

  // 12. Performance & UX
  if (section.id === 'performance') {
    const perf = report?.google_performance;
    const ttfb = report?.crawl_manifest?.ttfb_stats;
    return (
      <CroSectionFrame section={section} engineMode={engineMode}>
        <KpiGrid
          stats={[
            { label: 'Median TTFB', value: typeof ttfb?.median_ms === 'number' ? `${Math.round(ttfb.median_ms)} ms` : '—' },
            { label: 'Max TTFB', value: typeof ttfb?.max_ms === 'number' ? `${Math.round(ttfb.max_ms)} ms` : '—' },
            { label: 'Lab CWV', value: perf?.lab ? 'Measured' : 'Not measured' },
            { label: 'Field CrUX', value: perf?.field ? 'Observed' : 'Unavailable' },
          ]}
        />
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <div className="rounded-card border border-line-subtle bg-surface p-5">
            <h3 className="text-[14px] font-semibold text-ink-primary">Lab Performance (Synthetic)</h3>
            {perf?.lab ? (
              <pre className="mt-3 overflow-auto rounded bg-elevated p-3 font-mono text-[12px]">
                {JSON.stringify(perf.lab, null, 2)}
              </pre>
            ) : (
              <div className="mt-3">
                <NotMeasured reason="Lab PageSpeed metrics not returned for this audit." />
              </div>
            )}
          </div>
          <div className="rounded-card border border-line-subtle bg-surface p-5">
            <h3 className="text-[14px] font-semibold text-ink-primary">Field Performance (CrUX Real Users)</h3>
            {perf?.field ? (
              <pre className="mt-3 overflow-auto rounded bg-elevated p-3 font-mono text-[12px]">
                {JSON.stringify(perf.field, null, 2)}
              </pre>
            ) : (
              <div className="mt-3">
                <NotMeasured
                  status="DATA_UNAVAILABLE"
                  reason="CrUX field telemetry unavailable for this origin (never substituted with lab scores)."
                />
              </div>
            )}
          </div>
        </div>
      </CroSectionFrame>
    );
  }

  // 13. Audience Segments (OBSERVED)
  if (section.id === 'segments') {
    const sources = ga4?.traffic_sources ?? [];
    const landings = ga4?.landing_pages ?? [];
    return (
      <CroSectionFrame section={section} engineMode={engineMode}>
        {!ga4?.is_connected || (sources.length === 0 && landings.length === 0) ? (
          <NotMeasured
            status="NOT_CONFIGURED"
            reason="Audience segment conversion breakdowns (device, traffic source, landing page, geography) require connected GA4 or first-party behavioural analytics."
            actionLabel="Connect Analytics"
            onAction={() => onNavigate('/integrations')}
          />
        ) : (
          <DataTableCard
            title="Observed Traffic Source & Landing Page Segments"
            count={sources.length + landings.length}
            columns={['Segment', 'Observed Metrics']}
            rows={[...sources, ...landings].slice(0, 30).map((s) => [
              <span key="n" className="font-medium">{String(s.source ?? s.page ?? s.channel ?? 'Segment')}</span>,
              <span key="m" className="font-mono text-[11px] text-ink-secondary">{JSON.stringify(s)}</span>,
            ])}
            emptyTitle="No audience segment data"
            emptyDescription="Connect GA4 to inspect conversion rates by audience dimension."
          />
        )}
      </CroSectionFrame>
    );
  }

  // 14. Conversion Benchmarks
  if (section.id === 'benchmarks') {
    const hasObservedBaseline = Boolean(ga4?.is_connected && typeof ga4.conversion_rate === 'number');
    return (
      <CroSectionFrame section={section} engineMode={engineMode}>
        <KpiGrid
          stats={[
            { label: 'Observed Conversion Rate', value: hasObservedBaseline ? `${ga4?.conversion_rate}%` : '—' },
            { label: 'Observed Engagement Rate', value: ga4?.is_connected && typeof ga4.engagement_rate === 'number' ? `${ga4.engagement_rate}%` : '—' },
            { label: 'Historical CRO Runs', value: croAudits.length + coreDomainRuns.length },
            { label: 'External Benchmarks', value: 'Not connected' },
          ]}
        />
        {!hasObservedBaseline ? (
          <NotMeasured
            status="INSUFFICIENT_DATA"
            reason="Observed conversion benchmarks require connected analytics telemetry or multiple historical CRO runs. Unverified industry averages are never fabricated."
            actionLabel="Connect Analytics"
            onAction={() => onNavigate('/integrations')}
          />
        ) : null}
      </CroSectionFrame>
    );
  }

  // 15. Recommendations
  if (section.id === 'recommendations') {
    const remedies = [...(cro?.actionable_remedies ?? []), ...(forms?.actionable_remedies ?? [])];
    return (
      <CroSectionFrame section={section} engineMode={engineMode}>
        <KpiGrid
          stats={[
            { label: 'CRO Findings', value: findings.length },
            { label: 'Remediation Tasks', value: tasks.length },
            { label: 'Actionable Remedies', value: remedies.length },
            { label: 'Classification', value: 'HYPOTHESIS' },
          ]}
        />
        <DataTableCard
          title="Prioritized CRO Recommendations & Tasks"
          count={tasks.length + findings.length + remedies.length}
          columns={['Recommendation', 'Priority / Severity', 'Status / Owner', 'Action']}
          rows={[
            ...tasks.slice(0, 20).map((t) => [
              <span key="t" className="font-medium">{t.title || t.problem || t.task_id || 'CRO Task'}</span>,
              <span key="p" className="font-mono text-[11px]">{t.priority || 'P1'}</span>,
              <span key="s" className="text-ink-secondary">{t.verification_status || t.status || 'OPEN'}</span>,
              <span key="a" className="font-mono text-[11px] text-ink-muted">{t.owner || 'Growth'}</span>,
            ]),
            ...findings.slice(0, 20).map((f) => [
              <span key="t" className="font-medium">{f.title}</span>,
              f.severity ? <SeverityBadge key="p" severity={normalizeSeverity(f.severity)} /> : '—',
              <span key="s" className="text-ink-secondary">{f.category || 'CRO'}</span>,
              <button
                key="a"
                type="button"
                onClick={() => onSelectFinding(f)}
                className="text-[12px] font-medium text-accent hover:underline"
              >
                Inspect →
              </button>,
            ]),
            ...remedies.slice(0, 15).map((r) => [
              <span key="t" className="font-medium">{r}</span>,
              <span key="p" className="font-mono text-[11px]">HYPOTHESIS</span>,
              <span key="s" className="text-ink-secondary">Static CRO Audit</span>,
              <span key="a" className="font-mono text-[11px] text-ink-muted">—</span>,
            ]),
          ]}
          emptyTitle="No CRO recommendations yet"
          emptyDescription="Prioritized CRO actions appear once findings or remediation tasks are generated."
        />
      </CroSectionFrame>
    );
  }

  // 16. Audit History
  if (section.id === 'history') {
    const totalRuns = coreDomainRuns.length + croAudits.length;
    return (
      <CroSectionFrame section={section} engineMode={engineMode}>
        <KpiGrid
          stats={[
            { label: 'Domain', value: domain || report?.domain || '—' },
            { label: 'Core Audits', value: coreDomainRuns.length },
            { label: 'CRO Enterprise Audits', value: croAudits.length },
            { label: 'History Status', value: totalRuns >= 2 ? 'Comparable' : 'Baseline Only' },
          ]}
        />
        {totalRuns < 2 ? (
          <NotMeasured
            status="INSUFFICIENT_DATA"
            reason="At least two completed audits for this domain are required to compare CRO score trends and remediation progress."
          />
        ) : null}
        <DataTableCard
          title="Historical CRO Audits"
          count={totalRuns}
          columns={['Audit ID', 'Engine', 'Status', 'CRO Score', 'Date', 'Action']}
          rows={[
            ...coreDomainRuns.map((r) => [
              <span key="id" className="font-mono text-[11px]">{r.analysis_id}</span>,
              <span key="e" className="font-mono text-[11px]">Core</span>,
              <span key="st" className="font-mono text-[11px]">{r.status}</span>,
              <span key="sc" className="font-mono font-semibold tabular-nums">
                {typeof r.score_cro === 'number' ? Math.round(r.score_cro) : '—'}
              </span>,
              <span key="dt" className="font-mono text-[11px] text-ink-secondary">
                {r.created_at ? new Date(r.created_at).toLocaleString() : '—'}
              </span>,
              <button
                key="act"
                type="button"
                onClick={() => onSelectAudit(r.analysis_id)}
                className="text-[12px] font-medium text-accent hover:underline"
              >
                Load Audit →
              </button>,
            ]),
            ...croAudits.map((a) => [
              <span key="id" className="font-mono text-[11px]">{a.audit_id || a.id}</span>,
              <span key="e" className="font-mono text-[11px]">CRO Enterprise</span>,
              <span key="st" className="font-mono text-[11px]">{a.status || '—'}</span>,
              <span key="sc" className="font-mono font-semibold tabular-nums">
                {typeof a.overall_score === 'number' ? Math.round(a.overall_score) : '—'}
              </span>,
              <span key="dt" className="font-mono text-[11px] text-ink-secondary">
                {a.created_at ? new Date(a.created_at).toLocaleString() : '—'}
              </span>,
              <span key="act" className="font-mono text-[11px] text-ink-muted">Standalone</span>,
            ]),
          ]}
          emptyTitle="No CRO audit history found"
          emptyDescription="Completed audits for this domain appear here chronologically."
        />
      </CroSectionFrame>
    );
  }

  // Exports
  const deliverables = auditId
    ? [
        {
          name: 'Full Audit Report JSON (incl. CRO, Form, WCAG & Copywriting)',
          format: 'JSON',
          description: 'Complete structured report payload including cro_audit, form_audit, wcag_audit, and page copywriting.',
          href: `${API_BASE}/analyses/${auditId}/report`,
        },
        {
          name: 'Audit Findings JSON',
          format: 'JSON',
          description: 'All evidence-backed findings including CRO, UX, and WCAG accessibility records.',
          href: `${API_BASE}/analyses/${auditId}/findings`,
        },
        {
          name: 'CRO Conversion Book (PDF — Download)',
          format: 'PDF',
          description: 'Compiled CRO conversion, WCAG accessibility, and journey optimization PDF book.',
          href: `${API_BASE}/reports/${auditId}/cro-report?format=pdf&download=true`,
        },
        {
          name: 'CRO Conversion Book (PDF — Inline Preview)',
          format: 'PDF',
          description: 'Open the CRO PDF book inline in a new browser tab.',
          href: `${API_BASE}/reports/${auditId}/cro-report?format=pdf&download=false`,
        },
        {
          name: 'Master Audit Book (PDF — Download)',
          format: 'PDF',
          description: 'Full multi-pillar Master Audit Book PDF including CRO, SEO, GEO, and AEO.',
          href: `${API_BASE}/reports/${auditId}/audit-book?format=pdf&download=true`,
        },
      ]
    : [];

  return (
    <CroSectionFrame section={section} engineMode={engineMode}>
      <DataTableCard
        title="CRO Reports & Evidence Deliverables"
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
        emptyTitle="Select an audit to export CRO deliverables"
        emptyDescription="CRO report and findings exports are generated from completed audit runs."
      />
    </CroSectionFrame>
  );
}

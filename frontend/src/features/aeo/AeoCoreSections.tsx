import type { ReactNode } from 'react';
import { ScoreRing } from '@/components/trust/ScoreRing';
import { NotMeasured } from '@/components/trust/NotMeasured';
import { ProvenanceBadge } from '@/components/trust/ProvenanceBadge';
import { SeverityBadge } from '@/components/trust/SeverityBadge';
import { EmptyState } from '@/components/states/DataStates';
import type { ForensicFinding } from '@/components/drawers/FindingDetailContent';
import { DataTableCard, KpiGrid, normalizeSeverity } from '@/features/seo/SeoSectionLayout';
import type { AeoSectionMeta } from './aeoSections';
import type {
  AeoAnalyticsPayload,
  AeoHistoryPayload,
  AeoIntelligencePayload,
  AeoReportPayload,
} from './aeoTypes';

export interface AeoSectionsProps {
  section: AeoSectionMeta;
  engineMode: 'Core' | 'AEO Enterprise';
  report: AeoReportPayload | undefined;
  analytics: AeoAnalyticsPayload | undefined;
  intelligence: AeoIntelligencePayload | undefined;
  history: AeoHistoryPayload | undefined;
  findings: ForensicFinding[];
  onSelectFinding: (f: ForensicFinding) => void;
  onNavigate: (path: string) => void;
}

function fmtNum(v: number | null | undefined, suffix = ''): string {
  return typeof v === 'number' ? `${Math.round(v)}${suffix}` : '—';
}

export function AeoSectionFrame({
  section,
  engineMode,
  children,
}: {
  section: AeoSectionMeta;
  engineMode: 'Core' | 'AEO Enterprise';
  children: ReactNode;
}) {
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <div className="font-mono text-[11px] uppercase tracking-wider text-ink-muted">
            {section.number ? `Section ${section.number}` : 'Deliverables'} · {engineMode}
          </div>
          <h2 className="text-[17px] font-semibold text-ink-primary">{section.label}</h2>
          <p className="text-[12px] text-ink-secondary">{section.subtitle}</p>
        </div>
        <ProvenanceBadge epistemicClass="PYTHON_VERIFIED" />
      </div>
      {children}
    </div>
  );
}

export function AeoCoreSections(props: AeoSectionsProps) {
  const { section, engineMode, report, analytics, intelligence, history, findings, onSelectFinding } =
    props;

  const pillarA = analytics?.pillar_a_content_readiness;
  const pillarB = analytics?.pillar_b_technical_eligibility;
  const summary = intelligence?.summary ?? analytics?.aeo_intelligence_summary;
  const graph = intelligence?.question_page_graph;
  const nodes = graph?.nodes ?? [];
  const sandbox = report?.dynamic_sandbox_evaluations ?? [];

  // 01. Overview
  if (section.id === 'overview') {
    const readinessScore =
      typeof pillarA?.composite_readiness_score === 'number'
        ? pillarA.composite_readiness_score
        : typeof report?.aeo_intelligence?.aeo_readiness_score === 'number'
          ? report.aeo_intelligence.aeo_readiness_score
          : null;

    return (
      <AeoSectionFrame section={section} engineMode={engineMode}>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
          <ScoreRing
            label="Content Readiness (Pillar A)"
            value={{
              score: readinessScore,
              reason: 'Content readiness not measured for this audit',
            }}
          />
          <ScoreRing
            label="Technical Eligibility (Pillar B)"
            value={{
              score:
                typeof pillarB?.composite_eligibility_score === 'number'
                  ? pillarB.composite_eligibility_score
                  : null,
              reason: 'Technical eligibility not measured for this audit',
            }}
          />
          <div className="rounded-card border border-line-subtle bg-surface p-5">
            <div className="text-[12px] font-medium uppercase tracking-wider text-ink-muted">
              Question Coverage
            </div>
            <dl className="mt-3 grid grid-cols-3 gap-2 font-mono text-[13px]">
              <div>
                <dt className="text-[11px] text-ink-muted">Answered</dt>
                <dd className="tabular-nums text-ink-primary">
                  {summary?.fully_answered_count ?? '—'}
                </dd>
              </div>
              <div>
                <dt className="text-[11px] text-ink-muted">Partial</dt>
                <dd className="tabular-nums text-ink-primary">
                  {summary?.partially_answered_count ?? '—'}
                </dd>
              </div>
              <div>
                <dt className="text-[11px] text-ink-muted">Gaps</dt>
                <dd className="tabular-nums text-ink-primary">
                  {summary?.unanswered_count ?? '—'}
                </dd>
              </div>
            </dl>
            <p className="mt-3 border-t border-line-subtle pt-2 text-[11px] text-ink-secondary">
              AEO measures answer readiness and extraction structure — observed AI citations live in
              GEO Intelligence.
            </p>
          </div>
        </div>

        <KpiGrid
          stats={[
            { label: 'Questions Evaluated', value: summary?.total_questions ?? nodes.length },
            { label: 'Avg Completeness', value: fmtNum(summary?.avg_answer_completeness_pct, '%') },
            { label: 'Passage Extractability', value: fmtNum(summary?.avg_passage_extractability_score) },
            { label: 'Historical Snapshots', value: history?.total_snapshots ?? 0 },
          ]}
        />

        <section className="rounded-card border border-line-subtle bg-surface p-5">
          <h3 className="text-[14px] font-semibold text-ink-primary">
            High-Priority AEO Findings ({findings.length})
          </h3>
          {findings.length === 0 ? (
            <div className="mt-3">
              <EmptyState
                title="No AEO findings in this audit"
                description="No verified answerability or structured-data defects were recorded for the selected audit."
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
      </AeoSectionFrame>
    );
  }

  // 02. Readiness (Deterministic checks — Pillar A + Pillar B + Core Metrics)
  if (section.id === 'readiness') {
    const metrics = analytics?.core_metrics ?? [];
    return (
      <AeoSectionFrame section={section} engineMode={engineMode}>
        <KpiGrid
          stats={[
            { label: 'Question Coverage', value: fmtNum(pillarA?.question_coverage_pct, '%') },
            { label: 'Crawlability', value: fmtNum(pillarB?.crawlability_score) },
            { label: 'Indexability', value: fmtNum(pillarB?.indexability_score) },
            { label: 'Schema Validity', value: fmtNum(pillarB?.structured_data_validity_score) },
          ]}
        />
        <DataTableCard
          title="Deterministic AEO Readiness Checks"
          count={metrics.length}
          columns={['Metric', 'Code', 'Observed Value', 'Evidence State', 'Formula / Notes']}
          rows={metrics.map((m) => [
            <span key="n" className="font-medium">{m.name}</span>,
            <span key="c" className="font-mono text-[11px] text-ink-muted">{m.code}</span>,
            <span key="v" className="font-mono font-semibold tabular-nums">
              {m.value === null ? '—' : `${m.value}${m.unit === '%' ? '%' : ''}`}
            </span>,
            <span key="s" className="font-mono text-[11px]">{m.state}</span>,
            <span key="f" className="text-ink-secondary">{m.notes || m.formula || '—'}</span>,
          ])}
          emptyTitle="No readiness metrics returned"
          emptyDescription="Run an audit with the AEO pillar enabled to compute deterministic readiness formulas."
        />
      </AeoSectionFrame>
    );
  }

  // 03. Answerability
  if (section.id === 'answerability') {
    const comp = intelligence?.answer_completeness ?? [];
    const directCount = comp.filter((c) => c.is_direct_answer).length;
    const ambiguousCount = comp.filter((c) => c.is_ambiguous).length;

    return (
      <AeoSectionFrame section={section} engineMode={engineMode}>
        <KpiGrid
          stats={[
            { label: 'Evaluated Passages', value: comp.length },
            { label: 'Avg Completeness', value: fmtNum(summary?.avg_answer_completeness_pct, '%') },
            { label: 'Direct Answers', value: directCount },
            { label: 'Ambiguous Answers', value: ambiguousCount },
          ]}
        />
        <DataTableCard
          title="Answer Completeness & Directness Audit"
          count={comp.length}
          columns={['Question', 'Target URL', 'Status', 'Completeness', 'Direct / Context', 'Missing Elements']}
          rows={comp.map((c) => [
            <span key="q" className="font-medium">{c.question_text}</span>,
            <span key="u" className="font-mono text-[11px] break-all text-ink-secondary">{c.target_url}</span>,
            <span key="st" className="font-mono text-[11px]">{c.answer_status}</span>,
            <span key="sc" className="font-mono font-semibold tabular-nums">
              {Math.round(c.completeness_score_pct)}%
            </span>,
            <span key="dc" className="text-ink-secondary">
              {c.is_direct_answer ? 'Direct' : 'Indirect'} · {c.context_preserved ? 'Context OK' : 'Context lost'}
            </span>,
            <span key="m" className="text-ink-secondary">
              {c.missing_elements?.length ? c.missing_elements.join(', ') : 'None'}
            </span>,
          ])}
          emptyTitle="No answerability evaluations available"
          emptyDescription="Answer completeness runs on matched question-to-page passages once crawled pages exist."
        />
      </AeoSectionFrame>
    );
  }

  // 04. Questions & Answers — strictly shows actual crawled page answers (NOT AI-synthesized RAG answers)
  if (section.id === 'questions') {
    const sandboxByQuestion = new Map(
      sandbox.map((s) => [s.generated_question.trim().toLowerCase(), s]),
    );

    const rows = nodes.map((n) => {
      const sb = sandboxByQuestion.get(n.question_text.trim().toLowerCase());
      const actualExtractedAnswer =
        n.answer_passage?.trim() ||
        n.evidence_excerpt?.trim() ||
        sb?.crawled_answer?.trim() ||
        sb?.evidence_snippet?.trim() ||
        null;

      return [
        <span key="q" className="font-medium">{n.question_text}</span>,
        <span key="a" className="block max-w-[360px] text-ink-secondary">
          {actualExtractedAnswer || 'No verbatim answer passage extracted from crawled page'}
        </span>,
        <span key="u" className="font-mono text-[11px] break-all text-ink-secondary">
          {n.target_url || sb?.evidence_url || 'Unmapped'}
        </span>,
        <span key="st" className="font-mono text-[11px]">{n.coverage_status}</span>,
        <span key="cp" className="font-mono tabular-nums">
          {Math.round(n.completeness_pct)}%
        </span>,
      ];
    });

    return (
      <AeoSectionFrame section={section} engineMode={engineMode}>
        <KpiGrid
          stats={[
            { label: 'Total Questions', value: graph?.total_questions ?? nodes.length },
            { label: 'Fully Answered', value: graph?.fully_answered_count ?? 0 },
            { label: 'Partially Answered', value: graph?.partially_answered_count ?? 0 },
            { label: 'Unanswered', value: graph?.unanswered_count ?? 0 },
          ]}
        />
        <DataTableCard
          title="Question Inventory & Actual Extracted Page Answers"
          count={rows.length}
          columns={['Question', 'Actual Extracted Page Answer (Verbatim)', 'Source Page', 'Coverage', 'Completeness']}
          rows={rows}
          emptyTitle="No question-to-page mappings returned"
          emptyDescription="Run an audit with crawled pages to map buyer questions to actual on-page answer passages."
        />
      </AeoSectionFrame>
    );
  }

  // 05. Snippets & FAQ
  if (section.id === 'snippets') {
    const serp = report?.serp_appearance;
    const faqQuestions = (intelligence?.question_universe?.questions ?? []).filter(
      (q) => q.origin_stream === 'FAQ_SECTION',
    );
    const voice = intelligence?.conversational_voice ?? [];
    const suggestedFaqs = (report?.page_reports ?? []).flatMap(
      (p) => (p.suggested_copy?.faq_items ?? []).map((item) => ({ url: p.url ?? '—', ...item })),
    );

    return (
      <AeoSectionFrame section={section} engineMode={engineMode}>
        <KpiGrid
          stats={[
            { label: 'Rich Snippet Ready', value: fmtNum(serp?.rich_snippet_readiness_pct, '%') },
            { label: 'FAQ Questions Detected', value: faqQuestions.length },
            { label: 'Conversational Readiness', value: fmtNum(summary?.avg_conversational_readiness_score) },
            { label: 'Suggested FAQ Items', value: suggestedFaqs.length },
          ]}
        />
        <DataTableCard
          title="Featured Snippet & FAQ Eligibility"
          count={(serp?.snippets?.length ?? 0) + suggestedFaqs.length}
          columns={['URL', 'Snippet / FAQ Question', 'Eligibility / Types', 'Status']}
          rows={[
            ...(serp?.snippets ?? []).slice(0, 20).map((s) => [
              <span key="u" className="font-mono text-[11px] break-all">{s.url}</span>,
              <span key="t" className="font-medium">{s.desktop_title || '—'}</span>,
              <span key="rt" className="text-ink-secondary">
                {s.rich_snippet_types?.length ? s.rich_snippet_types.join(', ') : 'Standard snippet'}
              </span>,
              <span key="st" className="font-mono text-[11px]">
                {s.rich_snippet_eligible ? 'Eligible' : 'Not eligible'}
              </span>,
            ]),
            ...suggestedFaqs.slice(0, 15).map((f) => [
              <span key="u" className="font-mono text-[11px] break-all">{f.url}</span>,
              <span key="q" className="font-medium">{f.question}</span>,
              <span key="a" className="line-clamp-2 text-ink-secondary">{f.answer}</span>,
              <span key="st" className="font-mono text-[11px]">Suggested FAQ</span>,
            ]),
          ]}
          emptyTitle="No FAQ or snippet data detected"
          emptyDescription="Crawl pages with FAQ sections or structured snippets to evaluate snippet readiness."
        />
        {voice.length > 0 ? (
          <DataTableCard
            title="Concise Spoken / Snippet Passage Audits"
            count={voice.length}
            columns={['URL', 'Conversational Score', 'Spoken Passages']}
            rows={voice.map((v) => [
              <span key="u" className="font-mono text-[11px] break-all">{v.url || '—'}</span>,
              <span key="s" className="font-mono font-semibold tabular-nums">
                {fmtNum(v.conversational_readiness_score)}
              </span>,
              <span key="c" className="font-mono tabular-nums">{v.spoken_answer_count ?? v.audits?.length ?? 0}</span>,
            ])}
            emptyTitle="No conversational audits"
            emptyDescription="No pages were audited for spoken/concise snippet clarity."
          />
        ) : null}
      </AeoSectionFrame>
    );
  }

  // 06. Content Gaps
  if (section.id === 'content-gaps') {
    const gapNodes = nodes.filter((n) => n.coverage_status !== 'FULLY_ANSWERED');
    const sandboxGaps = sandbox.filter((s) =>
      ['UNANSWERABLE', 'PARTIAL', 'CONFLICTING'].includes(String(s.answerability_status ?? '').toUpperCase()),
    );
    const competing = graph?.competing_pages_detected ?? [];

    return (
      <AeoSectionFrame section={section} engineMode={engineMode}>
        <KpiGrid
          stats={[
            { label: 'Unanswered Questions', value: graph?.unanswered_count ?? 0 },
            { label: 'Partial Answers', value: graph?.partially_answered_count ?? 0 },
            { label: 'Competing Pages', value: competing.length },
            { label: 'Sandbox Gap Findings', value: sandboxGaps.length },
          ]}
        />
        <DataTableCard
          title="Unanswered & Incomplete Question Gaps"
          count={gapNodes.length + sandboxGaps.length}
          columns={['Question', 'Gap Status', 'Anomalies / Missing Aspects', 'Target Page']}
          rows={[
            ...gapNodes.map((n) => [
              <span key="q" className="font-medium">{n.question_text}</span>,
              <span key="st" className="font-mono text-[11px]">{n.coverage_status}</span>,
              <span key="an" className="text-ink-secondary">
                {n.detected_anomalies?.length ? n.detected_anomalies.join(', ') : `${Math.round(n.completeness_pct)}% complete`}
              </span>,
              <span key="u" className="font-mono text-[11px] break-all text-ink-secondary">
                {n.target_url || 'New page needed'}
              </span>,
            ]),
            ...sandboxGaps.slice(0, 20).map((s) => [
              <span key="q" className="font-medium">{s.generated_question}</span>,
              <span key="st" className="font-mono text-[11px]">{s.answerability_status || 'GAP'}</span>,
              <span key="an" className="text-ink-secondary">
                {s.gap_analysis || s.missing_aspects?.join(', ') || 'Missing evidence'}
              </span>,
              <span key="u" className="font-mono text-[11px] break-all text-ink-secondary">
                {s.target_update_page || s.source_url || '—'}
              </span>,
            ]),
          ]}
          emptyTitle="No AEO content gaps detected"
          emptyDescription="All evaluated questions had matching on-page answers."
        />
      </AeoSectionFrame>
    );
  }

  // 07. Answer Library (Read-only audit repository with explicit persistence disclosure)
  if (section.id === 'answer-library') {
    const libraryRows = [
      ...nodes
        .filter((n) => Boolean(n.answer_passage || n.evidence_excerpt))
        .map((n) => ({
          question: n.question_text,
          answer: n.answer_passage || n.evidence_excerpt || '—',
          sourceUrl: n.target_url || '—',
          status: n.coverage_status,
          ownerNote: n.supporting_evidence_id ? `Evidence: ${n.supporting_evidence_id}` : 'Extracted from crawl',
        })),
      ...sandbox
        .filter((s) => Boolean(s.recommended_answer))
        .map((s) => ({
          question: s.generated_question,
          answer: s.recommended_answer || '—',
          sourceUrl: s.target_update_page || s.evidence_url || '—',
          status: s.requires_owner_confirmation ? 'NEEDS_OWNER_REVIEW' : 'RECOMMENDED',
          ownerNote: s.owner_confirmation_brief || 'Recommended draft',
        })),
    ];

    return (
      <AeoSectionFrame section={section} engineMode={engineMode}>
        <NotMeasured
          status="NOT_CONFIGURED"
          reason="Read-only audit repository: displays verified on-page answers and recommended drafts from this audit. Persistent multi-owner approval workflows are not yet backed by a server-side Answer Library table."
        />
        <KpiGrid
          stats={[
            { label: 'Library Entries', value: libraryRows.length },
            { label: 'Verified On-Page', value: nodes.filter((n) => n.coverage_status === 'FULLY_ANSWERED').length },
            { label: 'Draft Recommendations', value: sandbox.filter((s) => Boolean(s.recommended_answer)).length },
            { label: 'Owner Confirmations Flagged', value: sandbox.filter((s) => Boolean(s.requires_owner_confirmation)).length },
          ]}
        />
        <DataTableCard
          title="Reusable Answer Repository (Audit Snapshot)"
          count={libraryRows.length}
          columns={['Question', 'Extracted / Recommended Answer', 'Source Page', 'Status & Provenance']}
          rows={libraryRows.slice(0, 35).map((r) => [
            <span key="q" className="font-medium">{r.question}</span>,
            <span key="a" className="block max-w-[360px] text-ink-secondary">{r.answer}</span>,
            <span key="u" className="font-mono text-[11px] break-all text-ink-secondary">{r.sourceUrl}</span>,
            <div key="st" className="space-y-0.5">
              <div className="font-mono text-[11px]">{r.status}</div>
              <div className="text-[11px] text-ink-muted">{r.ownerNote}</div>
            </div>,
          ])}
          emptyTitle="No answer entries extracted"
          emptyDescription="Run an audit with crawled pages to populate extracted and recommended answers."
        />
      </AeoSectionFrame>
    );
  }

  // 08. Content Structure
  const hh = report?.heading_hierarchy;
  const passages = (intelligence?.passage_extractability ?? []).flatMap((r) => r.passages ?? []);
  const definitionCount = passages.filter((p) => p.has_explicit_definition).length;
  const selfContainedCount = passages.filter((p) => p.is_self_contained).length;
  const headingIssues = [
    ...(hh?.missing_h1 ?? []).map((i) => ({ url: i.url, type: 'Missing H1', detail: i.detail || '—' })),
    ...(hh?.multiple_h1 ?? []).map((i) => ({ url: i.url, type: 'Multiple H1', detail: i.detail || '—' })),
    ...(hh?.duplicate_h1 ?? []).map((i) => ({ url: i.url, type: 'Duplicate H1', detail: i.detail || '—' })),
  ];

  return (
    <AeoSectionFrame section={section} engineMode={engineMode}>
      <KpiGrid
        stats={[
          { label: 'H1 Health Score', value: fmtNum(hh?.h1_health_score) },
          { label: 'Heading Issues', value: hh?.total_heading_issues ?? headingIssues.length },
          { label: 'Self-Contained Passages', value: selfContainedCount },
          { label: 'Explicit Definitions', value: definitionCount },
        ]}
      />
      <DataTableCard
        title="Heading Hierarchy & Structural Organization Issues"
        count={headingIssues.length}
        columns={['URL', 'Structural Issue', 'Detail']}
        rows={headingIssues.slice(0, 30).map((item) => [
          <span key="u" className="font-mono text-[11px] break-all">{item.url}</span>,
          <span key="t" className="font-medium">{item.type}</span>,
          <span key="d" className="text-ink-secondary">{item.detail}</span>,
        ])}
        emptyTitle="No heading hierarchy defects detected"
        emptyDescription="Evaluated pages passed H1 and heading-structure checks."
      />
    </AeoSectionFrame>
  );
}

import { useState } from 'react';
import { Check, Copy } from 'lucide-react';
import type { EpistemicClass } from '@/api/types';
import { EmptyState } from '@/components/states/DataStates';
import { NotMeasured } from '@/components/trust/NotMeasured';
import { ProvenanceBadge } from '@/components/trust/ProvenanceBadge';
import { SeverityBadge } from '@/components/trust/SeverityBadge';
import { humanizeAiReason } from '@/components/trust/AiSource';
import { VisualSectionPreview } from '@/components/visual/VisualSectionPreview';
import { Callout, Card, DataTableCard, KpiGrid, Pill, fmtNum, normalizeSeverity } from '@/features/geo/GeoSectionLayout';
import type { CopySectionMeta } from './copySections';
import { aiCopy, type CopyPageReport } from './copyTypes';

export interface CopyViewProps {
  section: CopySectionMeta;
  pages: CopyPageReport[];
  page: CopyPageReport | undefined;
}

const PILLAR_LABEL: Record<string, string> = {
  seo: 'SEO',
  aeo: 'AEO',
  geo: 'GEO',
  cro: 'CRO',
  content: 'Content',
  trust: 'Trust',
  competitor: 'Competitor',
};

// ─── Shared chrome ──────────────────────────────────────────────────────────

function Header({ section, provenance, note }: { section: CopySectionMeta; provenance: EpistemicClass; note?: string }) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-2">
      <div>
        <div className="font-mono text-[11px] uppercase text-ink-muted">
          Section {section.number}
          {section.agent ? ` · ${section.agent}` : ''}
        </div>
        <h2 className="text-[17px] font-semibold text-ink-primary">{section.label}</h2>
        <p className="text-[12px] text-ink-secondary">{section.subtitle}</p>
        {note ? <p className="mt-1 max-w-3xl text-[11px] text-ink-muted">{note}</p> : null}
      </div>
      <ProvenanceBadge epistemicClass={provenance} />
    </div>
  );
}

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text);
          setCopied(true);
          setTimeout(() => setCopied(false), 1500);
        } catch {
          /* clipboard unavailable */
        }
      }}
      className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px] font-medium text-accent hover:bg-elevated"
    >
      {copied ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
      {copied ? 'Copied' : 'Copy'}
    </button>
  );
}

function BeforeAfter({ label, current, suggested }: { label: string; current?: string | null; suggested?: string | null }) {
  if (!suggested && !current) return null;
  return (
    <div className="rounded-control border border-line-subtle bg-elevated/40 p-3">
      <div className="flex items-center justify-between">
        <span className="text-[12px] font-medium text-ink-muted">{label}</span>
        {suggested ? <CopyButton text={suggested} /> : null}
      </div>
      <div className="mt-1.5 grid grid-cols-1 gap-2 md:grid-cols-2">
        <div>
          <div className="text-[10.5px] text-ink-muted">Current</div>
          <p className="text-[12.5px] text-ink-secondary">{current || '—'}</p>
        </div>
        <div>
          <div className="text-[10.5px] text-[var(--prov-proposed)]">Suggested</div>
          <p className="whitespace-pre-wrap text-[12.5px] font-medium text-ink-primary">{suggested || 'No change recommended'}</p>
        </div>
      </div>
    </div>
  );
}

/** Banner when the selected page has no completed AI rewrite. */
function AiStatus({ page }: { page: CopyPageReport | undefined }) {
  const cw = page?.copywriting;
  if (!page) return <NotMeasured status="DATA_UNAVAILABLE" reason="No page selected." />;
  if (cw?.llm_status === 'ok') return null;
  const status = cw?.llm_status ?? 'pending';
  const notIncluded = status === 'not_included' || status === 'skipped';
  return (
    <NotMeasured
      status={notIncluded ? 'NOT_CONFIGURED' : 'DATA_UNAVAILABLE'}
      reason={
        cw?.llm_failure_reason ||
        (notIncluded
          ? 'AI copywriting is not included in this audit plan or no LLM key is configured. Only deterministic observations are available.'
          : `AI rewrite did not complete (status: ${status}). Deterministic observations are still shown under Page Observations.`)
      }
    />
  );
}

// ─── 01 Overview ────────────────────────────────────────────────────────────

export function CopyOverview({ section, pages }: CopyViewProps) {
  const ok = pages.filter((p) => p.copywriting?.llm_status === 'ok');
  const rewrites = ok.reduce((a, p) => a + (aiCopy(p)?.sections?.filter((s) => s.suggested_copy).length ?? 0), 0);
  const traced = ok.reduce(
    (a, p) => a + (aiCopy(p)?.sections?.filter((s) => (s.addresses_findings ?? []).length > 0).length ?? 0),
    0,
  );
  const findingsRead = pages.reduce((a, p) => a + (p.copywriting?.analysis_inputs?.findings_total ?? 0), 0);
  const issues = pages.reduce((a, p) => a + (p.copywriting?.issues?.length ?? 0), 0);

  return (
    <div className="space-y-4">
      <Header
        section={section}
        provenance="RECOMMENDATION"
        note="The copywriter reads each page's verified SEO, AEO, GEO, CRO, trust and competitor findings first, then writes section-by-section rewrites. Suggestions are never published automatically."
      />
      <KpiGrid
        stats={[
          { label: 'Pages with AI rewrites', value: `${ok.length}/${pages.length}` },
          { label: 'Section rewrites', value: rewrites },
          { label: 'Rewrites traced to findings', value: rewrites ? `${traced}/${rewrites}` : null },
          { label: 'Findings read', value: findingsRead, hint: `${issues} copy issues detected` },
        ]}
      />
      <DataTableCard
        title="Pages"
        count={pages.length}
        columns={['Page', 'Type', 'AI status', 'Copy score', 'Findings read', 'Rewrites', 'Issues']}
        rows={pages.map((p) => {
          const cw = p.copywriting;
          return [
            <span key="u" className="break-all font-mono text-[11.5px]">{p.is_homepage ? '★ ' : ''}{p.url}</span>,
            <span key="t" className="font-mono text-[11px]">{p.page_type}</span>,
            <Pill key="s" tone={cw?.llm_status === 'ok' ? 'good' : 'warn'}>{cw?.llm_status ?? 'pending'}</Pill>,
            <span key="sc" className="font-mono">{cw?.llm_status === 'ok' ? fmtNum(cw?.score) ?? '—' : '—'}</span>,
            <span key="f" className="font-mono">{cw?.analysis_inputs?.findings_total ?? '—'}</span>,
            <span key="r" className="font-mono">{aiCopy(p)?.sections?.filter((s) => s.suggested_copy).length ?? 0}</span>,
            <span key="i" className="font-mono">{cw?.issues?.length ?? 0}</span>,
          ];
        })}
        emptyTitle="No pages"
        emptyDescription="This audit has no page reports."
      />
    </div>
  );
}

// ─── 02 Analysis Inputs ─────────────────────────────────────────────────────

export function CopyInputs({ section, page }: CopyViewProps) {
  const inputs = page?.copywriting?.analysis_inputs;
  return (
    <div className="space-y-4">
      <Header
        section={section}
        provenance="PYTHON_VERIFIED"
        note="Exactly what the copywriter received for this page before writing. Purely technical defects (speed, status codes) are excluded because copy cannot fix them."
      />
      {!inputs || Object.keys(inputs).length === 0 ? (
        <NotMeasured
          status="DATA_UNAVAILABLE"
          reason="This audit ran before analysis-input tracking was added. Re-run the audit to see which findings informed the copy."
        />
      ) : (
        <>
          <KpiGrid
            stats={[
              { label: 'Findings read', value: inputs.findings_total ?? 0 },
              { label: 'AEO unanswered questions', value: inputs.aeo_unanswered_questions ?? 0 },
              { label: 'Weak AI buyer answers', value: inputs.ai_answer_gaps ?? 0 },
              { label: 'Competitive gaps', value: inputs.competitive_gaps ?? 0 },
            ]}
          />
          <Card title="Findings by pillar">
            {Object.keys(inputs.findings_by_pillar ?? {}).length === 0 ? (
              <p className="text-[12px] text-ink-muted">No copy-addressable findings were mapped to this page.</p>
            ) : (
              <div className="flex flex-wrap gap-1.5">
                {Object.entries(inputs.findings_by_pillar ?? {}).map(([p, n]) => (
                  <Pill key={p}>{PILLAR_LABEL[p] ?? p}: {n}</Pill>
                ))}
              </div>
            )}
            {(inputs.competitors_considered ?? []).length > 0 ? (
              <p className="mt-3 text-[12px] text-ink-secondary">
                Competitors considered: {(inputs.competitors_considered ?? []).join(', ')}
              </p>
            ) : (
              <p className="mt-3 text-[11px] text-ink-muted">No competitor analysis was available for this audit.</p>
            )}
          </Card>
          <DataTableCard
            title="Findings the copywriter read"
            count={inputs.findings?.length}
            columns={['Finding', 'Pillar', 'Severity', 'Scope']}
            rows={(inputs.findings ?? []).map((f) => [
              <span key="t" className="text-[12.5px]">{f.title}</span>,
              <Pill key="p">{PILLAR_LABEL[f.pillar] ?? f.pillar}</Pill>,
              <SeverityBadge key="s" severity={normalizeSeverity(f.severity)} />,
              <span key="sc" className="font-mono text-[11px]">{f.scope === 'page' ? 'this page' : 'site-wide'}</span>,
            ])}
            emptyTitle="No findings"
            emptyDescription="No verified copy-addressable findings were mapped to this page."
          />
        </>
      )}
    </div>
  );
}

// ─── 03 Section Rewrites ────────────────────────────────────────────────────

export function CopySectionRewrites({ section, page }: CopyViewProps) {
  const sug = aiCopy(page);
  const titleById = Object.fromEntries((page?.copywriting?.analysis_inputs?.findings ?? []).map((f) => [f.id, f]));
  const sections = sug?.sections ?? [];
  return (
    <div className="space-y-4">
      <Header section={section} provenance="RECOMMENDATION" note={page?.copywriting?.ai_copy_analysis || page?.copywriting?.analysis || undefined} />
      <AiStatus page={page} />
      {sug && sections.length === 0 ? (
        <EmptyState title="No section rewrites" description="The copywriter found no observed section on this page that needed new wording." />
      ) : null}
      {sections.map((sec, idx) => (
        <div key={sec.section_id ?? idx} className="space-y-1.5">
          <div className="flex flex-wrap items-center gap-1.5">
            {sec.status ? <Pill tone={sec.status === 'NO_CHANGE_NEEDED' ? 'good' : 'warn'}>{sec.status.replace(/_/g, ' ').toLowerCase()}</Pill> : null}
            {(sec.insight_sources ?? []).map((s) => (
              <Pill key={s}>{PILLAR_LABEL[s] ?? s}</Pill>
            ))}
            {(sec.addresses_findings ?? []).length === 0 ? (
              <span className="text-[11px] text-ink-muted">Not linked to a specific finding</span>
            ) : null}
          </div>
          <VisualSectionPreview
            title={sec.section_name || sec.section_id || `Section ${idx + 1}`}
            url={sec.page_url || page?.url}
            selector={sec.dom_selector}
            screenshotUrl={sec.visual_snapshot_url}
            currentCopy={sec.current_preview}
            suggestedRewrite={sec.suggested_copy}
            rewriteReason={sec.seo_geo_notes || sec.purpose}
          />
          {(sec.addresses_findings ?? []).length > 0 ? (
            <div className="rounded-control border border-line-subtle bg-elevated/40 px-3 py-2">
              <div className="text-[12px] font-medium text-ink-muted">Resolves findings</div>
              <ul className="mt-1 space-y-1">
                {(sec.addresses_findings ?? []).map((id) => {
                  const f = titleById[id];
                  return (
                    <li key={id} className="flex flex-wrap items-center gap-1.5 text-[12px] text-ink-primary">
                      {f ? <SeverityBadge severity={normalizeSeverity(f.severity)} /> : null}
                      {f ? <Pill>{PILLAR_LABEL[f.pillar] ?? f.pillar}</Pill> : null}
                      <span>{f?.title ?? id}</span>
                    </li>
                  );
                })}
              </ul>
            </div>
          ) : null}
        </div>
      ))}
    </div>
  );
}

// ─── 04 SERP Copy ───────────────────────────────────────────────────────────

export function CopySerp({ section, page }: CopyViewProps) {
  const sug = aiCopy(page);
  const ex = page?.copywriting?.extracted_content;
  return (
    <div className="space-y-4">
      <Header section={section} provenance="RECOMMENDATION" note={page?.copywriting?.specialist_insights?.seo} />
      <AiStatus page={page} />
      {sug ? (
        <Card>
          <div className="space-y-3">
            <BeforeAfter label="Title tag" current={ex?.title ?? page?.title} suggested={sug.title} />
            <BeforeAfter label="Meta description" current={ex?.meta_description} suggested={sug.meta_description} />
            <BeforeAfter label="H1" current={(ex?.h1 ?? []).join(' / ')} suggested={sug.h1} />
          </div>
          <div className="mt-3 flex flex-wrap gap-3 font-mono text-[11px] text-ink-muted">
            <span>title: {page?.seo?.title_status ?? '—'} ({page?.seo?.title_length ?? '—'} chars)</span>
            <span>meta: {page?.seo?.meta_status ?? '—'} ({page?.seo?.meta_length ?? '—'} chars)</span>
            <span>h1: {page?.seo?.h1_status ?? '—'}</span>
          </div>
        </Card>
      ) : null}
    </div>
  );
}

// ─── 05 Answer & GEO Copy ───────────────────────────────────────────────────

export function CopyAnswer({ section, page }: CopyViewProps) {
  const sug = aiCopy(page);
  const faqs = sug?.faq_items ?? [];
  return (
    <div className="space-y-4">
      <Header
        section={section}
        provenance="RECOMMENDATION"
        note={page?.copywriting?.specialist_insights?.geo || 'Answer-ready copy aimed at citation by AI answer engines. Whether engines cite it is measured separately in GEO Observed Visibility.'}
      />
      <AiStatus page={page} />
      {sug ? (
        <>
          <Card title="Citation snippet">
            {sug.geo_snippet ? (
              <div className="flex items-start justify-between gap-2">
                <p className="text-[13px] text-ink-primary">{sug.geo_snippet}</p>
                <CopyButton text={sug.geo_snippet} />
              </div>
            ) : (
              <p className="text-[12px] text-ink-muted">No citation snippet recommended for this page.</p>
            )}
          </Card>
          <Card title={`FAQ copy (${faqs.length})`}>
            {faqs.length === 0 ? (
              <p className="text-[12px] text-ink-muted">No FAQ copy. FAQs are only written when the page already asks the question and the answer is in the crawled text.</p>
            ) : (
              <dl className="space-y-3">
                {faqs.map((f, i) => (
                  <div key={i} className="rounded-control border border-line-subtle bg-elevated/50 p-3">
                    <dt className="text-[13px] font-semibold text-ink-primary">{f.question}</dt>
                    <dd className="mt-1 text-[13px] text-ink-secondary">{f.answer}</dd>
                    {f.target_engine ? <div className="mt-1 font-mono text-[10.5px] text-ink-muted">{f.target_engine}</div> : null}
                  </div>
                ))}
              </dl>
            )}
          </Card>
        </>
      ) : null}
    </div>
  );
}

// ─── 06 Conversion Copy ─────────────────────────────────────────────────────

export function CopyConversion({ section, page }: CopyViewProps) {
  const sug = aiCopy(page);
  const ex = page?.copywriting?.extracted_content;
  return (
    <div className="space-y-4">
      <Header section={section} provenance="RECOMMENDATION" note={page?.copywriting?.specialist_insights?.cro} />
      <AiStatus page={page} />
      {sug ? (
        <Card>
          <div className="space-y-3">
            <BeforeAfter label="3-second hook" current={null} suggested={sug.hook_3sec} />
            <BeforeAfter label="Hero" current={null} suggested={sug.hero} />
            <BeforeAfter label="Primary CTA" current={(ex?.ctas ?? [])[0]} suggested={sug.primary_cta} />
            <BeforeAfter label="Secondary CTA" current={(ex?.ctas ?? [])[1]} suggested={sug.secondary_cta} />
          </div>
          {(sug.supporting_points ?? []).length > 0 ? (
            <div className="mt-3">
              <div className="text-[12px] font-medium text-ink-muted">Supporting points</div>
              <ul className="mt-1 list-disc space-y-0.5 pl-5 text-[12.5px] text-ink-primary">
                {(sug.supporting_points ?? []).map((p) => (
                  <li key={p}>{p}</li>
                ))}
              </ul>
            </div>
          ) : null}
          {page?.copywriting?.cta_quality ? (
            <p className="mt-3 text-[12px] text-ink-secondary">CTA assessment: {page.copywriting.cta_quality}</p>
          ) : null}
        </Card>
      ) : null}
    </div>
  );
}

// ─── 07 Voice & Clarity ─────────────────────────────────────────────────────

export function CopyVoice({ section, page }: CopyViewProps) {
  const cw = page?.copywriting;
  const ok = cw?.llm_status === 'ok';
  const dims: Array<[string, string | undefined]> = [
    ['Voice', cw?.voice],
    ['Clarity', cw?.clarity],
    ['Persuasion', cw?.persuasion],
    ['Audience fit', cw?.audience_fit],
    ['CTA quality', cw?.cta_quality],
  ];
  return (
    <div className="space-y-4">
      <Header section={section} provenance="AI_INFERRED" note={cw?.specialist_insights?.clarity} />
      <AiStatus page={page} />
      {ok ? (
        <>
          <KpiGrid
            stats={[
              { label: 'Copy score', value: fmtNum(cw?.score) },
              { label: 'SEO copy score', value: fmtNum(cw?.seo_score) },
              { label: 'GEO copy score', value: fmtNum(cw?.geo_score) },
              { label: 'Words', value: cw?.extracted_content?.word_count ?? null },
            ]}
          />
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            {dims.filter(([, v]) => v).map(([k, v]) => (
              <Card key={k} title={k}>
                <p className="text-[12.5px] text-ink-primary">{v}</p>
              </Card>
            ))}
          </div>
          {(cw?.what_works ?? []).length > 0 ? (
            <Card title="What already works">
              <ul className="list-disc space-y-0.5 pl-5 text-[12.5px] text-ink-primary">
                {(cw?.what_works ?? []).map((w) => (
                  <li key={w}>{w}</li>
                ))}
              </ul>
            </Card>
          ) : null}
          {cw?.specialist_insights?.sections ? <Callout>{cw.specialist_insights.sections}</Callout> : null}
        </>
      ) : null}
    </div>
  );
}

// ─── 08 Copy Issues ─────────────────────────────────────────────────────────

export function CopyIssues({ section, pages }: CopyViewProps) {
  const rows = pages.flatMap((p) => (p.copywriting?.issues ?? []).map((i) => ({ page: p, issue: i })));
  return (
    <div className="space-y-4">
      <Header section={section} provenance="AI_INFERRED" />
      <DataTableCard
        title="Copy issues across pages"
        count={rows.length}
        columns={['Severity', 'Area', 'Issue', 'Why it matters', 'Page']}
        rows={rows.map(({ page, issue }, i) => [
          <SeverityBadge key={`s${i}`} severity={normalizeSeverity(issue.severity)} />,
          <span key={`a${i}`} className="font-mono text-[11px]">{issue.area}</span>,
          <span key={`i${i}`} className="text-[12.5px] font-medium">{issue.issue}</span>,
          <span key={`w${i}`} className="text-[11.5px] text-ink-secondary">{issue.why_it_matters || '—'}</span>,
          <span key={`p${i}`} className="break-all font-mono text-[11px]">{page.url}</span>,
        ])}
        emptyTitle="No copy issues"
        emptyDescription="No copy issues were reported for completed AI rewrites."
      />
    </div>
  );
}

/** The page's in-depth AI analysis. It runs before copywriting and can succeed when the rewrite does not. */
function PageAnalysis({ page }: { page: CopyPageReport | undefined }) {
  const a = page?.ai_analysis;
  if (!a || !a.status || a.status === 'pending') return null; // audits made before this step existed
  if (a.status !== 'ok') {
    return (
      <NotMeasured
        status={a.status === 'failed' ? 'DATA_UNAVAILABLE' : 'NOT_CONFIGURED'}
        reason={`Page analysis did not run. ${a.reason ? humanizeAiReason(a.reason) : ''}`.trim()}
      />
    );
  }
  const issues = a.issues ?? [];
  const partial = (a.words_read ?? 0) < (a.words_total ?? 0);
  return (
    <>
      <Card title="In-depth page analysis (AI)">
        <p className="text-[12.5px] text-ink-primary">{a.summary}</p>
        <p className="mt-1 text-[11px] text-ink-muted">
          {partial
            ? `Read the first ${(a.words_read ?? 0).toLocaleString()} of ${(a.words_total ?? 0).toLocaleString()} words. This page is longer than its limit.`
            : `Read all ${(a.words_read ?? 0).toLocaleString()} words.`}
        </p>
        <dl className="mt-2 grid grid-cols-1 gap-2 text-[12px] md:grid-cols-2">
          {Object.entries(a.insights ?? {}).map(([k, v]) => (
            <div key={k}><dt className="text-ink-muted">{PILLAR_LABEL[k] ?? k}</dt><dd className="text-ink-primary">{v}</dd></div>
          ))}
        </dl>
      </Card>
      <DataTableCard
        title="Problems found on this page"
        count={issues.length}
        columns={['Severity', 'Area', 'Problem', 'On the page', 'Fix']}
        rows={issues.map((i, n) => [
          <SeverityBadge key={`s${n}`} severity={normalizeSeverity(i.severity)} />,
          <span key={`a${n}`} className="font-mono text-[11px]">{PILLAR_LABEL[i.pillar] ?? i.pillar} · {i.section || i.area}</span>,
          <span key={`i${n}`} className="text-[12.5px] font-medium">{i.issue}</span>,
          <span key={`q${n}`} className="text-[11.5px] text-ink-secondary">{i.quote || '—'}</span>,
          <span key={`f${n}`} className="text-[11.5px] text-ink-secondary">{i.fix || '—'}</span>,
        ])}
        emptyTitle="No problems found"
        emptyDescription="The AI read this page and reported no problems."
      />
    </>
  );
}

// ─── 09 Page Observations ───────────────────────────────────────────────────

export function CopyObservations({ section, page }: CopyViewProps) {
  const cw = page?.copywriting;
  const ex = cw?.extracted_content;
  return (
    <div className="space-y-4">
      <Header section={section} provenance="PYTHON_VERIFIED" note="Counts and observations are measured from the crawled page by code. The in-depth analysis is written by AI and marked as such." />
      <KpiGrid
        stats={[
          { label: 'Words', value: ex?.word_count ?? page?.word_count ?? null },
          { label: 'H1 count', value: ex?.h1?.length ?? null },
          { label: 'H2 count', value: ex?.h2?.length ?? null },
          { label: 'CTAs found', value: ex?.ctas?.length ?? null },
        ]}
      />
      <PageAnalysis page={page} />
      <Card title="Observations">
        {(cw?.python_observations ?? []).length === 0 ? (
          <p className="text-[12px] text-ink-muted">No deterministic observations recorded for this page.</p>
        ) : (
          <ul className="list-disc space-y-1 pl-5 text-[12.5px] text-ink-secondary">
            {(cw?.python_observations ?? []).map((o, i) => (
              <li key={i}>{o}</li>
            ))}
          </ul>
        )}
      </Card>
      {ex ? (
        <Card title="Extracted content">
          <dl className="grid grid-cols-1 gap-2 text-[12px] md:grid-cols-2">
            <div><dt className="text-ink-muted">Title</dt><dd className="text-ink-primary">{ex.title || '—'}</dd></div>
            <div><dt className="text-ink-muted">Meta description</dt><dd className="text-ink-primary">{ex.meta_description || '—'}</dd></div>
            <div><dt className="text-ink-muted">H2s</dt><dd className="text-ink-primary">{(ex.h2 ?? []).join(' · ') || '—'}</dd></div>
            <div><dt className="text-ink-muted">CTAs</dt><dd className="text-ink-primary">{(ex.ctas ?? []).join(' · ') || '—'}</dd></div>
          </dl>
        </Card>
      ) : null}
    </div>
  );
}

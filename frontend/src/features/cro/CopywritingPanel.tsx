import { useState } from 'react';
import { Copy, Check, AlertTriangle, Sparkles } from 'lucide-react';
import { SeverityBadge } from '@/components/trust/SeverityBadge';
import { ProvenanceBadge } from '@/components/trust/ProvenanceBadge';
import { NotMeasured } from '@/components/trust/NotMeasured';
import { VisualSectionPreview } from '@/components/visual/VisualSectionPreview';
import type { Severity } from '@/api/types';

export interface CopyIssueItem {
  area: string;
  severity?: string;
  issue: string;
  why_it_matters?: string;
}

export interface CopySectionItem {
  section_id?: string;
  section_name?: string;
  status?: string;
  current_preview?: string | null;
  suggested_copy?: string;
  purpose?: string;
  seo_geo_notes?: string | null;
  keywords?: string[];
  page_url?: string | null;
  visual_snapshot_url?: string | null;
  dom_selector?: string | null;
}

export interface SuggestedCopyPayload {
  title?: string;
  meta_description?: string;
  h1?: string;
  hero?: string;
  primary_cta?: string;
  secondary_cta?: string | null;
  supporting_points?: string[];
  body_rewrite?: string;
  geo_snippet?: string | null;
  hook_3sec?: string | null;
  sections?: CopySectionItem[];
  faq_items?: Array<{ question: string; answer: string; target_engine?: string | null }>;
  notes?: string | null;
}

export interface PageCopyAuditPayload {
  score?: number | null;
  voice?: string;
  clarity?: string;
  persuasion?: string;
  audience_fit?: string;
  cta_quality?: string;
  issues?: CopyIssueItem[];
  what_works?: string[];
  analysis?: string;
  ai_copy_analysis?: string | null;
  suggested?: SuggestedCopyPayload | null;
  ai_rewritten_copy?: SuggestedCopyPayload | null;
  python_observations?: string[];
  llm_status?: string;
  llm_failure_reason?: string | null;
  copy_validation_status?: string;
}

export interface PageReportPayload {
  url: string;
  page_type?: string;
  title?: string | null;
  is_homepage?: boolean;
  copywriting?: PageCopyAuditPayload | null;
}

function CopyableBlock({ label, text }: { label: string; text?: string | null }) {
  const [copied, setCopied] = useState(false);
  if (!text) return null;

  const onCopy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      // Ignore clipboard failure
    }
  };

  return (
    <div className="rounded-control border border-line-subtle bg-elevated/60 p-3">
      <div className="flex items-center justify-between gap-2">
        <span className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
          {label}
        </span>
        <button
          type="button"
          onClick={() => void onCopy()}
          className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px] font-medium text-accent hover:bg-surface"
        >
          {copied ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
          {copied ? 'Copied' : 'Copy'}
        </button>
      </div>
      <p className="mt-1.5 whitespace-pre-wrap text-[13px] text-ink-primary">{text}</p>
    </div>
  );
}

export function CopywritingPanel({ pageReports }: { pageReports: PageReportPayload[] }) {
  const [selectedIdx, setSelectedIdx] = useState(0);

  if (!pageReports || pageReports.length === 0) {
    return (
      <NotMeasured
        status="DATA_UNAVAILABLE"
        reason="No page reports with copywriting data were returned for this audit."
      />
    );
  }

  const page = pageReports[selectedIdx] ?? pageReports[0];
  const cw = page?.copywriting;
  const suggested = cw?.ai_rewritten_copy ?? cw?.suggested ?? null;
  const analysisText = cw?.ai_copy_analysis || cw?.analysis || '';
  const llmStatus = cw?.llm_status ?? 'pending';

  return (
    <div className="space-y-5">
      {/* Page Selector */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-card border border-line-subtle bg-surface p-4">
        <div>
          <h2 className="text-[15px] font-semibold text-ink-primary">
            Page Copywriting & Rewrites ({pageReports.length} {pageReports.length === 1 ? 'page' : 'pages'})
          </h2>
          <p className="text-[12px] text-ink-secondary">
            Deterministic extraction separated from AI copy rewrites. Proposed rewrites are not published automatically.
          </p>
        </div>
        <select
          aria-label="Select page for copywriting"
          value={selectedIdx}
          onChange={(e) => setSelectedIdx(Number(e.target.value))}
          className="max-w-md rounded-control border border-line-subtle bg-surface px-3 py-1.5 font-mono text-[12px] text-ink-primary"
        >
          {pageReports.map((p, idx) => (
            <option key={p.url + idx} value={idx}>
              {p.is_homepage ? '★ ' : ''}
              {p.url}
            </option>
          ))}
        </select>
      </div>

      {/* Honest LLM status disclosure */}
      {llmStatus && llmStatus !== 'ok' ? (
        <div
          role="status"
          className="flex items-start gap-2.5 rounded-card border border-[var(--sev-high)]/30 bg-[var(--sev-high-bg)] p-4 text-[13px] text-[var(--sev-high)]"
        >
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          <div>
            <div className="font-semibold">
              AI Copywriting Status: <span className="font-mono">{llmStatus}</span>
            </div>
            <div className="mt-0.5 text-[12px]">
              {cw?.llm_failure_reason ||
                (llmStatus === 'not_included' || llmStatus === 'skipped'
                  ? 'AI copywriting rewrites require a tier with copywriting enabled (Starter / Growth / Premium / Enterprise) and an active LLM API key.'
                  : 'AI rewrite synthesis did not complete; deterministic Python observations are shown below.')}
            </div>
          </div>
        </div>
      ) : null}

      {/* Deterministic Python Observations */}
      {cw?.python_observations?.length ? (
        <section className="rounded-card border border-line-subtle bg-surface p-5">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-[14px] font-semibold text-ink-primary">Deterministic Copy Observations</h3>
            <ProvenanceBadge epistemicClass="PYTHON_VERIFIED" />
          </div>
          <ul className="mt-3 list-disc space-y-1.5 pl-5 text-[13px] text-ink-secondary">
            {cw.python_observations.map((obs, idx) => (
              <li key={idx}>{obs}</li>
            ))}
          </ul>
        </section>
      ) : null}

      {/* AI Copy Analysis + Voice/Clarity/Persuasion */}
      {analysisText || cw?.voice || cw?.clarity || cw?.persuasion ? (
        <section className="space-y-3 rounded-card border border-[var(--prov-ai)]/30 bg-[var(--prov-ai-bg)]/40 p-5">
          <div className="flex items-center justify-between gap-2">
            <h3 className="flex items-center gap-1.5 text-[14px] font-semibold text-ink-primary">
              <Sparkles className="h-4 w-4 text-[var(--prov-ai)]" />
              <span>Copywriting Analysis</span>
            </h3>
            <ProvenanceBadge epistemicClass="AI_INFERRED" />
          </div>
          {analysisText ? (
            <p className="whitespace-pre-line text-[13px] leading-relaxed text-ink-primary">
              {analysisText}
            </p>
          ) : null}
          <dl className="grid grid-cols-1 gap-2 text-[12px] sm:grid-cols-2 lg:grid-cols-4">
            {cw?.voice ? (
              <div className="rounded bg-surface p-2.5">
                <dt className="text-[10px] font-semibold uppercase text-ink-muted">Voice</dt>
                <dd className="mt-0.5 text-ink-primary">{cw.voice}</dd>
              </div>
            ) : null}
            {cw?.clarity ? (
              <div className="rounded bg-surface p-2.5">
                <dt className="text-[10px] font-semibold uppercase text-ink-muted">Clarity</dt>
                <dd className="mt-0.5 text-ink-primary">{cw.clarity}</dd>
              </div>
            ) : null}
            {cw?.persuasion ? (
              <div className="rounded bg-surface p-2.5">
                <dt className="text-[10px] font-semibold uppercase text-ink-muted">Persuasion</dt>
                <dd className="mt-0.5 text-ink-primary">{cw.persuasion}</dd>
              </div>
            ) : null}
            {cw?.cta_quality ? (
              <div className="rounded bg-surface p-2.5">
                <dt className="text-[10px] font-semibold uppercase text-ink-muted">CTA Quality</dt>
                <dd className="mt-0.5 text-ink-primary">{cw.cta_quality}</dd>
              </div>
            ) : null}
          </dl>
        </section>
      ) : null}

      {/* Suggested Headline / Meta / Hero / CTA Rewrites */}
      {suggested ? (
        <section className="space-y-3 rounded-card border border-line-subtle bg-surface p-5">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-[14px] font-semibold text-ink-primary">
              Suggested Page Copy Rewrites
            </h3>
            <ProvenanceBadge epistemicClass="RECOMMENDATION" />
          </div>
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            <CopyableBlock label="Title Tag" text={suggested.title} />
            <CopyableBlock label="Meta Description" text={suggested.meta_description} />
            <CopyableBlock label="Primary H1" text={suggested.h1} />
            <CopyableBlock label="3-Second Hook" text={suggested.hook_3sec} />
            <CopyableBlock label="Hero Copy" text={suggested.hero} />
            <CopyableBlock label="Primary CTA" text={suggested.primary_cta} />
            <CopyableBlock label="Secondary CTA" text={suggested.secondary_cta} />
            <CopyableBlock label="GEO Citation Snippet" text={suggested.geo_snippet} />
          </div>
          <CopyableBlock label="Body Copy Rewrite" text={suggested.body_rewrite} />
        </section>
      ) : null}

      {/* Section-by-Section Visual Rewrites */}
      {suggested?.sections?.length ? (
        <div className="space-y-4">
          <h3 className="text-[14px] font-semibold text-ink-primary">
            Section-by-Section Rewrites ({suggested.sections.length})
          </h3>
          {suggested.sections.map((sec, idx) => (
            <VisualSectionPreview
              key={sec.section_id ?? idx}
              title={sec.section_name || sec.section_id || `Section ${idx + 1}`}
              url={sec.page_url || page?.url}
              selector={sec.dom_selector}
              screenshotUrl={sec.visual_snapshot_url}
              currentCopy={sec.current_preview}
              suggestedRewrite={sec.suggested_copy}
              rewriteReason={sec.seo_geo_notes || sec.purpose}
            />
          ))}
        </div>
      ) : null}

      {/* Copywriting Issues */}
      {cw?.issues?.length ? (
        <section className="rounded-card border border-line-subtle bg-surface p-5">
          <h3 className="text-[14px] font-semibold text-ink-primary">
            Copywriting Issues ({cw.issues.length})
          </h3>
          <ul className="mt-3 divide-y divide-line-subtle">
            {cw.issues.map((item, idx) => (
              <li key={idx} className="py-3">
                <div className="flex flex-wrap items-center gap-2">
                  <SeverityBadge
                    severity={
                      (['CRITICAL', 'HIGH', 'MEDIUM', 'LOW', 'INFO'].includes(
                        String(item.severity ?? '').toUpperCase(),
                      )
                        ? String(item.severity).toUpperCase()
                        : 'MEDIUM') as Severity
                    }
                  />
                  <span className="font-mono text-[11px] text-ink-muted">{item.area}</span>
                </div>
                <div className="mt-1 text-[13px] font-medium text-ink-primary">{item.issue}</div>
                {item.why_it_matters ? (
                  <p className="mt-0.5 text-[12px] text-ink-secondary">{item.why_it_matters}</p>
                ) : null}
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      {/* FAQ Items */}
      {suggested?.faq_items?.length ? (
        <section className="rounded-card border border-line-subtle bg-surface p-5">
          <h3 className="text-[14px] font-semibold text-ink-primary">
            Suggested FAQ Copy ({suggested.faq_items.length})
          </h3>
          <dl className="mt-3 space-y-3">
            {suggested.faq_items.map((faq, idx) => (
              <div key={idx} className="rounded-control border border-line-subtle bg-elevated/50 p-3">
                <dt className="text-[13px] font-semibold text-ink-primary">{faq.question}</dt>
                <dd className="mt-1 text-[13px] text-ink-secondary">{faq.answer}</dd>
              </div>
            ))}
          </dl>
        </section>
      ) : null}
    </div>
  );
}

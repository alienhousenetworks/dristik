import { useMemo, useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { useSearchParams } from 'react-router-dom';
import { Check, Copy, Sparkles } from 'lucide-react';
import { useLogicalLocation, useNavigate } from '@/lib/projectRouting';
import { api } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { EngineChip } from '@/components/trust/IntegrityStrip';
import { NotMeasured } from '@/components/trust/NotMeasured';
import { useActiveAudit } from '@/lib/useActiveAudit';
import { useActiveProject } from '@/stores/projectStore';
import { COPY_SECTIONS, COPY_SECTION_BY_ID, resolveCopySectionFromPath, type CopySectionId } from './copySections';
import type { CopyReportPayload } from './copyTypes';
import {
  CopyAnswer,
  CopyConversion,
  CopyInputs,
  CopyIssues,
  CopyObservations,
  CopyOverview,
  CopySectionRewrites,
  CopySerp,
  CopyVoice,
  type CopyViewProps,
} from './CopySectionsView';

const VIEWS: Record<CopySectionId, (p: CopyViewProps) => JSX.Element> = {
  overview: CopyOverview,
  inputs: CopyInputs,
  sections: CopySectionRewrites,
  serp: CopySerp,
  answer: CopyAnswer,
  conversion: CopyConversion,
  voice: CopyVoice,
  issues: CopyIssues,
  observations: CopyObservations,
};

/** Sections that show every page at once; the rest focus on one selected page. */
const ALL_PAGE_SECTIONS = new Set<CopySectionId>(['overview', 'issues']);

type PageType = 'landing' | 'homepage' | 'product' | 'service' | 'cta' | 'headline';

interface GeneratedCopyResponse {
  mode: 'ai_generated' | 'deterministic_template';
  page_type: PageType;
  topic: string;
  target_keyword: string;
  brand_name?: string | null;
  domain?: string | null;
  headline: string;
  subheadline: string;
  direct_answer: string;
  body_sections: { heading: string; copy: string }[];
  ctas: string[];
  meta_title: string;
  meta_description: string;
}

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  const copy = () => {
    void navigator.clipboard.writeText(text);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1500);
  };
  return (
    <button
      type="button"
      onClick={copy}
      className="inline-flex items-center gap-1 rounded-control border border-line-subtle px-2 py-1 text-[11px] text-ink-secondary hover:bg-elevated"
    >
      {copied ? <Check className="h-3 w-3 text-status-ok" /> : <Copy className="h-3 w-3" />}
      {copied ? 'Copied' : 'Copy'}
    </button>
  );
}

function OnDemandCopyGenerator({ projectId }: { projectId?: string }) {
  const [pageType, setPageType] = useState<PageType>('landing');
  const [topic, setTopic] = useState('');
  const [targetKeyword, setTargetKeyword] = useState('');
  const [brandVoice, setBrandVoice] = useState('');
  const [audience, setAudience] = useState('');

  const generate = useMutation({
    mutationFn: () =>
      api.post<GeneratedCopyResponse>('/content-studio/copywriting/generate', {
        page_type: pageType,
        topic: topic.trim(),
        target_keyword: targetKeyword.trim(),
        brand_voice: brandVoice.trim() || undefined,
        audience: audience.trim() || undefined,
        project_id: projectId || undefined,
      }),
  });

  const canSubmit = topic.trim().length >= 2 && targetKeyword.trim().length >= 2 && !generate.isPending;
  const res = generate.data;

  return (
    <div className="space-y-4">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (canSubmit) generate.mutate();
        }}
        className="space-y-3 rounded-card border border-line-subtle bg-surface p-4"
      >
        <div className="grid gap-3 md:grid-cols-3">
          <label className="space-y-1 text-[12px]">
            <span className="text-ink-secondary">Page type</span>
            <select
              value={pageType}
              onChange={(e) => setPageType(e.target.value as PageType)}
              className="w-full rounded-control border border-line-subtle bg-elevated px-2.5 py-1.5 text-[13px] text-ink-primary"
            >
              <option value="landing">Landing page</option>
              <option value="homepage">Homepage</option>
              <option value="product">Product page</option>
              <option value="service">Service page</option>
              <option value="cta">CTA block</option>
              <option value="headline">Headline</option>
            </select>
          </label>
          <label className="space-y-1 text-[12px]">
            <span className="text-ink-secondary">Topic *</span>
            <input
              type="text"
              required
              value={topic}
              onChange={(e) => setTopic(e.target.value)}
              placeholder="e.g. Automated SOC2 compliance"
              className="w-full rounded-control border border-line-subtle bg-elevated px-2.5 py-1.5 text-[13px] text-ink-primary"
            />
          </label>
          <label className="space-y-1 text-[12px]">
            <span className="text-ink-secondary">Target keyword *</span>
            <input
              type="text"
              required
              value={targetKeyword}
              onChange={(e) => setTargetKeyword(e.target.value)}
              placeholder="e.g. SOC2 automation platform"
              className="w-full rounded-control border border-line-subtle bg-elevated px-2.5 py-1.5 text-[13px] text-ink-primary"
            />
          </label>
        </div>
        <div className="grid gap-3 md:grid-cols-2">
          <label className="space-y-1 text-[12px]">
            <span className="text-ink-secondary">Brand voice (optional)</span>
            <input
              type="text"
              value={brandVoice}
              onChange={(e) => setBrandVoice(e.target.value)}
              placeholder="e.g. Direct, technical, no-fluff"
              className="w-full rounded-control border border-line-subtle bg-elevated px-2.5 py-1.5 text-[13px] text-ink-primary"
            />
          </label>
          <label className="space-y-1 text-[12px]">
            <span className="text-ink-secondary">Audience (optional)</span>
            <input
              type="text"
              value={audience}
              onChange={(e) => setAudience(e.target.value)}
              placeholder="e.g. VP Engineering & Security Leads"
              className="w-full rounded-control border border-line-subtle bg-elevated px-2.5 py-1.5 text-[13px] text-ink-primary"
            />
          </label>
        </div>
        <div className="flex items-center justify-end">
          <button
            type="submit"
            disabled={!canSubmit}
            className="inline-flex items-center gap-1.5 rounded-control bg-accent px-3.5 py-1.5 text-[13px] font-medium text-white hover:bg-accent-hover disabled:opacity-50"
          >
            <Sparkles className="h-3.5 w-3.5" />
            {generate.isPending ? 'Generating…' : 'Generate copy'}
          </button>
        </div>
      </form>

      {generate.error ? <ErrorState error={generate.error} /> : null}

      {res ? (
        <div className="space-y-3 rounded-card border border-line-subtle bg-surface p-4">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line-subtle pb-2">
            <span className="text-[12px] font-medium text-ink-secondary">
              {res.page_type.toUpperCase()} · {res.target_keyword}
            </span>
            <span className="rounded-control bg-elevated px-2 py-0.5 text-[11px] font-medium text-ink-secondary">
              {res.mode === 'ai_generated' ? 'AI Generated' : 'Deterministic Template'}
            </span>
          </div>

          <div className="space-y-1">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-medium uppercase tracking-wide text-ink-muted">Headline</span>
              <CopyButton text={res.headline} />
            </div>
            <p className="text-[16px] font-semibold text-ink-primary">{res.headline}</p>
          </div>

          {res.subheadline ? (
            <div className="space-y-1">
              <div className="flex items-center justify-between">
                <span className="text-[11px] font-medium uppercase tracking-wide text-ink-muted">Subheadline</span>
                <CopyButton text={res.subheadline} />
              </div>
              <p className="text-[13px] text-ink-secondary">{res.subheadline}</p>
            </div>
          ) : null}

          <div className="space-y-1 rounded-control bg-elevated/60 p-3">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-medium uppercase tracking-wide text-ink-muted">AEO Direct Answer</span>
              <CopyButton text={res.direct_answer} />
            </div>
            <p className="text-[13px] text-ink-primary">{res.direct_answer}</p>
          </div>

          {res.body_sections.length ? (
            <div className="space-y-2">
              <span className="text-[11px] font-medium uppercase tracking-wide text-ink-muted">Body Sections</span>
              {res.body_sections.map((sec, idx) => (
                <div key={`${sec.heading}-${idx}`} className="rounded-control border border-line-subtle p-3">
                  <div className="flex items-center justify-between gap-2">
                    <h4 className="text-[13px] font-semibold text-ink-primary">{sec.heading}</h4>
                    <CopyButton text={`${sec.heading}\n\n${sec.copy}`} />
                  </div>
                  <p className="mt-1 text-[13px] text-ink-secondary">{sec.copy}</p>
                </div>
              ))}
            </div>
          ) : null}

          {res.ctas.length ? (
            <div className="space-y-1.5">
              <div className="flex items-center justify-between">
                <span className="text-[11px] font-medium uppercase tracking-wide text-ink-muted">CTAs</span>
                <CopyButton text={res.ctas.join('\n')} />
              </div>
              <div className="flex flex-wrap gap-2">
                {res.ctas.map((cta, i) => (
                  <span key={`${cta}-${i}`} className="rounded-control border border-line-subtle bg-elevated px-2.5 py-1 text-[12px] font-medium text-ink-primary">
                    {cta}
                  </span>
                ))}
              </div>
            </div>
          ) : null}

          <div className="grid gap-3 border-t border-line-subtle pt-3 md:grid-cols-2">
            <div className="space-y-1">
              <div className="flex items-center justify-between">
                <span className="text-[11px] font-medium uppercase tracking-wide text-ink-muted">Meta Title ({res.meta_title.length})</span>
                <CopyButton text={res.meta_title} />
              </div>
              <p className="font-mono text-[12px] text-ink-primary">{res.meta_title}</p>
            </div>
            <div className="space-y-1">
              <div className="flex items-center justify-between">
                <span className="text-[11px] font-medium uppercase tracking-wide text-ink-muted">Meta Description ({res.meta_description.length})</span>
                <CopyButton text={res.meta_description} />
              </div>
              <p className="font-mono text-[12px] text-ink-secondary">{res.meta_description}</p>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}

export function CopywritingWorkspacePage() {
  const location = useLogicalLocation();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const [showGenerator, setShowGenerator] = useState(false);
  const { project } = useActiveProject();
  const sectionId = resolveCopySectionFromPath(location.pathname);
  const section = COPY_SECTION_BY_ID[sectionId];

  const {
    auditId,
    analysesQuery,
    setActiveAuditId,
  } = useActiveAudit(null, 50);

  const reportQuery = useQuery({
    queryKey: ['copywriting', 'report', auditId],
    queryFn: () => api.get<CopyReportPayload>(`/analyses/${auditId}/report`),
    enabled: Boolean(auditId),
  });

  const pages = useMemo(() => {
    const list = reportQuery.data?.page_reports ?? [];
    return [...list].sort((a, b) => Number(Boolean(b.is_homepage)) - Number(Boolean(a.is_homepage)));
  }, [reportQuery.data]);
  const pageIdx = Math.min(Math.max(Number(params.get('page') ?? 0) || 0, 0), Math.max(pages.length - 1, 0));
  const page = pages[pageIdx];

  const setParam = (key: string, value: string) => {
    if (key === 'audit') setActiveAuditId(value);
    const next = new URLSearchParams(params);
    next.set(key, value);
    if (key === 'audit') next.delete('page');
    setParams(next, { replace: true });
  };

  const go = (path: string) => {
    const qs = params.toString();
    navigate(qs ? `${path}?${qs}` : path);
  };

  if (analysesQuery.isLoading || reportQuery.isLoading) return <LoadingSkeleton rows={6} />;
  if (reportQuery.error) return <ErrorState error={reportQuery.error} onRetry={() => void reportQuery.refetch()} />;

  const View = VIEWS[sectionId];

  return (
    <div className="space-y-5">
      <PageHeader
        title="Copywriting Intelligence"
        description="AI copywriting grounded in the full audit. Each page's SEO, AEO, GEO, CRO, trust and competitor findings are read first, then rewritten section by section."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <EngineChip engine="Core" />
                      </div>
        }
      />

      <nav aria-label="Copywriting sections" className="flex flex-wrap gap-1 border-b border-line-subtle pb-3" role="tablist">
        {COPY_SECTIONS.map((s) => {
          const active = !showGenerator && s.id === sectionId;
          return (
            <button
              key={s.id}
              role="tab"
              type="button"
              aria-selected={active}
              onClick={() => {
                setShowGenerator(false);
                go(s.path);
              }}
              className={`inline-flex items-center gap-1.5 rounded-control px-2.5 py-1.5 text-[12px] font-medium transition-colors ${
                active ? 'bg-accent-soft text-accent' : 'text-ink-secondary hover:bg-elevated hover:text-ink-primary'
              }`}
            >
              <span className="font-mono text-[10px] opacity-70">{s.number}</span>
              <span>{s.label}</span>
            </button>
          );
        })}
        <button
          role="tab"
          type="button"
          aria-selected={showGenerator}
          onClick={() => setShowGenerator(true)}
          className={`inline-flex items-center gap-1.5 rounded-control px-2.5 py-1.5 text-[12px] font-medium transition-colors ${
            showGenerator ? 'bg-accent-soft text-accent' : 'text-ink-secondary hover:bg-elevated hover:text-ink-primary'
          }`}
        >
          <Sparkles className="h-3 w-3" />
          <span>On-Demand Generator</span>
        </button>
      </nav>

      {showGenerator ? (
        <OnDemandCopyGenerator projectId={project?.project_id} />
      ) : !auditId ? (
        <NotMeasured
          status="NOT_CONFIGURED"
          reason="No audit found. Run an audit to generate copywriting analysis."
          actionLabel="New audit"
          onAction={() => navigate('/audits/new')}
        />
      ) : pages.length === 0 ? (
        <NotMeasured
          status="DATA_UNAVAILABLE"
          reason={
            reportQuery.data?.page_reports_unavailable_reason ??
            'This audit predates per-page reason tracking: the stored report has 0 page reports and no recorded cause. Re-run the audit to capture one.'
          }
        />
      ) : (
        <>
          {!ALL_PAGE_SECTIONS.has(sectionId) ? (
            <div className="flex flex-wrap items-center gap-2 rounded-control border border-line-subtle bg-elevated/50 px-4 py-2">
              <span className="text-[12px] text-ink-secondary">Page</span>
              <select
                aria-label="Select page"
                value={pageIdx}
                onChange={(e) => setParam('page', e.target.value)}
                className="max-w-full flex-1 rounded-control border border-line-subtle bg-surface px-2.5 py-1 font-mono text-[12px]"
              >
                {pages.map((p, i) => (
                  <option key={`${p.url}-${i}`} value={i}>
                    {p.is_homepage ? '★ ' : ''}
                    {p.url}
                  </option>
                ))}
              </select>
            </div>
          ) : null}
          <View section={section} pages={pages} page={page} />
        </>
      )}
    </div>
  );
}

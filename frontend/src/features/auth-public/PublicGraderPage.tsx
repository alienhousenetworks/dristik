import { useState, type FormEvent } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { Check, Copy, Loader2, Lock, Minus, X } from 'lucide-react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { api } from '@/api/client';
import { ErrorState } from '@/components/states/DataStates';
import { ScoreRing } from '@/components/trust/ScoreRing';
import { cn } from '@/lib/cn';

interface Finding {
  evidence_id: string;
  title: string;
  severity: string;
  description: string;
  suggested_fix: string;
}

interface Technical {
  domain: string;
  geo_score: number | null;
  grade: string | null;
  grade_label: string;
  coverage_note: string;
  ai_crawler_access_score: number | null;
  machine_readability_score: number | null;
  structured_data_score: number | null;
  content_citability_score: number | null;
  trust_eeat_score: number | null;
  has_robots_txt: boolean | null;
  has_sitemap_xml: boolean | null;
  has_llms_txt: boolean | null;
  title_text: string | null;
  description_text: string | null;
  top_findings: Finding[];
  locked_findings_count: number;
  checks_not_run: string[];
  fetch_error: string | null;
}

interface Probe {
  engine: string;
  prompt: string;
  status: string;
  cited: boolean | null;
  mentioned: boolean | null;
  rank: number | null;
  cited_domains: string[];
  reason: string | null;
}

interface AiResult {
  status: string;
  measured_probes: number;
  attempted_probes: number;
  cited_probes: number;
  mentioned_probes: number;
  visibility_pct: number | null;
  per_engine: { engine: string; label: string; measured: number; attempted: number; cited: number; visibility_pct: number | null; status: string }[];
  cited_instead: { domain: string; answers: number }[];
  probes: Probe[];
  budget_stopped: boolean;
  method: string;
}

export interface GraderRun {
  grade_id: string;
  domain: string;
  created_at: string;
  share_path: string;
  cached?: boolean;
  refresh_note?: string;
  technical: Technical;
  live_ai: {
    status: string;
    reason: string | null;
    topic: string | null;
    topic_source: string | null;
    prompts: string[];
    engines: string[];
    finished_at: string | null;
    result: AiResult | null;
    poll: boolean;
  };
}

const AI_STATUS_TEXT: Record<string, string> = {
  QUEUED: 'Asking AI engines…',
  RUNNING: 'Asking AI engines…',
  MEASURED: 'Measured',
  NOT_CONFIGURED: 'Not available',
  NOT_MEASURED: 'Not measured',
  BUDGET_EXCEEDED: 'Limit reached',
  UNAVAILABLE: 'No live answers',
  FAILED: 'Failed',
};

function Component({ label, value }: { label: string; value: number | null }) {
  return (
    <div className="flex items-center justify-between text-[12px]">
      <span className="text-ink-secondary">{label}</span>
      <span className={cn('font-medium', value === null ? 'text-ink-muted' : 'text-ink-primary')}>{value === null ? 'Not measured' : `${value}/100`}</span>
    </div>
  );
}

function Flag({ label, value }: { label: string; value: boolean | null }) {
  const Icon = value === null ? Minus : value ? Check : X;
  return (
    <span className={cn('inline-flex items-center gap-1 text-[12px]', value === null ? 'text-ink-muted' : value ? 'text-status-ok' : 'text-status-failed')}>
      <Icon className="h-3.5 w-3.5" /> {label}
    </span>
  );
}

function LiveAiPanel({ run }: { run: GraderRun }) {
  const ai = run.live_ai;
  const r = ai.result;
  return (
    <section className="rounded-card border border-line-subtle bg-surface p-5" aria-label="Live AI visibility">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 className="text-[15px] font-semibold text-ink-primary">Live AI visibility</h2>
          <p className="mt-0.5 text-[12px] text-ink-secondary">
            {ai.topic ? (
              <>
                Does AI recommend {run.domain} for “{ai.topic}” without being told the brand?
                {ai.topic_source === 'homepage_title' ? ' (topic read from your homepage title)' : ''}
              </>
            ) : (
              'Unbranded prompts about your category, sent to live AI answer engines.'
            )}
          </p>
        </div>
        <span className="inline-flex shrink-0 items-center gap-1 rounded border border-line-subtle px-2 py-0.5 text-[11px] font-semibold uppercase tracking-wide text-ink-secondary">
          {ai.poll ? <Loader2 className="h-3 w-3 animate-spin" /> : null}
          {AI_STATUS_TEXT[ai.status] ?? ai.status}
        </span>
      </div>

      {ai.reason && !r ? <p className="mt-3 text-[13px] text-ink-secondary">{ai.reason}</p> : null}

      {ai.poll ? (
        <ul className="mt-3 space-y-1 text-[12px] text-ink-muted">
          {ai.prompts.map((p) => (
            <li key={p}>• {p}</li>
          ))}
        </ul>
      ) : null}

      {r && r.status === 'MEASURED' ? (
        <div className="mt-4 space-y-4">
          <div className="flex flex-wrap items-end gap-6">
            <div>
              <div className="text-[36px] font-semibold leading-none text-ink-primary">{r.visibility_pct}%</div>
              <div className="mt-1 text-[12px] text-ink-muted">
                cited in {r.cited_probes} of {r.measured_probes} live answers
                {r.attempted_probes > r.measured_probes ? ` (${r.attempted_probes - r.measured_probes} returned no answer)` : ''}
              </div>
            </div>
            <div className="flex flex-wrap gap-3">
              {r.per_engine.map((e) => (
                <div key={e.engine} className="rounded-control border border-line-subtle px-3 py-2">
                  <div className="text-[11px] text-ink-muted">{e.label}</div>
                  <div className="text-[15px] font-semibold text-ink-primary">
                    {e.visibility_pct === null ? '—' : `${e.visibility_pct}%`}
                  </div>
                  <div className="text-[10px] text-ink-muted">{e.cited}/{e.measured} answers</div>
                </div>
              ))}
            </div>
          </div>

          {r.cited_instead.length ? (
            <div>
              <h3 className="text-[12px] font-semibold text-ink-secondary">Cited instead of you</h3>
              <div className="mt-1.5 flex flex-wrap gap-1.5">
                {r.cited_instead.map((d) => (
                  <span key={d.domain} className="rounded-full border border-line-subtle bg-elevated px-2.5 py-0.5 text-[12px] text-ink-primary">
                    {d.domain} <span className="text-ink-muted">×{d.answers}</span>
                  </span>
                ))}
              </div>
            </div>
          ) : null}

          <div className="overflow-hidden rounded-control border border-line-subtle">
            <table className="w-full text-[12px]">
              <thead className="bg-elevated text-left text-ink-muted">
                <tr>
                  <th className="px-3 py-1.5 font-medium">Prompt</th>
                  <th className="px-3 py-1.5 font-medium">Engine</th>
                  <th className="px-3 py-1.5 font-medium">Result</th>
                </tr>
              </thead>
              <tbody>
                {r.probes.map((p) => (
                  <tr key={`${p.engine}-${p.prompt}`} className="border-t border-line-subtle">
                    <td className="px-3 py-1.5 text-ink-primary">{p.prompt}</td>
                    <td className="px-3 py-1.5 text-ink-secondary">{r.per_engine.find((e) => e.engine === p.engine)?.label ?? p.engine}</td>
                    <td className="px-3 py-1.5">
                      {p.status !== 'MEASURED' ? (
                        <span className="text-ink-muted" title={p.reason ?? ''}>No answer</span>
                      ) : p.cited ? (
                        <span className="text-status-ok">Cited{p.rank ? ` (source #${p.rank})` : ''}</span>
                      ) : p.mentioned ? (
                        <span className="text-status-degraded">Named, not linked</span>
                      ) : (
                        <span className="text-status-failed">Not cited</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="text-[11px] text-ink-muted">{r.method} Answers vary between runs; this is a small sample.</p>
        </div>
      ) : null}
    </section>
  );
}

function GraderResult({ run }: { run: GraderRun }) {
  const t = run.technical;
  const [copied, setCopied] = useState(false);
  const shareUrl = `${window.location.origin}${run.share_path}`;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2 text-[12px] text-ink-muted">
        <span>
          {run.domain} · checked {new Date(run.created_at).toLocaleString()}
          {run.cached ? ' · stored result' : ''}
        </span>
        <button
          type="button"
          onClick={() => {
            void navigator.clipboard?.writeText(shareUrl);
            setCopied(true);
          }}
          className="inline-flex items-center gap-1 rounded-control border border-line-subtle px-2 py-1 hover:bg-elevated"
        >
          <Copy className="h-3 w-3" /> {copied ? 'Link copied' : 'Copy share link'}
        </button>
      </div>
      {run.refresh_note ? <p className="text-[12px] text-ink-secondary">{run.refresh_note}</p> : null}

      <LiveAiPanel run={run} />

      <section className="grid gap-4 md:grid-cols-[220px_1fr]">
        <ScoreRing label="AI readiness (homepage)" value={{ score: t.geo_score, grade: t.grade, reason: t.fetch_error ?? undefined }} />
        <div className="space-y-1.5 rounded-card border border-line-subtle bg-surface p-4">
          <Component label="AI crawler access" value={t.ai_crawler_access_score} />
          <Component label="Machine readability" value={t.machine_readability_score} />
          <Component label="Structured data" value={t.structured_data_score} />
          <Component label="Content citability" value={t.content_citability_score} />
          <Component label="Trust signals" value={t.trust_eeat_score} />
          <div className="flex flex-wrap gap-3 pt-2">
            <Flag label="robots.txt" value={t.has_robots_txt} />
            <Flag label="sitemap.xml" value={t.has_sitemap_xml} />
            <Flag label="llms.txt" value={t.has_llms_txt} />
          </div>
        </div>
      </section>
      <p className="text-[11px] text-ink-muted">{t.coverage_note}</p>

      {t.top_findings.length ? (
        <section className="rounded-card border border-line-subtle bg-surface p-5">
          <h2 className="text-[15px] font-semibold text-ink-primary">What to fix first</h2>
          <ul className="mt-3 space-y-3">
            {t.top_findings.map((f) => (
              <li key={f.evidence_id}>
                <div className="text-[13px] font-medium text-ink-primary">
                  <span className="mr-2 text-[10px] font-semibold uppercase text-ink-muted">{f.severity}</span>
                  {f.title}
                </div>
                <p className="text-[12px] text-ink-secondary">{f.description}</p>
                <p className="text-[12px] text-ink-muted">Fix: {f.suggested_fix}</p>
              </li>
            ))}
          </ul>
          {t.locked_findings_count ? (
            <p className="mt-3 inline-flex items-center gap-1 text-[12px] text-ink-secondary">
              <Lock className="h-3.5 w-3.5" /> {t.locked_findings_count} more finding(s) in the full audit.
            </p>
          ) : null}
        </section>
      ) : null}

      <section className="rounded-card border border-line-subtle bg-surface p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="text-[14px] font-semibold text-ink-primary">Track this every week</div>
            <p className="text-[12px] text-ink-secondary">Not checked here: {t.checks_not_run.join(', ').toLowerCase()}.</p>
          </div>
          <Link
            to={`/signup?domain=${encodeURIComponent(run.domain)}`}
            className="rounded-control bg-accent px-4 py-2 text-[13px] font-medium text-white hover:bg-accent-hover"
          >
            Run the full audit
          </Link>
        </div>
      </section>
    </div>
  );
}

function useGraderRun(gradeId: string | undefined, initial?: GraderRun) {
  return useQuery({
    queryKey: ['public-grader', gradeId],
    queryFn: () => api.get<GraderRun>(`/public/grader/runs/${gradeId}`),
    enabled: Boolean(gradeId),
    initialData: initial,
    refetchInterval: (q) => (q.state.data?.live_ai.poll ? 2500 : false),
  });
}

export function PublicGraderPage() {
  const { gradeId } = useParams<{ gradeId: string }>();
  const navigate = useNavigate();
  const [url, setUrl] = useState('');
  const [topic, setTopic] = useState('');
  const [showTopic, setShowTopic] = useState(false);

  const start = useMutation({
    mutationFn: () => api.post<GraderRun>('/public/grader/runs', { domain: url.trim(), topic: topic.trim() || undefined }),
    onSuccess: (run) => navigate(run.share_path, { replace: false }),
  });
  const run = useGraderRun(gradeId);

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (url.trim()) start.mutate();
  };

  return (
    <div className="min-h-screen bg-canvas px-4 py-12">
      <div className="mx-auto max-w-3xl space-y-6">
        <div className="flex items-center justify-between">
          <Link to="/grader" className="flex items-center gap-2">
            <span className="flex h-8 w-8 items-center justify-center rounded-[8px] bg-accent text-[14px] font-bold text-white">D</span>
            <span className="text-[16px] font-semibold text-ink-primary">Dristik AI Visibility Grader</span>
          </Link>
          <Link to="/login" className="text-[13px] font-medium text-accent hover:underline">
            Sign in
          </Link>
        </div>

        <form onSubmit={handleSubmit} className="space-y-3 rounded-card border border-line-subtle bg-surface p-6">
          <div className="flex flex-col gap-3 sm:flex-row">
            <input
              required
              placeholder="yourwebsite.com"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              aria-label="Website"
              className="flex-1 rounded-control border border-line-subtle bg-surface px-3 py-2 text-[14px]"
            />
            <button
              type="submit"
              disabled={start.isPending}
              className="inline-flex items-center justify-center gap-1.5 rounded-control bg-accent px-5 py-2 text-[14px] font-medium text-white hover:bg-accent-hover disabled:opacity-50"
            >
              {start.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : null}
              {start.isPending ? 'Checking…' : 'Check AI visibility'}
            </button>
          </div>
          {showTopic ? (
            <label className="block text-[12px] text-ink-secondary">
              What do you sell, in a few words (without your brand name)?
              <input
                value={topic}
                maxLength={80}
                onChange={(e) => setTopic(e.target.value)}
                placeholder="crm for small business"
                className="mt-1 w-full rounded-control border border-line-subtle bg-surface px-3 py-2 text-[13px]"
              />
            </label>
          ) : (
            <button type="button" onClick={() => setShowTopic(true)} className="text-[12px] text-accent hover:underline">
              Set the category yourself (optional)
            </button>
          )}
          <p className="text-[11px] text-ink-muted">
            Checks the homepage and asks live AI engines a few questions about your category. Free, limited per day.
          </p>
        </form>

        {start.error ? <ErrorState error={start.error} /> : null}
        {gradeId ? (
          run.isLoading ? (
            <div className="flex justify-center py-10 text-ink-muted">
              <Loader2 className="h-6 w-6 animate-spin" />
            </div>
          ) : run.error ? (
            <ErrorState error={run.error} />
          ) : run.data ? (
            <GraderResult run={run.data} />
          ) : null
        ) : null}
      </div>
    </div>
  );
}

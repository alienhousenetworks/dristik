import { Fragment, useRef, useState } from 'react';
import { Link, useNavigate } from '@/lib/projectRouting';
import { Trash2, Upload } from 'lucide-react';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { MeasurementBadge, actionLink } from '@/components/measurement/MetricCard';
import { relativeTime, type MeasurementStatus } from '@/components/measurement/types';
import { cn } from '@/lib/cn';
import { useActiveProject } from '@/stores/projectStore';
import {
  useCrawlerLogs,
  useDeleteCrawlerLog,
  useGeoPages,
  useUploadCrawlerLog,
  type CrawlerUpload,
  type GeoPagesPayload,
} from '@/features/projects/api';

const PURPOSE_LABEL: Record<string, string> = { training: 'Model training', search: 'AI search index', user_fetch: 'Live user request' };

function PagesTable({ data }: { data: GeoPagesPayload }) {
  const [open, setOpen] = useState<string | null>(null);
  if (data.status !== 'DERIVED') {
    const link = actionLink(data.action ?? null);
    return (
      <div className="border-dashed bg-elevated rounded-card border border-line-subtle p-5">
        <MeasurementBadge status={data.status as MeasurementStatus} />
        <p className="mt-2 text-[13px] text-ink-secondary">{data.reason}</p>
        {link ? <Link to={link.to} className="mt-1 inline-block text-[12px] text-accent">{link.label} →</Link> : null}
      </div>
    );
  }
  return (
    <div className="rounded-card border border-line-subtle bg-surface">
      <div className="grid gap-3 border-b border-line-subtle p-4 text-[12px] sm:grid-cols-3">
        <div>
          <div className="text-ink-muted">Pages cited by AI</div>
          <div className="text-[18px] font-semibold text-ink-primary">
            {data.citations?.status === 'DERIVED' ? data.citations.pages_cited : '—'}
          </div>
          <div className="text-ink-muted">{data.citations?.status === 'DERIVED' ? `in ${data.citations.answers} live answers` : data.citations?.reason}</div>
        </div>
        <div>
          <div className="text-ink-muted">Passage readiness</div>
          <div className="text-[18px] font-semibold text-ink-primary">{data.passages?.readiness_score ?? '—'}</div>
          <div className="text-ink-muted">{data.passages?.status === 'DERIVED' ? `${data.passages.scanned} passages on ${data.passages.pages_with_text} pages` : data.passages?.reason}</div>
        </div>
        <div className="text-ink-muted">
          From audit {data.crawl_audit ? <Link className="text-accent" to={`/audits/${data.crawl_audit.analysis_id}/overview`}>{relativeTime(data.crawl_audit.completed_at)}</Link> : '—'}. Passage scores are deterministic checks (standalone, attributed, specific, factual); no AI rewrites are generated here.
        </div>
      </div>
      <table className="w-full text-[13px]">
        <thead className="text-left text-[12px] text-ink-muted">
          <tr>
            <th className="px-4 py-2 font-medium">Page</th>
            <th className="px-4 py-2 text-right font-medium">AI citations</th>
            <th className="px-4 py-2 font-medium">Engines</th>
            <th className="px-4 py-2 text-right font-medium">Passages</th>
            <th className="px-4 py-2 text-right font-medium">Avg score</th>
          </tr>
        </thead>
        <tbody>
          {data.pages.map((p) => (
            <Fragment key={p.path}>
              <tr className="cursor-pointer border-t border-line-subtle hover:bg-elevated" onClick={() => setOpen(open === p.path ? null : p.path)}>
                <td className="max-w-[320px] truncate px-4 py-2 text-ink-primary" title={p.url}><button type="button" aria-expanded={open === p.path} className="max-w-full truncate text-left hover:text-accent">{p.path}</button></td>
                <td className={cn('px-4 py-2 text-right', p.ai_citations ? 'font-medium text-ink-primary' : 'text-ink-muted')}>{p.ai_citations}</td>
                <td className="px-4 py-2 text-[12px] text-ink-muted">{p.cited_by_engines.join(', ') || '—'}</td>
                <td className="px-4 py-2 text-right">{p.passages}</td>
                <td className="px-4 py-2 text-right">{p.avg_passage_score ?? '—'}</td>
              </tr>
              {open === p.path ? (
                <tr className="bg-elevated">
                  <td colSpan={5} className="px-4 py-3 text-[12px]">
                    {p.cited_for_queries.length ? <p className="mb-2 text-ink-secondary">Cited for: {p.cited_for_queries.map((q) => `“${q}”`).join(', ')}</p> : null}
                    {p.weakest.length ? (
                      <ul className="space-y-2">
                        {p.weakest.map((w) => (
                          <li key={w.text}>
                            <span className="font-medium">{w.score ?? '—'}/100</span> <span className="text-ink-muted">{w.tier}</span>
                            <p className="text-ink-primary">{w.text}</p>
                            {w.issues.length ? <p className="text-ink-muted">Fails: {w.issues.join(', ').replace(/_/g, ' ')}</p> : null}
                          </li>
                        ))}
                      </ul>
                    ) : (
                      <p className="text-ink-muted">No passages stored for this page.</p>
                    )}
                  </td>
                </tr>
              ) : null}
            </Fragment>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function UploadSummary({ upload, onDelete }: { upload: CrawlerUpload; onDelete: () => void }) {
  const s = upload.summary;
  return (
    <div className="rounded-card border border-line-subtle bg-surface p-4">
      <div className="flex items-start justify-between text-[12px]">
        <div>
          <span className="font-medium text-ink-primary">{upload.filename}</span>
          <span className="ml-2 text-ink-muted">
            {s.first_seen ? `${new Date(s.first_seen).toLocaleDateString()} – ${new Date(s.last_seen ?? s.first_seen).toLocaleDateString()}` : 'no timestamps'} · {s.lines_parsed.toLocaleString()} lines read
            {s.lines_unparsed ? `, ${s.lines_unparsed.toLocaleString()} not recognised` : ''} · uploaded {relativeTime(upload.uploaded_at)}
          </span>
        </div>
        <button type="button" aria-label="Delete upload" onClick={onDelete} className="rounded-control border border-line-subtle px-2 py-1 text-ink-muted hover:bg-elevated">
          <Trash2 className="h-3 w-3" />
        </button>
      </div>
      {s.bots.length ? (
        <table className="mt-2 w-full text-[12px]">
          <thead className="text-left text-ink-muted">
            <tr>
              <th className="py-1 font-medium">Crawler</th>
              <th className="py-1 font-medium">Purpose</th>
              <th className="py-1 text-right font-medium">Requests</th>
              <th className="py-1 text-right font-medium">Blocked</th>
              <th className="py-1 pl-4 font-medium">Most fetched</th>
            </tr>
          </thead>
          <tbody>
            {s.bots.map((b) => (
              <tr key={b.bot} className="border-t border-line-subtle">
                <td className="py-1 text-ink-primary">{b.bot} <span className="text-ink-muted">({b.operator})</span></td>
                <td className="py-1 text-ink-muted">{PURPOSE_LABEL[b.purpose] ?? b.purpose}</td>
                <td className="py-1 text-right">{b.requests.toLocaleString()}</td>
                <td className={cn('py-1 text-right', b.blocked ? 'text-status-failed' : 'text-ink-muted')}>{b.blocked ? `${b.blocked} (${b.blocked_pct}%)` : '0'}</td>
                <td className="truncate py-1 pl-4 text-ink-muted">{b.top_paths[0]?.path ?? '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <p className="mt-2 text-[12px] text-ink-secondary">No AI crawler requests in this log.</p>
      )}
      {s.suspicious_ips ? <p className="mt-1 text-[11px] text-status-degraded">{s.suspicious_ips} IP(s) claimed three or more different crawler names; some traffic may be spoofed.</p> : null}
    </div>
  );
}

function CrawlerSection({ projectId }: { projectId: string }) {
  const logs = useCrawlerLogs(projectId);
  const upload = useUploadCrawlerLog(projectId);
  const remove = useDeleteCrawlerLog(projectId);
  const input = useRef<HTMLInputElement>(null);
  return (
    <section aria-label="AI crawlers" className="space-y-3">
      <div className="flex items-center justify-between">
        <h2 className="text-[15px] font-semibold text-ink-primary">AI crawler activity</h2>
        <input
          ref={input}
          type="file"
          accept=".log,.txt,.json,.jsonl,.gz"
          className="hidden"
          aria-label="Access log file"
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f) upload.mutate(f);
            e.target.value = '';
          }}
        />
        <button
          type="button"
          disabled={upload.isPending}
          onClick={() => input.current?.click()}
          className="inline-flex items-center gap-1.5 rounded-control bg-accent px-3 py-1.5 text-[12px] font-medium text-white hover:bg-accent-hover disabled:opacity-50"
        >
          <Upload className="h-3.5 w-3.5" /> {upload.isPending ? 'Analysing…' : 'Upload access log'}
        </button>
      </div>
      <p className="text-[12px] text-ink-muted">
        Nginx/Apache combined logs or Cloudflare/CloudFront JSON lines, plain or .gz, up to 25 MB. Only totals are kept — no IP addresses or raw lines. {logs.data?.identity_note}
      </p>
      {upload.error ? <ErrorState error={upload.error} /> : null}
      {upload.data?.duplicate ? <p className="text-[12px] text-ink-muted">That file was already uploaded.</p> : null}
      {logs.isLoading ? <LoadingSkeleton rows={2} /> : null}
      {logs.data && logs.data.uploads.length === 0 ? <p className="border-dashed bg-elevated rounded-card border border-line-subtle p-4 text-[13px] text-ink-secondary">{logs.data.reason}</p> : null}
      {logs.data?.uploads.map((u) => (
        <UploadSummary key={u.upload_id} upload={u} onDelete={() => remove.mutate(u.upload_id)} />
      ))}
    </section>
  );
}

export function GeoPagesPage() {
  const navigate = useNavigate();
  const { project, isLoading } = useActiveProject();
  const pages = useGeoPages(project?.project_id);
  if (isLoading) return <LoadingSkeleton rows={5} />;
  if (!project) return <EmptyState title="No project yet" description="Create a project first." actionLabel="Create project" onAction={() => navigate('/projects?new=1')} />;
  return (
    <div className="space-y-6">
      <PageHeader title="Pages, Passages & Crawlers" description={`Which pages of ${project.primary_domain} AI engines cite, how citable their passages are, and which AI crawlers visit.`} />
      <section aria-label="Pages">
        {pages.isLoading ? <LoadingSkeleton rows={4} /> : pages.error ? <ErrorState error={pages.error} /> : pages.data ? <PagesTable data={pages.data} /> : null}
      </section>
      <CrawlerSection projectId={project.project_id} />
    </div>
  );
}

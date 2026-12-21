import { useEffect, useState } from 'react';
import { Link, useNavigate } from '@/lib/projectRouting';
import { CheckCircle2, MinusCircle, XCircle } from 'lucide-react';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { MeasurementBadge, actionLink } from '@/components/measurement/MetricCard';
import { cn } from '@/lib/cn';
import { useActiveProject } from '@/stores/projectStore';
import type { MeasurementStatus, MetricAction } from '@/components/measurement/types';
import { useSetYoutubeChannel, useYoutubeAiCitations, useYoutubeAudit, useYoutubeChannel, useYoutubeKeyword } from '@/features/projects/api';

const num = (v: number | null | undefined) => (v === null || v === undefined ? '—' : v.toLocaleString());

function Blocked({ status, reason, action }: { status: string; reason: string | null; action?: MetricAction | null }) {
  const link = actionLink(action ?? null);
  return (
    <div className="border-dashed bg-elevated rounded-card border border-line-subtle p-4">
      <MeasurementBadge status={status as MeasurementStatus} />
      <p className="mt-1 text-[13px] text-ink-secondary">{reason}</p>
      {link ? <Link to={link.to} className="text-[12px] text-accent">{link.label} →</Link> : null}
    </div>
  );
}

function ChannelSetting({ projectId }: { projectId: string }) {
  const q = useYoutubeChannel(projectId);
  const save = useSetYoutubeChannel(projectId);
  const [value, setValue] = useState('');
  useEffect(() => setValue(q.data?.channel ?? ''), [q.data?.channel]);
  return (
    <form className="flex flex-wrap items-center gap-2 text-[12px]" onSubmit={(e) => { e.preventDefault(); save.mutate(value.trim() || null); }}>
      <label htmlFor="yt-channel" className="text-ink-secondary">Your channel</label>
      <input id="yt-channel" value={value} onChange={(e) => setValue(e.target.value)} placeholder="https://youtube.com/@yourbrand or @handle" className="w-72 rounded-control border border-line-subtle bg-surface px-2 py-1" />
      <button type="submit" disabled={save.isPending} className="rounded-control border border-line-subtle px-2 py-1 hover:bg-elevated">Save</button>
      {save.error ? <ErrorState error={save.error} /> : null}
      {save.isSuccess ? <span className="text-status-ok">Saved</span> : null}
    </form>
  );
}

function KeywordTab({ projectId }: { projectId: string }) {
  const [kw, setKw] = useState('');
  const run = useYoutubeKeyword(projectId);
  const d = run.data;
  return (
    <div className="space-y-3">
      <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); if (kw.trim()) run.mutate({ keyword: kw.trim() }); }}>
        <input value={kw} onChange={(e) => setKw(e.target.value)} placeholder="Search YouTube for a keyword" aria-label="YouTube keyword" className="flex-1 rounded-control border border-line-subtle bg-surface px-3 py-1.5 text-[13px]" />
        <button type="submit" disabled={run.isPending} className="rounded-control bg-accent px-4 text-[13px] font-medium text-white hover:bg-accent-hover disabled:opacity-50">{run.isPending ? 'Searching…' : 'Analyse'}</button>
      </form>
      {run.error ? <ErrorState error={run.error} /> : null}
      {d && d.status !== 'OBSERVED' ? <Blocked status={d.status} reason={d.reason} action={d.action} /> : null}
      {d?.status === 'OBSERVED' && d.summary ? (
        <>
          <div className="grid gap-3 sm:grid-cols-4">
            {[
              ['Your best position', d.summary.channel_configured ? (d.summary.your_best_position ?? 'not in top 20') : 'set your channel'],
              ['Median views (top 20)', num(d.summary.median_views)],
              ['Top 10 with keyword in title', d.summary.top10_keyword_in_title_rate === null ? '—' : `${d.summary.top10_keyword_in_title_rate}%`],
              ['Shorts in top 10', d.summary.shorts_in_top10],
            ].map(([label, value]) => (
              <div key={String(label)} className="rounded-card border border-line-subtle bg-surface p-3"><div className="text-[11px] text-ink-muted">{label}</div><div className="mt-0.5 text-[18px] font-semibold text-ink-primary">{value}</div></div>
            ))}
          </div>
          <div className="overflow-x-auto rounded-card border border-line-subtle bg-surface">
            <table className="w-full text-[12px]">
              <thead className="text-left text-[12px] text-ink-muted"><tr><th className="px-3 py-2 font-medium">#</th><th className="px-3 py-2 font-medium">Video</th><th className="px-3 py-2 font-medium">Channel</th><th className="px-3 py-2 text-right font-medium">Views</th><th className="px-3 py-2 font-medium">Published</th></tr></thead>
              <tbody>
                {d.videos.map((v) => (
                  <tr key={v.video_id ?? v.url} className={cn('border-t border-line-subtle', v.is_you && 'bg-status-ok/10')}>
                    <td className="px-3 py-1.5">{v.position}</td>
                    <td className="px-3 py-1.5"><a href={v.url ?? '#'} target="_blank" rel="noreferrer noopener" className="text-ink-primary hover:text-accent">{v.title}</a>{v.is_short ? <span className="ml-1 text-[10px] text-ink-muted">short</span> : null}</td>
                    <td className="px-3 py-1.5">{v.channel_name}{v.is_you ? <span className="ml-1 text-status-ok">(you)</span> : null}</td>
                    <td className="px-3 py-1.5 text-right">{num(v.views)}</td>
                    <td className="px-3 py-1.5 text-ink-muted">{v.published ? String(v.published).slice(0, 10) : '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="text-[11px] text-ink-muted">{d.source}.</p>
        </>
      ) : null}
    </div>
  );
}

function AuditTab({ projectId }: { projectId: string }) {
  const [video, setVideo] = useState('');
  const [kw, setKw] = useState('');
  const run = useYoutubeAudit(projectId);
  const d = run.data;
  const icon = { pass: <CheckCircle2 className="h-4 w-4 text-status-ok" />, fail: <XCircle className="h-4 w-4 text-status-failed" />, not_applicable: <MinusCircle className="h-4 w-4 text-ink-muted" /> };
  return (
    <div className="space-y-3">
      <form className="flex flex-wrap gap-2 text-[13px]" onSubmit={(e) => { e.preventDefault(); if (video.trim()) run.mutate({ video: video.trim(), target_keyword: kw.trim() || undefined }); }}>
        <input value={video} onChange={(e) => setVideo(e.target.value)} placeholder="YouTube video URL or ID" aria-label="Video" className="min-w-[260px] flex-1 rounded-control border border-line-subtle bg-surface px-3 py-1.5" />
        <input value={kw} onChange={(e) => setKw(e.target.value)} placeholder="Target keyword (optional)" aria-label="Target keyword" className="w-56 rounded-control border border-line-subtle bg-surface px-3 py-1.5" />
        <button type="submit" disabled={run.isPending} className="rounded-control bg-accent px-4 font-medium text-white hover:bg-accent-hover disabled:opacity-50">{run.isPending ? 'Auditing…' : 'Audit video'}</button>
      </form>
      {run.error ? <ErrorState error={run.error} /> : null}
      {d && d.status !== 'OBSERVED' ? <Blocked status={d.status} reason={d.reason} action={d.action} /> : null}
      {d?.status === 'OBSERVED' && d.video ? (
        <div className="grid gap-4 lg:grid-cols-[320px_1fr]">
          <div className="rounded-card border border-line-subtle bg-surface p-3 text-[12px]">
            <a href={d.video.url} target="_blank" rel="noreferrer noopener" className="text-[13px] font-semibold text-ink-primary hover:text-accent">{d.video.title}</a>
            <p className="text-ink-muted">{d.video.channel_name}</p>
            <div className="mt-2 text-[28px] font-semibold text-ink-primary">{d.score ?? '—'}<span className="text-[13px] text-ink-muted">/100</span></div>
            <p className="text-ink-muted">{num(d.video.views)} views · {num(d.video.likes)} likes · {num(d.video.comments)} comments · {d.video.engagement_rate ?? '—'}% engagement</p>
            <p className="mt-1 text-ink-muted">Tags: {d.video.tags.join(', ') || 'none'}</p>
          </div>
          <ul className="space-y-1.5 rounded-card border border-line-subtle bg-surface p-3 text-[12px]">
            {d.checks.map((c) => (
              <li key={c.rule} className="flex items-start gap-2">{icon[c.status]}<span className="text-ink-secondary">{c.detail}</span></li>
            ))}
            <li className="pt-1 text-[11px] text-ink-muted">{d.score_method}</li>
          </ul>
        </div>
      ) : null}
    </div>
  );
}

const clock = (secs: number) => {
  const h = Math.floor(secs / 3600);
  const m = Math.floor((secs % 3600) / 60);
  const s = String(secs % 60).padStart(2, '0');
  return h ? `${h}:${String(m).padStart(2, '0')}:${s}` : `${m}:${s}`;
};

function AiCitationsCard({ projectId }: { projectId: string }) {
  const q = useYoutubeAiCitations(projectId);
  return (
    <section aria-label="Videos cited in AI answers" className="rounded-card border border-line-subtle bg-surface p-4 text-[13px]">
      <h2 className="text-[14px] font-semibold text-ink-primary">Videos cited in AI answers (last 90 days)</h2>
      <p className="mt-0.5 text-[12px] text-ink-muted">YouTube links that AI engines gave in your tracked prompts, and the moment in the video they pointed to.</p>
      {q.isLoading ? <LoadingSkeleton rows={2} /> : q.error ? <ErrorState error={q.error} /> : !q.data?.videos.length ? (
        <p className="mt-2 text-[12px] text-ink-secondary">
          No AI answer cited a YouTube video yet. Citations come from your AI visibility prompt runs. <Link to="/ai-visibility" className="text-accent">Open AI visibility →</Link>
        </p>
      ) : (
        <table className="mt-2 w-full text-[12px]">
          <thead className="text-left text-ink-muted"><tr><th className="py-1 font-medium">Video</th><th className="font-medium">Citations</th><th className="font-medium">Engines</th><th className="font-medium">Moments cited</th><th className="font-medium">Last cited</th></tr></thead>
          <tbody>
            {q.data.videos.map((v) => {
              const moments = [...v.timestamps_seconds.map(clock), ...v.inline_timestamps];
              return (
                <tr key={v.video_id} className="border-t border-line-subtle">
                  <td className="py-1.5"><a href={v.url} target="_blank" rel="noreferrer" className="text-accent">{v.title || v.video_id}</a></td>
                  <td>{v.citations}</td>
                  <td>{v.engines.join(', ') || '—'}</td>
                  <td>{moments.length ? [...new Set(moments)].join(', ') : 'whole video'}</td>
                  <td>{new Date(v.last_cited).toLocaleDateString()}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </section>
  );
}

export function YoutubePage() {
  const navigate = useNavigate();
  const { project, isLoading } = useActiveProject();
  const [tab, setTab] = useState<'keyword' | 'audit'>('keyword');
  if (isLoading) return <LoadingSkeleton rows={4} />;
  if (!project) return <EmptyState title="No project yet" description="Create a project to analyse YouTube." actionLabel="Create project" onAction={() => navigate('/projects?new=1')} />;
  return (
    <div className="space-y-4">
      <PageHeader title="YouTube SEO" description="What ranks on YouTube for a keyword, where your channel stands, and a checklist audit of any video." />
      <ChannelSetting projectId={project.project_id} />
      <div role="tablist" className="flex gap-1 border-b border-line-subtle text-[13px]">
        {([['keyword', 'Keyword results'], ['audit', 'Video audit']] as const).map(([id, label]) => (
          <button key={id} type="button" role="tab" aria-selected={tab === id} onClick={() => setTab(id)} className={cn('-mb-px border-b-2 px-3 py-1.5', tab === id ? 'border-accent text-ink-primary' : 'border-transparent text-ink-muted')}>{label}</button>
        ))}
      </div>
      {tab === 'keyword' ? <KeywordTab projectId={project.project_id} /> : <AuditTab projectId={project.project_id} />}
      <AiCitationsCard projectId={project.project_id} />
    </div>
  );
}

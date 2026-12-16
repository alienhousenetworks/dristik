import { useState } from 'react';
import { Link, useNavigate } from '@/lib/projectRouting';
import { CheckCircle2, Undo2, XCircle } from 'lucide-react';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { relativeTime } from '@/components/measurement/types';
import { ApiError } from '@/api/client';
import { cn } from '@/lib/cn';
import { useActiveProject } from '@/stores/projectStore';
import { useGbpAction, useGbpChanges, useGbpLocations, type GbpChange, type GbpKind } from '@/features/projects/api';

const STATUS_TONE: Record<GbpChange['status'], string> = {
  draft: 'text-ink-muted', submitted: 'text-status-degraded', approved: 'text-accent', published: 'text-status-ok',
  rejected: 'text-status-failed', failed: 'text-status-failed', rolled_back: 'text-ink-secondary',
};
const KIND_LABEL: Record<GbpKind, string> = { post: 'Post', description: 'Business description', review_reply: 'Review reply' };

function summary(c: GbpChange): string {
  const p = c.payload as Record<string, string>;
  return p.summary ?? p.description ?? p.comment ?? '';
}

function NewChange({ projectId, locations }: { projectId: string; locations: { location: string; title: string | null }[] }) {
  const [kind, setKind] = useState<GbpKind>('post');
  const [location, setLocation] = useState(locations[0]?.location ?? '');
  const [text, setText] = useState('');
  const [cta, setCta] = useState('');
  const [ctaUrl, setCtaUrl] = useState('');
  const [review, setReview] = useState('');
  const act = useGbpAction(projectId);
  const submit = () => {
    const payload: Record<string, unknown> =
      kind === 'post' ? { summary: text, ...(cta ? { call_to_action: { action_type: cta, url: ctaUrl } } : {}) }
        : kind === 'description' ? { description: text } : { review_name: review, comment: text };
    act.mutate({ kind: 'create', body: { kind, location, payload } }, { onSuccess: () => { setText(''); setReview(''); } });
  };
  const limit = kind === 'post' ? 1500 : kind === 'description' ? 750 : 4096;
  return (
    <div className="space-y-2 rounded-card border border-line-subtle bg-surface p-3 text-[12px]">
      <h3 className="text-[13px] font-semibold text-ink-primary">Draft a change</h3>
      <div className="flex flex-wrap gap-2">
        <select aria-label="Change type" value={kind} onChange={(e) => setKind(e.target.value as GbpKind)} className="rounded-control border border-line-subtle bg-surface px-2 py-1">
          {(Object.keys(KIND_LABEL) as GbpKind[]).map((k) => <option key={k} value={k}>{KIND_LABEL[k]}</option>)}
        </select>
        <select aria-label="Location" value={location} onChange={(e) => setLocation(e.target.value)} className="rounded-control border border-line-subtle bg-surface px-2 py-1">
          {locations.map((l) => <option key={l.location} value={l.location}>{l.title ?? l.location}</option>)}
        </select>
      </div>
      {kind === 'review_reply' ? <input value={review} onChange={(e) => setReview(e.target.value)} placeholder={`${location}/reviews/REVIEW_ID`} aria-label="Review" className="w-full rounded-control border border-line-subtle bg-surface px-2 py-1" /> : null}
      <textarea value={text} onChange={(e) => setText(e.target.value)} rows={4} maxLength={limit} aria-label="Text" placeholder={kind === 'post' ? 'What is new?' : kind === 'description' ? 'Describe the business (no URLs)' : 'Your reply'} className="w-full rounded-control border border-line-subtle bg-surface px-2 py-1" />
      <div className="text-right text-[11px] text-ink-muted">{text.length}/{limit}</div>
      {kind === 'post' ? (
        <div className="flex flex-wrap gap-2">
          <select aria-label="Button" value={cta} onChange={(e) => setCta(e.target.value)} className="rounded-control border border-line-subtle bg-surface px-2 py-1">
            <option value="">No button</option>{['LEARN_MORE', 'BOOK', 'ORDER', 'SHOP', 'SIGN_UP', 'CALL'].map((c) => <option key={c} value={c}>{c.replace('_', ' ').toLowerCase()}</option>)}
          </select>
          {cta && cta !== 'CALL' ? <input value={ctaUrl} onChange={(e) => setCtaUrl(e.target.value)} placeholder="https://…" aria-label="Button URL" className="flex-1 rounded-control border border-line-subtle bg-surface px-2 py-1" /> : null}
        </div>
      ) : null}
      <button type="button" disabled={!text.trim() || !location || act.isPending} onClick={submit} className="rounded-control bg-accent px-3 py-1.5 font-medium text-white hover:bg-accent-hover disabled:opacity-50">Save draft</button>
      {act.error ? <ErrorState error={act.error} /> : null}
      {act.data?.warnings?.map((w) => <p key={w} className="text-status-degraded">{w}</p>)}
    </div>
  );
}

function textKey(c: GbpChange): 'summary' | 'description' | 'comment' {
  return c.kind === 'post' ? 'summary' : c.kind === 'description' ? 'description' : 'comment';
}

function ChangeRow({ change, projectId }: { change: GbpChange; projectId: string }) {
  const act = useGbpAction(projectId);
  const [editing, setEditing] = useState<string | null>(null);
  const [ack, setAck] = useState(false);
  const [reason, setReason] = useState('');
  const c = change;
  return (
    <li className="rounded-card border border-line-subtle bg-surface p-3 text-[12px]">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="font-medium text-ink-primary">{KIND_LABEL[c.kind]} <span className="font-normal text-ink-muted">· {c.location} · {relativeTime(c.created_at)}</span></span>
        <span className={cn('font-medium capitalize', STATUS_TONE[c.status])}>{c.status.replace('_', ' ')}</span>
      </div>
      {editing !== null ? (
        <div className="mt-1 space-y-1">
          <textarea aria-label="Edit text" className="h-24 w-full rounded-control border border-line-subtle bg-surface p-2" value={editing} onChange={(e) => setEditing(e.target.value)} />
          <div className="flex gap-2">
            <button
              type="button"
              className="rounded-control bg-accent px-2 py-1 font-medium text-white disabled:opacity-50"
              disabled={act.isPending || !editing.trim()}
              onClick={() => act.mutate({ kind: 'edit', id: c.change_id, payload: { ...(c.payload as Record<string, unknown>), [textKey(c)]: editing } }, { onSuccess: () => setEditing(null) })}
            >
              Save
            </button>
            <button type="button" className="px-2 py-1 text-ink-secondary hover:underline" onClick={() => setEditing(null)}>Cancel</button>
          </div>
        </div>
      ) : (
        <p className="mt-1 whitespace-pre-line text-ink-secondary">{summary(c)}</p>
      )}
      {c.rejected_reason ? <p className="mt-1 text-status-failed">Rejected: {c.rejected_reason}</p> : null}
      {c.error ? <p className="mt-1 text-status-failed">{c.error}</p> : null}
      {c.status === 'published' || c.status === 'rolled_back' ? (
        <p className={cn('mt-1 inline-flex items-center gap-1', c.verified ? 'text-status-ok' : 'text-status-degraded')}>
          {c.verified ? <CheckCircle2 className="h-3 w-3" /> : <XCircle className="h-3 w-3" />} {c.verification_detail}
          {c.self_approved ? <span className="ml-2 text-ink-muted">(self-approved)</span> : null}
        </p>
      ) : null}
      <div className="mt-2 flex flex-wrap items-center gap-2">
        {(c.status === 'draft' || c.status === 'rejected') && editing === null ? <button type="button" onClick={() => setEditing(summary(c))} className="rounded-control border border-line-subtle px-2 py-1">Edit</button> : null}
        {c.status === 'draft' ? <button type="button" onClick={() => act.mutate({ kind: 'submit', id: c.change_id })} className="rounded-control border border-line-subtle px-2 py-1">Submit for approval</button> : null}
        {c.status === 'submitted' ? (
          <>
            <label className="flex items-center gap-1 text-ink-muted"><input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} /> I created this change and approve it myself</label>
            <button type="button" onClick={() => act.mutate({ kind: 'approve', id: c.change_id, acknowledge_self_approval: ack })} className="rounded-control bg-accent px-2 py-1 font-medium text-white">Approve</button>
          </>
        ) : null}
        {c.status === 'submitted' || c.status === 'approved' ? (
          <>
            <input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Reason" aria-label="Reject reason" className="w-40 rounded-control border border-line-subtle bg-surface px-2 py-1" />
            <button type="button" onClick={() => act.mutate({ kind: 'reject', id: c.change_id, reason })} className="rounded-control border border-line-subtle px-2 py-1 text-status-failed">Reject</button>
          </>
        ) : null}
        {c.status === 'approved' ? <button type="button" onClick={() => act.mutate({ kind: 'publish', id: c.change_id })} className="rounded-control bg-accent px-2 py-1 font-medium text-white">Publish to Google</button> : null}
        {c.status === 'published' ? <button type="button" onClick={() => act.mutate({ kind: 'rollback', id: c.change_id })} className="inline-flex items-center gap-1 rounded-control border border-line-subtle px-2 py-1"><Undo2 className="h-3 w-3" /> Roll back</button> : null}
      </div>
      {act.error ? <div className="mt-1"><ErrorState error={act.error} /></div> : null}
    </li>
  );
}

export function GbpChangesPage() {
  const navigate = useNavigate();
  const { project, isLoading } = useActiveProject();
  const locs = useGbpLocations(project?.project_id);
  const changes = useGbpChanges(project?.project_id);
  if (isLoading) return <LoadingSkeleton rows={4} />;
  if (!project) return <EmptyState title="No project yet" description="Create a project to manage your Business Profile." actionLabel="Create project" onAction={() => navigate('/projects?new=1')} />;
  const notConnected = locs.error instanceof ApiError && locs.error.status === 409;
  return (
    <div className="space-y-4">
      <PageHeader title="Business Profile changes" description="Draft posts, description edits and review replies; nothing is published to Google until a manager approves it. Every publish is read back and can be rolled back." />
      {locs.isLoading ? <LoadingSkeleton rows={2} /> : null}
      {notConnected ? (
        <div className="border-dashed bg-elevated rounded-card border border-line-subtle p-4 text-[13px] text-ink-secondary">
          Google Business Profile is not connected. <Link to="/integrations" className="text-accent">Connect it in Integrations →</Link>
        </div>
      ) : locs.error ? <ErrorState error={locs.error} /> : null}
      {locs.data ? (locs.data.locations.length ? <NewChange projectId={project.project_id} locations={locs.data.locations} /> : <p className="text-[13px] text-ink-secondary">No locations found in the connected Google account.</p>) : null}
      {changes.isLoading ? <LoadingSkeleton rows={3} /> : null}
      {changes.error ? <ErrorState error={changes.error} /> : null}
      <ul className="space-y-2">{(changes.data?.changes ?? []).map((c) => <ChangeRow key={c.change_id} change={c} projectId={project.project_id} />)}</ul>
      {changes.data && !changes.data.changes.length ? <p className="text-[12px] text-ink-muted">No changes yet.</p> : null}
    </div>
  );
}

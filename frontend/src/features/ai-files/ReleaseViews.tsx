import { useEffect, useMemo, useState } from 'react';
import { relativeTime } from '@/components/measurement/types';
import { ConfirmDialog } from '@/components/states/ConfirmDialog';
import { Card, Empty, Loading, MutationError, Td, Th, Tile, btn, input, link, primary, sel } from '@/features/brand-vault/ui';
import { cn } from '@/lib/cn';
import {
  FILE_NAMES, fileName, useDiff, useFMutation, useMeta, useOverview, useRelease, useReleases, useValidations,
  type Deployment, type ReleaseLight, type Validation,
} from './api';
import type { FViewProps } from './AiFilesPage';
import { DiffBlock, IssueList, ReleaseBadge, StatusText, shortUrl } from './ui';

const DEPLOY_STATUS: Record<string, string> = {
  serving: 'Served by Dristik', serving_from_dristik: 'Live on next fetch', pushed: 'Pushed', pr_opened: 'Pull request opened',
  notified: 'Webhook delivered', awaiting_manual_upload: 'Waiting for manual upload', no_change: 'Already up to date', failed: 'Failed',
};

export function DeploymentLog({ items, targets }: { items: Deployment[]; targets?: Record<string, { label: string }> }) {
  if (!items.length) return <Empty>No deployments yet.</Empty>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full">
        <thead><tr><Th>When</Th><Th>Action</Th><Th>Target</Th><Th>Result</Th><Th>Detail</Th><Th>By</Th></tr></thead>
        <tbody>{items.map((d) => (
          <tr key={d.deploy_id} className="border-t border-line-subtle text-[12px]">
            <Td>{relativeTime(d.created_at)}</Td>
            <Td className="capitalize">{d.action}</Td>
            <Td>{d.target === 'dristik' ? 'Dristik serve endpoint' : targets?.[d.target]?.label ?? d.target}</Td>
            <Td><StatusText status={d.status === 'failed' ? 'fail' : d.status === 'awaiting_manual_upload' ? 'warn' : 'pass'} label={DEPLOY_STATUS[d.status] ?? d.status} /></Td>
            <Td className="max-w-[22rem] text-ink-secondary">
              {typeof d.detail.pr_url === 'string' ? <a className={link} href={d.detail.pr_url} target="_blank" rel="noreferrer">PR #{String(d.detail.pr_number)}</a>
                : String(d.detail.error ?? d.detail.message ?? '')}
            </Td>
            <Td className="text-ink-muted">{d.actor}</Td>
          </tr>
        ))}</tbody>
      </table>
    </div>
  );
}

// ------------------------------------------------------------------------------ overview
export function OverviewView({ pid, goTo }: FViewProps) {
  const o = useOverview(pid);
  const meta = useMeta(pid);
  if (!o.data) return <Loading q={o} />;
  const d = o.data;
  const lv = d.last_validation;
  const next = !d.latest ? { text: 'Generate your first release: Dristik imports your live robots.txt and ranks your crawled pages.', view: 'generator' as const, cta: 'Open the generator' }
    : d.pending_review ? { text: `${d.pending_review} release(s) waiting for review.`, view: 'rollback' as const, cta: 'Review releases' }
      : d.approved_unpublished ? { text: 'An approved release has not been published yet.', view: 'rollback' as const, cta: 'Publish' }
        : d.published && !lv ? { text: 'Deploy the published release, then validate the live files.', view: 'deploy' as const, cta: 'Set up deployment' }
          : lv?.drift ? { text: 'The live files do not match the published release.', view: 'validation' as const, cta: 'See what differs' }
            : null;
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Tile label="Published release" value={d.published ? `v${d.published.version_no}` : 'None'} sub={d.published?.published_at ? relativeTime(d.published.published_at) : undefined} />
        <Tile label="Waiting for review" value={d.pending_review} />
        <Tile label="Last validation" value={lv ? <StatusText status={lv.status} /> : 'Never'} sub={lv ? relativeTime(lv.created_at) : undefined} />
        <Tile label="Live files match" value={!lv ? '—' : lv.drift ? <StatusText status="fail" label="No (drift)" /> : <StatusText status="pass" label="Yes" />}
          sub={d.settings.last_success_at ? `Last success ${relativeTime(d.settings.last_success_at)}` : undefined} />
      </div>
      {next && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-card border border-accent/30 bg-accent/5 p-3 text-[12px]">
          <span>{next.text}</span>
          <button type="button" className={primary} onClick={() => goTo(next.view)}>{next.cta}</button>
        </div>
      )}
      <Card title="Live files" actions={<button type="button" className={btn} onClick={() => goTo('validation')}>Validation history</button>}>
        {!d.live_files ? <Empty>Not validated yet. Run Validate live files after deploying.</Empty> : (
          <table className="w-full">
            <thead><tr><Th>File</Th><Th>Managed</Th><Th>HTTP</Th><Th>Live release</Th></tr></thead>
            <tbody>{Object.entries(d.live_files).map(([k, f]) => (
              <tr key={k} className="border-t border-line-subtle text-[12px]">
                <Td><a className={link} href={f.url} target="_blank" rel="noreferrer">{fileName(k)}</a></Td>
                <Td>{f.managed ? 'Yes' : 'No'}</Td>
                <Td>{f.status ?? 'unreachable'}</Td>
                <Td>{f.detected ? `v${f.detected.version_no}` : f.status === 200 ? 'Not from Dristik' : '—'}</Td>
              </tr>
            ))}</tbody>
          </table>
        )}
      </Card>
      <Card title="Recent deployments"><DeploymentLog items={d.deployments} targets={meta.data?.targets} /></Card>
      <p className="text-[11px] text-ink-muted">robots.txt is advisory: it declares policy, it does not enforce it. No major AI engine has committed to reading llms.txt, so publishing it does not guarantee indexing or citation.</p>
    </div>
  );
}

// ------------------------------------------------------------------------------ releases, review, publish, rollback
function ReleaseDetail({ pid, id, goTo }: { pid: string; id: string; goTo: FViewProps['goTo'] }) {
  const r = useRelease(pid, id);
  const [note, setNote] = useState('');
  const [ack, setAck] = useState(false);
  const approve = useFMutation<{ note: string; acknowledge_conflicts: boolean }>(pid, 'post', () => `/releases/${id}/approve`);
  const reject = useFMutation<{ note: string }>(pid, 'post', () => `/releases/${id}/reject`);
  const publish = useFMutation<Record<string, never>>(pid, 'post', () => `/releases/${id}/publish`, () => ({}));
  const [confirm, setConfirm] = useState(false);
  if (!r.data) return <Loading q={r} />;
  const rel = r.data;
  const c = rel.checks;
  return (
    <div className="space-y-3">
      <div className="grid gap-3 md:grid-cols-3">
        <Tile label="Pages in llms.txt" value={rel.selection.included} sub={`${rel.selection.excluded} left out`} />
        <Tile label="Policy conflicts" value={c.conflicts.length} sub={`${c.conflicts.filter((x) => x.severity === 'error').length} blocking`} />
        <Tile label="llms-full.txt pages" value={c.llms_full_stats?.pages ?? '—'} />
      </div>
      {c.blocking.length > 0 && <div role="alert" className="rounded-control border border-severity-critical/40 bg-severity-critical/5 p-2 text-[12px] text-severity-critical">{c.blocking.join(' ')}</div>}
      <div className="grid gap-3 md:grid-cols-2">
        <div><h3 className="mb-1 text-[12px] font-semibold">robots.txt syntax</h3><IssueList items={c.robots?.issues ?? []} /></div>
        <div><h3 className="mb-1 text-[12px] font-semibold">Crawler policy</h3><IssueList items={c.conflicts} /></div>
        <div><h3 className="mb-1 text-[12px] font-semibold">llms.txt</h3><IssueList items={c.llms?.issues ?? []} /></div>
        <div><h3 className="mb-1 text-[12px] font-semibold">Sources</h3>
          <p className="text-[12px] text-ink-secondary">
            {rel.source.crawled_pages} crawled page(s), {rel.source.sitemap_urls} sitemap URL(s); header from {rel.source.header_source === 'approved_brand_profile' ? `approved brand profile v${rel.source.brand_profile_version}` : 'the homepage (no approved brand profile)'}.
          </p>
          <ul className="mt-1 text-[11px] text-ink-muted">{Object.entries(rel.source.signals).map(([k, v]) => <li key={k}>{k}: {v}</li>)}</ul>
        </div>
      </div>
      <div className="flex flex-wrap gap-2">
        <button type="button" className={btn} onClick={() => goTo('preview', id)}>Preview files</button>
        <button type="button" className={btn} onClick={() => goTo('generator', id)}>Review page selection</button>
      </div>
      {rel.status === 'draft' && (
        <div className="space-y-2 rounded-control border border-line-subtle p-3">
          <label className="block text-[12px]">Review note<input className={input} value={note} onChange={(e) => setNote(e.target.value)} /></label>
          {c.blocking.length > 0 && (
            <label className="flex items-center gap-2 text-[12px]"><input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} />I understand the blocking issues above and want to approve anyway.</label>
          )}
          <div className="flex gap-2">
            <button type="button" className={primary} disabled={approve.isPending} onClick={() => approve.mutate({ note, acknowledge_conflicts: ack })}>Approve</button>
            <button type="button" className={btn} disabled={reject.isPending} onClick={() => reject.mutate({ note })}>Reject</button>
          </div>
          <MutationError error={approve.error ?? reject.error} />
        </div>
      )}
      {rel.status === 'approved' && (
        <div className="flex items-center gap-2">
          <button type="button" className={primary} onClick={() => setConfirm(true)}>Publish v{rel.version_no}</button>
          <span className="text-[11px] text-ink-muted">Approved by {rel.approved_by} {relativeTime(rel.approved_at)}.</span>
          <MutationError error={publish.error} />
        </div>
      )}
      <ConfirmDialog open={confirm} title={`Publish release v${rel.version_no}?`} confirmLabel="Publish" pending={publish.isPending}
        description="Pull targets (Worker, WordPress, your server) serve it within five minutes; push targets get a pull request, KV write or webhook now."
        onCancel={() => setConfirm(false)} onConfirm={() => publish.mutate({}, { onSettled: () => setConfirm(false) })} />
    </div>
  );
}

export function RollbackView({ pid, focus, goTo }: FViewProps) {
  const rs = useReleases(pid);
  const [open, setOpen] = useState<string | null>(focus);
  const [target, setTarget] = useState<ReleaseLight | null>(null);
  const rollback = useFMutation<{ id: string }>(pid, 'post', (b) => `/releases/${b.id}/rollback`, () => ({}));
  useEffect(() => { if (focus) setOpen(focus); }, [focus]);
  // Open the release that needs attention when nothing is chosen.
  useEffect(() => {
    if (!open && rs.data) setOpen(rs.data.releases.find((r) => r.status === 'draft' || r.status === 'approved')?.release_id ?? null);
  }, [rs.data]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!rs.data) return <Loading q={rs} />;
  const list = rs.data.releases;
  const current = rs.data.published_release_id;
  return (
    <div className="space-y-4">
      <Card title="Releases" actions={<button type="button" className={primary} onClick={() => goTo('generator')}>New release</button>}>
        {!list.length ? <Empty>No releases yet.</Empty> : (
          <table className="w-full">
            <thead><tr><Th>Version</Th><Th>Status</Th><Th>Files</Th><Th>Checks</Th><Th>Created</Th><Th>Published</Th><Th /></tr></thead>
            <tbody>{list.map((r) => (
              <tr key={r.release_id} className={cn('border-t border-line-subtle text-[12px]', open === r.release_id && 'bg-elevated/50')}>
                <Td><button type="button" className={link} onClick={() => setOpen(open === r.release_id ? null : r.release_id)}>v{r.version_no}</button>
                  {r.release_id === current && <span className="ml-1 text-[10px] font-semibold text-status-ok">LIVE</span>}</Td>
                <Td><ReleaseBadge status={r.status} /></Td>
                <Td className="text-ink-secondary">{Object.entries(FILE_NAMES).filter(([k]) => r.hashes[k]).map(([, n]) => n).join(', ')}</Td>
                <Td>{r.checks.blocking.length ? <StatusText status="fail" label={`${r.checks.blocking.length} blocking`} />
                  : r.checks.conflicts.some((c) => c.severity === 'warning') ? <StatusText status="warn" label={`${r.checks.conflicts.length} finding(s)`} /> : <StatusText status="pass" label="Clean" />}</Td>
                <Td className="text-ink-secondary">{relativeTime(r.created_at)} · {r.created_by}{r.note ? ` · ${r.note}` : ''}</Td>
                <Td className="text-ink-secondary">{r.published_at ? relativeTime(r.published_at) : '—'}</Td>
                <Td>
                  {r.published_at && r.release_id !== current && <button type="button" className={btn} onClick={() => setTarget(r)}>Roll back to v{r.version_no}</button>}
                </Td>
              </tr>
            ))}</tbody>
          </table>
        )}
        <MutationError error={rollback.error} />
      </Card>
      {open && <Card title="Release review"><ReleaseDetail pid={pid} id={open} goTo={goTo} /></Card>}
      <ConfirmDialog open={Boolean(target)} title={`Roll back to v${target?.version_no}?`} confirmLabel="Roll back" destructive pending={rollback.isPending}
        description="The older release becomes the published one. Pull targets follow within five minutes; push targets get it again (new pull request, KV write or webhook)."
        onCancel={() => setTarget(null)} onConfirm={() => target && rollback.mutate({ id: target.release_id }, { onSettled: () => setTarget(null) })} />
    </div>
  );
}

// ------------------------------------------------------------------------------ validation history
function ValidationDetail({ v }: { v: Validation }) {
  return (
    <div className="space-y-3">
      <table className="w-full">
        <thead><tr><Th>File</Th><Th>HTTP</Th><Th>Type</Th><Th>Size</Th><Th>Live release</Th><Th>Expected</Th></tr></thead>
        <tbody>{Object.values(v.results.files).map((f) => (
          <tr key={f.file} className="border-t border-line-subtle text-[12px]">
            <Td><a className={link} href={f.url} target="_blank" rel="noreferrer">{f.file}</a>{!f.managed && <span className="ml-1 text-[10px] text-ink-muted">not managed</span>}</Td>
            <Td>{f.status ?? f.error ?? '—'}</Td><Td className="text-ink-secondary">{f.content_type || '—'}</Td><Td>{f.bytes ? `${f.bytes} B` : '—'}</Td>
            <Td>{f.detected ? `v${f.detected.version_no}` : f.status === 200 ? 'Not from Dristik' : '—'}</Td>
            <Td>{f.expected ? `v${f.expected.version_no}` : '—'}</Td>
          </tr>
        ))}</tbody>
      </table>
      <ul className="space-y-1">
        {v.results.checks.map((c, i) => (
          <li key={i} className="text-[12px]">
            <div className="flex flex-wrap items-center gap-2"><StatusText status={c.status} /><span className="font-medium">{c.label}</span><span className="text-ink-secondary">{c.detail}</span></div>
            {Array.isArray(c.data) && c.data.length > 0 && ['llms_links', 'llms_redirects', 'llms_canonicals', 'llms_noindex', 'sitemap_consistency', 'policy_conflicts'].includes(c.code) && (
              <ul className="ml-6 mt-0.5 list-disc text-[11px] text-ink-muted">
                {(c.data as (string | { url?: string; message?: string; status?: number | null; canonical?: string | null; final_url?: string | null })[]).slice(0, 10).map((x, n) => (
                  <li key={n}>{typeof x === 'string' ? shortUrl(x) : x.message ?? `${shortUrl(x.url ?? '')}${x.status ? ` (HTTP ${x.status})` : ''}${x.canonical ? ` → canonical ${shortUrl(x.canonical)}` : ''}${x.final_url ? ` → ${shortUrl(x.final_url)}` : ''}`}</li>
                ))}
              </ul>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

export function ValidationView({ pid }: FViewProps) {
  const vs = useValidations(pid);
  const run = useFMutation<Record<string, never>, Validation>(pid, 'post', () => '/validate', () => ({}));
  const [open, setOpen] = useState<string | null>(null);
  if (!vs.data) return <Loading q={vs} />;
  const list = vs.data.validations;
  const shown = open ?? list[0]?.validation_id ?? null;
  return (
    <div className="space-y-4">
      <Card title="Validation history" actions={<button type="button" className={primary} disabled={run.isPending} onClick={() => run.mutate({}, { onSuccess: (v) => setOpen(v.validation_id) })}>{run.isPending ? 'Validating…' : 'Validate live files'}</button>}>
        <p className="mb-2 text-[11px] text-ink-muted">Checks reachability, HTTP status, content type, syntax, which release is live, broken and redirected links, canonical URLs, sitemap consistency and crawler-policy conflicts. Projects with a published release are re-validated automatically.</p>
        <MutationError error={run.error} />
        {!list.length ? <Empty>No validations yet.</Empty> : (
          <table className="w-full">
            <thead><tr><Th>When</Th><Th>Result</Th><Th>Live matches published</Th><Th>Live release</Th><Th>Trigger</Th></tr></thead>
            <tbody>{list.map((v) => (
              <tr key={v.validation_id} className={cn('cursor-pointer border-t border-line-subtle text-[12px]', shown === v.validation_id && 'bg-elevated/50')} onClick={() => setOpen(v.validation_id)}>
                <Td><button type="button" className={link}>{relativeTime(v.created_at)}</button></Td>
                <Td><StatusText status={v.status} /></Td>
                <Td>{v.expected_release_id ? (v.drift ? <StatusText status="fail" label="No" /> : <StatusText status="pass" label="Yes" />) : 'Nothing published'}</Td>
                <Td>{v.detected_release_id ? v.detected_release_id.slice(-6) : '—'}</Td>
                <Td className="capitalize text-ink-secondary">{v.trigger}</Td>
              </tr>
            ))}</tbody>
          </table>
        )}
      </Card>
      {shown && list.find((v) => v.validation_id === shown) && <Card title="Details"><ValidationDetail v={list.find((v) => v.validation_id === shown)!} /></Card>}
    </div>
  );
}

// ------------------------------------------------------------------------------ diff
export function DiffView({ pid }: FViewProps) {
  const rs = useReleases(pid);
  const [a, setA] = useState<string | null>(null);
  const [b, setB] = useState<string | null>(null);
  const list = useMemo(() => rs.data?.releases ?? [], [rs.data]);
  useEffect(() => {
    if (list.length >= 2 && !a && !b) { setA(list[1]!.release_id); setB(list[0]!.release_id); }
  }, [list, a, b]);
  const d = useDiff(pid, a, b);
  if (!rs.data) return <Loading q={rs} />;
  if (list.length < 2) return <Card><Empty>Two releases are needed to compare.</Empty></Card>;
  const pick = (v: string | null, set: (x: string) => void, label: string) => (
    <label className="text-[12px]">{label}{' '}
      <select className={sel} value={v ?? ''} onChange={(e) => set(e.target.value)}>
        {list.map((r) => <option key={r.release_id} value={r.release_id}>v{r.version_no} ({r.status})</option>)}
      </select>
    </label>
  );
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">{pick(a, setA, 'From')}{pick(b, setB, 'To')}</div>
      {a === b ? <Empty>Pick two different releases.</Empty> : !d.data ? <Loading q={d} /> : (
        <>
          <Card title="Crawler policy changes">
            {!d.data.policy_changes.length ? <Empty>No crawler changed policy.</Empty> : (
              <ul className="text-[12px]">{d.data.policy_changes.map((c) => <li key={c.token}><b>{c.token}</b>: {c.from} → {c.to}</li>)}</ul>
            )}
          </Card>
          <Card title="Pages in llms.txt">
            <p className="text-[12px]">Added: {d.data.pages_added.length ? d.data.pages_added.join(', ') : 'none'}</p>
            <p className="text-[12px]">Removed: {d.data.pages_removed.length ? d.data.pages_removed.join(', ') : 'none'}</p>
          </Card>
          {Object.entries(d.data.files).map(([name, f]) => (
            <Card key={name} title={`${name}: +${f.added} −${f.removed}`}><DiffBlock diff={f.diff} /></Card>
          ))}
        </>
      )}
    </div>
  );
}

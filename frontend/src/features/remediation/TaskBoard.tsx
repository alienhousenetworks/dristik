import { useMemo, useState, type FormEvent, type ReactNode } from 'react';
import { useMutation, useQueries, useQuery, useQueryClient } from '@tanstack/react-query';
import * as Dialog from '@radix-ui/react-dialog';
import { ExternalLink, X } from 'lucide-react';
import { api } from '@/api/client';
import { cn } from '@/lib/cn';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import {
  PILLAR_LABEL,
  STAGES,
  domainVariants,
  fromCro,
  fromGeo,
  fromPatch,
  fromSeo,
  groupByStage,
  type BoardTask,
  type CroTaskRaw,
  type GeoTaskRaw,
  type PatchRaw,
  type Pillar,
  type SeoTaskRaw,
} from './taskBoardModel';

const KEY = 'task-board';
const MAX_AUDITS = 10;

interface SourceState {
  pillar: Pillar;
  count: number;
  note: string | null;
  loading: boolean;
  error: unknown;
}

/** Loads fix work from all four backends for one audit and its domain. */
function useBoardTasks(auditId: string | null, domain: string | null, patches: PatchRaw[]) {
  const variants = domainVariants(domain);

  const croAudits = useQueries({
    queries: variants.map((d) => ({
      queryKey: [KEY, 'cro-audits', d],
      queryFn: () => api.get<{ items?: { audit_id: string }[] }>('/cro/audits', { domain: d, limit: MAX_AUDITS }),
      retry: false,
    })),
  });
  const geoAudits = useQueries({
    queries: variants.map((d) => ({
      queryKey: [KEY, 'geo-audits', d],
      queryFn: () => api.get<{ audits?: { audit_id: string }[] }>('/geo/audits', { domain: d, limit: MAX_AUDITS }),
      retry: false,
    })),
  });
  const croIds = [...new Set(croAudits.flatMap((q) => (q.data?.items ?? []).map((a) => a.audit_id)))].slice(0, MAX_AUDITS);
  const geoIds = [...new Set(geoAudits.flatMap((q) => (q.data?.audits ?? []).map((a) => a.audit_id)))].slice(0, MAX_AUDITS);

  const croTasks = useQueries({
    queries: croIds.map((id) => ({
      queryKey: [KEY, 'cro-tasks', id],
      queryFn: () => api.get<{ items?: CroTaskRaw[] }>('/cro/remediation/tasks', { audit_id: id }),
      retry: false,
    })),
  });
  const geoTasks = useQueries({
    queries: geoIds.map((id) => ({
      queryKey: [KEY, 'geo-tasks', id],
      queryFn: () => api.get<{ tasks?: GeoTaskRaw[] }>('/geo/remediation/tasks', { audit_id: id }),
      retry: false,
    })),
  });
  const seo = useQuery({
    queryKey: [KEY, 'seo-tasks', auditId],
    queryFn: () => api.get<{ tasks?: SeoTaskRaw[] }>(`/seo/audits/${auditId}/tasks`),
    enabled: Boolean(auditId),
    retry: false,
  });

  const tasks = useMemo(() => {
    const out: BoardTask[] = [];
    if (auditId) for (const p of patches) out.push(fromPatch(p, auditId));
    if (auditId) for (const t of seo.data?.tasks ?? []) out.push(fromSeo(t, auditId));
    croTasks.forEach((q, i) => (q.data?.items ?? []).forEach((t) => out.push(fromCro(t, croIds[i]!))));
    geoTasks.forEach((q, i) => (q.data?.tasks ?? []).forEach((t) => out.push(fromGeo(t, geoIds[i]!))));
    const seen = new Set<string>();
    return out.filter((t) => (seen.has(t.key) ? false : (seen.add(t.key), true)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [auditId, patches, seo.data, croTasks.map((q) => q.dataUpdatedAt).join(), geoTasks.map((q) => q.dataUpdatedAt).join()]);

  const count = (p: Pillar) => tasks.filter((t) => t.pillar === p).length;
  const sources: SourceState[] = [
    { pillar: 'site', count: count('site'), note: auditId ? null : 'select an audit', loading: false, error: null },
    {
      pillar: 'seo',
      count: count('seo'),
      note: auditId ? null : 'select an audit',
      loading: seo.isLoading,
      error: seo.error,
    },
    {
      pillar: 'cro',
      count: count('cro'),
      note: !domain ? 'no domain' : croAudits.some((q) => q.isLoading) ? null : croIds.length ? `${croIds.length} CRO audit${croIds.length === 1 ? '' : 's'}` : `no CRO audit for ${domain}`,
      loading: croAudits.some((q) => q.isLoading) || croTasks.some((q) => q.isLoading),
      error: croAudits.find((q) => q.error)?.error ?? croTasks.find((q) => q.error)?.error ?? null,
    },
    {
      pillar: 'geo',
      count: count('geo'),
      note: !domain ? 'no domain' : geoAudits.some((q) => q.isLoading) ? null : geoIds.length ? `${geoIds.length} GEO audit${geoIds.length === 1 ? '' : 's'}` : `no GEO audit for ${domain}`,
      loading: geoAudits.some((q) => q.isLoading) || geoTasks.some((q) => q.isLoading),
      error: geoAudits.find((q) => q.error)?.error ?? geoTasks.find((q) => q.error)?.error ?? null,
    },
  ];
  return { tasks, sources };
}

// ------------------------------------------------------------------ board

export function TaskBoard({
  auditId,
  domain,
  patches,
  onOpenPatch,
}: {
  auditId: string | null;
  domain: string | null;
  patches: PatchRaw[];
  onOpenPatch: (patchId: string) => void;
}) {
  const { tasks, sources } = useBoardTasks(auditId, domain, patches);
  const [pillar, setPillar] = useState<Pillar | 'all'>('all');
  const [query, setQuery] = useState('');
  const [openKey, setOpenKey] = useState<string | null>(null);

  const visible = tasks.filter(
    (t) =>
      (pillar === 'all' || t.pillar === pillar) &&
      (!query || `${t.title} ${t.owner ?? ''} ${t.urls.join(' ')}`.toLowerCase().includes(query.toLowerCase())),
  );
  const columns = groupByStage(visible);
  const open = tasks.find((t) => t.key === openKey) ?? null;
  const loading = sources.some((s) => s.loading);

  if (!auditId && !domain) {
    return <EmptyState title="Select an audit" description="The board shows the fix work generated for the selected audit and its domain." />;
  }

  return (
    <section aria-label="Task board" className="space-y-3">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-[15px] font-semibold text-ink-primary">Task board</h2>
          <p className="text-[12px] text-ink-secondary">
            Every fix for {domain ?? 'this audit'}, from proposal to independent verification. Deployed is not the same as fixed: a task
            moves to Verified only after a re-check passes.
          </p>
        </div>
        <label className="flex items-center gap-2 text-[12px] text-ink-secondary">
          <span className="sr-only">Search tasks</span>
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search"
            className="w-56 rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 text-[13px] text-ink-primary"
          />
        </label>
      </div>

      <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Filter by source">
        {(['all', 'site', 'seo', 'cro', 'geo'] as const).map((p) => {
          const n = p === 'all' ? tasks.length : tasks.filter((t) => t.pillar === p).length;
          return (
            <button
              key={p}
              type="button"
              aria-pressed={pillar === p}
              onClick={() => setPillar(p)}
              className={cn(
                'rounded-control border px-2.5 py-1 text-[12px] transition-colors',
                pillar === p ? 'border-accent bg-accent-soft text-accent' : 'border-line-subtle text-ink-secondary hover:bg-elevated',
              )}
            >
              {p === 'all' ? 'All' : PILLAR_LABEL[p]} <span className="tabular-nums text-ink-muted">{n}</span>
            </button>
          );
        })}
      </div>

      <p className="text-[12px] text-ink-muted" aria-live="polite">
        {sources
          .map((s) => `${PILLAR_LABEL[s.pillar]}: ${s.loading ? 'loading' : s.error ? 'could not load' : `${s.count}${s.note ? ` (${s.note})` : ''}`}`)
          .join(' · ')}
      </p>
      {sources.filter((s) => s.error).map((s) => (
        <div key={s.pillar}>
          <p className="mb-1 text-[12px] text-ink-secondary">{PILLAR_LABEL[s.pillar]} tasks</p>
          <ErrorState error={s.error} />
        </div>
      ))}

      {loading && tasks.length === 0 ? (
        <LoadingSkeleton rows={3} />
      ) : tasks.length === 0 ? (
        <EmptyState
          title="No fix work yet"
          description="Tasks appear here once an audit for this domain produces fixes. Run an SEO, CRO or GEO audit to generate them."
        />
      ) : (
        <div className="grid grid-flow-col auto-cols-[minmax(240px,1fr)] gap-3 overflow-x-auto pb-2">
          {STAGES.map((stage) => (
            <div key={stage.id} className="flex min-h-[200px] flex-col rounded-card border border-line-subtle bg-surface">
              <div className="border-b border-line-subtle px-3 py-2">
                <div className="flex items-center justify-between text-[13px] font-medium text-ink-primary">
                  <span>{stage.label}</span>
                  <span className="tabular-nums text-ink-muted">{columns[stage.id].length}</span>
                </div>
                <p className="text-[12px] text-ink-muted">{stage.hint}</p>
              </div>
              <ul className="flex-1 space-y-2 p-2">
                {columns[stage.id].map((t) => (
                  <li key={t.key}>
                    <button
                      type="button"
                      onClick={() => setOpenKey(t.key)}
                      className="w-full rounded-control border border-line-subtle bg-canvas p-2.5 text-left transition-colors hover:border-line-strong"
                    >
                      <div className="flex items-center gap-1.5 text-[12px] text-ink-muted">
                        <span className="font-medium text-ink-secondary">{PILLAR_LABEL[t.pillar]}</span>
                        {t.priority ? <span>· {t.priority}</span> : null}
                      </div>
                      <div className="mt-0.5 line-clamp-3 text-[13px] text-ink-primary">{t.title}</div>
                      <div className="mt-1 truncate text-[12px] text-ink-muted">
                        {t.owner ?? 'No owner'}
                        {t.urls[0] ? ` · ${shortUrl(t.urls[0])}` : ''}
                      </div>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      )}

      <TaskSheet task={open} onClose={() => setOpenKey(null)} onOpenPatch={onOpenPatch} />
    </section>
  );
}

function shortUrl(u: string): string {
  try {
    const x = new URL(u);
    return x.pathname === '/' ? x.host : x.pathname;
  } catch {
    return u;
  }
}

// ------------------------------------------------------------------ detail sheet

const BASE: Record<'cro' | 'geo', string> = { cro: '/cro/remediation/tasks', geo: '/geo/remediation/tasks' };

function TaskSheet({ task, onClose, onOpenPatch }: { task: BoardTask | null; onClose: () => void; onOpenPatch: (id: string) => void }) {
  return (
    <Dialog.Root open={Boolean(task)} onOpenChange={(o) => (!o ? onClose() : undefined)}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-black/25" />
        <Dialog.Content
          aria-describedby={undefined}
          className="fixed inset-y-0 right-0 z-50 flex w-full max-w-[640px] flex-col border-l border-line-subtle bg-canvas shadow-drawer sm:rounded-l-drawer"
        >
          {task ? <TaskDetail task={task} onClose={onClose} onOpenPatch={onOpenPatch} /> : null}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

function TaskDetail({ task, onClose, onOpenPatch }: { task: BoardTask; onClose: () => void; onOpenPatch: (id: string) => void }) {
  const stage = STAGES.find((s) => s.id === task.stage)!;
  return (
    <>
      <div className="flex items-start justify-between gap-3 border-b border-line-subtle bg-surface px-4 py-3">
        <div className="min-w-0">
          <p className="text-[12px] text-ink-muted">
            {PILLAR_LABEL[task.pillar]} · {stage.label} · <span className="font-mono">{task.status}</span>
          </p>
          <Dialog.Title className="mt-0.5 text-[15px] font-semibold text-ink-primary">{task.title}</Dialog.Title>
        </div>
        <Dialog.Close asChild>
          <button type="button" aria-label="Close" className="rounded-control p-1 text-ink-muted hover:bg-elevated hover:text-ink-primary">
            <X className="h-4 w-4" />
          </button>
        </Dialog.Close>
      </div>
      <div className="flex-1 space-y-5 overflow-y-auto px-4 py-4 text-[13px]">
        <dl className="grid grid-cols-[120px_1fr] gap-x-3 gap-y-1.5">
          <Field label="Priority">{task.priority ?? '—'}</Field>
          <Field label="Owner">{task.owner ?? 'No owner'}</Field>
          {task.department ? <Field label="Team">{task.department}</Field> : null}
          {task.deploymentRef ? <Field label="Deployment">{task.deploymentRef}</Field> : null}
          {task.findingId ? <Field label="Finding">{task.findingId}</Field> : null}
        </dl>

        {task.change ? <Block title="What to change"><p className="whitespace-pre-wrap text-ink-primary">{task.change}</p></Block> : null}
        {task.instructions ? <Block title="How"><p className="whitespace-pre-wrap text-ink-secondary">{task.instructions}</p></Block> : null}
        {task.urls.length ? (
          <Block title={`Pages (${task.urls.length})`}>
            <ul className="space-y-0.5">
              {task.urls.slice(0, 12).map((u) => (
                <li key={u}>
                  <a href={u} target="_blank" rel="noreferrer noopener" className="inline-flex items-center gap-1 break-all text-accent hover:underline">
                    {u} <ExternalLink className="h-3 w-3 shrink-0" />
                  </a>
                </li>
              ))}
            </ul>
          </Block>
        ) : null}
        {task.criteria.length ? (
          <Block title="Done when">
            <ul className="list-disc space-y-0.5 pl-5 text-ink-secondary">
              {task.criteria.map((c, i) => <li key={i}>{c}</li>)}
            </ul>
          </Block>
        ) : null}

        {task.pillar === 'site' ? (
          <Block title="Actions">
            <p className="mb-2 text-ink-secondary">Site fixes are reviewed, applied and rolled back from the patch view, which shows the exact diff.</p>
            <button
              type="button"
              onClick={() => {
                onClose();
                onOpenPatch(task.id);
              }}
              className="rounded-control bg-accent px-3 py-1.5 text-[13px] font-medium text-white hover:bg-accent-hover"
            >
              Open in patch review
            </button>
          </Block>
        ) : (
          <TaskActions task={task} />
        )}
      </div>
    </>
  );
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <>
      <dt className="text-ink-muted">{label}</dt>
      <dd className="text-ink-primary">{children}</dd>
    </>
  );
}

function Block({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section>
      <h3 className="mb-1.5 text-[13px] font-medium text-ink-primary">{title}</h3>
      {children}
    </section>
  );
}

const btn = 'rounded-control bg-accent px-3 py-1.5 text-[13px] font-medium text-white hover:bg-accent-hover disabled:opacity-50';
const btnQuiet = 'rounded-control border border-line-subtle px-3 py-1.5 text-[13px] text-ink-primary hover:bg-elevated disabled:opacity-50';
const input = 'w-full rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 text-[13px] text-ink-primary';

function TaskActions({ task }: { task: BoardTask }) {
  const qc = useQueryClient();
  const refresh = () => void qc.invalidateQueries({ queryKey: [KEY] });
  const seoTaskPath = `/seo/tasks/${encodeURIComponent(task.id)}?audit_id=${encodeURIComponent(task.auditId ?? '')}`;

  const approve = useMutation({
    mutationFn: async () => {
      if (task.pillar === 'seo') {
        if (task.persisted) return api.patch(seoTaskPath, { approval_status: 'APPROVED' });
        // Bundle-only task: saving it creates the task row, approved.
        return api.post(`/seo/findings/${encodeURIComponent(task.findingId ?? task.id)}/tasks`, { audit_id: task.auditId, priority: task.priority ?? 'P1' });
      }
      return api.post(`${BASE[task.pillar as 'cro' | 'geo']}/${encodeURIComponent(task.id)}/approve`, {});
    },
    onSuccess: refresh,
  });

  const canEditStatus = task.pillar === 'geo' || (task.pillar === 'seo' && task.persisted);
  const [owner, setOwner] = useState(task.owner ?? '');
  const [workStatus, setWorkStatus] = useState('in_progress');
  const update = useMutation({
    mutationFn: () =>
      task.pillar === 'geo'
        ? api.patch(`${BASE.geo}/${encodeURIComponent(task.id)}`, { status: workStatus, owner: owner || undefined })
        : api.patch(seoTaskPath, { status: workStatus.toUpperCase(), assigned_owner: owner || undefined }),
    onSuccess: refresh,
  });

  const canDeploy = (task.pillar === 'cro' || task.pillar === 'geo') && task.approved && task.stage === 'progress';
  const [ref, setRef] = useState('');
  const deploy = useMutation({
    mutationFn: () => api.post(`${BASE[task.pillar as 'cro' | 'geo']}/${encodeURIComponent(task.id)}/deploy`, { deployment_ref: ref.trim() }),
    onSuccess: refresh,
  });

  return (
    <>
      {!task.approved && task.stage === 'approve' ? (
        <Block title="Approve">
          <p className="mb-2 text-ink-secondary">Approving records your name and time on the task. It does not change the website.</p>
          <button type="button" className={btn} disabled={approve.isPending} onClick={() => approve.mutate()}>
            {approve.isPending ? 'Approving…' : 'Approve fix'}
          </button>
          {approve.error ? <div className="mt-2"><ErrorState error={approve.error} /></div> : null}
        </Block>
      ) : null}

      {canEditStatus && task.stage !== 'verified' ? (
        <Block title="Owner and status">
          <form
            className="flex flex-wrap items-end gap-2"
            onSubmit={(e: FormEvent) => {
              e.preventDefault();
              update.mutate();
            }}
          >
            <label className="flex min-w-[180px] flex-1 flex-col gap-1 text-[12px] text-ink-secondary">
              Owner
              <input className={input} value={owner} onChange={(e) => setOwner(e.target.value)} placeholder="Name or email" />
            </label>
            <label className="flex flex-col gap-1 text-[12px] text-ink-secondary">
              Status
              <select className={input} value={workStatus} onChange={(e) => setWorkStatus(e.target.value)}>
                {task.pillar === 'geo' ? <option value="open">Open</option> : null}
                <option value="in_progress">In progress</option>
                <option value="blocked">Blocked</option>
              </select>
            </label>
            <button type="submit" className={btnQuiet} disabled={update.isPending}>
              {update.isPending ? 'Saving…' : 'Save'}
            </button>
          </form>
          {update.error ? <div className="mt-2"><ErrorState error={update.error} /></div> : null}
        </Block>
      ) : null}

      {canDeploy ? (
        <Block title="Record deployment">
          <p className="mb-2 text-ink-secondary">Once the change is live, record where it shipped (release, PR or ticket). The task then waits for verification.</p>
          <form
            className="flex flex-wrap items-end gap-2"
            onSubmit={(e: FormEvent) => {
              e.preventDefault();
              deploy.mutate();
            }}
          >
            <label className="flex min-w-[220px] flex-1 flex-col gap-1 text-[12px] text-ink-secondary">
              Deployment reference
              <input className={input} value={ref} onChange={(e) => setRef(e.target.value)} placeholder="release-2026.12 or PR URL" required minLength={2} />
            </label>
            <button type="submit" className={btn} disabled={deploy.isPending || ref.trim().length < 2}>
              {deploy.isPending ? 'Saving…' : 'Mark deployed'}
            </button>
          </form>
          {deploy.error ? <div className="mt-2"><ErrorState error={deploy.error} /></div> : null}
        </Block>
      ) : null}

      <VerifyBlock task={task} onDone={refresh} />
      {task.pillar === 'cro' || task.pillar === 'geo' ? <VerificationHistory task={task} /> : null}
      {task.pillar === 'seo' && task.findingId && task.auditId ? <CloseFinding task={task} onDone={refresh} /> : null}
    </>
  );
}

// ------------------------------------------------------------------ verification

type Row = { label: string; value: string; tone?: 'ok' | 'bad' | 'muted' };

function verifyRows(pillar: Pillar, body: Record<string, unknown>): Row[] {
  const tone = (good: boolean | null): Row['tone'] => (good === null ? 'muted' : good ? 'ok' : 'bad');
  if (pillar === 'cro') {
    const v = body as Record<string, string | unknown[]>;
    return [
      { label: 'Change is live', value: String(v.implementation_verified), tone: tone(v.implementation_verified === 'passed' ? true : v.implementation_verified === 'failed' ? false : null) },
      { label: 'Works in the browser', value: String(v.functional_verification), tone: tone(v.functional_verification === 'passed' ? true : v.functional_verification === 'failed' ? false : null) },
      { label: 'Analytics event', value: String(v.analytics_verification), tone: tone(v.analytics_verification === 'verified' ? true : v.analytics_verification === 'failed' ? false : null) },
      { label: 'Business outcome', value: String(v.business_outcome).replace(/_/g, ' '), tone: tone(v.business_outcome === 'improved' ? true : v.business_outcome === 'degraded' ? false : null) },
      { label: 'Regressions', value: String((v.regressions_detected as unknown[] | undefined)?.length ?? 0), tone: tone(!((v.regressions_detected as unknown[] | undefined)?.length)) },
    ];
  }
  if (pillar === 'geo') {
    const v = ((body.verification ?? body) as Record<string, unknown>);
    const regs = (v.regression_details as string[] | undefined) ?? [];
    return [
      { label: 'Overall', value: String(v.overall_status).replace(/_/g, ' '), tone: tone(v.overall_status === 'verified' ? true : v.overall_status === 'failed' || v.overall_status === 'regressed' ? false : null) },
      { label: 'Change is live', value: v.implementation_verified ? 'yes' : 'no', tone: tone(Boolean(v.implementation_verified)) },
      { label: 'AI answers improved', value: String(v.outcome_improved).replace(/_/g, ' ').toLowerCase(), tone: tone(v.outcome_improved === 'OBSERVED' ? true : v.outcome_improved === 'REGRESSED' ? false : null) },
      { label: 'Regressions', value: regs.length ? regs.join('; ') : 'none', tone: tone(regs.length === 0) },
      ...(((v.unavailable_tests as string[] | undefined) ?? []).length
        ? [{ label: 'Not tested', value: (v.unavailable_tests as string[]).join(', '), tone: 'muted' as const }]
        : []),
    ];
  }
  const v = body as Record<string, unknown>;
  return [
    { label: 'Result', value: String(v.verification_status ?? v.status ?? '').replace(/_/g, ' ').toLowerCase(), tone: tone(Boolean(v.passed)) },
    { label: 'Checked page', value: String(v.target_url ?? '—') },
    { label: 'Summary', value: String(v.check_summary ?? v.verification_check ?? '—') },
  ];
}

function Rows({ rows }: { rows: Row[] }) {
  return (
    <dl className="grid grid-cols-[160px_1fr] gap-x-3 gap-y-1 rounded-control border border-line-subtle bg-surface p-3">
      {rows.map((r) => (
        <div key={r.label} className="contents">
          <dt className="text-ink-muted">{r.label}</dt>
          <dd className={cn(r.tone === 'ok' && 'text-status-ok', r.tone === 'bad' && 'text-status-failed', r.tone === 'muted' && 'text-ink-muted', !r.tone && 'text-ink-primary')}>
            {r.value}
          </dd>
        </div>
      ))}
    </dl>
  );
}

function VerifyBlock({ task, onDone }: { task: BoardTask; onDone: () => void }) {
  const [targetUrl, setTargetUrl] = useState(task.urls[0] ?? '');
  const [expectedText, setExpectedText] = useState('');
  const [schemaType, setSchemaType] = useState('');
  const [live, setLive] = useState(true);
  const verify = useMutation({
    mutationFn: () => {
      const id = encodeURIComponent(task.id);
      if (task.pillar === 'cro') {
        return api.post<Record<string, unknown>>(`${BASE.cro}/${id}/verify`, {
          expected_text_present: expectedText || undefined,
          use_live_browser: live,
        });
      }
      if (task.pillar === 'geo') {
        return api.post<Record<string, unknown>>(`${BASE.geo}/${id}/verify`, {
          target_url: targetUrl || undefined,
          expected_text_present: expectedText || undefined,
          expected_schema_type: schemaType || undefined,
          live_recrawl: live,
        });
      }
      return api.post<Record<string, unknown>>(`/seo/tasks/${id}/verify?audit_id=${encodeURIComponent(task.auditId ?? '')}`, {
        target_url: targetUrl || undefined,
      });
    },
    onSuccess: onDone,
  });

  const show = task.pillar === 'seo' || ['deployed', 'attention', 'verified'].includes(task.stage);
  if (!show) return null;

  return (
    <Block title={task.stage === 'verified' ? 'Re-check' : 'Verify independently'}>
      <p className="mb-2 text-ink-secondary">
        {task.pillar === 'seo'
          ? 'Re-crawls the page now and checks the original problem is gone.'
          : 'Checks the live page against the acceptance criteria. Run by someone other than the person who deployed it (auditor or admin role).'}
      </p>
      <form
        className="space-y-2"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          verify.mutate();
        }}
      >
        {task.pillar !== 'cro' ? (
          <label className="flex flex-col gap-1 text-[12px] text-ink-secondary">
            Page to check
            <input className={input} type="url" value={targetUrl} onChange={(e) => setTargetUrl(e.target.value)} placeholder="https://…" />
          </label>
        ) : null}
        {task.pillar !== 'seo' ? (
          <label className="flex flex-col gap-1 text-[12px] text-ink-secondary">
            Text that should now be on the page (optional)
            <input className={input} value={expectedText} onChange={(e) => setExpectedText(e.target.value)} />
          </label>
        ) : null}
        {task.pillar === 'geo' ? (
          <label className="flex flex-col gap-1 text-[12px] text-ink-secondary">
            Structured data type that should be present (optional)
            <input className={input} value={schemaType} onChange={(e) => setSchemaType(e.target.value)} placeholder="Organization, FAQPage…" />
          </label>
        ) : null}
        {task.pillar !== 'seo' ? (
          <label className="flex items-center gap-2 text-[12px] text-ink-secondary">
            <input type="checkbox" checked={live} onChange={(e) => setLive(e.target.checked)} />
            {task.pillar === 'cro' ? 'Load the live page in a browser' : 'Re-crawl the live page'}
          </label>
        ) : null}
        <button type="submit" className={btn} disabled={verify.isPending}>
          {verify.isPending ? 'Checking…' : 'Run check'}
        </button>
      </form>
      {verify.error ? <div className="mt-2"><ErrorState error={verify.error} /></div> : null}
      {verify.data ? <div className="mt-3"><Rows rows={verifyRows(task.pillar, verify.data)} /></div> : null}
    </Block>
  );
}

function VerificationHistory({ task }: { task: BoardTask }) {
  const q = useQuery({
    queryKey: [KEY, 'task-detail', task.pillar, task.id],
    queryFn: () => api.get<{ verifications?: Record<string, unknown>[] }>(`${BASE[task.pillar as 'cro' | 'geo']}/${encodeURIComponent(task.id)}`),
    retry: false,
  });
  const items = [...(q.data?.verifications ?? [])].sort((a, b) => String(b.verified_at ?? '').localeCompare(String(a.verified_at ?? '')));
  if (q.isLoading || (!q.error && items.length === 0)) return null;
  return (
    <Block title={`Earlier checks (${items.length})`}>
      {q.error ? <ErrorState error={q.error} /> : null}
      <ul className="space-y-2">
        {items.slice(0, 5).map((v, i) => (
          <li key={String(v.verification_id ?? i)}>
            <p className="mb-1 text-[12px] text-ink-muted">
              {v.verified_at ? new Date(String(v.verified_at)).toLocaleString() : 'Unknown time'}
              {v.verified_by || v.verifier ? ` · ${String(v.verified_by ?? v.verifier)}` : ''}
            </p>
            <Rows rows={verifyRows(task.pillar, v)} />
          </li>
        ))}
      </ul>
    </Block>
  );
}

const CLOSE_REASONS: { value: string; label: string }[] = [
  { value: 'FALSE_POSITIVE', label: 'Not a real problem (false positive)' },
  { value: 'ACCEPTED_RISK', label: 'Known, and we accept it' },
  { value: 'DEFERRED', label: 'Later, not now' },
  { value: 'NOT_REPRODUCIBLE', label: 'Could not reproduce it' },
];

/** SEO only: close the underlying finding without a fix, with a reason that stays in its history. */
function CloseFinding({ task, onDone }: { task: BoardTask; onDone: () => void }) {
  const [reason, setReason] = useState('FALSE_POSITIVE');
  const [note, setNote] = useState('');
  const close = useMutation({
    mutationFn: () =>
      api.patch(`/seo/findings/${encodeURIComponent(task.findingId ?? '')}?audit_id=${encodeURIComponent(task.auditId ?? '')}`, {
        status: reason,
        note: note.trim() || undefined,
      }),
    onSuccess: onDone,
  });
  return (
    <details className="rounded-control border border-line-subtle p-3 text-[13px]">
      <summary className="cursor-pointer font-medium text-ink-primary">Close without fixing</summary>
      <form
        className="mt-2 space-y-2"
        onSubmit={(e) => {
          e.preventDefault();
          close.mutate();
        }}
      >
        <label className="flex flex-col gap-1 text-[12px] text-ink-secondary">
          Reason
          <select className="rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 text-[13px] text-ink-primary" value={reason} onChange={(e) => setReason(e.target.value)}>
            {CLOSE_REASONS.map((r) => (
              <option key={r.value} value={r.value}>
                {r.label}
              </option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1 text-[12px] text-ink-secondary">
          Why (kept in the finding's history)
          <input className="rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 text-[13px] text-ink-primary" required minLength={5} value={note} onChange={(e) => setNote(e.target.value)} />
        </label>
        <button type="submit" disabled={close.isPending || note.trim().length < 5} className="rounded-control border border-line-subtle px-3 py-1.5 text-[13px] hover:bg-elevated disabled:opacity-50">
          {close.isPending ? 'Saving…' : 'Close finding'}
        </button>
        {close.isSuccess ? <p className="text-[12px] text-status-ok">Closed. It will not count as fixed.</p> : null}
      </form>
      {close.error ? <ErrorState error={close.error} /> : null}
    </details>
  );
}

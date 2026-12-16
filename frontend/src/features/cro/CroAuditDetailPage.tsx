import { CroOperationsPanel } from './CroOperationsPanel';
import { useState } from 'react';
import { useParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowLeft, Pause, Play } from 'lucide-react';
import { api, ApiError } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { ConfirmDialog } from '@/components/states/ConfirmDialog';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { ResultView } from '@/features/explore/ResultView';
import { cn } from '@/lib/cn';
import { Link } from '@/lib/projectRouting';
import type { CroAudit } from './croTypes';

/** GET /cro/audits/{id} (app/routers/cro_router.py get_cro_audit). */
interface CroAuditDetail {
  audit: CroAudit;
  scorecard: Record<string, unknown> | null;
  qa_report: Record<string, unknown> | null;
}

/** CROFinding (app/cro/models.py), the fields this page shows. */
interface CroFinding {
  finding_id: string;
  category: string;
  title: string;
  description: string;
  root_cause: string;
  severity: 'critical' | 'high' | 'medium' | 'low' | 'informational';
  measurement_status: string;
  business_impact: string | null;
  recommendation: string;
  implementation_instructions: string;
  affected_urls: string[];
  acceptance_criteria: string[];
  effort: string;
  owner_role: string;
  priority_score: number;
  claim_boundary: string;
}

interface CroRecommendation {
  recommendation_id: string;
  title: string;
  summary: string;
  category: string;
  original_state: string | null;
  proposed_state: string | null;
  implementation_instructions: string;
  effort: string;
  owner_role: string;
  priority_rank: number;
  approval_status: string;
  acceptance_criteria: string[];
}

const ACTIVE = new Set(['queued', 'running', 'paused']);
const RESUMABLE = new Set(['paused', 'partial', 'failed', 'cancelled']);

const TABS = [
  { id: 'findings', label: 'Findings' },
  { id: 'recommendations', label: 'Recommendations' },
  { id: 'pages', label: 'Pages' },
  { id: 'journeys', label: 'Journeys' },
  { id: 'funnels', label: 'Funnels' },
  { id: 'ctas', label: 'CTAs' },
  { id: 'forms', label: 'Forms' },
  { id: 'elements', label: 'Elements' },
  { id: 'goals', label: 'Goals' },
  { id: 'audiences', label: 'Audiences' },
  { id: 'scores', label: 'Scorecard' },
  { id: 'evidence', label: 'Evidence' },
  { id: 'analytics', label: 'Analytics' },
  { id: 'remediation', label: 'Remediation' },
  { id: 'reports', label: 'Reports' },
  { id: 'operations', label: 'Set up and operate' },
] as const;
type TabId = (typeof TABS)[number]['id'];

const SEVERITY_STYLE: Record<CroFinding['severity'], string> = {
  critical: 'border-[var(--sev-critical)]/40 text-[var(--sev-critical)]',
  high: 'border-[var(--sev-high)]/40 text-[var(--sev-high)]',
  medium: 'border-line-subtle text-ink-primary',
  low: 'border-line-subtle text-ink-secondary',
  informational: 'border-line-subtle text-ink-muted',
};

function pct(v: number | null | undefined): string {
  return typeof v === 'number' ? `${Math.round(v)}%` : '—';
}

function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="rounded-card border border-line-subtle bg-surface p-3">
      <div className="text-[12px] text-ink-muted">{label}</div>
      <div className="mt-0.5 text-[20px] font-semibold tabular-nums text-ink-primary">{value}</div>
      {hint ? <div className="text-[11px] text-ink-muted">{hint}</div> : null}
    </div>
  );
}

function FindingsList({ items }: { items: CroFinding[] }) {
  const [open, setOpen] = useState<string | null>(null);
  if (!items.length) return <EmptyState title="No findings" description="This audit recorded no CRO findings." />;
  const sorted = [...items].sort((a, b) => b.priority_score - a.priority_score);
  return (
    <ul className="divide-y divide-line-subtle rounded-card border border-line-subtle bg-surface">
      {sorted.map((f) => (
        <li key={f.finding_id} className="p-3">
          <button
            type="button"
            className="flex w-full items-start gap-3 text-left"
            aria-expanded={open === f.finding_id}
            onClick={() => setOpen(open === f.finding_id ? null : f.finding_id)}
          >
            <span className={cn('mt-0.5 shrink-0 rounded border px-1.5 py-0.5 text-[12px] font-medium', SEVERITY_STYLE[f.severity])}>
              {f.severity}
            </span>
            <span className="min-w-0 flex-1">
              <span className="block text-[13px] font-medium text-ink-primary">{f.title}</span>
              <span className="block text-[11px] text-ink-muted">
                {f.category} · {f.measurement_status.replace(/_/g, ' ')} · effort {f.effort} · {f.owner_role}
              </span>
            </span>
            <span className="font-mono text-[11px] text-ink-muted">{Math.round(f.priority_score)}</span>
          </button>
          {open === f.finding_id ? (
            <div className="mt-3 space-y-2 pl-[72px] text-[13px] text-ink-secondary">
              <p>{f.description}</p>
              {f.root_cause ? <p><span className="font-medium text-ink-primary">Root cause: </span>{f.root_cause}</p> : null}
              {f.business_impact ? <p><span className="font-medium text-ink-primary">Impact: </span>{f.business_impact}</p> : null}
              {f.recommendation ? <p><span className="font-medium text-ink-primary">Recommendation: </span>{f.recommendation}</p> : null}
              {f.implementation_instructions ? <p className="whitespace-pre-line">{f.implementation_instructions}</p> : null}
              {f.acceptance_criteria.length ? (
                <ul className="list-disc pl-5">{f.acceptance_criteria.map((c) => <li key={c}>{c}</li>)}</ul>
              ) : null}
              {f.affected_urls.length ? (
                <div className="flex flex-wrap gap-2 text-[11px]">
                  {f.affected_urls.slice(0, 8).map((u) => (
                    <a key={u} href={u} target="_blank" rel="noreferrer noopener" className="text-accent hover:underline">{u}</a>
                  ))}
                </div>
              ) : null}
              {f.claim_boundary ? <p className="text-[11px] text-ink-muted">{f.claim_boundary}</p> : null}
            </div>
          ) : null}
        </li>
      ))}
    </ul>
  );
}

function RecommendationsList({ items }: { items: CroRecommendation[] }) {
  if (!items.length) return <EmptyState title="No recommendations" description="This audit produced no recommendations." />;
  return (
    <ul className="space-y-3">
      {[...items].sort((a, b) => a.priority_rank - b.priority_rank).map((r) => (
        <li key={r.recommendation_id} className="rounded-card border border-line-subtle bg-surface p-4">
          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded border border-line-subtle px-1.5 py-0.5 font-mono text-[10px]">P{r.priority_rank}</span>
            <h3 className="text-[14px] font-medium text-ink-primary">{r.title}</h3>
            <span className="text-[11px] text-ink-muted">{r.category} · {r.owner_role} · effort {r.effort} · {r.approval_status}</span>
          </div>
          <p className="mt-2 text-[13px] text-ink-secondary">{r.summary}</p>
          {r.original_state || r.proposed_state ? (
            <div className="mt-3 grid gap-2 text-[12px] sm:grid-cols-2">
              <div className="rounded-control bg-elevated p-2"><div className="mb-1 text-[11px] text-ink-muted">Now</div>{r.original_state ?? '—'}</div>
              <div className="rounded-control bg-elevated p-2"><div className="mb-1 text-[11px] text-ink-muted">Proposed</div>{r.proposed_state ?? '—'}</div>
            </div>
          ) : null}
        </li>
      ))}
    </ul>
  );
}

function TabContent({ auditId, tab }: { auditId: string; tab: TabId }) {
  const q = useQuery({
    queryKey: ['cro', 'audit', auditId, tab],
    queryFn: () => api.get<Record<string, unknown>>(`/cro/audits/${auditId}/${tab}`),
  });
  if (q.isLoading) return <LoadingSkeleton rows={5} />;
  if (q.isError) return <ErrorState error={q.error} onRetry={() => void q.refetch()} />;
  const data = q.data ?? {};
  if (tab === 'findings') return <FindingsList items={(data.items as CroFinding[]) ?? []} />;
  if (tab === 'recommendations') return <RecommendationsList items={(data.items as CroRecommendation[]) ?? []} />;
  // Collections come back as { items, count }; show the rows. Other tabs are documents.
  const body = Array.isArray(data.items) && Object.keys(data).every((k) => ['audit_id', 'items', 'count', 'registry'].includes(k))
    ? data.items
    : data;
  if (Array.isArray(body) && body.length === 0) return <EmptyState title={`No ${tab} recorded`} description="This audit did not record any." />;
  return <ResultView data={body} filename={`cro-${auditId}-${tab}.json`} />;
}

/** One CRO Enterprise audit: status, scores, coverage and every artifact it produced. */
export function CroAuditDetailPage() {
  const { auditId = '' } = useParams<{ auditId: string }>();
  const qc = useQueryClient();
  const [tab, setTab] = useState<TabId>('findings');
  const [confirmCancel, setConfirmCancel] = useState(false);

  const detail = useQuery({
    queryKey: ['cro', 'audit', auditId],
    queryFn: () => api.get<CroAuditDetail>(`/cro/audits/${auditId}`),
    enabled: Boolean(auditId),
    refetchInterval: (query) => (query.state.data && ACTIVE.has(query.state.data.audit.status) ? 5000 : false),
  });

  const refresh = () => void qc.invalidateQueries({ queryKey: ['cro', 'audit', auditId] });
  const cancel = useMutation({ mutationFn: () => api.post(`/cro/audits/${auditId}/cancel`), onSuccess: refresh });
  const resume = useMutation({ mutationFn: () => api.post(`/cro/audits/${auditId}/resume`), onSuccess: refresh, onSettled: refresh });

  if (detail.isLoading) return <LoadingSkeleton rows={8} />;
  if (detail.isError) {
    if (detail.error instanceof ApiError && detail.error.status === 404) {
      return <EmptyState title="CRO audit not found" description="It may belong to another organisation, or it was removed." />;
    }
    return <ErrorState error={detail.error} onRetry={() => void detail.refetch()} />;
  }
  const a = detail.data!.audit;
  const actionError = cancel.error ?? resume.error;

  return (
    <div className="space-y-5">
      <Link to="/cro/history" className="inline-flex items-center gap-1 text-[12px] text-ink-secondary hover:text-ink-primary">
        <ArrowLeft className="h-3.5 w-3.5" /> CRO history
      </Link>
      <PageHeader
        title={`CRO audit · ${a.domain}`}
        description={`${a.target_url} · ${a.mode} mode · started ${a.started_at ? new Date(a.started_at).toLocaleString() : '—'}`}
        actions={
          <>
            <span className="rounded border border-line-subtle px-2 py-1 font-mono text-[11px] uppercase">
              {a.status}{ACTIVE.has(a.status) ? ` · ${a.current_stage}` : ''}
            </span>
            {ACTIVE.has(a.status) ? (
              <button type="button" onClick={() => setConfirmCancel(true)} disabled={cancel.isPending}
                className="inline-flex items-center gap-1.5 rounded-control border border-line-subtle px-3 py-1.5 text-[13px] text-ink-secondary hover:bg-elevated disabled:opacity-50">
                <Pause className="h-3.5 w-3.5" /> Cancel
              </button>
            ) : null}
            {RESUMABLE.has(a.status) ? (
              <button type="button" onClick={() => resume.mutate()} disabled={resume.isPending}
                className="inline-flex items-center gap-1.5 rounded-control bg-accent px-3 py-1.5 text-[13px] font-medium text-white hover:bg-accent-hover disabled:opacity-50">
                <Play className="h-3.5 w-3.5" /> {resume.isPending ? 'Resuming…' : 'Resume'}
              </button>
            ) : null}
          </>
        }
      />
      {actionError ? <ErrorState error={actionError} /> : null}

      <div className="grid gap-3 sm:grid-cols-3 lg:grid-cols-6">
        <Stat label="Experience score" value={typeof a.experience_score === 'number' ? String(Math.round(a.experience_score)) : '—'} />
        <Stat label="Measurement score" value={typeof a.measurement_score === 'number' ? String(Math.round(a.measurement_score)) : '—'}
          hint={a.analytics_connected ? 'Analytics connected' : 'No analytics connected'} />
        <Stat label="Findings" value={String(a.findings_count)} hint={`${a.critical_findings_count} critical`} />
        <Stat label="Pages audited" value={String(a.pages_audited)} />
        <Stat label="Scope / evidence" value={`${pct(a.scope_coverage_pct)} / ${pct(a.evidence_coverage_pct)}`} hint={`Test coverage ${pct(a.test_coverage_pct)}`} />
        <Stat label="QA" value={a.qa_status.replace(/_/g, ' ')} />
      </div>

      {a.limitations.length ? (
        <div className="rounded-card border border-line-subtle bg-elevated p-3 text-[12px] text-ink-secondary">
          <div className="mb-1 font-medium text-ink-primary">Limitations of this audit</div>
          <ul className="list-disc space-y-0.5 pl-5">{a.limitations.map((l) => <li key={l}>{l}</li>)}</ul>
        </div>
      ) : null}

      <div role="tablist" aria-label="Audit sections" className="flex flex-wrap gap-1 border-b border-line-subtle">
        {TABS.map((t) => (
          <button key={t.id} role="tab" type="button" aria-selected={tab === t.id} onClick={() => setTab(t.id)}
            className={cn('-mb-px border-b-2 px-3 py-2 text-[13px]', tab === t.id ? 'border-accent font-medium text-accent' : 'border-transparent text-ink-secondary hover:text-ink-primary')}>
            {t.label}
          </button>
        ))}
      </div>
      <div role="tabpanel">
        {tab === 'operations' ? (
          <CroOperationsPanel auditId={auditId} domain={a.domain} targetUrl={a.target_url} />
        ) : (
          <TabContent key={tab} auditId={auditId} tab={tab} />
        )}
      </div>

      <ConfirmDialog
        open={confirmCancel}
        title="Cancel this CRO audit?"
        description="The audit stops at its current stage. You can resume it later; work already done is kept."
        confirmLabel="Cancel audit"
        destructive
        pending={cancel.isPending}
        onCancel={() => setConfirmCancel(false)}
        onConfirm={() => {
          setConfirmCancel(false);
          cancel.mutate();
        }}
      />
    </div>
  );
}

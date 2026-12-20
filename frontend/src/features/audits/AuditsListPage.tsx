import { useMemo, useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Activity, BookOpen, CheckCircle2, Plus, Search, Trash2 } from 'lucide-react';
import { useLocation, useSearchParams } from 'react-router-dom';
import { Link } from '@/lib/projectRouting';
import { api } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { ConfirmDialog } from '@/components/states/ConfirmDialog';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { auditStatusLabel, isRunningAudit, useAnalysesList } from '@/features/dashboard/api';
import { useUiStore } from '@/stores/uiStore';
import { RunningNow } from './RunningNow';

export function AuditsListPage() {
  const { pathname } = useLocation();
  const isRunningPage = pathname.endsWith('/running');
  const isHistoryPage = pathname.endsWith('/history');
  const [params, setParams] = useSearchParams();
  const [deleteTarget, setDeleteTarget] = useState<{ id: string; domain: string } | null>(null);
  const queryClient = useQueryClient();
  const activeAuditId = useUiStore((s) => s.context.auditId);
  const selectAudit = useUiStore((s) => s.selectAudit);

  const q = params.get('q') ?? '';
  const defaultFilter = pathname.endsWith('/running')
    ? 'running'
    : pathname.endsWith('/history')
      ? 'completed'
      : 'all';
  const statusFilter = params.get('status') ?? defaultFilter;
  const query = useAnalysesList(100, {
    refetchInterval: (q) => (q.state.data?.some((a) => isRunningAudit(a.status)) ? 5000 : false),
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) => api.delete(`/analyses/${id}`),
    onSuccess: () => {
      setDeleteTarget(null);
      void queryClient.invalidateQueries({ queryKey: ['analyses', 'list'] });
    },
  });

  const rows = useMemo(() => {
    const list = Array.isArray(query.data) ? query.data : [];
    return list.filter((item) => {
      const matchesQ =
        !q ||
        item.domain.toLowerCase().includes(q.toLowerCase()) ||
        item.analysis_id.toLowerCase().includes(q.toLowerCase());
      const st = String(item.status).toLowerCase();
      const matchesStatus =
        statusFilter === 'all' ||
        (statusFilter === 'running' ? isRunningAudit(st) : st === statusFilter);
      return matchesQ && matchesStatus;
    });
  }, [query.data, q, statusFilter]);

  if (query.isLoading) return <LoadingSkeleton rows={6} />;
  if (query.error) return <ErrorState error={query.error} onRetry={() => void query.refetch()} />;

  return (
    <div className="space-y-4">
      <PageHeader
        title={isRunningPage ? 'Running Audits' : isHistoryPage ? 'Audit History' : 'Audits'}
        description={
          isRunningPage
            ? 'Audits that are queued or still executing. This list refreshes every few seconds.'
            : 'Manage workspace audit runs, monitor live execution, and inspect completed reports.'
        }
        actions={
          <>
            <Link
              to="/audits/templates"
              className="rounded-control border border-line-subtle bg-surface px-3.5 py-2 text-[13px] font-medium text-ink-primary hover:bg-elevated"
            >
              Presets
            </Link>
            <Link
              to="/audits/new"
              className="inline-flex items-center gap-1.5 rounded-control bg-accent px-3.5 py-2 text-[13px] font-medium text-white hover:bg-accent-hover"
            >
              <Plus className="h-4 w-4" />
              New Audit
            </Link>
          </>
        }
      />

      {!isRunningPage ? <RunningNow audits={query.data ?? []} /> : null}

      <div className="flex flex-wrap items-center gap-3 rounded-card border border-line-subtle bg-surface p-3">
        <div className="relative min-w-[220px] flex-1">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink-muted" />
          <input
            value={q}
            onChange={(e) => {
              const next = new URLSearchParams(params);
              if (e.target.value) next.set('q', e.target.value);
              else next.delete('q');
              setParams(next, { replace: true });
            }}
            placeholder="Filter loaded audits by domain or ID…"
            className="w-full rounded-control border border-line-subtle bg-elevated py-1.5 pl-8 pr-3 text-[13px] text-ink-primary"
          />
        </div>
        <select
          aria-label="Filter by status"
          value={statusFilter}
          onChange={(e) => {
            const next = new URLSearchParams(params);
            if (e.target.value === 'all' && defaultFilter === 'all') next.delete('status');
            else next.set('status', e.target.value);
            setParams(next, { replace: true });
          }}
          className="rounded-control border border-line-subtle bg-surface px-3 py-1.5 text-[13px] text-ink-primary"
        >
          <option value="all">All statuses</option>
          <option value="completed">Completed</option>
          <option value="running">Running</option>
          <option value="queued">Queued</option>
          <option value="failed">Failed</option>
          <option value="paused">Paused</option>
        </select>
      </div>

      {rows.length === 0 ? (
        <EmptyState
          variant={q || statusFilter !== 'all' ? 'filtered' : 'no_data'}
          title={
            isRunningPage && statusFilter === 'running' && !q
              ? 'No audits are running'
              : q || statusFilter !== 'all'
                ? 'No audits match your filters'
                : 'No audits yet'
          }
          description={
            isRunningPage && statusFilter === 'running' && !q
              ? 'Start an audit from New Audit. In-progress stages such as ingesting and specialist execution appear here.'
              : q || statusFilter !== 'all'
                ? 'Adjust or clear your filter criteria.'
                : 'Create your first audit to start measuring website intelligence.'
          }
        />
      ) : (
        <div className="overflow-x-auto rounded-card border border-line-subtle bg-surface">
          <table className="w-full border-collapse text-left text-[13px]">
            <thead>
              <tr className="border-b border-line-subtle bg-elevated text-[12px] font-medium text-ink-muted">
                <th className="px-[var(--cell-px)] py-2.5">Domain</th>
                <th className="px-[var(--cell-px)] py-2.5">Status</th>
                <th className="px-[var(--cell-px)] py-2.5">Progress</th>
                <th className="px-[var(--cell-px)] py-2.5">Pages</th>
                <th className="px-[var(--cell-px)] py-2.5">Score</th>
                <th className="px-[var(--cell-px)] py-2.5">Started</th>
                <th className="px-[var(--cell-px)] py-2.5 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line-subtle">
              {rows.map((run) => (
                <tr key={run.analysis_id} className="h-[var(--row-height)] hover:bg-elevated/60">
                  <td className="px-[var(--cell-px)]">
                    <Link
                      to={`/audits/${run.analysis_id}/overview`}
                      className="font-medium text-ink-primary hover:text-accent"
                    >
                      {run.domain}
                    </Link>
                    <div className="font-mono text-[11px] text-ink-muted">{run.analysis_id}</div>
                  </td>
                  <td className="px-[var(--cell-px)] font-mono text-[12px] text-ink-secondary">
                    {auditStatusLabel(run.status)}
                  </td>
                  <td className="tabular-nums px-[var(--cell-px)] font-mono text-[12px]">
                    {typeof run.progress === 'number' ? `${Math.round(run.progress)}%` : '—'}
                  </td>
                  <td className="tabular-nums px-[var(--cell-px)] font-mono text-[12px]">
                    {typeof run.page_count === 'number' ? run.page_count : '—'}
                  </td>
                  <td className="tabular-nums px-[var(--cell-px)] font-mono text-[12px]">
                    {typeof run.score_overall === 'number' ? Math.round(run.score_overall) : 'Not measured'}
                    {typeof run.score_overall === 'number' && run.score_confidence ? (
                      <div
                        className="text-[10px] text-ink-muted"
                        title="Confidence reflects how much of the score was measured and how many discovered URLs were inspected."
                      >
                        {run.score_confidence.toLowerCase()} confidence
                        {run.score_basis === 'SAMPLE' && run.url_coverage ? ` · sample ${run.url_coverage} URLs` : ''}
                      </div>
                    ) : null}
                  </td>
                  <td className="px-[var(--cell-px)] font-mono text-[11px] text-ink-muted">
                    {run.started_at ? new Date(run.started_at).toLocaleString() : '—'}
                  </td>
                  <td className="px-[var(--cell-px)] text-right">
                    <div className="inline-flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() =>
                          selectAudit({
                            analysis_id: run.analysis_id,
                            domain: run.domain,
                            status: String(run.status),
                          })
                        }
                        title="Scope entire workspace to this audit"
                        className={`inline-flex items-center gap-1 rounded-control border px-2 py-1 text-[12px] ${
                          activeAuditId === run.analysis_id
                            ? 'border-accent bg-accent-soft font-medium text-accent'
                            : 'border-line-subtle text-ink-secondary hover:bg-elevated hover:text-accent'
                        }`}
                      >
                        <CheckCircle2 className="h-3.5 w-3.5" />
                        {activeAuditId === run.analysis_id ? 'Active' : 'Select'}
                      </button>
                      <Link
                        to={`/execution/${run.analysis_id}`}
                        title="Live Audit Studio"
                        className="inline-flex items-center gap-1 rounded-control border border-line-subtle px-2 py-1 text-[12px] text-ink-secondary hover:bg-elevated hover:text-accent"
                      >
                        <Activity className="h-3.5 w-3.5" />
                        Studio
                      </Link>
                      <Link
                        to={`/reports/${run.analysis_id}`}
                        title="Report Workspace"
                        className="inline-flex items-center gap-1 rounded-control border border-line-subtle px-2 py-1 text-[12px] text-ink-secondary hover:bg-elevated hover:text-accent"
                      >
                        <BookOpen className="h-3.5 w-3.5" />
                        Report
                      </Link>
                      <button
                        type="button"
                        onClick={() => setDeleteTarget({ id: run.analysis_id, domain: run.domain })}
                        title="Delete audit"
                        aria-label={`Delete audit ${run.analysis_id}`}
                        className="inline-flex items-center rounded-control border border-line-subtle p-1 text-ink-muted hover:border-[var(--sev-critical)] hover:text-[var(--sev-critical)]"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="border-t border-line-subtle bg-elevated px-4 py-2 text-[11px] text-ink-muted">
            Loaded {rows.length} of {query.data?.length ?? 0} audits (backend returned list).
          </div>
        </div>
      )}

      {deleteMutation.error ? <ErrorState error={deleteMutation.error} /> : null}
      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title="Delete audit run?"
        description={
          deleteTarget
            ? `Permanently delete audit ${deleteTarget.id} (${deleteTarget.domain})? This cannot be undone.`
            : ''
        }
        confirmLabel={deleteMutation.isPending ? 'Deleting…' : 'Delete Audit'}
        destructive
        onCancel={() => setDeleteTarget(null)}
        onConfirm={() => {
          if (deleteTarget) deleteMutation.mutate(deleteTarget.id);
        }}
      />
    </div>
  );
}

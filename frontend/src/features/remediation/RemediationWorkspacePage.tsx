import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CheckCircle2, Download, RotateCcw, ShieldCheck, XCircle } from 'lucide-react';
import { useSearchParams } from 'react-router-dom';
import { api, API_BASE } from '@/api/client';
import { PageHeader } from '@/components/shell/PageHeader';
import { EmptyState, ErrorState, LoadingSkeleton } from '@/components/states/DataStates';
import { ConfirmDialog } from '@/components/states/ConfirmDialog';
import { ProvenanceBadge } from '@/components/trust/ProvenanceBadge';
import { useAnalysesList } from '@/features/dashboard/api';

interface RemediationPatch {
  patch_id?: string;
  id?: string;
  title?: string;
  finding_id?: string;
  patch_type?: string;
  risk_level?: string;
  status?: string;
  release_status?: string;
  ast_valid?: boolean | null;
  diff?: string | null;
  code?: string | null;
  rollback_recipe?: string | null;
}

interface PatchesResponse {
  patches?: RemediationPatch[];
}

type RemTab = 'overview' | 'kanban' | 'patches' | 'approvals' | 'verification';
type PatchAction = 'approve' | 'reject' | 'apply' | 'rollback' | 'verify';

const KANBAN_STATUSES = [
  'OPEN',
  'TRIAGED',
  'APPROVED',
  'IN_PROGRESS',
  'FIX_APPLIED',
  'READY_FOR_RETEST',
  'VERIFICATION_PENDING',
  'FIXED',
  'VERIFIED',
  'RETEST_FAILED',
] as const;

export function RemediationWorkspacePage({ initialTab = 'overview' }: { initialTab?: RemTab }) {
  const [params, setParams] = useSearchParams();
  const [tab, setTab] = useState<RemTab>(initialTab);
  const [selectedPatch, setSelectedPatch] = useState<RemediationPatch | null>(null);
  const [pendingAction, setPendingAction] = useState<{ patchId: string; action: PatchAction } | null>(null);
  const queryClient = useQueryClient();

  const analysesQuery = useAnalysesList(30);
  const analyses = useMemo(() => analysesQuery.data ?? [], [analysesQuery.data]);
  const selectedAuditId =
    params.get('audit') ||
    analyses.find((a) => String(a.status).toLowerCase() === 'completed')?.analysis_id ||
    analyses[0]?.analysis_id ||
    null;

  const patchesQuery = useQuery({
    queryKey: ['remediation', 'patches', selectedAuditId],
    queryFn: () => api.get<PatchesResponse | RemediationPatch[]>(`/remediation/patches/${selectedAuditId}`),
    enabled: Boolean(selectedAuditId),
  });

  const patchActionMutation = useMutation({
    mutationFn: ({ patchId, action }: { patchId: string; action: PatchAction }) =>
      api.post(`/remediation/patches/${patchId}/${action}`),
    onSuccess: () => {
      setPendingAction(null);
      void queryClient.invalidateQueries({ queryKey: ['remediation', 'patches', selectedAuditId] });
    },
  });

  const verifyAllMutation = useMutation({
    mutationFn: () => api.post(`/remediation/verify-all/${selectedAuditId}`),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['remediation', 'patches', selectedAuditId] });
    },
  });

  if (analysesQuery.isLoading || patchesQuery.isLoading) return <LoadingSkeleton rows={6} />;
  if (patchesQuery.error) {
    return <ErrorState error={patchesQuery.error} onRetry={() => void patchesQuery.refetch()} />;
  }

  const patches = Array.isArray(patchesQuery.data)
    ? patchesQuery.data
    : patchesQuery.data?.patches ?? [];

  const visiblePatches =
    tab === 'approvals'
      ? patches.filter((p) => String(p.release_status ?? p.status ?? '').toUpperCase().includes('PENDING'))
      : patches;

  const activePatch = selectedPatch ?? visiblePatches[0] ?? null;
  const activePatchId = activePatch?.patch_id ?? activePatch?.id ?? '';

  return (
    <div className="space-y-5">
      <PageHeader
        title="Remediation & Action Management"
        description="Safe engineering lifecycle: Finding → Patch Diff Review → Approval → Apply → Verification & Retest."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {analyses.length > 0 ? (
              <select
                aria-label="Select audit for remediation"
                value={selectedAuditId ?? ''}
                onChange={(e) => {
                  const next = new URLSearchParams(params);
                  next.set('audit', e.target.value);
                  setParams(next, { replace: true });
                }}
                className="rounded-control border border-line-subtle bg-surface px-2.5 py-1.5 font-mono text-[12px]"
              >
                {analyses.map((a) => (
                  <option key={a.analysis_id} value={a.analysis_id}>
                    {a.domain}
                  </option>
                ))}
              </select>
            ) : null}
            {selectedAuditId ? (
              <a
                href={`${API_BASE}/remediation/download-pack/${selectedAuditId}`}
                className="inline-flex items-center gap-1.5 rounded-control border border-line-subtle bg-surface px-3 py-1.5 text-[12px] font-medium text-ink-primary hover:bg-elevated"
              >
                <Download className="h-3.5 w-3.5" />
                Download Patch Pack
              </a>
            ) : null}
          </div>
        }
      />

      <div className="flex flex-wrap gap-1 border-b border-line-subtle pb-2" role="tablist">
        {(
          [
            ['overview', 'Command Centre'],
            ['kanban', 'Kanban Board'],
            ['patches', 'Patches & Diff Review'],
            ['approvals', 'Approvals Queue'],
            ['verification', 'Verification & Retests'],
          ] as const
        ).map(([id, label]) => (
          <button
            key={id}
            role="tab"
            type="button"
            aria-selected={tab === id}
            onClick={() => setTab(id)}
            className={`rounded-control px-3 py-1.5 text-[12px] font-medium ${
              tab === id
                ? 'bg-accent-soft text-accent'
                : 'text-ink-secondary hover:bg-elevated hover:text-ink-primary'
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {patchActionMutation.error ? <ErrorState error={patchActionMutation.error} /> : null}

      {tab === 'kanban' ? (
        <div className="flex gap-3 overflow-x-auto pb-2">
          {KANBAN_STATUSES.map((col) => {
            const colItems = patches.filter(
              (p) => String(p.status ?? 'OPEN').toUpperCase() === col,
            );
            return (
              <div
                key={col}
                className="w-60 shrink-0 rounded-card border border-line-subtle bg-surface p-3"
              >
                <div className="flex items-center justify-between font-mono text-[11px] font-semibold text-ink-secondary">
                  <span>{col}</span>
                  <span className="tabular-nums">{colItems.length}</span>
                </div>
                <ul className="mt-2.5 space-y-2">
                  {colItems.length === 0 ? (
                    <li className="text-[11px] text-ink-muted">No items</li>
                  ) : (
                    colItems.map((p, i) => (
                      <li
                        key={p.patch_id ?? p.id ?? i}
                        className="rounded-control border border-line-subtle bg-elevated p-2.5 text-[12px] text-ink-primary"
                      >
                        {p.title || p.patch_type || p.patch_id}
                      </li>
                    ))
                  )}
                </ul>
              </div>
            );
          })}
        </div>
      ) : tab === 'verification' ? (
        <div className="space-y-4 rounded-card border border-line-subtle bg-surface p-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-[15px] font-semibold text-ink-primary">
                Remediation Verification & Retests
              </h2>
              <p className="text-[12px] text-ink-secondary">
                Running Verify All re-crawls affected URLs and may incur compute time.
              </p>
            </div>
            <button
              type="button"
              disabled={!selectedAuditId || verifyAllMutation.isPending}
              onClick={() => verifyAllMutation.mutate()}
              className="inline-flex items-center gap-1.5 rounded-control bg-accent px-3.5 py-2 text-[12px] font-medium text-white hover:bg-accent-hover disabled:opacity-50"
            >
              <ShieldCheck className="h-4 w-4" />
              {verifyAllMutation.isPending ? 'Verifying…' : 'Verify All Fixes'}
            </button>
          </div>
          {verifyAllMutation.error ? <ErrorState error={verifyAllMutation.error} /> : null}
        </div>
      ) : visiblePatches.length === 0 ? (
        <EmptyState
          title="No remediation patches in this queue"
          description="Generated code and configuration patches appear here once an audit produces actionable remediation items."
        />
      ) : (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
          <div className="rounded-card border border-line-subtle bg-surface p-3 lg:col-span-4">
            <div className="mb-2 text-[12px] font-semibold text-ink-primary">
              Patches ({visiblePatches.length})
            </div>
            <ul className="space-y-1">
              {visiblePatches.map((p, idx) => {
                const pid = p.patch_id ?? p.id ?? String(idx);
                const selected = pid === activePatchId;
                return (
                  <li key={pid}>
                    <button
                      type="button"
                      onClick={() => setSelectedPatch(p)}
                      className={`w-full rounded-control border px-3 py-2 text-left text-[12px] ${
                        selected
                          ? 'border-accent bg-accent-soft text-accent'
                          : 'border-line-subtle bg-elevated/40 text-ink-primary hover:border-line-strong'
                      }`}
                    >
                      <div className="truncate font-medium">{p.title || p.patch_type || pid}</div>
                      <div className="mt-0.5 font-mono text-[10px] opacity-75">
                        {p.status ?? 'PROPOSED'} · risk: {p.risk_level ?? 'unknown'}
                      </div>
                    </button>
                  </li>
                );
              })}
            </ul>
          </div>

          <div className="space-y-4 rounded-card border border-line-subtle bg-surface p-5 lg:col-span-8">
            {activePatch ? (
              <>
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <div className="flex items-center gap-2">
                      <ProvenanceBadge epistemicClass="RECOMMENDATION" />
                      <span className="font-mono text-[11px] text-ink-muted">
                        status: {activePatch.status ?? 'PROPOSED'}
                      </span>
                      {typeof activePatch.ast_valid === 'boolean' ? (
                        <span className="font-mono text-[11px] text-ink-muted">
                          AST: {activePatch.ast_valid ? 'valid' : 'invalid'}
                        </span>
                      ) : null}
                    </div>
                    <h2 className="mt-2 text-[16px] font-semibold text-ink-primary">
                      {activePatch.title || activePatchId}
                    </h2>
                  </div>

                  {activePatchId ? (
                    <div className="flex flex-wrap gap-1.5">
                      <button
                        type="button"
                        onClick={() => setPendingAction({ patchId: activePatchId, action: 'approve' })}
                        className="inline-flex items-center gap-1 rounded-control border border-line-subtle bg-surface px-2.5 py-1 text-[12px] font-medium text-ink-primary hover:bg-elevated"
                      >
                        <CheckCircle2 className="h-3.5 w-3.5 text-[var(--status-ok)]" />
                        Approve
                      </button>
                      <button
                        type="button"
                        onClick={() => setPendingAction({ patchId: activePatchId, action: 'reject' })}
                        className="inline-flex items-center gap-1 rounded-control border border-line-subtle bg-surface px-2.5 py-1 text-[12px] font-medium text-ink-primary hover:bg-elevated"
                      >
                        <XCircle className="h-3.5 w-3.5 text-[var(--sev-critical)]" />
                        Reject
                      </button>
                      <button
                        type="button"
                        onClick={() => setPendingAction({ patchId: activePatchId, action: 'apply' })}
                        className="rounded-control bg-accent px-2.5 py-1 text-[12px] font-medium text-white hover:bg-accent-hover"
                      >
                        Apply
                      </button>
                      <button
                        type="button"
                        onClick={() => setPendingAction({ patchId: activePatchId, action: 'rollback' })}
                        className="inline-flex items-center gap-1 rounded-control border border-[var(--sev-critical)]/40 px-2.5 py-1 text-[12px] font-medium text-[var(--sev-critical)] hover:bg-[var(--sev-critical-bg)]"
                      >
                        <RotateCcw className="h-3.5 w-3.5" />
                        Rollback
                      </button>
                    </div>
                  ) : null}
                </div>

                <pre className="max-h-80 overflow-auto rounded-control border border-line-subtle bg-elevated p-4 font-mono text-[12px] text-ink-primary">
                  {activePatch.diff || activePatch.code || 'No patch diff returned.'}
                </pre>

                {activePatch.rollback_recipe ? (
                  <div className="rounded-control border border-line-subtle bg-elevated/60 p-3 text-[12px]">
                    <div className="font-semibold text-ink-primary">Rollback Recipe</div>
                    <pre className="mt-1 whitespace-pre-wrap font-mono text-[11px] text-ink-secondary">
                      {activePatch.rollback_recipe}
                    </pre>
                  </div>
                ) : null}
              </>
            ) : null}
          </div>
        </div>
      )}

      <ConfirmDialog
        open={Boolean(pendingAction)}
        title={`Confirm patch ${pendingAction?.action ?? ''}`}
        description={`This will invoke POST /api/v1/remediation/patches/${pendingAction?.patchId}/${pendingAction?.action} and refresh backend state.`}
        confirmLabel={`Confirm ${pendingAction?.action ?? ''}`}
        destructive={pendingAction?.action === 'reject' || pendingAction?.action === 'rollback'}
        pending={patchActionMutation.isPending}
        onCancel={() => setPendingAction(null)}
        onConfirm={() => {
          if (pendingAction) patchActionMutation.mutate(pendingAction);
        }}
      />
    </div>
  );
}
